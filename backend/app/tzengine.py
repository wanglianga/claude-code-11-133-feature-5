"""虚构偏移表时区引擎（服务端权威实现）。

核心约定
--------
* 所有时间坐标都是「自表中 epoch_utc 起算的 UTC 整数分钟」(int)。
* 偏移表每个段为左闭右开 ``[start_utc_min, end_utc_min)``，段内偏移
  ``offset_min`` 为相对 UTC 的整数分钟。
* 本地墙钟坐标 ``local_min = utc_min + offset_min``，与 epoch 同日的
  朴素墙钟轴对齐（epoch 为 2026-01-01T00:00Z，其朴素本地轴零点即
  2026-01-01 00:00 墙钟）。
* UTC -> 本地永远唯一（段覆盖范围内）。
* 本地 -> UTC 可能 0 解（跳变空缺）或 2 解（回拨重复）；0 解由调用方
  拒绝，2 解必须由用户明确选择早一次/晚一次。
* 覆盖范围外抛 ``OutOfCoverage``，绝不回退浏览器/系统时区。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TABLE_PATH = REPO_ROOT / "tz" / "offset_table.json"

MINUTES_PER_DAY = 1440


class TzError(ValueError):
    """时区引擎基础错误。"""


class UnknownZone(TzError):
    """偏移表中没有该虚构时区。"""


class OutOfCoverage(TzError):
    """请求时间落在偏移表覆盖范围之外。"""


class NonexistentLocalTime(TzError):
    """本地墙钟时间在偏移表中没有任何对应 UTC 时刻（跳变空缺，零解）。"""

    def __init__(self, zone_id: str, local_min: int):
        self.zone_id = zone_id
        self.local_min = local_min
        super().__init__(
            f"zone {zone_id}: 本地墙钟分钟 {local_min} "
            f"({format_local_min(local_min)}) 在偏移表中不存在（零解）"
        )


class AmbiguousLocalTime(TzError):
    """本地墙钟时间对应两个 UTC 时刻（回拨重复，两解），需用户选择。"""

    def __init__(self, zone_id: str, local_min: int, candidates: list["LocalCandidate"]):
        self.zone_id = zone_id
        self.local_min = local_min
        self.candidates = candidates
        super().__init__(
            f"zone {zone_id}: 本地墙钟分钟 {local_min} 有 {len(candidates)} 个解，"
            f"必须明确选择早一次或晚一次"
        )


@dataclass(frozen=True)
class Segment:
    start_utc_min: int
    end_utc_min: int
    offset_min: int

    def contains_utc(self, utc_min: int) -> bool:
        return self.start_utc_min <= utc_min < self.end_utc_min

    def wall_interval(self) -> tuple[int, int]:
        """该段在本地墙钟轴上覆盖的左闭右开区间。"""
        return self.start_utc_min + self.offset_min, self.end_utc_min + self.offset_min


@dataclass(frozen=True)
class Zone:
    id: str
    name: str
    description: str
    segments: tuple[Segment, ...]

    def offset_at(self, utc_min: int) -> int:
        for seg in self.segments:
            if seg.contains_utc(utc_min):
                return seg.offset_min
        raise OutOfCoverage(
            f"zone {self.id}: UTC 分钟 {utc_min} 超出偏移表覆盖范围 "
            f"[{self.segments[0].start_utc_min}, {self.segments[-1].end_utc_min})"
        )


@dataclass(frozen=True)
class LocalCandidate:
    """本地反解的一个实际时刻候选。"""

    utc_min: int
    offset_min: int
    segment_index: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "utc_min": self.utc_min,
            "offset_min": self.offset_min,
            "segment_index": self.segment_index,
            "utc_label": format_utc_min(self.utc_min),
            "local_label": format_local_min(self.utc_min + self.offset_min),
        }


@dataclass(frozen=True)
class GeometryPiece:
    """事件 UTC 区间与某个偏移段、某个本地日相交得到的投影片段。"""

    start_utc_min: int
    end_utc_min: int
    start_local_min: int
    end_local_min: int
    offset_min: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_utc_min": self.start_utc_min,
            "end_utc_min": self.end_utc_min,
            "start_local_min": self.start_local_min,
            "end_local_min": self.end_local_min,
            "offset_min": self.offset_min,
        }


@dataclass(frozen=True)
class DaySlice:
    """事件在某显示区本地日的切片（同一事件可有多日切片，全部指向同一 event_uid）。"""

    event_uid: str
    zone_id: str
    date: str  # YYYY-MM-DD（显示区本地日）
    start_utc_min: int
    end_utc_min: int
    start_local_min: int  # 当日墙钟分钟（0..1440 坐标，跨段时取几何最小）
    end_local_min: int
    layout_start: int  # 分栏用投影起点（墙钟坐标）
    layout_end: int
    geometry: tuple[GeometryPiece, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_uid": self.event_uid,
            "zone_id": self.zone_id,
            "date": self.date,
            "start_utc_min": self.start_utc_min,
            "end_utc_min": self.end_utc_min,
            "start_local_min": self.start_local_min,
            "end_local_min": self.end_local_min,
            "layout_start": self.layout_start,
            "layout_end": self.layout_end,
            "geometry": [p.to_dict() for p in self.geometry],
        }


# ---------------------------------------------------------------------------
# 表加载与校验
# ---------------------------------------------------------------------------

_TABLE_CACHE: dict[str, Any] | None = None


def epoch_date(table: dict[str, Any] | None = None) -> date:
    table = table or load_table()
    raw = table["epoch_utc"]
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    return datetime.fromisoformat(raw).astimezone(timezone.utc).date()


def load_table(path: str | Path | None = None, *, force: bool = False) -> dict[str, Any]:
    global _TABLE_CACHE
    if path is None and _TABLE_CACHE is not None and not force:
        return _TABLE_CACHE
    candidates: list[Path] = []
    if path is not None:
        candidates.append(Path(path))
    else:
        env_path = Path(__import__("os").environ.get("TZ_TABLE_PATH", "")) if __import__("os").environ.get("TZ_TABLE_PATH") else None
        if env_path is not None:
            candidates.append(env_path)
        candidates.append(DEFAULT_TABLE_PATH)
        candidates.append(Path(__file__).resolve().parent / "data" / "offset_table.json")
    last_err: Exception | None = None
    for cand in candidates:
        try:
            data = json.loads(cand.read_text(encoding="utf-8"))
            validate_table(data)
            if path is None:
                _TABLE_CACHE = data
            return data
        except (OSError, json.JSONDecodeError, TzError) as exc:  # pragma: no cover - 路径分支
            last_err = exc
    raise FileNotFoundError(f"找不到合法偏移表，尝试过: {[str(c) for c in candidates]}; 最后错误: {last_err}")


def validate_table(table: dict[str, Any]) -> None:
    if table.get("schema") != "fictional-offset-table/v1":
        raise TzError("偏移表 schema 标识不正确")
    if not table.get("zones"):
        raise TzError("偏移表没有 zones")
    for zone in table["zones"]:
        segs = zone.get("segments", [])
        if not segs:
            raise TzError(f"zone {zone.get('id')} 没有 segments")
        prev_end: int | None = None
        for i, seg in enumerate(segs):
            for key in ("start_utc_min", "end_utc_min", "offset_min"):
                if not isinstance(seg.get(key), int) or isinstance(seg.get(key), bool):
                    raise TzError(f"zone {zone['id']} segment {i} 的 {key} 必须是整数")
            if seg["end_utc_min"] <= seg["start_utc_min"]:
                raise TzError(f"zone {zone['id']} segment {i} 不是左闭右开正区间")
            if prev_end is not None and seg["start_utc_min"] != prev_end:
                raise TzError(
                    f"zone {zone['id']} segments 不连续：上一段结束 {prev_end}，"
                    f"本段开始 {seg['start_utc_min']}"
                )
            prev_end = seg["end_utc_min"]


def get_zone(table: dict[str, Any], zone_id: str) -> Zone:
    for z in table["zones"]:
        if z["id"] == zone_id:
            return Zone(
                id=z["id"],
                name=z.get("name", z["id"]),
                description=z.get("description", ""),
                segments=tuple(Segment(**s) for s in z["segments"]),
            )
    raise UnknownZone(f"未知虚构时区 {zone_id}；表中可用: {[z['id'] for z in table['zones']]}")


def list_zones(table: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"id": z["id"], "name": z.get("name", z["id"]), "description": z.get("description", "")}
        for z in table["zones"]
    ]


# ---------------------------------------------------------------------------
# 坐标换算
# ---------------------------------------------------------------------------

def day_index(date_value: str | date, table: dict[str, Any] | None = None) -> int:
    """本地日期相对 epoch 日期的天数（epoch 当天 = 0）。"""
    if isinstance(date_value, str):
        d = date.fromisoformat(date_value)
    else:
        d = date_value
    return (d - epoch_date(table)).days


def date_from_day_index(index: int, table: dict[str, Any] | None = None) -> str:
    return (epoch_date(table) + timedelta(days=index)).isoformat()


def local_min_from_date_time(date_str: str, minute_of_day: int) -> int:
    if not 0 <= minute_of_day < MINUTES_PER_DAY:
        raise TzError(f"minute_of_day 必须在 [0,1440)，收到 {minute_of_day}")
    return day_index(date_str) * MINUTES_PER_DAY + minute_of_day


def split_local_min(local_min: int) -> tuple[str, int]:
    """墙钟坐标 -> (YYYY-MM-DD, 当日分钟)。Python // 对负数向下取整。"""
    di, mod = divmod(local_min, MINUTES_PER_DAY)
    return date_from_day_index(di), mod


def format_local_min(local_min: int) -> str:
    date_str, mod = split_local_min(local_min)
    hh, mm = divmod(mod, 60)
    return f"{date_str} {hh:02d}:{mm:02d}"


def format_utc_min(utc_min: int) -> str:
    """把 UTC 分钟坐标格式化为 RFC3339 风格字符串（仅展示用）。"""
    base = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=utc_min)
    return base.strftime("%Y-%m-%dT%H:%MZ")


def utc_to_local(zone: Zone, utc_min: int) -> dict[str, Any]:
    offset = zone.offset_at(utc_min)
    local_min = utc_min + offset
    date_str, minute_of_day = split_local_min(local_min)
    return {
        "utc_min": utc_min,
        "offset_min": offset,
        "local_min": local_min,
        "date": date_str,
        "minute_of_day": minute_of_day,
        "local_label": f"{date_str} {minute_of_day // 60:02d}:{minute_of_day % 60:02d}",
        "utc_label": format_utc_min(utc_min),
    }


def resolve_local(zone: Zone, local_min: int) -> list[LocalCandidate]:
    """本地墙钟坐标反解 UTC，返回按 utc_min 升序的全部候选（0/1/2）。"""
    candidates: list[LocalCandidate] = []
    for i, seg in enumerate(zone.segments):
        ws, we = seg.wall_interval()
        if ws <= local_min < we:
            candidates.append(
                LocalCandidate(utc_min=local_min - seg.offset_min, offset_min=seg.offset_min, segment_index=i)
            )
    candidates.sort(key=lambda c: (c.utc_min, c.segment_index))
    return candidates


def resolve_date_time(zone: Zone, date_str: str, minute_of_day: int) -> list[LocalCandidate]:
    return resolve_local(zone, local_min_from_date_time(date_str, minute_of_day))


def choose_candidate(
    candidates: list[LocalCandidate], choice: str | int | None, zone_id: str = "", local_min: int = 0
) -> LocalCandidate:
    """按用户选择挑一个实际时刻。

    choice: ``"earlier"`` / ``"later"``，或显式 utc_min 整数。
    零解应在调用前拒绝；两解且未给选择抛 AmbiguousLocalTime。
    """
    if not candidates:
        raise NonexistentLocalTime(zone_id, local_min)
    if choice is None:
        if len(candidates) == 1:
            return candidates[0]
        raise AmbiguousLocalTime(zone_id, local_min, candidates)
    if isinstance(choice, bool):  # pragma: no cover - 防御
        raise TzError("choice 不能是布尔值")
    if isinstance(choice, int):
        for c in candidates:
            if c.utc_min == choice:
                return c
        raise TzError(f"选择的 utc_min={choice} 不在候选 {[c.utc_min for c in candidates]} 中")
    if choice == "earlier":
        return candidates[0]
    if choice == "later":
        return candidates[-1]
    raise TzError(f"未知 choice={choice!r}，只支持 'earlier'/'later' 或 utc_min 整数")


def resolve_or_raise(
    zone: Zone, date_str: str, minute_of_day: int, choice: str | int | None = None
) -> LocalCandidate:
    """供事件创建/编辑使用的完整反解：零解拒绝，两解要求显式选择。"""
    local_min = local_min_from_date_time(date_str, minute_of_day)
    candidates = resolve_local(zone, local_min)
    if not candidates:
        raise NonexistentLocalTime(zone.id, local_min)
    if len(candidates) == 1:
        return candidates[0]
    if choice is None:
        raise AmbiguousLocalTime(zone.id, local_min, candidates)
    return choose_candidate(candidates, choice)


# ---------------------------------------------------------------------------
# 本地日切片与异常时段
# ---------------------------------------------------------------------------

def day_wall_bounds(date_str: str, table: dict[str, Any] | None = None) -> tuple[int, int]:
    di = day_index(date_str, table)
    return di * MINUTES_PER_DAY, (di + 1) * MINUTES_PER_DAY


def slice_event_to_day(
    event_uid: str,
    start_utc_min: int,
    end_utc_min: int,
    zone: Zone,
    date_str: str,
) -> DaySlice | None:
    """把事件 UTC 区间投影到指定显示区本地日，按偏移段切出几何片段后聚合为一个日切片。

    切片只按本地日界拆分；同一日本地时间因回拨出现两段投影时，保留在同一
    ``DaySlice.geometry`` 中。事件区间为左闭右开，终点严格大于起点由存储层保证。
    """
    if end_utc_min <= start_utc_min:
        raise TzError("事件区间必须满足 end_utc_min > start_utc_min")
    day_start, day_end = day_wall_bounds(date_str)
    pieces: list[GeometryPiece] = []
    for seg in zone.segments:
        # UTC 区间与偏移段求交（左闭右开）
        us = max(start_utc_min, seg.start_utc_min)
        ue = min(end_utc_min, seg.end_utc_min)
        if us >= ue:
            continue
        ws = us + seg.offset_min
        we = ue + seg.offset_min
        # 投影墙钟区间与本地日求交
        ls = max(ws, day_start)
        le = min(we, day_end)
        if ls >= le:
            continue
        # 段内墙钟=UTC+offset 为线性平移，用墙钟裁剪量反推片段的 UTC 端点，
        # 保证每个 geometry piece 的 UTC 起止与本地起止严格对应。
        pus = us + (ls - ws)
        pue = ue - (we - le)
        pieces.append(
            GeometryPiece(
                start_utc_min=pus,
                end_utc_min=pue,
                start_local_min=ls,
                end_local_min=le,
                offset_min=seg.offset_min,
            )
        )
    if not pieces:
        return None
    pieces.sort(key=lambda p: (p.start_local_min, p.start_utc_min))
    return DaySlice(
        event_uid=event_uid,
        zone_id=zone.id,
        date=date_str,
        start_utc_min=min(p.start_utc_min for p in pieces),
        end_utc_min=max(p.end_utc_min for p in pieces),
        start_local_min=min(p.start_local_min for p in pieces),
        end_local_min=max(p.end_local_min for p in pieces),
        layout_start=min(p.start_local_min for p in pieces),
        layout_end=max(p.end_local_min for p in pieces),
        geometry=tuple(pieces),
    )


def slices_for_date_range(
    event_uid: str,
    start_utc_min: int,
    end_utc_min: int,
    zone: Zone,
    start_date: str,
    end_date: str,
) -> list[DaySlice]:
    """枚举日期范围内每一天的切片（含跨午夜事件产生的多日切片）。"""
    out: list[DaySlice] = []
    d = date.fromisoformat(start_date)
    end_d = date.fromisoformat(end_date)
    while d <= end_d:
        sl = slice_event_to_day(event_uid, start_utc_min, end_utc_min, zone, d.isoformat())
        if sl is not None:
            out.append(sl)
        d += timedelta(days=1)
    return out


def day_anomalies(zone: Zone, date_str: str) -> list[dict[str, Any]]:
    """计算某本地日墙上的「空缺（gap，零解）」与「重复（fold，两解）」时段。

    返回按当日墙钟分钟排序的区间：
    ``{kind: "gap"|"fold", start_min, end_min, segments?, candidates?}``。
    做法：取所有段墙钟区间端点与日界作为临界点，每个基本区间用中点判断
    被哪些段覆盖——覆盖数 0 即空缺，>=2 即重复。
    """
    day_start, day_end = day_wall_bounds(date_str)
    critical = {day_start, day_end}
    for seg in zone.segments:
        ws, we = seg.wall_interval()
        critical.add(max(ws, day_start))
        critical.add(min(we, day_end))
    points = sorted(p for p in critical if day_start <= p <= day_end)

    raw: list[dict[str, Any]] = []
    for i in range(len(points) - 1):
        left, right = points[i], points[i + 1]
        if right <= left:
            continue
        mid = (left + right) // 2
        covering = [
            idx
            for idx, seg in enumerate(zone.segments)
            if seg.wall_interval()[0] <= mid < seg.wall_interval()[1]
        ]
        if len(covering) == 0:
            raw.append({"kind": "gap", "start_min": left - day_start, "end_min": right - day_start})
        elif len(covering) >= 2:
            raw.append(
                {
                    "kind": "fold",
                    "start_min": left - day_start,
                    "end_min": right - day_start,
                    "segments": covering,
                }
            )

    # 合并相邻同类区间
    merged: list[dict[str, Any]] = []
    for a in raw:
        if (
            merged
            and merged[-1]["kind"] == a["kind"]
            and merged[-1]["end_min"] == a["start_min"]
        ):
            merged[-1]["end_min"] = a["end_min"]
            if "segments" in a:
                merged[-1]["segments"] = sorted(
                    set(merged[-1].get("segments", []) + a["segments"])
                )
        else:
            merged.append(dict(a))

    # 为 fold 区间补充反解候选（取区间内一个确定墙钟坐标）
    for a in merged:
        if a["kind"] == "fold":
            wall_abs = day_start + a["start_min"] + 1
            a["candidates"] = [c.to_dict() for c in resolve_local(zone, wall_abs)]
    return merged


def intervals_overlap_utc(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    """UTC 半开区间交叠判定：结束等于下一开始不算交叠。"""
    return start_a < end_b and start_b < end_a

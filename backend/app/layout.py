"""每日日程片段的区间分栏布局（服务端权威实现，与前端 layout.ts 同语义）。

规则（题目约定）
----------------
* 输入是某显示区某一本地日的片段，区间坐标使用该日墙钟分钟
  （``layout_start`` / ``layout_end``，左闭右开）。
* 交叠判定用半开区间：``a.start < b.end and b.start < a.end``；
  结束等于下一开始不算交叠。
* 先按 ``(起点, 终点, 事件号)`` 排序（事件号即数据库数值主键，保证
  确定性 tie-break）。
* 逐项取「最小可用列」：某列上最后一个片段的终点 <= 当前起点时该列可用。
* 冲突连通组（交叠图的连通分量）各自分栏；组列宽 = 组内最大同时占用
  列数（= 贪心得到的列数 = 区间图最大团）。
* 不同连通组在纵向上互不相交，可复用同一套列坐标体系；渲染时每组按
  自己的 cols 划分宽度。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .tzengine import intervals_overlap_utc  # noqa: F401  (保留语义入口)


@dataclass(frozen=True)
class LayoutItem:
    """参与某日布局的一个片段。"""

    key: str  # 片段唯一键（通常是 event_uid + date）
    event_uid: str
    event_no: int  # 事件数值主键，排序第三键
    start: int  # 墙钟布局起点（当日分钟）
    end: int  # 墙钟布局终点（当日分钟）
    title: str = ""

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError(f"布局区间必须为正区间: {self.key} [{self.start},{self.end})")


@dataclass
class ColumnAssignment:
    key: str
    event_uid: str
    event_no: int
    group_id: int
    col: int  # 组内 0-based 列
    cols: int  # 所在组的总列数（组列宽分母）
    start: int
    end: int


@dataclass
class LayoutGroup:
    group_id: int
    item_keys: list[str] = field(default_factory=list)
    max_columns: int = 0
    range_start: int = 10**18
    range_end: int = -10**18

    def to_dict(self, assignments: dict[str, ColumnAssignment]) -> dict[str, Any]:
        return {
            "group_id": self.group_id,
            "item_keys": list(self.item_keys),
            "event_uids": [assignments[k].event_uid for k in self.item_keys],
            "max_columns": self.max_columns,
            "range_start": self.range_start,
            "range_end": self.range_end,
        }


def _overlap(a: LayoutItem, b: LayoutItem) -> bool:
    return a.start < b.end and b.start < a.end


def build_connected_groups(items: list[LayoutItem]) -> list[list[int]]:
    """交叠图连通分量，返回每组的下标列表（按组内最小起点排序组顺序）。"""
    n = len(items)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(n):
        for j in range(i + 1, n):
            if _overlap(items[i], items[j]):
                union(i, j)

    comps: dict[int, list[int]] = {}
    for i in range(n):
        comps.setdefault(find(i), []).append(i)
    groups = list(comps.values())
    # 组顺序按组内最早起点、再按最早事件号，保证确定性
    groups.sort(key=lambda idxs: (min(items[i].start for i in idxs),
                                   min(items[i].event_no for i in idxs)))
    return groups


def layout_day(items: list[LayoutItem]) -> dict[str, Any]:
    """对整日片段做分栏，返回可直接序列化的布局报告。"""
    # 全局确定性排序：起点、终点、事件号（再用 key 兜底）
    ordered = sorted(items, key=lambda it: (it.start, it.end, it.event_no, it.key))
    order_index = {it.key: i for i, it in enumerate(ordered)}

    groups_idx = build_connected_groups(ordered)
    assignments: dict[str, ColumnAssignment] = {}
    groups_out: list[LayoutGroup] = []

    for gid, idxs in enumerate(groups_idx):
        group_items = [ordered[i] for i in idxs]
        # 组内仍按题目排序键处理
        group_items.sort(key=lambda it: (it.start, it.end, it.event_no, it.key))
        # col_end[c] = 第 c 列当前最后一个片段的终点
        col_ends: list[int] = []
        key_to_col: dict[str, int] = {}
        for it in group_items:
            chosen: int | None = None
            for c, last_end in enumerate(col_ends):
                if last_end <= it.start:  # 半开：前一个终点 == 当前起点可复用
                    chosen = c
                    break
            if chosen is None:
                chosen = len(col_ends)
                col_ends.append(it.end)
            else:
                col_ends[chosen] = it.end
            key_to_col[it.key] = chosen
        max_cols = len(col_ends)
        grp = LayoutGroup(
            group_id=gid,
            item_keys=[it.key for it in group_items],
            max_columns=max_cols,
            range_start=min(it.start for it in group_items),
            range_end=max(it.end for it in group_items),
        )
        groups_out.append(grp)
        for it in group_items:
            assignments[it.key] = ColumnAssignment(
                key=it.key,
                event_uid=it.event_uid,
                event_no=it.event_no,
                group_id=gid,
                col=key_to_col[it.key],
                cols=max_cols,
                start=it.start,
                end=it.end,
            )

    return {
        "items": [
            {
                "key": it.key,
                "event_uid": it.event_uid,
                "event_no": it.event_no,
                "title": it.title,
                "start": it.start,
                "end": it.end,
            }
            for it in ordered
        ],
        "groups": [g.to_dict(assignments) for g in groups_out],
        "assignments": {k: vars(v) for k, v in assignments.items()},
    }


def validate_layout_no_occlusion(report: dict[str, Any]) -> list[str]:
    """校验布局结果：同列片段不得交叠；列数必须等于组内最大同时占用。

    返回问题列表（空列表表示通过）。
    """
    problems: list[str] = []
    assigns = report["assignments"]
    by_group: dict[int, list[dict[str, Any]]] = {}
    for key, a in assigns.items():
        by_group.setdefault(a["group_id"], []).append(a)
    for gid, arr in by_group.items():
        cols = max(a["cols"] for a in arr)
        # 同列不交叠
        per_col: dict[int, list[dict[str, Any]]] = {}
        for a in arr:
            per_col.setdefault(a["col"], []).append(a)
        for col, lst in per_col.items():
            lst.sort(key=lambda a: (a["start"], a["end"]))
            for prev, cur in zip(lst, lst[1:]):
                if prev["end"] > cur["start"]:
                    problems.append(
                        f"group {gid} col {col}: {prev['key']} 与 {cur['key']} 遮挡 "
                        f"[{prev['start']},{prev['end']}) vs [{cur['start']},{cur['end']})"
                    )
        # 列数 == 最大同时占用数（扫描；半开区间同点先释放终点再占用起点）
        events: list[tuple[int, int]] = []
        for a in arr:
            events.append((a["start"], +1))
            events.append((a["end"], -1))
        events.sort(key=lambda x: (x[0], x[1]))  # 同点 -1(结束) 在 +1(开始) 前
        cur = peak = 0
        for _, delta in events:
            cur += delta
            peak = max(peak, cur)
        if peak != cols:
            problems.append(f"group {gid}: 列数 {cols} 与最大同时占用 {peak} 不一致")
    return problems


def relayout_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """对比两次布局，记录重排范围（哪些片段的列/组/宽度发生变化）。"""
    b = before["assignments"]
    a = after["assignments"]
    changed: list[dict[str, Any]] = []
    for key in sorted(set(b) | set(a)):
        if key not in b:
            changed.append({"key": key, "change": "added", "after": a[key]})
        elif key not in a:
            changed.append({"key": key, "change": "removed", "before": b[key]})
        else:
            bb, aa = b[key], a[key]
            lane_changed = (bb["col"], bb["cols"], bb["group_id"]) != (
                aa["col"],
                aa["cols"],
                aa["group_id"],
            )
            geo_changed = (bb["start"], bb["end"]) != (aa["start"], aa["end"])
            if lane_changed or geo_changed:
                changed.append(
                    {
                        "key": key,
                        "event_uid": aa["event_uid"],
                        "change": "repositioned" if lane_changed else "moved",
                        "geometry_before": {"start": bb["start"], "end": bb["end"]},
                        "geometry_after": {"start": aa["start"], "end": aa["end"]},
                        "before": {"group_id": bb["group_id"], "col": bb["col"], "cols": bb["cols"]},
                        "after": {"group_id": aa["group_id"], "col": aa["col"], "cols": aa["cols"]},
                    }
                )
    before_groups = {g["group_id"]: g for g in before["groups"]}
    after_groups = {g["group_id"]: g for g in after["groups"]}
    return {
        "changed_items": changed,
        "changed_count": len(changed),
        "groups_before": list(before_groups.values()),
        "groups_after": list(after_groups.values()),
        "relayout_range": {
            "min_start": min(
                [a["start"] for a in after["assignments"].values()] or [0]
            ),
            "max_end": max(
                [a["end"] for a in after["assignments"].values()] or [0]
            ),
        },
    }

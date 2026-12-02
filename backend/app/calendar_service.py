"""日历领域服务：把时区引擎、布局算法与 ORM 组合起来，供路由与种子/验证脚本复用。"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import reminders as rem
from . import tzengine as tz
from .clock import utc_now_min
from .errors import ApiError
from .layout import LayoutItem, layout_day, validate_layout_no_occlusion
from .models import Calendar, Event, User
from .schemas import EventCreate, EventMove, EventUpdate, LocalTimeInput

__all__ = ["ApiError"]


# ---------------------------------------------------------------------------
# 序列化
# ---------------------------------------------------------------------------

def user_dict(u: User) -> dict[str, Any]:
    return {"id": u.id, "username": u.username, "display_name": u.display_name}


def calendar_dict(c: Calendar) -> dict[str, Any]:
    return {
        "id": c.id,
        "owner_id": c.owner_id,
        "name": c.name,
        "color": c.color,
        "is_visible": c.is_visible,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


def event_dict(e: Event) -> dict[str, Any]:
    return {
        "id": e.id,  # 数值事件号（布局第三排序键）
        "uid": e.uid,  # 唯一身份
        "calendar_id": e.calendar_id,
        "title": e.title,
        "description": e.description or "",
        "created_zone_id": e.created_zone_id,
        "start_utc_min": e.start_utc_min,
        "end_utc_min": e.end_utc_min,
        "duration_min": e.duration_min,
        "revision": e.revision,
        "time_version": e.time_version,
        "seed_key": e.seed_key,
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
    }


# ---------------------------------------------------------------------------
# 权限与查询
# ---------------------------------------------------------------------------

def get_owned_calendar(db: Session, user: User, calendar_id: int) -> Calendar:
    cal = db.get(Calendar, calendar_id)
    if cal is None or cal.owner_id != user.id:
        raise ApiError(404, "CALENDAR_NOT_FOUND", f"日历 {calendar_id} 不存在或不属于当前账号")
    return cal


def get_owned_event(db: Session, user: User, uid: str) -> Event:
    ev = db.scalar(select(Event).where(Event.uid == uid))
    if ev is None:
        raise ApiError(404, "EVENT_NOT_FOUND", f"事件 {uid} 不存在")
    cal = db.get(Calendar, ev.calendar_id)
    if cal is None or cal.owner_id != user.id:
        raise ApiError(404, "EVENT_NOT_FOUND", f"事件 {uid} 不存在或不属于当前账号")
    return ev


def user_calendar_ids(db: Session, user: User) -> list[int]:
    rows = db.scalars(select(Calendar.id).where(Calendar.owner_id == user.id)).all()
    return list(rows)


# ---------------------------------------------------------------------------
# 本地时间反解（把引擎异常翻译成 API 错误）
# ---------------------------------------------------------------------------

def resolve_local_input(table: dict[str, Any], zone_id: str, li: LocalTimeInput) -> tz.LocalCandidate:
    try:
        zone = tz.get_zone(table, zone_id)
    except tz.UnknownZone as exc:
        raise ApiError(400, "UNKNOWN_ZONE", str(exc)) from exc
    try:
        return tz.resolve_or_raise(zone, li.date, li.minute_of_day, li.choice)
    except tz.NonexistentLocalTime as exc:
        raise ApiError(
            422,
            "LOCAL_TIME_NONEXISTENT",
            f"本地时间 {li.date} {li.minute_of_day // 60:02d}:{li.minute_of_day % 60:02d} "
            "在虚构偏移表中不存在（跳变空缺，零解），请改选时间",
            extra={
                "zone_id": zone_id,
                "date": li.date,
                "minute_of_day": li.minute_of_day,
                "local_min": exc.local_min,
            },
        ) from exc
    except tz.AmbiguousLocalTime as exc:
        raise ApiError(
            409,
            "LOCAL_TIME_AMBIGUOUS",
            "该本地时间在回拨窗口内对应两个实际 UTC 时刻，请明确选择早一次或晚一次",
            extra={
                "zone_id": zone_id,
                "date": li.date,
                "minute_of_day": li.minute_of_day,
                "local_min": exc.local_min,
                "candidates": [c.to_dict() for c in exc.candidates],
            },
        ) from exc
    except tz.TzError as exc:
        raise ApiError(400, "INVALID_LOCAL_TIME", str(exc)) from exc


def check_revision(ev: Event, expected_revision: int | None) -> None:
    if expected_revision is not None and expected_revision != ev.revision:
        raise ApiError(
            409,
            "REVISION_CONFLICT",
            f"预期修订号 {expected_revision} 与当前修订号 {ev.revision} 不一致，"
            "旧标签保存被拒绝且未覆盖，请刷新后基于最新版本编辑",
            extra={"current_revision": ev.revision, "current": event_dict(ev)},
        )


# ---------------------------------------------------------------------------
# 冲突（仅提示，不拒绝）
# ---------------------------------------------------------------------------

def find_conflicts(db: Session, user: User, start_utc: int, end_utc: int, exclude_uid: str | None = None) -> list[dict[str, Any]]:
    stmt = (
        select(Event)
        .join(Calendar, Event.calendar_id == Calendar.id)
        .where(Calendar.owner_id == user.id)
        .where(Event.end_utc_min > start_utc, Event.start_utc_min < end_utc)
    )
    if exclude_uid is not None:
        stmt = stmt.where(Event.uid != exclude_uid)
    rows = db.scalars(stmt.order_by(Event.start_utc_min, Event.id)).all()
    return [event_dict(e) for e in rows]


# ---------------------------------------------------------------------------
# 事件写操作
# ---------------------------------------------------------------------------

def create_event(db: Session, user: User, payload: EventCreate) -> tuple[Event, list[dict[str, Any]]]:
    cal = get_owned_calendar(db, user, payload.calendar_id)
    table = tz.load_table()
    try:
        tz.get_zone(table, payload.created_zone_id)
    except tz.UnknownZone as exc:
        raise ApiError(400, "UNKNOWN_ZONE", str(exc)) from exc
    start_c = resolve_local_input(table, payload.created_zone_id, payload.start)
    end_c = resolve_local_input(table, payload.created_zone_id, payload.end)
    if end_c.utc_min <= start_c.utc_min:
        raise ApiError(
            422,
            "END_NOT_AFTER_START",
            "终点的实际 UTC 时刻必须严格晚于起点（区间左闭右开）",
            extra={"start_utc_min": start_c.utc_min, "end_utc_min": end_c.utc_min},
        )
    ev = Event(
        calendar_id=cal.id,
        title=payload.title.strip(),
        description=payload.description or "",
        created_zone_id=payload.created_zone_id,
        start_utc_min=start_c.utc_min,
        end_utc_min=end_c.utc_min,
        duration_min=end_c.utc_min - start_c.utc_min,
        revision=1,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    conflicts = find_conflicts(db, user, ev.start_utc_min, ev.end_utc_min, exclude_uid=ev.uid)
    return ev, conflicts


def update_event(db: Session, user: User, uid: str, payload: EventUpdate,
                 now_min: int | None = None) -> tuple[Event, list[dict[str, Any]]]:
    ev = get_owned_event(db, user, uid)
    check_revision(ev, payload.expected_revision)

    if payload.calendar_id is not None and payload.calendar_id != ev.calendar_id:
        get_owned_calendar(db, user, payload.calendar_id)
        ev.calendar_id = payload.calendar_id

    zone_id = payload.created_zone_id or ev.created_zone_id
    if payload.created_zone_id is not None:
        table = tz.load_table()
        try:
            tz.get_zone(table, payload.created_zone_id)
        except tz.UnknownZone as exc:
            raise ApiError(400, "UNKNOWN_ZONE", str(exc)) from exc

    start_utc = ev.start_utc_min
    end_utc = ev.end_utc_min
    table = tz.load_table()
    if payload.start is not None:
        start_c = resolve_local_input(table, zone_id, payload.start)
        start_utc = start_c.utc_min
    elif payload.start_utc_min is not None:
        start_utc = payload.start_utc_min
    if payload.end is not None:
        # 编辑本地结束时刻：重新反解，并据此核正 UTC 时长
        end_c = resolve_local_input(table, zone_id, payload.end)
        end_utc = end_c.utc_min
    elif payload.end_utc_min is not None:
        # 拖拽结束手柄：前端已按偏移表反解为实际 UTC，服务端核正时长
        end_utc = payload.end_utc_min
    if end_utc <= start_utc:
        raise ApiError(
            422,
            "END_NOT_AFTER_START",
            "编辑后终点的实际 UTC 时刻必须严格晚于起点",
            extra={"start_utc_min": start_utc, "end_utc_min": end_utc},
        )

    if payload.title is not None:
        ev.title = payload.title.strip()
    if payload.description is not None:
        ev.description = payload.description
    ev.created_zone_id = zone_id
    time_changed = start_utc != ev.start_utc_min or end_utc != ev.end_utc_min
    ev.start_utc_min = start_utc
    ev.end_utc_min = end_utc
    ev.duration_min = end_utc - start_utc
    ev.revision = ev.revision + 1
    if time_changed:
        # 时间版 +1：旧时间版未完成提醒全部作废，并按旧提前量集合在新版重登记
        ev.time_version = ev.time_version + 1
        rem.on_event_time_changed(db, ev, now_min if now_min is not None else utc_now_min())
    db.commit()
    db.refresh(ev)
    conflicts = find_conflicts(db, user, ev.start_utc_min, ev.end_utc_min, exclude_uid=ev.uid)
    return ev, conflicts


def move_event(db: Session, user: User, uid: str, payload: EventMove,
               now_min: int | None = None) -> tuple[Event, list[dict[str, Any]]]:
    """拖动移动：只改开始时刻，默认保留原 UTC 持续分钟数。"""
    ev = get_owned_event(db, user, uid)
    check_revision(ev, payload.expected_revision)
    duration = payload.duration_min if payload.duration_min is not None else ev.duration_min
    if not isinstance(duration, int) or duration <= 0:
        raise ApiError(422, "INVALID_DURATION", "持续分钟数必须是正整数")
    new_start = payload.start_utc_min
    new_end = new_start + duration
    time_changed = new_start != ev.start_utc_min or new_end != ev.end_utc_min
    ev.start_utc_min = new_start
    ev.end_utc_min = new_end
    ev.duration_min = duration
    ev.revision = ev.revision + 1
    if time_changed:
        ev.time_version = ev.time_version + 1
        rem.on_event_time_changed(db, ev, now_min if now_min is not None else utc_now_min())
    db.commit()
    db.refresh(ev)
    conflicts = find_conflicts(db, user, ev.start_utc_min, ev.end_utc_min, exclude_uid=ev.uid)
    return ev, conflicts


def delete_event(db: Session, user: User, uid: str, expected_revision: int | None = None,
                 now_min: int | None = None) -> None:
    ev = get_owned_event(db, user, uid)
    check_revision(ev, expected_revision)
    # 取消会议：全部时间版的未完成提醒作废（完成历史保留），同事务提交
    rem.on_event_deleted(db, ev, now_min if now_min is not None else utc_now_min())
    db.delete(ev)
    db.commit()


def delete_calendar(db: Session, user: User, calendar_id: int, now_min: int | None = None) -> None:
    """删除日历：先作废其全部事件的未完成提醒（等同逐场取消），再级联删除。"""
    cal = get_owned_calendar(db, user, calendar_id)
    now = now_min if now_min is not None else utc_now_min()
    events = db.scalars(select(Event).where(Event.calendar_id == cal.id)).all()
    for ev in events:
        rem.on_event_deleted(db, ev, now)
    db.delete(cal)
    db.commit()


# ---------------------------------------------------------------------------
# 网格 / 切片 / 布局
# ---------------------------------------------------------------------------

def _events_in_utc_window(db: Session, user: User, utc_lo: int, utc_hi: int, calendar_id: int | None) -> list[Event]:
    stmt = (
        select(Event)
        .join(Calendar, Event.calendar_id == Calendar.id)
        .where(Calendar.owner_id == user.id)
        .where(Event.end_utc_min > utc_lo, Event.start_utc_min < utc_hi)
        .order_by(Event.start_utc_min, Event.id)
    )
    if calendar_id is not None:
        get_owned_calendar(db, user, calendar_id)
        stmt = stmt.where(Event.calendar_id == calendar_id)
    return list(db.scalars(stmt).all())


def _slice_dict(sl: tz.DaySlice, day_start_abs: int, ev: Event, cal: Calendar) -> dict[str, Any]:
    def rel(p: tz.GeometryPiece) -> dict[str, Any]:
        d = p.to_dict()
        d["start_local_min"] = p.start_local_min - day_start_abs
        d["end_local_min"] = p.end_local_min - day_start_abs
        return d

    return {
        "key": f"{ev.uid}@{sl.date}",
        "event_uid": ev.uid,
        "event_no": ev.id,
        "calendar_id": ev.calendar_id,
        "calendar_name": cal.name,
        "color": cal.color,
        "title": ev.title,
        "description": ev.description or "",
        "created_zone_id": ev.created_zone_id,
        "revision": ev.revision,
        "date": sl.date,
        "start_utc_min": sl.start_utc_min,
        "end_utc_min": sl.end_utc_min,
        "start_local_min": sl.start_local_min - day_start_abs,
        "end_local_min": sl.end_local_min - day_start_abs,
        "layout_start": sl.layout_start - day_start_abs,
        "layout_end": sl.layout_end - day_start_abs,
        "geometry": [rel(p) for p in sl.geometry],
    }


def build_day_payload(db: Session, user: User, table: dict[str, Any], zone: tz.Zone,
                      date_str: str, events: list[Event], calendars: dict[int, Calendar]) -> dict[str, Any]:
    day_start_abs, day_end_abs = tz.day_wall_bounds(date_str, table)
    slices: list[dict[str, Any]] = []
    for ev in events:
        sl = tz.slice_event_to_day(ev.uid, ev.start_utc_min, ev.end_utc_min, zone, date_str)
        if sl is None:
            continue
        cal = calendars.get(ev.calendar_id)
        if cal is None:  # pragma: no cover
            continue
        slices.append(_slice_dict(sl, day_start_abs, ev, cal))

    items = [
        LayoutItem(
            key=s["key"],
            event_uid=s["event_uid"],
            event_no=s["event_no"],
            start=s["layout_start"],
            end=s["layout_end"],
            title=s["title"],
        )
        for s in slices
    ]
    report = layout_day(items)
    problems = validate_layout_no_occlusion(report)
    anomalies = tz.day_anomalies(zone, date_str)
    return {
        "date": date_str,
        "day_start_local_min": 0,
        "day_end_local_min": 1440,
        "anomalies": anomalies,
        "slices": slices,
        "layout": report,
        "layout_problems": problems,
    }


def build_grid(db: Session, user: User, zone_id: str, start_date: str, days: int,
               calendar_id: int | None = None) -> dict[str, Any]:
    if not 1 <= days <= 31:
        raise ApiError(400, "INVALID_DAYS", "days 必须在 1..31")
    try:
        d0 = date.fromisoformat(start_date)
    except ValueError as exc:
        raise ApiError(400, "INVALID_DATE", f"非法日期 {start_date}") from exc
    table = tz.load_table()
    try:
        zone = tz.get_zone(table, zone_id)
    except tz.UnknownZone as exc:
        raise ApiError(400, "UNKNOWN_ZONE", str(exc)) from exc

    end_date = d0 + timedelta(days=days - 1)
    w0, _ = tz.day_wall_bounds(start_date, table)
    _, w1 = tz.day_wall_bounds(end_date.isoformat(), table)
    # 由墙钟日范围反推可能相交的 UTC 窗口（各段偏移不同，取包络）
    utc_lo = min(w0 - seg.offset_min for seg in zone.segments)
    utc_hi = max(w1 - seg.offset_min for seg in zone.segments)
    events = _events_in_utc_window(db, user, utc_lo, utc_hi, calendar_id)
    cal_ids = {e.calendar_id for e in events}
    calendars = {
        c.id: c for c in db.scalars(select(Calendar).where(Calendar.id.in_(cal_ids or [0]))).all()
    }

    day_payloads: list[dict[str, Any]] = []
    cur = d0
    for _ in range(days):
        day_payloads.append(build_day_payload(db, user, table, zone, cur.isoformat(), events, calendars))
        cur += timedelta(days=1)

    # UTC 真实交叠冲突对（半开，终点==起点不算）
    conflict_pairs: list[dict[str, Any]] = []
    for i, a in enumerate(events):
        for b in events[i + 1 :]:
            if tz.intervals_overlap_utc(a.start_utc_min, a.end_utc_min, b.start_utc_min, b.end_utc_min):
                conflict_pairs.append({"event_uid_a": a.uid, "event_uid_b": b.uid})

    return {
        "zone": {"id": zone.id, "name": zone.name},
        "start_date": start_date,
        "days": days,
        "end_date": end_date.isoformat(),
        "table_epoch_utc": table["epoch_utc"],
        "days_payload": day_payloads,
        "events": [event_dict(e) for e in events],
        "conflict_pairs": conflict_pairs,
    }

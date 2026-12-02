"""应用内提醒中心领域服务。

身份与不变量
------------
* 提醒身份 = (会议号 event_uid, 时间版 time_version, 提前量 advance_min)，
  到期 UTC = 会议开始 - 提前量；身份上有数据库唯一约束 ``uq_reminder_identity``。
* 会议改时间 -> ``time_version`` +1：旧时间版所有「尚未完成」提醒（未发现的到期
  记录、已发现但未完成的待办）全部作废；用户完成的历史保留；并按旧提前量集合在
  新时间版重新登记（用户意图延续，身份已变）。取消会议同理作废但不重登记。
* 发现只生成一次待办：``reminder_dues.status`` 原子翻转（UPDATE ... WHERE
  status='pending'）+ ``reminder_todos.due_id`` 唯一约束，两标签/两进程并发
  补查也只落一条；旧任务回包核时间版与状态，不得重建待办。
* 不发送邮件/系统推送；应用关闭期间不承诺即时通知。恢复时立即补查已到期且未
  登记者，按到期先后进入错过清单，记录实际发现时刻（不伪造准时发生）。
* 安静时段：用户本地时段依虚构偏移表解释为 UTC 禁打扰区间；到期落其中则在下
  一「已确认非安静」分钟才生成待办（标明原到期与延后原因）；偏移表覆盖不够时
  报「无法确定」而不猜测。60 秒发现保证仅适用于非安静时段内待发现项，安静结束
  恢复同一保证（由调度器保证，见 reminder_schedulers.py / reminder_runtime.py）。
* 提前量锚定会议开始时刻落库，与页面刷新时间无关。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import tzengine as tz
from .errors import ApiError
from .models import (
    Calendar,
    Event,
    QuietHoursSetting,
    ReminderDue,
    ReminderRule,
    ReminderTodo,
    User,
)

# 待办状态
STATE_UNREAD = "unread"
STATE_READ = "read"
STATE_SNOOZED = "snoozed"
STATE_DONE = "done"
STATE_INVALIDATED = "invalidated"
ACTIVE_STATES = (STATE_UNREAD, STATE_READ, STATE_SNOOZED)

# 安静时段判定
QUIET_NOT_QUIET = "not_quiet"
QUIET_DEFERRED = "deferred"
QUIET_UNDETERMINED = "undetermined"

MAX_ADVANCE_MIN = 1_000_000  # 非负提前量的防御性上限（约 2 年，覆盖表跨度）
MAX_REMINDERS_PER_EVENT = 32
# 「下一已确认非安静分钟」前向扫描上限：约 31 天。覆盖不够/超限 -> 无法确定。
_QUIET_SCAN_LIMIT = 31 * 1440


# ---------------------------------------------------------------------------
# 权限与查询
# ---------------------------------------------------------------------------

def get_owned_event(db: Session, user: User, uid: str) -> Event:
    ev = db.scalar(select(Event).where(Event.uid == uid))
    if ev is None:
        raise ApiError(404, "EVENT_NOT_FOUND", f"事件 {uid} 不存在")
    cal = db.get(Calendar, ev.calendar_id)
    if cal is None or cal.owner_id != user.id:
        raise ApiError(404, "EVENT_NOT_FOUND", f"事件 {uid} 不存在或不属于当前账号")
    return ev


def _event_owner_id(db: Session, ev: Event) -> int:
    cal = db.get(Calendar, ev.calendar_id)
    if cal is None:  # pragma: no cover - 外键保证
        raise ApiError(500, "CALENDAR_MISSING", "事件所属日历缺失")
    return cal.owner_id


def get_owned_todo(db: Session, user: User, todo_id: int) -> ReminderTodo:
    todo = db.get(ReminderTodo, todo_id)
    if todo is None or todo.user_id != user.id:
        raise ApiError(404, "TODO_NOT_FOUND", f"提醒待办 {todo_id} 不存在或不属于当前账号")
    return todo


# ---------------------------------------------------------------------------
# 安静时段：本地时段 -> UTC 禁打扰区间（依虚构偏移表，不猜浏览器时区）
# ---------------------------------------------------------------------------

def get_quiet_hours(db: Session, user_id: int) -> QuietHoursSetting | None:
    return db.scalar(select(QuietHoursSetting).where(QuietHoursSetting.user_id == user_id))


def quiet_hours_dict(st: QuietHoursSetting | None) -> dict[str, Any]:
    if st is None:
        return {
            "enabled": False,
            "zone_id": None,
            "start_minute_of_day": None,
            "end_minute_of_day": None,
        }
    return {
        "enabled": st.enabled,
        "zone_id": st.zone_id,
        "start_minute_of_day": st.start_minute_of_day,
        "end_minute_of_day": st.end_minute_of_day,
    }


def put_quiet_hours(
    db: Session, user: User, *, enabled: bool, zone_id: str,
    start_minute_of_day: int, end_minute_of_day: int, now_min: int,
) -> QuietHoursSetting:
    table = tz.load_table()
    try:
        tz.get_zone(table, zone_id)
    except tz.UnknownZone as exc:
        raise ApiError(400, "UNKNOWN_ZONE", str(exc)) from exc
    for m in (start_minute_of_day, end_minute_of_day):
        if not isinstance(m, int) or isinstance(m, bool) or not 0 <= m < 1440:
            raise ApiError(422, "INVALID_QUIET_MINUTE", "安静时段边界必须是 [0,1440) 的整数分钟")
    if enabled and start_minute_of_day == end_minute_of_day:
        raise ApiError(
            422, "INVALID_QUIET_RANGE",
            "安静时段起点与终点不能相同（全天安静会导致永远没有非安静分钟）；"
            "如需关闭请置 enabled=false",
        )
    st = get_quiet_hours(db, user.id)
    if st is None:
        st = QuietHoursSetting(user_id=user.id)
        db.add(st)
    st.enabled = enabled
    st.zone_id = zone_id
    st.start_minute_of_day = start_minute_of_day
    st.end_minute_of_day = end_minute_of_day
    st.updated_at_min = now_min
    db.commit()
    db.refresh(st)
    return st


def _in_quiet_range(start_mod: int, end_mod: int, minute_of_day: int) -> bool:
    """本地当日分钟是否落在安静区间 [start, end)（支持跨午夜回卷）。"""
    if start_mod < end_mod:
        return start_mod <= minute_of_day < end_mod
    return minute_of_day >= start_mod or minute_of_day < end_mod


def is_quiet_minute(st: QuietHoursSetting, zone: tz.Zone, utc_min: int) -> bool:
    """某 UTC 分钟是否处于安静时段。覆盖范围外抛 OutOfCoverage（调用方报无法确定）。"""
    offset = zone.offset_at(utc_min)  # 覆盖不够 -> OutOfCoverage，不猜
    tod = (utc_min + offset) % tz.MINUTES_PER_DAY
    return _in_quiet_range(st.start_minute_of_day, st.end_minute_of_day, tod)


def next_confirmed_non_quiet_minute(st: QuietHoursSetting, zone: tz.Zone, from_min: int) -> int | None:
    """从 from_min 起第一个「已确认非安静」分钟：偏移可确定且不在安静区间。

    扫描途中偏移表覆盖不够（OutOfCoverage）或超过扫描上限 -> 返回 None（无法确定）。
    """
    t = from_min
    for _ in range(_QUIET_SCAN_LIMIT):
        try:
            offset = zone.offset_at(t)
        except tz.OutOfCoverage:
            return None
        tod = (t + offset) % tz.MINUTES_PER_DAY
        if not _in_quiet_range(st.start_minute_of_day, st.end_minute_of_day, tod):
            return t
        t += 1
    return None


def effective_discovery(
    st: QuietHoursSetting | None, table: dict[str, Any], due_utc_min: int
) -> tuple[int, str, str | None]:
    """计算一条到期的应发现分钟与安静状态。

    返回 (expected_discover_min, quiet_status, defer_reason)：
    * 未启用/非安静 -> (due, not_quiet, None)
    * 落在安静区间 -> (下一已确认非安静分钟, deferred, 延后原因)；
    * 偏移表覆盖不够（到期本身或前向扫描越界）-> (due, undetermined, 说明)，
      报无法确定而不猜：不按安静延后，按到期即发现并在待办上标注。
    """
    if st is None or not st.enabled:
        return due_utc_min, QUIET_NOT_QUIET, None
    try:
        zone = tz.get_zone(table, st.zone_id)
    except tz.UnknownZone:
        return due_utc_min, QUIET_UNDETERMINED, f"安静时段时区 {st.zone_id} 不在偏移表中，无法确定"
    try:
        quiet = is_quiet_minute(st, zone, due_utc_min)
    except tz.OutOfCoverage:
        return (
            due_utc_min, QUIET_UNDETERMINED,
            f"到期 {tz.format_utc_min(due_utc_min)} 超出偏移表覆盖，安静时段无法确定",
        )
    if not quiet:
        return due_utc_min, QUIET_NOT_QUIET, None
    nxt = next_confirmed_non_quiet_minute(st, zone, due_utc_min)
    if nxt is None:
        return (
            due_utc_min, QUIET_UNDETERMINED,
            "安静时段结束点超出偏移表覆盖，下一非安静分钟无法确定",
        )
    reason = (
        f"原到期 {tz.format_utc_min(due_utc_min)} 落在本地安静时段 "
        f"{st.start_minute_of_day // 60:02d}:{st.start_minute_of_day % 60:02d}-"
        f"{st.end_minute_of_day // 60:02d}:{st.end_minute_of_day % 60:02d}（{st.zone_id}），"
        f"延后到下一已确认非安静分钟 {tz.format_utc_min(nxt)}"
    )
    return nxt, QUIET_DEFERRED, reason


# ---------------------------------------------------------------------------
# 提醒登记（按当前时间版替换提前量集合）
# ---------------------------------------------------------------------------

def _validate_advance_minutes(advance_minutes: list[int]) -> list[int]:
    if len(advance_minutes) > MAX_REMINDERS_PER_EVENT:
        raise ApiError(422, "TOO_MANY_REMINDERS", f"单次会议提醒条数上限 {MAX_REMINDERS_PER_EVENT}")
    out: list[int] = []
    for m in advance_minutes:
        if not isinstance(m, int) or isinstance(m, bool):
            raise ApiError(422, "INVALID_ADVANCE", "提前量必须是整数分钟")
        if m < 0:
            raise ApiError(422, "INVALID_ADVANCE", "提前量必须是非负整数分钟（0 表示会议开始时）")
        if m > MAX_ADVANCE_MIN:
            raise ApiError(422, "INVALID_ADVANCE", f"提前量超过上限 {MAX_ADVANCE_MIN} 分钟")
        if m not in out:
            out.append(m)
    return sorted(out)


def _register_rule(db: Session, ev: Event, owner_id: int, advance_min: int, now_min: int) -> ReminderRule:
    """登记一条提醒及其 initial 到期记录（调用方负责 commit）。"""
    rule = ReminderRule(
        user_id=owner_id,
        event_uid=ev.uid,
        event_id=ev.id,
        time_version=ev.time_version,
        advance_min=advance_min,
        due_utc_min=ev.start_utc_min - advance_min,  # 到期 UTC = 会议开始 - 提前量
        status="pending",
        created_at_min=now_min,
    )
    db.add(rule)
    db.flush()
    db.add(
        ReminderDue(
            user_id=owner_id,
            rule_id=rule.id,
            event_uid=ev.uid,
            time_version=ev.time_version,
            advance_min=advance_min,
            kind="initial",
            due_utc_min=rule.due_utc_min,
            status="pending",
        )
    )
    db.flush()
    return rule


def _invalidate_rules(db: Session, rules: list[ReminderRule], now_min: int, reason: str) -> None:
    """作废规则及其全部未完成产物：未发现的到期记录、已发现但未完成的待办。

    用户完成（done）的历史保留不动。
    """
    for rule in rules:
        rule.status = "invalidated"
        rule.invalidated_at_min = now_min
        rule.invalidate_reason = reason
        dues = db.scalars(select(ReminderDue).where(ReminderDue.rule_id == rule.id)).all()
        for due in dues:
            if due.status == "pending":
                due.status = "invalidated"
                due.invalidated_at_min = now_min
                due.invalidate_reason = reason
        due_ids = [d.id for d in dues]
        if not due_ids:
            continue
        todos = db.scalars(select(ReminderTodo).where(ReminderTodo.due_id.in_(due_ids))).all()
        for todo in todos:
            if todo.state in ACTIVE_STATES:
                todo.state = STATE_INVALIDATED
                todo.invalidated_at_min = now_min
                todo.invalidate_reason = reason
                todo.state_updated_at_min = now_min
    db.flush()


def set_event_reminders(
    db: Session, user: User, event_uid: str, advance_minutes: list[int], now_min: int
) -> dict[str, Any]:
    """把某次会议当前时间版的提醒集合替换为给定提前量列表（幂等）。

    新增：登记规则 + initial 到期记录；移除：作废旧规则及其未完成产物。
    改期产生的新时间版由 on_event_time_changed 负责延续，这里只作用于当前版本。
    """
    ev = get_owned_event(db, user, event_uid)
    desired = _validate_advance_minutes(advance_minutes)
    existing = db.scalars(
        select(ReminderRule).where(
            ReminderRule.event_uid == ev.uid,
            ReminderRule.time_version == ev.time_version,
            ReminderRule.status == "pending",
        )
    ).all()
    existing_map = {r.advance_min: r for r in existing}
    to_remove = [r for m, r in existing_map.items() if m not in desired]
    if to_remove:
        _invalidate_rules(db, to_remove, now_min, "removed")
    for m in desired:
        if m not in existing_map:
            _register_rule(db, ev, user.id, m, now_min)
    db.commit()
    return event_reminders_payload(db, user, event_uid)


def event_reminders_payload(db: Session, user: User, event_uid: str) -> dict[str, Any]:
    """某次会议当前时间版的提醒规则（含安静时段修正后的应发现分钟）。"""
    ev = get_owned_event(db, user, event_uid)
    table = tz.load_table()
    st = get_quiet_hours(db, user.id)
    rules = db.scalars(
        select(ReminderRule)
        .where(ReminderRule.event_uid == ev.uid, ReminderRule.time_version == ev.time_version)
        .order_by(ReminderRule.advance_min)
    ).all()
    items = []
    for r in rules:
        expected, quiet_status, reason = effective_discovery(st, table, r.due_utc_min)
        items.append(
            {
                "id": r.id,
                "event_uid": r.event_uid,
                "time_version": r.time_version,
                "advance_min": r.advance_min,
                "due_utc_min": r.due_utc_min,
                "status": r.status,
                "expected_discover_utc_min": expected,
                "quiet_status": quiet_status,
                "defer_reason": reason,
                "invalidated_at_min": r.invalidated_at_min,
                "invalidate_reason": r.invalidate_reason,
            }
        )
    return {
        "event_uid": ev.uid,
        "event_id": ev.id,
        "time_version": ev.time_version,
        "start_utc_min": ev.start_utc_min,
        "reminders": items,
    }


# ---------------------------------------------------------------------------
# 改期 / 取消挂钩（由 calendar_service 在时间变更事务内调用）
# ---------------------------------------------------------------------------

def on_event_time_changed(db: Session, ev: Event, now_min: int) -> None:
    """会议时间已改变（time_version 已 +1）：旧时间版未完成提醒全部作废，
    并按旧提前量集合在新时间版重新登记。调用方负责统一 commit。"""
    owner_id = _event_owner_id(db, ev)
    old_rules = db.scalars(
        select(ReminderRule).where(
            ReminderRule.event_uid == ev.uid,
            ReminderRule.time_version < ev.time_version,
            ReminderRule.status == "pending",
        )
    ).all()
    advance_set = sorted({r.advance_min for r in old_rules})
    if old_rules:
        _invalidate_rules(db, old_rules, now_min, "rescheduled")
    for m in advance_set:
        _register_rule(db, ev, owner_id, m, now_min)
    db.flush()


def on_event_deleted(db: Session, ev: Event, now_min: int) -> None:
    """取消会议：全部时间版的未完成提醒作废（不重登记）。调用方负责 commit。"""
    rules = db.scalars(
        select(ReminderRule).where(
            ReminderRule.event_uid == ev.uid, ReminderRule.status == "pending"
        )
    ).all()
    if rules:
        _invalidate_rules(db, rules, now_min, "cancelled")
        db.flush()


# ---------------------------------------------------------------------------
# 发现：到期 -> 生成待办（原子、幂等、只生成一次）
# ---------------------------------------------------------------------------

class _ClaimLost(Exception):
    """并发下原子翻转失败：另一进程/标签已登记该到期记录。"""


def _try_discover(
    db: Session,
    due: ReminderDue,
    now_min: int,
    *,
    recovery: bool,
    table: dict[str, Any],
    quiet_cache: dict[int, QuietHoursSetting | None],
    expect_time_version: int | None = None,
) -> ReminderTodo | None:
    """尝试发现一条到期记录。返回新待办；不应发现/已被发现/已作废返回 None。

    * 核时间版：expect_time_version 与记录不符 -> 旧任务回包，放弃；
    * 安静时段：应发现分钟未到 -> 暂不发现；
    * 原子翻转 due.status（SAVEPOINT 保护，不拖垮同批其他发现）：
      并发补查只有一方获胜生成待办。
    """
    if due.status != "pending":
        return None
    if expect_time_version is not None and due.time_version != expect_time_version:
        return None  # 撞改期：时间版不符，旧任务回包不得重建待办
    if due.due_utc_min > now_min:
        return None
    if due.user_id not in quiet_cache:
        quiet_cache[due.user_id] = get_quiet_hours(db, due.user_id)
    st = quiet_cache[due.user_id]
    expected, quiet_status, reason = effective_discovery(st, table, due.due_utc_min)
    if expected > now_min:
        return None  # 仍在安静时段，到下一已确认非安静分钟才生成待办

    rule = db.get(ReminderRule, due.rule_id)
    ev = db.scalar(select(Event).where(Event.uid == due.event_uid))
    todo = ReminderTodo(
        user_id=due.user_id,
        due_id=due.id,
        rule_id=due.rule_id,
        event_uid=due.event_uid,
        event_id=rule.event_id if rule else (ev.id if ev else 0),
        event_title=ev.title if ev else "",
        time_version=due.time_version,
        advance_min=due.advance_min,
        kind=due.kind,
        parent_todo_id=due.parent_todo_id,
        due_utc_min=due.due_utc_min,
        expected_discover_utc_min=expected,
        discovered_at_min=now_min,  # 实际发现时刻，不伪造准时
        missed=recovery,  # 恢复补查 -> 进入错过清单
        deferred=quiet_status == QUIET_DEFERRED,
        defer_reason=reason,
        quiet_status=quiet_status,
        state=STATE_UNREAD,
        state_updated_at_min=now_min,
    )
    try:
        with db.begin_nested():  # SAVEPOINT：失败只回滚本条的认领
            res = db.execute(
                update(ReminderDue)
                .where(ReminderDue.id == due.id, ReminderDue.status == "pending")
                .values(status="discovered", discovered_at_min=now_min)
            )
            if res.rowcount != 1:
                raise _ClaimLost
            db.add(todo)
            db.flush()
    except (_ClaimLost, IntegrityError):
        return None  # 另一进程/标签已原子登记，本次放弃
    return todo


def discover_due(
    db: Session, now_min: int, *, recovery: bool = False, user_id: int | None = None
) -> list[ReminderTodo]:
    """扫描待提醒时间索引，发现到期项并生成待办（按到期先后）。

    recovery=True 用于应用恢复补查：发现的项 missed=True 进入错过清单。
    进程持续运行期间的周期扫描/手动触发用 recovery=False。
    """
    stmt = (
        select(ReminderDue)
        .where(ReminderDue.status == "pending", ReminderDue.due_utc_min <= now_min)
        .order_by(ReminderDue.due_utc_min, ReminderDue.id)
    )
    if user_id is not None:
        stmt = stmt.where(ReminderDue.user_id == user_id)
    candidates = list(db.scalars(stmt).all())
    table = tz.load_table()
    quiet_cache: dict[int, QuietHoursSetting | None] = {}
    found: list[ReminderTodo] = []
    for due in candidates:
        todo = _try_discover(db, due, now_min, recovery=recovery, table=table, quiet_cache=quiet_cache)
        if todo is not None:
            found.append(todo)
    db.commit()
    for t in found:
        db.refresh(t)
    return found


def discover_one(
    db: Session,
    due_id: int,
    now_min: int,
    *,
    recovery: bool = False,
    expect_time_version: int | None = None,
) -> ReminderTodo | None:
    """单条发现（持久到期任务的回调用）：核时间版，旧任务回包不得重建待办。"""
    due = db.get(ReminderDue, due_id)
    if due is None:
        return None
    table = tz.load_table()
    todo = _try_discover(
        db, due, now_min, recovery=recovery, table=table, quiet_cache={},
        expect_time_version=expect_time_version,
    )
    db.commit()
    if todo is not None:
        db.refresh(todo)
    return todo


# ---------------------------------------------------------------------------
# 待办状态迁移：已读 / 稍后 / 完成（三者分开）
# ---------------------------------------------------------------------------

def _flip_state(
    db: Session, todo: ReminderTodo, from_states: tuple[str, ...], to_state: str,
    now_min: int, error_code: str,
) -> None:
    res = db.execute(
        update(ReminderTodo)
        .where(ReminderTodo.id == todo.id, ReminderTodo.state.in_(from_states))
        .values(state=to_state, state_updated_at_min=now_min)
    )
    if res.rowcount != 1:
        db.rollback()
        raise ApiError(
            409, error_code,
            f"待办当前状态不允许该操作（期望 {list(from_states)}，实际 {db.get(ReminderTodo, todo.id).state}）",
        )


def mark_read(db: Session, user: User, todo_id: int, now_min: int) -> ReminderTodo:
    """标为已读：unread -> read。已读不等于完成；read 上重复调用幂等。"""
    todo = get_owned_todo(db, user, todo_id)
    if todo.state == STATE_READ:
        return todo
    _flip_state(db, todo, (STATE_UNREAD,), STATE_READ, now_min, "TODO_STATE_CONFLICT")
    db.commit()
    db.refresh(todo)
    return todo


def mark_done(db: Session, user: User, todo_id: int, now_min: int) -> ReminderTodo:
    """完成：unread/read/snoozed -> done。完成历史在改期/取消后仍保留。"""
    todo = get_owned_todo(db, user, todo_id)
    if todo.state == STATE_DONE:
        return todo
    res = db.execute(
        update(ReminderTodo)
        .where(ReminderTodo.id == todo.id, ReminderTodo.state.in_(ACTIVE_STATES))
        .values(state=STATE_DONE, state_updated_at_min=now_min, done_at_min=now_min)
    )
    if res.rowcount != 1:
        db.rollback()
        raise ApiError(409, "TODO_STATE_CONFLICT", "已作废的待办不能完成")
    db.commit()
    db.refresh(todo)
    return todo


def snooze_todo(db: Session, user: User, todo_id: int, minutes: int, now_min: int) -> dict[str, Any]:
    """稍后提醒：产生一条带父提醒身份（同一 rule）的新到期记录，原待办 -> snoozed。

    新到期 = 当前时刻 + minutes；若落安静区，发现时按同一规则延后。
    唯一身份 (rule_id, 'snooze', due_utc_min) 使两标签同时稍后也只登记一条。
    """
    if not isinstance(minutes, int) or isinstance(minutes, bool) or minutes <= 0 or minutes > MAX_ADVANCE_MIN:
        raise ApiError(422, "INVALID_SNOOZE", "稍后分钟数必须是正整数分钟")
    todo = get_owned_todo(db, user, todo_id)
    _flip_state(db, todo, (STATE_UNREAD, STATE_READ), STATE_SNOOZED, now_min, "TODO_STATE_CONFLICT")
    due_min = now_min + minutes
    new_due = ReminderDue(
        user_id=user.id,
        rule_id=todo.rule_id,
        event_uid=todo.event_uid,
        time_version=todo.time_version,
        advance_min=todo.advance_min,
        kind="snooze",
        due_utc_min=due_min,
        parent_todo_id=todo.id,
        status="pending",
    )
    db.add(new_due)
    try:
        with db.begin_nested():  # SAVEPOINT：撞唯一身份则复用已登记的那条
            db.flush()
    except IntegrityError:
        new_due = db.scalar(
            select(ReminderDue).where(
                ReminderDue.rule_id == todo.rule_id,
                ReminderDue.kind == "snooze",
                ReminderDue.due_utc_min == due_min,
            )
        )
    db.commit()
    db.refresh(todo)
    db.refresh(new_due)
    return {"todo": todo, "snooze_due": new_due}


# ---------------------------------------------------------------------------
# 提醒中心视图
# ---------------------------------------------------------------------------

def _todo_dict(db: Session, todo: ReminderTodo, events: dict[str, Event]) -> dict[str, Any]:
    ev = events.get(todo.event_uid)
    return {
        "id": todo.id,
        "event_uid": todo.event_uid,
        "event_id": todo.event_id,
        "event_title": ev.title if ev else todo.event_title,
        "time_version": todo.time_version,
        "advance_min": todo.advance_min,
        "kind": todo.kind,
        "parent_todo_id": todo.parent_todo_id,
        "due_utc_min": todo.due_utc_min,
        "expected_discover_utc_min": todo.expected_discover_utc_min,
        "discovered_at_min": todo.discovered_at_min,
        "missed": todo.missed,
        "deferred": todo.deferred,
        "defer_reason": todo.defer_reason,
        "quiet_status": todo.quiet_status,
        "state": todo.state,
        "state_updated_at_min": todo.state_updated_at_min,
        "done_at_min": todo.done_at_min,
        "invalidated_at_min": todo.invalidated_at_min,
        "invalidate_reason": todo.invalidate_reason,
        # 对应会议详情（逐条一致）：会议已取消时为 None
        "event": None
        if ev is None
        else {
            "uid": ev.uid,
            "id": ev.id,
            "title": ev.title,
            "start_utc_min": ev.start_utc_min,
            "end_utc_min": ev.end_utc_min,
            "revision": ev.revision,
            "time_version": ev.time_version,
        },
    }


def reminder_center(db: Session, user: User, now_min: int) -> dict[str, Any]:
    """当前待办 / 错过清单 / 即将到期 / 已作废 / 完成历史，逐条附会议详情。"""
    todos = db.scalars(
        select(ReminderTodo).where(ReminderTodo.user_id == user.id).order_by(ReminderTodo.id)
    ).all()
    uids = {t.event_uid for t in todos}
    events = {
        e.uid: e for e in db.scalars(select(Event).where(Event.uid.in_(uids or {""}))).all()
    }
    items = [_todo_dict(db, t, events) for t in todos]
    for x in items:
        x["item_type"] = "todo"

    def _sort_due(xs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(xs, key=lambda x: (x["due_utc_min"], x["id"]))

    active = [x for x in items if x["state"] in ACTIVE_STATES]

    # 作废 = 已发现后作废的待办 + 未被发现即作废的到期记录（改期/取消/移除）
    invalidated: list[dict[str, Any]] = [x for x in items if x["state"] == STATE_INVALIDATED]
    stale_dues = db.scalars(
        select(ReminderDue).where(
            ReminderDue.user_id == user.id, ReminderDue.status == "invalidated"
        )
    ).all()
    stale_uids = {d.event_uid for d in stale_dues} - uids
    if stale_uids:
        events.update(
            (e.uid, e)
            for e in db.scalars(select(Event).where(Event.uid.in_(stale_uids))).all()
        )
    for d in stale_dues:
        ev = events.get(d.event_uid)
        invalidated.append(
            {
                "item_type": "scheduled",
                "id": f"due-{d.id}",
                "due_id": d.id,
                "event_uid": d.event_uid,
                "event_id": ev.id if ev else None,
                "event_title": ev.title if ev else "",
                "time_version": d.time_version,
                "advance_min": d.advance_min,
                "kind": d.kind,
                "parent_todo_id": d.parent_todo_id,
                "due_utc_min": d.due_utc_min,
                "state": STATE_INVALIDATED,
                "invalidated_at_min": d.invalidated_at_min,
                "invalidate_reason": d.invalidate_reason,
                "event": None
                if ev is None
                else {
                    "uid": ev.uid,
                    "id": ev.id,
                    "title": ev.title,
                    "start_utc_min": ev.start_utc_min,
                    "end_utc_min": ev.end_utc_min,
                    "revision": ev.revision,
                    "time_version": ev.time_version,
                },
            }
        )
    invalidated.sort(key=lambda x: (-(x["invalidated_at_min"] or 0), str(x["id"])))

    center = {
        "now_utc_min": now_min,
        "quiet_hours": quiet_hours_dict(get_quiet_hours(db, user.id)),
        "todos": _sort_due([x for x in active if not x["missed"]]),
        # 错过清单：恢复补查发现的项，按到期先后，含实际发现时刻
        "missed": _sort_due([x for x in active if x["missed"]]),
        "invalidated": invalidated,
        "done": sorted(
            (x for x in items if x["state"] == STATE_DONE),
            key=lambda x: (-(x["done_at_min"] or 0), x["id"]),
        ),
    }

    # 即将到期：未发现的到期记录（含安静时段修正后的应发现分钟）
    table = tz.load_table()
    st = get_quiet_hours(db, user.id)
    dues = db.scalars(
        select(ReminderDue)
        .where(ReminderDue.user_id == user.id, ReminderDue.status == "pending")
        .order_by(ReminderDue.due_utc_min, ReminderDue.id)
    ).all()
    ev_uids = {d.event_uid for d in dues}
    due_events = {
        e.uid: e for e in db.scalars(select(Event).where(Event.uid.in_(ev_uids or {""}))).all()
    }
    upcoming = []
    for d in dues:
        expected, quiet_status, reason = effective_discovery(st, table, d.due_utc_min)
        ev = due_events.get(d.event_uid)
        upcoming.append(
            {
                "due_id": d.id,
                "event_uid": d.event_uid,
                "event_id": ev.id if ev else None,
                "event_title": ev.title if ev else "",
                "time_version": d.time_version,
                "advance_min": d.advance_min,
                "kind": d.kind,
                "parent_todo_id": d.parent_todo_id,
                "due_utc_min": d.due_utc_min,
                "expected_discover_utc_min": expected,
                "quiet_status": quiet_status,
                "defer_reason": reason,
            }
        )
    center["upcoming"] = upcoming
    return center


def reminder_summary(db: Session, user: User, now_min: int) -> dict[str, Any]:
    """顶栏铃铛角标：未读数（当前待办与错过清单分开统计）。"""
    todos = db.scalars(
        select(ReminderTodo).where(
            ReminderTodo.user_id == user.id, ReminderTodo.state == STATE_UNREAD
        )
    ).all()
    unread = sum(1 for t in todos if not t.missed)
    missed_unread = sum(1 for t in todos if t.missed)
    next_due = db.scalar(
        select(ReminderDue.due_utc_min)
        .where(ReminderDue.user_id == user.id, ReminderDue.status == "pending")
        .order_by(ReminderDue.due_utc_min)
        .limit(1)
    )
    return {
        "now_utc_min": now_min,
        "unread": unread,
        "missed_unread": missed_unread,
        "next_pending_due_utc_min": next_due,
    }

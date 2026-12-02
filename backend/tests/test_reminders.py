"""提醒中心测试：身份/发现/改期/取消/安静时段/稍后/原子登记/回退/验收场景。

服务级用例用显式 now_min（虚拟时钟语义）；API 用例走真实时钟。
"""

from __future__ import annotations

import threading

import pytest
from sqlalchemy import select

from app import reminders as rem
from app import calendar_service as svc
from app.database import SessionLocal
from app.errors import ApiError
from app.models import Calendar, Event, ReminderDue, ReminderRule, ReminderTodo, User
from app.schemas import EventMove, EventUpdate
from app.security import hash_password

D = 100 * 1440  # 场景日零点（2026-04-11，覆盖范围内）


@pytest.fixture
def svc_env():
    db = SessionLocal()
    user = User(username="rem_user", display_name="提醒员", password_hash=hash_password("secret123"))
    db.add(user)
    db.commit()
    db.refresh(user)
    cal = Calendar(owner_id=user.id, name="提醒日历", color="#123456")
    db.add(cal)
    db.commit()
    db.refresh(cal)
    try:
        yield db, user, cal
    finally:
        db.close()


def _mk_event(db, cal, start, end=None, title="场景会"):
    end = end if end is not None else start + 60
    ev = Event(
        calendar_id=cal.id, title=title, description="", created_zone_id="FIC-BETA",
        start_utc_min=start, end_utc_min=end, duration_min=end - start,
        revision=1, time_version=1,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return ev


def _rules(db, uid):
    return db.scalars(
        select(ReminderRule).where(ReminderRule.event_uid == uid).order_by(ReminderRule.time_version, ReminderRule.advance_min)
    ).all()


def _dues(db, uid):
    return db.scalars(
        select(ReminderDue).where(ReminderDue.event_uid == uid).order_by(ReminderDue.due_utc_min)
    ).all()


def _todos(db, uid):
    return db.scalars(
        select(ReminderTodo).where(ReminderTodo.event_uid == uid).order_by(ReminderTodo.id)
    ).all()


# ---------------------------------------------------------------------------
# 登记与身份
# ---------------------------------------------------------------------------

def test_register_identity_due_and_idempotent_replace(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    # 提前量集合替换：去重、排序、到期 = 开始 - 提前量（锚定会议开始，与登记时刻无关）
    rem.set_event_reminders(db, user, ev.uid, [10, 0, 10], D + 500)
    rules = _rules(db, ev.uid)
    assert [(r.advance_min, r.due_utc_min, r.status, r.time_version) for r in rules] == [
        (0, D + 600, "pending", 1),
        (10, D + 590, "pending", 1),
    ]
    dues = _dues(db, ev.uid)
    assert [(d.kind, d.due_utc_min, d.status) for d in dues] == [
        ("initial", D + 590, "pending"),
        ("initial", D + 600, "pending"),
    ]
    # 重复设置同一集合：幂等，无新增
    rem.set_event_reminders(db, user, ev.uid, [0, 10], D + 501)
    assert len(_rules(db, ev.uid)) == 2 and len(_dues(db, ev.uid)) == 2
    # 替换集合：移除的作废（removed），新增登记
    rem.set_event_reminders(db, user, ev.uid, [5], D + 502)
    rules = _rules(db, ev.uid)
    by_advance = {r.advance_min: r for r in rules}
    assert by_advance[0].status == "invalidated" and by_advance[0].invalidate_reason == "removed"
    assert by_advance[10].status == "invalidated"
    assert by_advance[5].status == "pending" and by_advance[5].due_utc_min == D + 595


def test_register_validation(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    with pytest.raises(ApiError) as ei:
        rem.set_event_reminders(db, user, ev.uid, [-1], D)
    assert ei.value.error == "INVALID_ADVANCE"
    with pytest.raises(ApiError):
        rem.set_event_reminders(db, user, ev.uid, [True], D)  # 布尔不是合法整数分钟
    with pytest.raises(ApiError):
        rem.set_event_reminders(db, user, "no-such-uid", [5], D)


# ---------------------------------------------------------------------------
# 验收场景：10:00 会议提前 10 分钟，09:49 改 11:00；10:40 关闭、11:10 恢复
# ---------------------------------------------------------------------------

def test_acceptance_reschedule_then_missed_recovery(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)  # UTC 10:00
    rem.set_event_reminders(db, user, ev.uid, [10], D + 500)

    # 09:49 改期到 11:00
    svc.move_event(db, user, ev.uid, EventMove(start_utc_min=D + 660), now_min=D + 589)
    db.refresh(ev)
    assert ev.time_version == 2
    rules = _rules(db, ev.uid)
    assert len(rules) == 2
    old, new = rules
    assert old.time_version == 1 and old.status == "invalidated" and old.invalidate_reason == "rescheduled"
    assert new.time_version == 2 and new.status == "pending" and new.due_utc_min == D + 650  # 11:00-10=10:50

    # 09:50 不应弹出旧提醒（旧时间版已作废）
    assert rem.discover_due(db, D + 590) == []
    assert _todos(db, ev.uid) == []

    # 10:40 应用关闭（进程无操作）；11:10 恢复 -> 立即补查，10:50 到期的提醒进错过清单
    found = rem.discover_due(db, D + 670, recovery=True)
    assert len(found) == 1
    todo = found[0]
    assert todo.due_utc_min == D + 650
    assert todo.discovered_at_min == D + 670  # 实际发现时刻，不伪造准时
    assert todo.missed is True and todo.state == "unread"

    center = rem.reminder_center(db, user, D + 670)
    assert [x["id"] for x in center["missed"]] == [todo.id]  # 错过清单按到期先后
    assert center["todos"] == []
    # 再次恢复补查：已发现的不重复出现
    assert rem.discover_due(db, D + 671, recovery=True) == []
    assert len(_todos(db, ev.uid)) == 1


def test_reschedule_invalidates_discovered_but_keeps_done(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10, 20], D)
    found = rem.discover_due(db, D + 590)
    assert len(found) == 2
    done_todo = rem.mark_done(db, user, found[0].id, D + 591)
    assert done_todo.state == "done"
    # 改期：已发现未完成的作废，已完成的保留
    svc.move_event(db, user, ev.uid, EventMove(start_utc_min=D + 700), now_min=D + 592)
    todos = _todos(db, ev.uid)
    states = {t.id: t.state for t in todos}
    assert states[done_todo.id] == "done"
    other = [t for t in todos if t.id != done_todo.id][0]
    assert states[other.id] == "invalidated" and other.invalidate_reason == "rescheduled"
    # 新时间版按旧提前量集合重登记
    new_rules = [r for r in _rules(db, ev.uid) if r.status == "pending"]
    assert sorted(r.advance_min for r in new_rules) == [10, 20]
    assert all(r.time_version == 2 and r.due_utc_min == D + 700 - r.advance_min for r in new_rules)


def test_cancel_invalidates_and_stale_callback_cannot_recreate(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    due = _dues(db, ev.uid)[0]
    svc.delete_event(db, user, ev.uid, now_min=D + 550)
    db.refresh(due)
    assert due.status == "invalidated" and due.invalidate_reason == "cancelled"
    # 旧任务回包不得重建待办：核状态/时间版后放弃
    assert rem.discover_one(db, due.id, D + 590, expect_time_version=1) is None
    assert rem.discover_due(db, D + 590) == []
    assert _todos(db, ev.uid) == []


def test_stale_task_callback_checks_time_version(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    old_due = _dues(db, ev.uid)[0]
    svc.move_event(db, user, ev.uid, EventMove(start_utc_min=D + 660), now_min=D + 589)
    db.refresh(old_due)
    assert old_due.status == "invalidated"
    # 旧定时器回调（携带旧时间版）：被拦截，不生成待办
    assert rem.discover_one(db, old_due.id, D + 590, expect_time_version=1) is None
    assert _todos(db, ev.uid) == []
    # 新时间版到期记录正常发现
    new_due = [d for d in _dues(db, ev.uid) if d.status == "pending"][0]
    todo = rem.discover_one(db, new_due.id, D + 650, expect_time_version=2)
    assert todo is not None and todo.time_version == 2


def test_time_version_only_bumps_on_time_change(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    # 仅改标题：时间版不变，提醒保留
    svc.update_event(db, user, ev.uid, EventUpdate(title="只改标题"), now_min=D + 100)
    db.refresh(ev)
    assert ev.time_version == 1
    assert [r.status for r in _rules(db, ev.uid)] == ["pending"]
    # 改时间：时间版 +1
    svc.update_event(db, user, ev.uid, EventUpdate(start_utc_min=D + 610, end_utc_min=D + 670), now_min=D + 101)
    db.refresh(ev)
    assert ev.time_version == 2


# ---------------------------------------------------------------------------
# 发现唯一性 / 并发 / 回退
# ---------------------------------------------------------------------------

def test_discovery_generates_todo_only_once(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    first = rem.discover_due(db, D + 590)
    assert len(first) == 1 and first[0].missed is False
    assert rem.discover_due(db, D + 590) == []  # 同刻重复扫描
    assert rem.discover_due(db, D + 600) == []  # 后续周期扫描
    assert len(_todos(db, ev.uid)) == 1


def test_two_tabs_concurrent_backfill_atomic(svc_env):
    """两标签同时补查：唯一身份原子登记，到期记录只生成一条待办。"""
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    barrier = threading.Barrier(8)
    errors: list[Exception] = []
    counts: list[int] = []

    def worker():
        s = SessionLocal()
        try:
            barrier.wait(timeout=10)
            found = rem.discover_due(s, D + 590, recovery=True)
            counts.append(len(found))
        except Exception as exc:  # pragma: no cover - 失败时记录
            errors.append(exc)
        finally:
            s.close()

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors
    assert sum(counts) == 1  # 只有一个「标签」登记成功
    assert len(_todos(db, ev.uid)) == 1
    assert _dues(db, ev.uid)[0].status == "discovered"


def test_clock_rollback_does_not_replay_processed(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    found = rem.discover_due(db, D + 590)
    todo = rem.mark_done(db, user, found[0].id, D + 591)
    # 时间回退到到期之前：已处理记录不再出现
    assert rem.discover_due(db, D + 500, recovery=True) == []
    assert rem.discover_due(db, D + 589) == []
    db.refresh(todo)
    assert todo.state == "done" and todo.discovered_at_min == D + 590
    assert len(_todos(db, ev.uid)) == 1


def test_missed_only_on_recovery(svc_env):
    db, user, cal = svc_env
    ev1 = _mk_event(db, cal, D + 600, title="运行中发现")
    ev2 = _mk_event(db, cal, D + 700, title="恢复补查")
    rem.set_event_reminders(db, user, ev1.uid, [10], D)
    rem.set_event_reminders(db, user, ev2.uid, [10], D)
    # 运行中扫描（可能晚于到期几分钟，但非恢复）：不进错过清单
    late = rem.discover_due(db, D + 593)
    assert len(late) == 1 and late[0].missed is False
    # 恢复补查：进错过清单
    rec = rem.discover_due(db, D + 720, recovery=True)
    assert len(rec) == 1 and rec[0].missed is True
    center = rem.reminder_center(db, user, D + 720)
    assert [x["event_uid"] for x in center["missed"]] == [ev2.uid]
    assert [x["event_uid"] for x in center["todos"]] == [ev1.uid]


# ---------------------------------------------------------------------------
# 安静时段
# ---------------------------------------------------------------------------

def _set_quiet(db, user, start=22 * 60, end=7 * 60, zone="FIC-BETA", now=D):
    return rem.put_quiet_hours(
        db, user, enabled=True, zone_id=zone,
        start_minute_of_day=start, end_minute_of_day=end, now_min=now,
    )


def test_quiet_hours_defer_to_next_confirmed_minute(svc_env):
    """到期落安静区 -> 下一已确认非安静分钟才生成待办，标明原到期与延后原因。"""
    db, user, cal = svc_env
    _set_quiet(db, user)  # BETA +420，安静 22:00-07:00
    # 到期 UTC = D+960 -> 本地 (960+420)=1380 = 23:00，落安静区
    ev = _mk_event(db, cal, D + 960)
    rem.set_event_reminders(db, user, ev.uid, [0], D)
    assert rem.discover_due(db, D + 960) == []  # 到期但安静，不生成
    assert rem.discover_due(db, D + 1439) == []  # 本地 06:59 仍安静
    found = rem.discover_due(db, D + 1440)  # 本地 07:00，下一已确认非安静分钟
    assert len(found) == 1
    todo = found[0]
    assert todo.deferred is True and todo.quiet_status == "deferred"
    assert todo.due_utc_min == D + 960  # 原到期保留
    assert todo.expected_discover_utc_min == D + 1440
    assert todo.missed is False  # 安静结束后按保证发现，不算错过
    assert "安静时段" in (todo.defer_reason or "")


def test_quiet_undetermined_when_coverage_insufficient(svc_env):
    """偏移表覆盖不够：报无法确定而不猜，按到期发现并标注。"""
    db, user, cal = svc_env
    _set_quiet(db, user)
    ev = _mk_event(db, cal, 1058400 + 500)  # 超出偏移表覆盖末端
    rem.set_event_reminders(db, user, ev.uid, [0], D)
    found = rem.discover_due(db, 1058900)
    assert len(found) == 1
    todo = found[0]
    assert todo.quiet_status == "undetermined"
    assert todo.deferred is False
    assert "无法确定" in (todo.defer_reason or "")


def test_quiet_hours_settings_validation(svc_env):
    db, user, cal = svc_env
    with pytest.raises(ApiError) as ei:
        _set_quiet(db, user, start=22 * 60, end=22 * 60)  # 全天安静不允许
    assert ei.value.error == "INVALID_QUIET_RANGE"
    with pytest.raises(ApiError):
        _set_quiet(db, user, zone="NO-SUCH-ZONE")
    st = _set_quiet(db, user)
    assert st.enabled and st.start_minute_of_day == 22 * 60


# ---------------------------------------------------------------------------
# 已读 / 稍后 / 完成
# ---------------------------------------------------------------------------

def test_read_snooze_done_are_separate(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    todo = rem.discover_due(db, D + 590)[0]
    # 已读不等于完成
    todo = rem.mark_read(db, user, todo.id, D + 591)
    assert todo.state == "read" and todo.done_at_min is None
    # 稍后：产生带父提醒身份的新到期记录，原待办 -> snoozed（不是完成）
    res = rem.snooze_todo(db, user, todo.id, 30, D + 595)
    snooze_due = res["snooze_due"]
    assert res["todo"].state == "snoozed" and res["todo"].done_at_min is None
    assert snooze_due.kind == "snooze" and snooze_due.due_utc_min == D + 625
    assert snooze_due.rule_id == todo.rule_id and snooze_due.parent_todo_id == todo.id
    assert snooze_due.time_version == todo.time_version and snooze_due.advance_min == todo.advance_min
    # 新到期记录被发现：新待办带父身份
    found = rem.discover_due(db, D + 625)
    assert len(found) == 1 and found[0].kind == "snooze" and found[0].parent_todo_id == todo.id
    # 原待办保持 snoozed；两条待办都可独立完成
    todos = _todos(db, ev.uid)
    assert {t.state for t in todos} == {"snoozed", "unread"}
    rem.mark_done(db, user, found[0].id, D + 626)
    rem.mark_done(db, user, todo.id, D + 627)
    assert {t.state for t in _todos(db, ev.uid)} == {"done"}


def test_snooze_state_conflicts(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    todo = rem.discover_due(db, D + 590)[0]
    res = rem.snooze_todo(db, user, todo.id, 30, D + 591)
    with pytest.raises(ApiError) as ei:
        rem.snooze_todo(db, user, todo.id, 30, D + 592)  # 已稍后不能再次稍后
    assert ei.value.status_code == 409
    done_todo = rem.mark_done(db, user, res["todo"].id, D + 593)
    with pytest.raises(ApiError):
        rem.snooze_todo(db, user, done_todo.id, 30, D + 594)  # 已完成不能稍后
    with pytest.raises(ApiError):
        rem.snooze_todo(db, user, todo.id, 0, D + 595)  # 稍后分钟必须为正


def test_snooze_into_quiet_defers_by_same_rule(svc_env):
    db, user, cal = svc_env
    _set_quiet(db, user)  # BETA 22:00-07:00
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    todo = rem.discover_due(db, D + 590)[0]
    # 稍后到 UTC D+960（本地 23:00，安静区）
    res = rem.snooze_todo(db, user, todo.id, D + 960 - D - 590, D + 590)
    assert res["snooze_due"].due_utc_min == D + 960
    assert rem.discover_due(db, D + 960) == []  # 落安静区，按同规则延后
    found = rem.discover_due(db, D + 1440)
    assert len(found) == 1 and found[0].deferred is True and found[0].kind == "snooze"


def test_snooze_invalidated_on_reschedule(svc_env):
    db, user, cal = svc_env
    ev = _mk_event(db, cal, D + 600)
    rem.set_event_reminders(db, user, ev.uid, [10], D)
    todo = rem.discover_due(db, D + 590)[0]
    res = rem.snooze_todo(db, user, todo.id, 60, D + 591)
    svc.move_event(db, user, ev.uid, EventMove(start_utc_min=D + 700), now_min=D + 592)
    db.refresh(res["snooze_due"])
    # 稍后产生的未到期记录同样作废（旧时间版尚未完成提醒）
    assert res["snooze_due"].status == "invalidated"
    assert rem.discover_due(db, D + 651) == []


# ---------------------------------------------------------------------------
# 提醒中心逐条一致性
# ---------------------------------------------------------------------------

def test_center_consistency_after_reopen(svc_env):
    db, user, cal = svc_env
    ev_done = _mk_event(db, cal, D + 600, title="已完成会")
    ev_inv = _mk_event(db, cal, D + 800, title="改期会")
    ev_future = _mk_event(db, cal, D + 2000, title="未来会")
    rem.set_event_reminders(db, user, ev_done.uid, [10], D)
    rem.set_event_reminders(db, user, ev_inv.uid, [15], D)
    rem.set_event_reminders(db, user, ev_future.uid, [5], D)

    t_done = rem.discover_due(db, D + 590)[0]
    rem.mark_done(db, user, t_done.id, D + 595)
    t_inv = rem.discover_due(db, D + 785)[0]
    svc.move_event(db, user, ev_inv.uid, EventMove(start_utc_min=D + 900), now_min=D + 786)

    # 关闭后恢复：补查（无新到期）后取中心
    rem.discover_due(db, D + 790, recovery=True)
    center = rem.reminder_center(db, user, D + 790)
    db.refresh(ev_done)
    db.refresh(ev_inv)
    db.refresh(ev_future)

    assert [x["event_uid"] for x in center["done"]] == [ev_done.uid]
    assert [x["event_uid"] for x in center["invalidated"]] == [ev_inv.uid]
    assert center["todos"] == [] and center["missed"] == []
    # 逐条一致：待办/作废/完成上的会议详情与当前事件记录一致
    assert center["done"][0]["event"]["start_utc_min"] == ev_done.start_utc_min
    assert center["done"][0]["event"]["time_version"] == ev_done.time_version
    inv = center["invalidated"][0]
    assert inv["event"]["time_version"] == ev_inv.time_version == 2
    assert inv["time_version"] == 1  # 作废的是旧时间版
    # 即将到期：改期重登记的新到期 + 未来会
    upcoming = {(x["event_uid"], x["advance_min"]): x for x in center["upcoming"]}
    assert upcoming[(ev_inv.uid, 15)]["due_utc_min"] == D + 900 - 15
    assert upcoming[(ev_future.uid, 5)]["due_utc_min"] == D + 2000 - 5


# ---------------------------------------------------------------------------
# API 全流程（真实时钟）
# ---------------------------------------------------------------------------

def _create_past_event(client, h, cal_id, title="API 会"):
    """创建一场开始于过去（2026-01-02 10:00 BETA 本地）的会议，到期必在过去。"""
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": title, "created_zone_id": "FIC-BETA",
        "start": {"date": "2026-01-02", "minute_of_day": 600},
        "end": {"date": "2026-01-02", "minute_of_day": 660},
    })
    assert r.status_code == 201, r.text
    return r.json()["event"]


def test_api_reminder_flow(auth_client):
    client, h, cal_id = auth_client
    ev = _create_past_event(client, h, cal_id)
    uid = ev["uid"]
    assert ev["time_version"] == 1

    # 非法提前量
    bad = client.put(f"/api/events/{uid}/reminders", headers=h, json={"advance_minutes": [-5]})
    assert bad.status_code == 422

    r = client.put(f"/api/events/{uid}/reminders", headers=h, json={"advance_minutes": [0, 10, 10]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["time_version"] == 1
    got = {(x["advance_min"], x["due_utc_min"]) for x in body["reminders"]}
    assert got == {(0, ev["start_utc_min"]), (10, ev["start_utc_min"] - 10)}

    r = client.get(f"/api/events/{uid}/reminders", headers=h)
    assert len(r.json()["reminders"]) == 2

    # 到期在过去 -> 手动触发扫描即发现（运行中发现，非错过）
    r = client.post("/api/reminders/discover", headers=h)
    assert r.json()["count"] == 2
    again = client.post("/api/reminders/discover", headers=h)
    assert again.json()["count"] == 0  # 发现只生成一次

    center = client.get("/api/reminder-center", headers=h).json()
    assert len(center["todos"]) == 2 and center["missed"] == []
    t1, t2 = center["todos"][0], center["todos"][1]

    # 已读 != 完成
    r = client.post(f"/api/reminder-todos/{t1['id']}/read", headers=h)
    assert r.json()["state"] == "read"
    # 稍后 5 分钟：新到期记录带父身份
    r = client.post(f"/api/reminder-todos/{t2['id']}/snooze", headers=h, json={"minutes": 5})
    assert r.json()["state"] == "snoozed"
    sd = r.json()["snooze_due"]
    assert sd["kind"] == "snooze" and sd["parent_todo_id"] == t2["id"]
    assert sd["time_version"] == t2["time_version"]
    # 完成已读那条
    r = client.post(f"/api/reminder-todos/{t1['id']}/done", headers=h)
    assert r.json()["state"] == "done"
    # 已完成不能再稍后
    r = client.post(f"/api/reminder-todos/{t1['id']}/snooze", headers=h, json={"minutes": 5})
    assert r.status_code == 409

    summary = client.get("/api/reminder-center/summary", headers=h).json()
    assert summary["unread"] == 0 and summary["missed_unread"] == 0

    # 改期：旧时间版未完成（snoozed）作废，完成历史保留；新版重登记
    r = client.post(f"/api/events/{uid}/move", headers=h,
                    json={"start_utc_min": ev["start_utc_min"] + 120})
    assert r.status_code == 200
    assert r.json()["event"]["time_version"] == 2
    center = client.get("/api/reminder-center", headers=h).json()
    assert [x["id"] for x in center["done"]] == [t1["id"]]
    inv_todos = [x for x in center["invalidated"] if x["item_type"] == "todo"]
    assert [x["id"] for x in inv_todos] == [t2["id"]]
    assert inv_todos[0]["invalidate_reason"] == "rescheduled"
    # 稍后产生的未到期记录也随改期作废（未被发现即作废的条目）
    inv_sched = [x for x in center["invalidated"] if x["item_type"] == "scheduled"]
    assert len(inv_sched) == 1 and inv_sched[0]["kind"] == "snooze"
    assert inv_sched[0]["invalidate_reason"] == "rescheduled"
    rr = client.get(f"/api/events/{uid}/reminders", headers=h).json()
    assert rr["time_version"] == 2
    assert sorted(x["advance_min"] for x in rr["reminders"]) == [0, 10]

    # 取消会议：新版未完成提醒作废，完成历史仍保留
    r = client.delete(f"/api/events/{uid}", headers=h)
    assert r.status_code == 200
    center = client.get("/api/reminder-center", headers=h).json()
    assert [x["id"] for x in center["done"]] == [t1["id"]]
    assert center["upcoming"] == []
    inv_reasons = {x["invalidate_reason"] for x in center["invalidated"]}
    assert "cancelled" in inv_reasons and "rescheduled" in inv_reasons


def test_api_quiet_hours_and_scheduler_stats(auth_client):
    client, h, cal_id = auth_client
    r = client.get("/api/reminder-settings/quiet-hours", headers=h)
    assert r.json()["enabled"] is False
    bad = client.put("/api/reminder-settings/quiet-hours", headers=h, json={
        "enabled": True, "zone_id": "FIC-BETA",
        "start_minute_of_day": 120, "end_minute_of_day": 120,
    })
    assert bad.status_code == 422
    r = client.put("/api/reminder-settings/quiet-hours", headers=h, json={
        "enabled": True, "zone_id": "FIC-BETA",
        "start_minute_of_day": 22 * 60, "end_minute_of_day": 7 * 60,
    })
    assert r.status_code == 200 and r.json()["enabled"] is True
    r = client.get("/api/reminder-settings/quiet-hours", headers=h)
    assert r.json()["start_minute_of_day"] == 22 * 60
    r = client.get("/api/reminders/scheduler", headers=h)
    body = r.json()
    assert body["strategy"] == "periodic-scan"
    assert 1 <= body["period_seconds"] <= 45
    assert body["discovery_guarantee_seconds"] == 60


def test_api_reminders_require_auth(client):
    assert client.get("/api/reminder-center").status_code == 401
    assert client.put("/api/events/x/reminders", json={"advance_minutes": []}).status_code == 401


def test_delete_calendar_invalidates_event_reminders(auth_client):
    """删除日历 = 取消其全部会议：未完成提醒作废，不再被发现。"""
    client, h, cal_id = auth_client
    ev = _create_past_event(client, h, cal_id)
    uid = ev["uid"]
    client.put(f"/api/events/{uid}/reminders", headers=h, json={"advance_minutes": [0]})
    r = client.delete(f"/api/calendars/{cal_id}", headers=h)
    assert r.status_code == 200
    center = client.get("/api/reminder-center", headers=h).json()
    assert center["upcoming"] == []
    assert any(
        x["invalidate_reason"] == "cancelled" and x["event_uid"] == uid
        for x in center["invalidated"]
    )
    r = client.post("/api/reminders/discover", headers=h)
    assert r.json()["count"] == 0  # 已作废，不再生成待办

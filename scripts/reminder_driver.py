#!/usr/bin/env python3
"""提醒中心虚拟时钟本地驱动：模拟关闭/恢复，对照两种到期发现调度策略。

覆盖：
* 场景A（验收）：UTC 10:00 会议提前 10 分钟，09:49 改期 11:00 -> 09:50 不提醒；
  10:40 关闭、11:10 恢复 -> 10:50 到期提醒在恢复时进错过清单（记录实际发现时刻）。
* 场景B（对照）：24 场会议 × 3 条提醒，比较「持久到期任务」与「周期扫描」两路的
  发现延迟与索引查询次数；断言运行中最多 60 秒发现、扫描周期 ≤45 秒、
  单次查找+登记模拟耗时 ≤10 秒。
* 场景C（安静时段）：到期落安静区延后到下一已确认非安静分钟；覆盖不够报无法确定。
* 场景D（健壮性）：稍后提醒带父身份、两标签并发补查原子登记、时间回退不重放、
  改期核时间版、重开后提醒中心逐条一致、提前量不随重开/刷新重置。

用法：
    .venv/bin/python scripts/reminder_driver.py
    REMINDER_DRIVER_DATABASE_URL=postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/ccdev_test \
        .venv/bin/python scripts/reminder_driver.py
退出码：全部通过 0，否则 1。报告写入仓库根 VERIFICATION_REMINDERS.md。
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/ccdev_test"
)
DRIVER_URL = os.environ.get("REMINDER_DRIVER_DATABASE_URL", os.environ["DATABASE_URL"])

from sqlalchemy import create_engine, select, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import calendar_service as svc  # noqa: E402
from app import reminders as rem  # noqa: E402
from app.clock import VirtualClock  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import Calendar, Event, ReminderDue, ReminderRule, ReminderTodo, User  # noqa: E402
from app.reminder_schedulers import (  # noqa: E402
    DISCOVERY_GUARANTEE_S,
    SIM_OP_LIMIT_S,
    PersistentTaskScheduler,
    PeriodicScanScheduler,
)
from app.schemas import EventMove  # noqa: E402
from app.security import hash_password  # noqa: E402

D = 100 * 1440  # 场景日零点（2026-04-11）
STEP_MIN = 5 / 60  # 驱动步长 5 秒（虚拟时钟）

engine = create_engine(DRIVER_URL, future=True)
SF = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True, expire_on_commit=False)

RESULTS: list[tuple[str, bool, str]] = []
REPORT_LINES: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    mark = "✓" if ok else "✗"
    line = f"  [{mark}] {name}{(' —— ' + detail) if detail else ''}"
    print(line)
    REPORT_LINES.append(line)


def report_heading(title: str) -> None:
    print(f"\n{title}")
    REPORT_LINES.append(f"\n{title}")


def reset_db() -> None:
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE TABLE reminder_todos, reminder_dues, reminder_rules, "
                "quiet_hours_settings, operations, sessions, events, calendars, users "
                "RESTART IDENTITY CASCADE"
            )
        )


def mk_user_cal() -> tuple[User, Calendar]:
    with SF() as db:
        user = User(username="driver", display_name="驱动员", password_hash=hash_password("secret123"))
        db.add(user)
        db.commit()
        db.refresh(user)
        cal = Calendar(owner_id=user.id, name="驱动日历", color="#246")
        db.add(cal)
        db.commit()
        db.refresh(cal)
        return user, cal


def mk_event(cal: Calendar, start: int, title: str, duration: int = 60) -> Event:
    with SF() as db:
        ev = Event(
            calendar_id=cal.id, title=title, description="", created_zone_id="FIC-BETA",
            start_utc_min=start, end_utc_min=start + duration, duration_min=duration,
            revision=1, time_version=1,
        )
        db.add(ev)
        db.commit()
        db.refresh(ev)
        return ev


def run_until(clock: VirtualClock, sched, target: float) -> None:
    while clock.now() < target - 1e-9:
        clock.advance(STEP_MIN)
        sched.tick(clock.now())


def todos_of(uid: str) -> list[ReminderTodo]:
    with SF() as db:
        return list(db.scalars(select(ReminderTodo).where(ReminderTodo.event_uid == uid)).all())


# ---------------------------------------------------------------------------
# 场景A：验收场景（两种策略各跑一遍）
# ---------------------------------------------------------------------------

def scenario_a(strategy: str) -> None:
    reset_db()
    user, cal = mk_user_cal()
    ev = mk_event(cal, D + 600, "验收会")  # UTC 10:00
    with SF() as db:
        rem.set_event_reminders(db, user, ev.uid, [10], D + 500)
    clock = VirtualClock(D + 585)  # 09:45
    sched = PersistentTaskScheduler(SF) if strategy == "task" else PeriodicScanScheduler(SF, 45.0)
    sched.start(clock.now())

    run_until(clock, sched, D + 589)  # 09:49 改期到 11:00
    with SF() as db:
        svc.move_event(db, user, ev.uid, EventMove(start_utc_min=D + 660), now_min=D + 589)
    if strategy == "task":
        sched.invalidate_and_rebuild()  # 改期使旧任务失效（事件挂钩触发）

    run_until(clock, sched, D + 600)  # 走到 10:00
    n_now = len(todos_of(ev.uid))
    check(f"A/{strategy}: 09:50 旧提醒不弹出", n_now == 0, f"10:00 时待办数={n_now}")

    # 旧任务回包不得重建待办（核时间版）
    with SF() as db:
        old_due = db.scalars(
            select(ReminderDue).where(ReminderDue.event_uid == ev.uid, ReminderDue.time_version == 1)
        ).first()
        stale = rem.discover_one(db, old_due.id, D + 595, expect_time_version=1)
    check(f"A/{strategy}: 旧任务回包被核时间版拦截", stale is None and len(todos_of(ev.uid)) == 0)

    run_until(clock, sched, D + 640)  # 10:40 关闭应用
    sched.stop()
    clock.set(D + 670)  # 关闭期间时钟走到 11:10
    sched.start(clock.now())  # 恢复：立即补查

    found = todos_of(ev.uid)
    ok = (
        len(found) == 1
        and found[0].due_utc_min == D + 650
        and found[0].discovered_at_min == D + 670
        and found[0].missed is True
    )
    check(
        f"A/{strategy}: 10:50 到期提醒在 11:10 恢复时进错过清单",
        ok,
        f"due={found[0].due_utc_min - D if found else None} 实际发现="
        f"{found[0].discovered_at_min - D if found else None} missed={found[0].missed if found else None}",
    )
    with SF() as db:
        center = rem.reminder_center(db, user, D + 670)
        rules = list(db.scalars(select(ReminderRule).where(ReminderRule.event_uid == ev.uid)))
    check(f"A/{strategy}: 错过清单按到期先后含该条且当前待办为空",
          [x["id"] for x in center["missed"]] == [found[0].id] and center["todos"] == [])
    # 提前量锚定会议开始，不随重开/刷新重置
    v2 = [r for r in rules if r.time_version == 2]
    check(f"A/{strategy}: 重开后提前量不重置（到期=11:00-10=10:50）",
          len(v2) == 1 and v2[0].due_utc_min == D + 650 and v2[0].advance_min == 10)
    if strategy == "task":
        check("A/task: 改期取消了旧定时器", sched.metrics.timers_cancelled >= 1,
              f"cancelled={sched.metrics.timers_cancelled}")


# ---------------------------------------------------------------------------
# 场景B：两种策略的发现延迟与索引查询次数对照
# ---------------------------------------------------------------------------

def scenario_b_one(strategy: str) -> "object":
    reset_db()
    user, cal = mk_user_cal()
    with SF() as db:
        for i in range(24):  # 24 场会议，各 3 条提醒 -> 72 条到期记录
            ev = Event(
                calendar_id=cal.id, title=f"对照会{i:02d}", description="", created_zone_id="FIC-BETA",
                start_utc_min=D + 540 + i * 30, end_utc_min=D + 570 + i * 30, duration_min=30,
                revision=1, time_version=1,
            )
            db.add(ev)
            db.flush()
            for adv in (0, 5, 15):
                rem._register_rule(db, ev, user.id, adv, D + 500)
        db.commit()
    clock = VirtualClock(D + 520)
    sched = PersistentTaskScheduler(SF) if strategy == "task" else PeriodicScanScheduler(SF, 45.0)
    sched.start(clock.now())
    run_until(clock, sched, D + 1320)  # 覆盖全部到期
    return sched


def scenario_b() -> None:
    sched_t = scenario_b_one("task")
    sched_s = scenario_b_one("scan")
    mt, ms = sched_t.metrics, sched_s.metrics

    def lat_stats(m):
        xs = [d.latency_s for d in m.discoveries]
        return (sum(xs) / len(xs) if xs else 0.0, max(xs) if xs else 0.0)

    avg_t, max_t = lat_stats(mt)
    avg_s, max_s = lat_stats(ms)
    report_heading("[场景B] 两路对照（24 会 × 3 提醒 = 72 到期，步长 5s，扫描周期 45s）")
    table = [
        "| 策略 | 发现数 | 平均发现延迟 | 最大发现延迟 | 索引查询次数 | 定时器(建/销/回包拦截) | 单次最大模拟耗时 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        f"| 持久到期任务 | {len(mt.discoveries)} | {avg_t:.1f}s | {max_t:.1f}s | {mt.index_queries} | "
        f"{mt.timers_created}/{mt.timers_cancelled}/{mt.stale_callbacks} | {mt.max_sim_op_s:.2f}s |",
        f"| 周期扫描(45s) | {len(ms.discoveries)} | {avg_s:.1f}s | {max_s:.1f}s | {ms.index_queries} | "
        f"- | {ms.max_sim_op_s:.2f}s |",
    ]
    for line in table:
        print(line)
        REPORT_LINES.append(line)
    check("B: 两路均发现全部 72 条且只发现一次",
          len(mt.discoveries) == 72 and len(ms.discoveries) == 72
          and len({d.todo_id for d in mt.discoveries}) == 72
          and len({d.todo_id for d in ms.discoveries}) == 72)
    check("B: 运行中最多 60 秒发现到期（两路）",
          max_t <= DISCOVERY_GUARANTEE_S and max_s <= DISCOVERY_GUARANTEE_S,
          f"task max={max_t:.1f}s, scan max={max_s:.1f}s")
    check("B: 任务路延迟低于扫描路（更接近到期时刻）", max_t < max_s)
    check("B: 扫描路索引查询随周期累积、任务路仅重建时查询",
          ms.index_queries > 100 and mt.index_queries <= 3,
          f"scan={ms.index_queries}, task={mt.index_queries}")
    check("B: 单次查找+登记模拟耗时 ≤10 秒（两路）",
          mt.max_sim_op_s <= SIM_OP_LIMIT_S and ms.max_sim_op_s <= SIM_OP_LIMIT_S,
          f"task={mt.max_sim_op_s:.2f}s, scan={ms.max_sim_op_s:.2f}s")
    check("B: 扫描周期 45s ≤ 45s 上限", sched_s.period_min * 60 <= 45.0)


# ---------------------------------------------------------------------------
# 场景C：安静时段
# ---------------------------------------------------------------------------

def scenario_c() -> None:
    reset_db()
    user, cal = mk_user_cal()
    with SF() as db:
        rem.put_quiet_hours(db, user, enabled=True, zone_id="FIC-BETA",
                            start_minute_of_day=22 * 60, end_minute_of_day=7 * 60, now_min=D)
    ev = mk_event(cal, D + 960, "安静会")  # 到期 D+960 = 本地 23:00（安静区）
    with SF() as db:
        rem.set_event_reminders(db, user, ev.uid, [0], D)
    clock = VirtualClock(D + 900)
    sched = PeriodicScanScheduler(SF, 45.0)
    sched.start(clock.now())
    run_until(clock, sched, D + 1200)  # 安静时段内
    check("C: 到期落安静区则安静时段内不生成待办", len(todos_of(ev.uid)) == 0)
    run_until(clock, sched, D + 1500)  # 安静结束（本地 07:00 = UTC D+1440）
    found = todos_of(ev.uid)
    ok = (
        len(found) == 1 and found[0].deferred is True
        and found[0].due_utc_min == D + 960
        and found[0].expected_discover_utc_min == D + 1440
        and found[0].missed is False
    )
    check("C: 下一已确认非安静分钟生成待办，标明原到期与延后原因", ok,
          f"原到期={found[0].due_utc_min - D if found else None} 应发现="
          f"{found[0].expected_discover_utc_min - D if found else None}")
    disc = sched.metrics.discoveries
    late = [d for d in disc if d.expected_discover_utc_min == D + 1440]
    check("C: 安静结束后恢复 60 秒发现保证", bool(late) and late[0].latency_s <= DISCOVERY_GUARANTEE_S,
          f"延迟={late[0].latency_s:.1f}s" if late else "未发现")

    # 覆盖不够 -> 无法确定而不猜
    ev2 = mk_event(cal, 1058400 + 500, "越界会")
    with SF() as db:
        rem.set_event_reminders(db, user, ev2.uid, [0], D)
    clock.set(1058900 - 1)
    sched.start(clock.now())
    run_until(clock, sched, 1058900 + 1)
    found2 = todos_of(ev2.uid)
    check("C: 偏移表覆盖不够报无法确定（不猜安静），按到期发现",
          len(found2) == 1 and found2[0].quiet_status == "undetermined")


# ---------------------------------------------------------------------------
# 场景D：稍后/并发/回退/一致性
# ---------------------------------------------------------------------------

def scenario_d() -> None:
    reset_db()
    user, cal = mk_user_cal()
    ev = mk_event(cal, D + 600, "健壮性会")
    with SF() as db:
        rem.set_event_reminders(db, user, ev.uid, [10], D)
    clock = VirtualClock(D + 580)
    sched = PersistentTaskScheduler(SF)
    sched.start(clock.now())
    run_until(clock, sched, D + 590)
    todo = todos_of(ev.uid)[0]

    # 稍后提醒：带父提醒身份的新到期记录
    with SF() as db:
        res = rem.snooze_todo(db, user, todo.id, 30, D + 590)
        snooze_due_id = res["snooze_due"].id
    sched.invalidate_and_rebuild()
    run_until(clock, sched, D + 621)
    kinds = sorted((t.kind, t.parent_todo_id) for t in todos_of(ev.uid))
    check("D: 稍后产生带父提醒身份的新到期记录并被发现",
          kinds == [("initial", None), ("snooze", todo.id)], f"{kinds}")

    # 两标签同时补查：唯一身份原子登记
    reset_db()
    user, cal = mk_user_cal()
    ev2 = mk_event(cal, D + 700, "并发会")
    with SF() as db:
        rem.set_event_reminders(db, user, ev2.uid, [10], D)
    barrier = threading.Barrier(8)
    counts: list[int] = []
    errors: list[Exception] = []

    def worker():
        s = SF()
        try:
            barrier.wait(timeout=10)
            counts.append(len(rem.discover_due(s, D + 700, recovery=True)))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            s.close()

    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]
    [t.join(timeout=30) for t in ts]
    n_todos = len(todos_of(ev2.uid))
    check("D: 两标签同时补查原子登记（8 并发 -> 1 条待办）",
          not errors and sum(counts) == 1 and n_todos == 1,
          f"发现计数和={sum(counts)} 待办数={n_todos}")

    # 时间回退：已处理记录不再出现
    clock2 = VirtualClock(D + 700)
    sched2 = PersistentTaskScheduler(SF)
    sched2.start(clock2.now())
    before = sched2.metrics.discoveries.__len__()
    clock2.set(D + 600)  # 回拨 100 分钟
    run_until(clock2, sched2, D + 710)
    n_after = len(todos_of(ev2.uid))
    check("D: 时间回退不让已处理记录再出现", n_after == 1 and len(sched2.metrics.discoveries) == before,
          f"待办数={n_after}")

    # 撞改期核时间版 + 重开后提醒中心逐条一致
    with SF() as db:
        t0 = todos_of(ev2.uid)[0]
        rem.mark_done(db, user, t0.id, D + 705)
        # 改期前再登记一条提前 25 分（v1，到期 D+675，尚未被发现）
        rem.set_event_reminders(db, user, ev2.uid, [10, 25], D + 705)
        svc.move_event(db, user, ev2.uid, EventMove(start_utc_min=D + 800), now_min=D + 706)
    sched2.invalidate_and_rebuild()
    run_until(clock2, sched2, D + 900)  # 新时间版到期 D+775/D+790 被发现
    with SF() as db:
        center = rem.reminder_center(db, user, D + 900)
        ev_row = db.scalar(select(Event).where(Event.uid == ev2.uid))
    done_ok = (
        len(center["done"]) == 1
        and center["done"][0]["event"]["time_version"] == ev_row.time_version
        and center["done"][0]["event"]["start_utc_min"] == ev_row.start_utc_min
    )
    inv = center["invalidated"]
    todos_now = center["todos"]
    check("D: 改期后完成历史保留且会议详情逐条一致", done_ok)
    check("D: 旧时间版未被发现记录作废（rescheduled）",
          any(x["item_type"] == "scheduled" and x["invalidate_reason"] == "rescheduled"
              and x["advance_min"] == 25 for x in inv))
    check("D: 新时间版按提前量重登记并发现（逐条对得上会议详情）",
          sorted((x["advance_min"], x["due_utc_min"]) for x in todos_now)
          == [(10, D + 790), (25, D + 775)]
          and all(x["event"]["time_version"] == ev_row.time_version for x in todos_now)
          and center["upcoming"] == [])


def main() -> int:
    print("=" * 64)
    print("提醒中心虚拟时钟驱动（持久到期任务 vs 周期扫描）")
    print(f"数据库: {DRIVER_URL.split('@')[-1]}  场景日零点 D={D}（2026-04-11）")
    print("=" * 64)
    report_heading("[场景A] 验收：10:00 提前 10 分；09:49 改 11:00；10:40 关闭、11:10 恢复")
    scenario_a("task")
    scenario_a("scan")
    scenario_b()
    report_heading("[场景C] 安静时段（BETA 22:00-07:00）与覆盖不够")
    scenario_c()
    report_heading("[场景D] 稍后/并发/回退/改期一致性")
    scenario_d()

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = len(RESULTS) - passed
    summary = f"SUMMARY: {passed} passed, {failed} failed"
    print(f"\n{summary}")

    report = [
        "# 提醒中心虚拟时钟驱动报告",
        "",
        f"- 数据库：`{DRIVER_URL.split('@')[-1]}`（独立测试库，跑前清表）",
        "- 时钟：虚拟时钟（5 秒步长），可模拟关闭/恢复/回拨",
        "- 约束：运行中最多 60 秒发现到期；扫描周期 ≤45 秒；单次查找+登记模拟耗时 ≤10 秒",
        "",
        *REPORT_LINES,
        "",
        summary,
        "",
    ]
    (REPO_ROOT / "VERIFICATION_REMINDERS.md").write_text("\n".join(report), encoding="utf-8")
    print(f"报告已写入 {REPO_ROOT / 'VERIFICATION_REMINDERS.md'}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

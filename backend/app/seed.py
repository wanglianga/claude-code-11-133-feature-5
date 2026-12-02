"""幂等演示种子数据。

固定场景日 2026-01-01（FIC-ALPHA 锚点偏移表生效日）：
* 贯穿长会 L：本地 01:00 -> 次日 00:00（UTC [0,1380)，横跨两次偏移跳变）；
* 早间密会组：A1/A2 同在本地 06:10-06:40 重复窗口，分别显式选「早一次」
  (UTC [250,280), +120) 与「晚一次」(UTC [310,340), +60)，另加 B0/M3/M4/M5
  形成连通密会链；
* 晚间密会组 E1..E4（19:00-21:30，半开边界 end==start 不复叠）；
* 跨午夜会 X1：01-01 23:30 -> 01-02 00:30，产生两个本地日切片；
* 跨区会 ZB1：FIC-BETA 创作 10:00-11:00（UTC [180,240)），在 ALPHA 投影为 05:00-06:00。
另在运行当天日期补少量今日会议，使默认日视图非空。

用法：
    python -m app.seed            # 幂等初始化
    python -m app.seed --reset   # 删除三个演示账号及其数据后重建
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta

from sqlalchemy import select

from . import tzengine as tz
from .database import SessionLocal, init_db
from .models import Calendar, Event, User
from .security import hash_password

DEMO_PASSWORD = "fictional123"
SPECIAL_DATE = "2026-01-01"


def _get_or_create_user(db, username: str, display_name: str) -> User:
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(username=username, display_name=display_name, password_hash=hash_password(DEMO_PASSWORD))
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def _get_or_create_calendar(db, owner: User, name: str, color: str) -> Calendar:
    cal = db.scalar(select(Calendar).where(Calendar.owner_id == owner.id, Calendar.name == name))
    if cal is None:
        cal = Calendar(owner_id=owner.id, name=name, color=color)
        db.add(cal)
        db.commit()
        db.refresh(cal)
    return cal


def _add_event(
    db,
    calendar: Calendar,
    seed_key: str,
    title: str,
    description: str,
    zone_id: str,
    start_date: str,
    start_min: int,
    end_date: str,
    end_min: int,
    *,
    start_choice: str | int | None = None,
    end_choice: str | int | None = None,
) -> Event:
    existing = db.scalar(select(Event).where(Event.seed_key == seed_key))
    if existing is not None:
        return existing
    table = tz.load_table()
    zone = tz.get_zone(table, zone_id)
    sc = tz.resolve_or_raise(zone, start_date, start_min, start_choice)
    ec = tz.resolve_or_raise(zone, end_date, end_min, end_choice)
    if ec.utc_min <= sc.utc_min:
        raise RuntimeError(f"种子事件 {seed_key} 终点不晚于起点: {sc.utc_min} -> {ec.utc_min}")
    ev = Event(
        calendar_id=calendar.id,
        title=title,
        description=description,
        created_zone_id=zone_id,
        start_utc_min=sc.utc_min,
        end_utc_min=ec.utc_min,
        duration_min=ec.utc_min - sc.utc_min,
        revision=1,
        seed_key=seed_key,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return ev


def seed_all(reset: bool = False) -> dict[str, int]:
    init_db()
    db = SessionLocal()
    try:
        if reset:
            for username in ("ana", "bo", "chen"):
                u = db.scalar(select(User).where(User.username == username))
                if u is not None:
                    db.delete(u)
                    db.commit()

        ana = _get_or_create_user(db, "ana", "Ana（跨区组织者）")
        bo = _get_or_create_user(db, "bo", "Bo（成员）")
        chen = _get_or_create_user(db, "chen", "Chen（成员）")

        main_cal = _get_or_create_calendar(db, ana, "跨区项目主日历", "#4f6ef7")
        collab_cal = _get_or_create_calendar(db, ana, "跨区协作日历", "#db2777")
        bo_cal = _get_or_create_calendar(db, bo, "Bo 的日历", "#16a34a")
        chen_cal = _get_or_create_calendar(db, chen, "Chen 的日历", "#d97706")

        d = SPECIAL_DATE
        d2 = "2026-01-02"

        # ---- 贯穿长会（桥接早晚两组，横跨两次偏移跳变）----
        _add_event(
            db, main_cal, "seed-long-all-day",
            "【贯穿长会】跨地区全天对齐会（横跨跳变/回拨）",
            "UTC [0,1380)，本地 Alpha 01:00 至次日 00:00（终点 1380 恰为 01-02 日界，"
            "左闭右开故在 01-01 为一个聚合日切片，内含 3 个偏移几何段 [01:00-03:00]/[04:00-07:00]/[06:00-24:00]）。",
            "FIC-ALPHA", d, 60, d2, 0,
        )

        # ---- 早间密会组 ----
        _add_event(
            db, main_cal, "seed-morning-a1-earlier",
            "早间密会 A1｜重复时刻选「早一次」06:10-06:40",
            "本地 06:10-06:40 位于回拨重复窗口；显式选择早一次，实际 UTC [250,280)，偏移 +120。",
            "FIC-ALPHA", d, 6 * 60 + 10, d, 6 * 60 + 40,
            start_choice="earlier", end_choice="earlier",
        )
        _add_event(
            db, main_cal, "seed-morning-a2-later",
            "早间密会 A2｜重复时刻选「晚一次」06:10-06:40",
            "同一钟面 06:10-06:40 的另一个实际时刻；显式选择晚一次，实际 UTC [310,340)，偏移 +60。",
            "FIC-ALPHA", d, 6 * 60 + 10, d, 6 * 60 + 40,
            start_choice="later", end_choice="later",
        )
        _add_event(
            db, main_cal, "seed-morning-b0-bridge",
            "早间密会 B0｜06:35-07:25 衔接枢纽",
            "把重复时刻 pair 与 07:15 后的密会链连成同一冲突连通组。",
            "FIC-ALPHA", d, 6 * 60 + 35, d, 7 * 60 + 25,
            start_choice="later",
        )
        _add_event(
            db, main_cal, "seed-morning-m3",
            "早间密会 C3｜07:15-08:00",
            "安全窗口内的重叠密会。",
            "FIC-ALPHA", d, 7 * 60 + 15, d, 8 * 60,
        )
        _add_event(
            db, main_cal, "seed-morning-m4",
            "早间密会 C4｜07:45-08:30",
            "与 C3 在 07:45-08:00 真实 UTC 交叠。",
            "FIC-ALPHA", d, 7 * 60 + 45, d, 8 * 60 + 30,
        )
        _add_event(
            db, main_cal, "seed-morning-m5",
            "早间密会 C5｜08:00-08:30（与 C3 首尾相接）",
            "起点 08:00 恰为 C3 终点：半开区间 end==start 不算交叠，可复用同一列。",
            "FIC-ALPHA", d, 8 * 60, d, 8 * 60 + 30,
        )

        # ---- 晚间密会组 ----
        _add_event(
            db, main_cal, "seed-evening-e1",
            "晚间密会 E1｜19:00-20:00",
            "晚间组第一列。",
            "FIC-ALPHA", d, 19 * 60, d, 20 * 60,
        )
        _add_event(
            db, main_cal, "seed-evening-e2",
            "晚间密会 E2｜19:30-20:30",
            "与 E1 在 19:30-20:00 交叠。",
            "FIC-ALPHA", d, 19 * 60 + 30, d, 20 * 60 + 30,
        )
        _add_event(
            db, main_cal, "seed-evening-e3",
            "晚间密会 E3｜20:00-21:00（与 E1 首尾相接）",
            "20:00 == E1 终点，不算交叠。",
            "FIC-ALPHA", d, 20 * 60, d, 21 * 60,
        )
        _add_event(
            db, main_cal, "seed-evening-e4",
            "晚间密会 E4｜20:15-21:30",
            "与 E2/E3 同时交叠，晚间组最大并发 3。",
            "FIC-ALPHA", d, 20 * 60 + 15, d, 21 * 60 + 30,
        )

        # ---- 跨午夜会 ----
        _add_event(
            db, main_cal, "seed-cross-midnight-x1",
            "跨午夜交接会 X1｜01-01 23:30 至 01-02 00:30",
            "应被本地日界切成两片，两片指向同一 uid；UTC [1350,1410)。",
            "FIC-ALPHA", d, 23 * 60 + 30, d2, 30,
        )

        # ---- 跨时区创作对照（Beta 创作，Alpha 投影）----
        _add_event(
            db, collab_cal, "seed-cross-zone-beta",
            "跨区同步 ZB1｜Beta 10:00-11:00（Alpha 视图为 05:00-06:00）",
            "创建时区 FIC-BETA(+420)，UTC [180,240)；显示区切到 FIC-ALPHA 时投影到墙钟 [300,360)。",
            "FIC-BETA", d, 10 * 60, d, 11 * 60,
        )

        # ---- 其他账号的演示事件 ----
        _add_event(
            db, bo_cal, "seed-bo-gamma-1",
            "Bo 的 Gamma 早会｜Gamma 09:00-10:00",
            "FIC-GAMMA(-300) 创作，UTC [840,900)；Alpha 投影为 15:00-16:00。",
            "FIC-GAMMA", d, 9 * 60, d, 10 * 60,
        )
        _add_event(
            db, bo_cal, "seed-bo-gamma-2",
            "Bo 的 Gamma 评审｜Gamma 10:30-11:30",
            "与上一场不重叠（间隔 30 分钟）。",
            "FIC-GAMMA", d, 10 * 60 + 30, d, 11 * 60 + 30,
        )
        _add_event(
            db, chen_cal, "seed-chen-delta-1",
            "Chen 的 Delta 站会｜Delta 09:00-09:30",
            "FIC-DELTA 在 UTC 600 跳变前偏移 0；UTC [540,570)。",
            "FIC-DELTA", d, 9 * 60, d, 9 * 60 + 30,
        )

        # ---- 运行当天的轻量今日事件（让默认视图非空；时间选在各偏移表安全窗）----
        today = date.today().isoformat()
        _add_event(
            db, main_cal, "seed-today--standup",
            "今日站会（本地 09:30-10:00）",
            "运行 seed 当天的演示事件，便于直接打开默认日视图。",
            "FIC-ALPHA", today, 9 * 60 + 30, today, 10 * 60,
        )
        _add_event(
            db, main_cal, "seed-today-review",
            "今日方案评审（本地 14:00-15:00）",
            "下午的单场会议。",
            "FIC-ALPHA", today, 14 * 60, today, 15 * 60,
        )
        _add_event(
            db, collab_cal, "seed-today-sync",
            "今日跨区同步（Beta 16:00-16:30）",
            "用 FIC-BETA 创作，切显示时区可看投影变化。",
            "FIC-BETA", today, 16 * 60, today, 16 * 60 + 30,
        )

        counts = {
            "users": db.query(User).count(),
            "calendars": db.query(Calendar).count(),
            "events": db.query(Event).count(),
        }
        return counts
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化/种子化多时区日历演示数据")
    parser.add_argument("--reset", action="store_true", help="删除演示账号后重建")
    args = parser.parse_args()
    counts = seed_all(reset=args.reset)
    print(f"[seed] 完成：{counts}")
    print(f"[seed] 测试账号：ana / bo / chen，密码均为 {DEMO_PASSWORD}")
    print(f"[seed] 固定场景日：{SPECIAL_DATE}（显示时区选 FIC-ALPHA）")


if __name__ == "__main__":
    main()

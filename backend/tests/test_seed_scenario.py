"""种子场景级测试：早晚密会+贯穿长会的布局，以及删除桥接长会后的拆组/一致性。"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import calendar_service as svc
from app import tzengine as tz
from app.database import SessionLocal
from app.models import Event, User
from app.seed import seed_all


def _day(db, user, zone="FIC-ALPHA", date="2026-01-01", days=1):
    grid = svc.build_grid(db, user, zone, date, days)
    return grid, grid["days_payload"][0]


def test_seed_demo_scenario_layout():
    counts = seed_all(reset=True)
    assert counts["users"] == 3
    assert counts["events"] == 19
    db = SessionLocal()
    try:
        ana = db.scalar(select(User).where(User.username == "ana"))
        grid, day = _day(db, ana)
        assert day["layout_problems"] == []
        # 01-01 Alpha 日切片：长会1 + 早间6 + 晚间4 + 跨午夜当日片1 + 跨区ZB1 1 = 13
        assert len(day["slices"]) == 13
        # 长会桥接全部 -> 单连通组，组宽 4（长会 + 早间峰值 3）
        assert len(day["layout"]["groups"]) == 1
        assert day["layout"]["groups"][0]["max_columns"] == 4
        # 锚点异常带
        assert [(a["kind"], a["start_min"], a["end_min"]) for a in day["anomalies"]] == [
            ("gap", 180, 240),
            ("fold", 360, 420),
        ]
        # A1 早一次 / A2 晚一次的服务端 UTC 记录
        a1 = db.scalar(select(Event).where(Event.seed_key == "seed-morning-a1-earlier"))
        a2 = db.scalar(select(Event).where(Event.seed_key == "seed-morning-a2-later"))
        assert (a1.start_utc_min, a1.end_utc_min) == (250, 280)
        assert (a2.start_utc_min, a2.end_utc_min) == (310, 340)
        # 长会 UTC [0,1380)
        long = db.scalar(select(Event).where(Event.seed_key == "seed-long-all-day"))
        assert (long.start_utc_min, long.end_utc_min, long.duration_min) == (0, 1380, 1380)
    finally:
        db.close()


def test_delete_bridge_long_splits_groups_and_records_stay_consistent():
    seed_all(reset=True)
    db = SessionLocal()
    try:
        ana = db.scalar(select(User).where(User.username == "ana"))
        long_ev = db.scalar(select(Event).where(Event.seed_key == "seed-long-all-day"))
        long_uid = long_ev.uid

        _, day_before = _day(db, ana)
        assert len(day_before["layout"]["groups"]) == 1

        # 删除中间贯穿长会（桥接）
        svc.delete_event(db, ana, long_uid)
        with pytest.raises(svc.ApiError) as ei:
            svc.get_owned_event(db, ana, long_uid)
        assert ei.value.status_code == 404

        grid, day_after = _day(db, ana)
        assert day_after["layout_problems"] == []
        # 拆成 4 个连通组：早间链(宽3)、晚间链(宽3)、跨午夜当日片(宽1)、ZB1(宽1)
        widths = sorted(g["max_columns"] for g in day_after["layout"]["groups"])
        assert widths == [1, 1, 3, 3]
        # 长会切片消失，其余 12 片仍在且全部指向各自事件
        uids = {s["event_uid"] for s in day_after["slices"]}
        assert long_uid not in uids
        assert len(day_after["slices"]) == 12

        # 跨午夜会在两天的切片与服务端 UTC 记录一致
        x1 = db.scalar(select(Event).where(Event.seed_key == "seed-cross-midnight-x1"))
        assert (x1.start_utc_min, x1.end_utc_min) == (1350, 1410)
        grid2 = svc.build_grid(db, ana, "FIC-ALPHA", "2026-01-01", 2)
        x_slices = [s for d in grid2["days_payload"] for s in d["slices"] if s["event_uid"] == x1.uid]
        assert len(x_slices) == 2
        for s in x_slices:
            assert s["start_utc_min"] >= x1.start_utc_min
            assert s["end_utc_min"] <= x1.end_utc_min
        assert x_slices[0]["end_utc_min"] == x_slices[1]["start_utc_min"] == 1380

        # 切显示区到 Beta：UTC 记录不变，投影改变
        grid_beta = svc.build_grid(db, ana, "FIC-BETA", "2026-01-01", 1)
        zb1 = db.scalar(select(Event).where(Event.seed_key == "seed-cross-zone-beta"))
        sb = next(s for s in grid_beta["days_payload"][0]["slices"] if s["event_uid"] == zb1.uid)
        assert (sb["start_utc_min"], sb["end_utc_min"]) == (180, 240)
        assert (sb["layout_start"], sb["layout_end"]) == (600, 660)
    finally:
        db.close()


def test_drag_move_seed_event_preserves_duration_and_relayouts():
    seed_all(reset=True)
    db = SessionLocal()
    try:
        ana = db.scalar(select(User).where(User.username == "ana"))
        m4 = db.scalar(select(Event).where(Event.seed_key == "seed-morning-m4"))
        original_duration = m4.duration_min
        from app.schemas import EventMove
        ev, _ = svc.move_event(db, ana, m4.uid, EventMove(start_utc_min=m4.start_utc_min + 30))
        assert ev.duration_min == original_duration == 45
        assert ev.end_utc_min - ev.start_utc_min == 45
        _, day = _day(db, ana)
        assert day["layout_problems"] == []
        moved_slice = next(s for s in day["slices"] if s["event_uid"] == m4.uid)
        # 墙钟投影整体 +30（该事件在单一 +60 段内）
        assert moved_slice["layout_start"] == 495 and moved_slice["layout_end"] == 540
    finally:
        db.close()

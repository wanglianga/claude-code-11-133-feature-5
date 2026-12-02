"""FastAPI 端到端接口测试（使用 ccdev_test 库）。"""

from __future__ import annotations

import uuid


def _local(date, minute, choice=None):
    d = {"date": date, "minute_of_day": minute}
    if choice is not None:
        d["choice"] = choice
    return d


def test_health_and_table(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert "FIC-ALPHA" in r.json()["tz_zones"]
    r = client.get("/api/tz/table")  # 无令牌 -> 401
    assert r.status_code == 401


def test_register_login_and_me(client):
    r = client.post("/api/auth/register", json={
        "username": "alice", "display_name": "Alice", "password": "secret123"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/auth/me", headers=h).json()["username"] == "alice"
    # 重复用户名
    assert client.post("/api/auth/register", json={
        "username": "alice", "display_name": "A2", "password": "secret123"}).status_code == 409
    # 错误密码
    bad = client.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
    assert bad.status_code == 401
    # 正确登录
    ok = client.post("/api/auth/login", json={"username": "alice", "password": "secret123"})
    assert ok.status_code == 200 and ok.json()["token"]


def test_create_event_nonexistent_and_ambiguous_then_choice(auth_client):
    client, h, cal_id = auth_client
    # 零解：03:30 落在 [180,240) 空缺
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "零解会", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-01", 3 * 60 + 30),
        "end": _local("2026-01-01", 4 * 60),
    })
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "LOCAL_TIME_NONEXISTENT"

    # 两解但不选择 -> 409 并返回候选
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "歧义会", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-01", 6 * 60 + 30),
        "end": _local("2026-01-01", 6 * 60 + 45),
    })
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["error"] == "LOCAL_TIME_AMBIGUOUS"
    assert [c["utc_min"] for c in detail["candidates"]] == [270, 330]

    # 选早一次 -> 保存 utc 270
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "早一次会", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-01", 6 * 60 + 30, "earlier"),
        "end": _local("2026-01-01", 6 * 60 + 45, "earlier"),
    })
    assert r.status_code == 201, r.text
    ev = r.json()["event"]
    assert (ev["start_utc_min"], ev["end_utc_min"], ev["duration_min"]) == (270, 285, 15)

    # 选晚一次 -> utc 330
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "晚一次会", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-01", 6 * 60 + 30, "later"),
        "end": _local("2026-01-01", 6 * 60 + 45, "later"),
    })
    assert r.status_code == 201
    ev2 = r.json()["event"]
    assert (ev2["start_utc_min"], ev2["end_utc_min"]) == (330, 345)
    # 同一钟面的两个实际时刻在 UTC 上不冲突
    assert r.json()["conflict_count"] == 0


def test_end_must_be_strictly_after_start(auth_client):
    client, h, cal_id = auth_client
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "坏区间", "created_zone_id": "FIC-BETA",
        "start": _local("2026-01-01", 10 * 60),
        "end": _local("2026-01-01", 10 * 60),
    })
    assert r.status_code == 422
    assert r.json()["detail"]["error"] == "END_NOT_AFTER_START"


def test_revision_conflict_does_not_overwrite(auth_client):
    client, h, cal_id = auth_client
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "原标题", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-02", 9 * 60),
        "end": _local("2026-01-02", 10 * 60),
        "operation_id": "op-rev-create-1",
    })
    uid = r.json()["event"]["uid"]
    assert r.json()["event"]["revision"] == 1

    # 基于修订 1 编辑 -> 成功，修订 2
    r = client.patch(f"/api/events/{uid}", headers=h, json={
        "title": "新标题", "expected_revision": 1, "operation_id": "op-rev-upd-1"})
    assert r.status_code == 200, r.text
    assert r.json()["event"]["revision"] == 2 and r.json()["event"]["title"] == "新标题"

    # 旧标签（expected=1）再保存 -> 409，且标题不被覆盖
    r = client.patch(f"/api/events/{uid}", headers=h, json={
        "title": "旧标签覆盖尝试", "expected_revision": 1, "operation_id": "op-rev-stale-1"})
    assert r.status_code == 409
    assert r.json()["detail"]["error"] == "REVISION_CONFLICT"
    cur = client.get(f"/api/events/{uid}", headers=h).json()["event"]
    assert cur["title"] == "新标题" and cur["revision"] == 2

    # 基于最新修订 2 -> 成功
    r = client.patch(f"/api/events/{uid}", headers=h, json={
        "title": "最新标题", "expected_revision": 2, "operation_id": "op-rev-upd-2"})
    assert r.status_code == 200 and r.json()["event"]["revision"] == 3


def test_operation_id_idempotency_and_query(auth_client):
    client, h, cal_id = auth_client
    op = "op-idem-" + uuid.uuid4().hex
    body = {
        "calendar_id": cal_id, "title": "幂等会", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-03", 9 * 60), "end": _local("2026-01-03", 10 * 60),
        "operation_id": op,
    }
    r1 = client.post("/api/events", headers=h, json=body)
    assert r1.status_code == 201
    uid1 = r1.json()["event"]["uid"]
    # 同操作号同载荷重试 -> 回放同一结果（同一 uid，不重复建）
    r2 = client.post("/api/events", headers=h, json=body)
    assert r2.status_code == 201
    assert r2.json()["event"]["uid"] == uid1
    # 按操作号查询未知响应
    q = client.get(f"/api/operations/{op}", headers=h)
    assert q.status_code == 200
    qj = q.json()
    assert qj["completed"] is True and qj["status_code"] == 201
    assert qj["response"]["event"]["uid"] == uid1
    # 同操作号不同载荷 -> 409
    body2 = dict(body, title="被篡改的载荷")
    r3 = client.post("/api/events", headers=h, json=body2)
    assert r3.status_code == 409
    assert r3.json()["detail"]["error"] == "OPERATION_ID_REUSED_WITH_DIFFERENT_PAYLOAD"
    # 查不存在的操作号 -> 404
    assert client.get("/api/operations/op-does-not-exist", headers=h).status_code == 404


def test_drag_move_preserves_utc_duration(auth_client):
    client, h, cal_id = auth_client
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "拖动会", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-04", 9 * 60), "end": _local("2026-01-04", 10 * 60 + 30),
    })
    ev = r.json()["event"]
    uid = ev["uid"]
    assert ev["duration_min"] == 90
    # 拖到 start_utc_min=500（相对 epoch 坐标），不传 duration -> 保留 90
    r = client.post(f"/api/events/{uid}/move", headers=h, json={"start_utc_min": 500})
    assert r.status_code == 200, r.text
    moved = r.json()["event"]
    assert moved["start_utc_min"] == 500
    assert moved["end_utc_min"] == 590
    assert moved["duration_min"] == 90
    assert moved["revision"] == ev["revision"] + 1
    # 显式给时长则按新时长核正
    r = client.post(f"/api/events/{uid}/move", headers=h, json={"start_utc_min": 600, "duration_min": 30})
    m2 = r.json()["event"]
    assert (m2["start_utc_min"], m2["end_utc_min"], m2["duration_min"]) == (600, 630, 30)


def test_cross_midnight_grid_slices_same_uid(auth_client):
    client, h, cal_id = auth_client
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "跨午夜", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-01", 23 * 60 + 30),
        "end": _local("2026-01-02", 30),
    })
    assert r.status_code == 201, r.text
    uid = r.json()["event"]["uid"]
    assert (r.json()["event"]["start_utc_min"], r.json()["event"]["end_utc_min"]) == (1350, 1410)

    g = client.get("/api/calendar/grid", headers=h, params={
        "zone_id": "FIC-ALPHA", "start_date": "2026-01-01", "days": 2}).json()
    slices = [s for d in g["days_payload"] for s in d["slices"] if s["event_uid"] == uid]
    assert len(slices) == 2
    by_date = {s["date"]: s for s in slices}
    assert by_date["2026-01-01"]["start_local_min"] == 1410
    assert by_date["2026-01-01"]["end_local_min"] == 1440
    assert by_date["2026-01-02"]["start_local_min"] == 0
    assert by_date["2026-01-02"]["end_local_min"] == 30
    # 两片 UTC 拼接一致，且都指向同一 uid
    assert by_date["2026-01-01"]["end_utc_min"] == by_date["2026-01-02"]["start_utc_min"] == 1380


def test_display_zone_change_only_changes_projection(auth_client):
    client, h, cal_id = auth_client
    # Beta 创作 10:00-11:00 => UTC [180,240)
    r = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "跨区", "created_zone_id": "FIC-BETA",
        "start": _local("2026-01-01", 10 * 60), "end": _local("2026-01-01", 11 * 60),
    })
    uid = r.json()["event"]["uid"]
    g_alpha = client.get("/api/calendar/grid", headers=h, params={
        "zone_id": "FIC-ALPHA", "start_date": "2026-01-01", "days": 1}).json()
    g_beta = client.get("/api/calendar/grid", headers=h, params={
        "zone_id": "FIC-BETA", "start_date": "2026-01-01", "days": 1}).json()
    sa = next(s for s in g_alpha["days_payload"][0]["slices"] if s["event_uid"] == uid)
    sb = next(s for s in g_beta["days_payload"][0]["slices"] if s["event_uid"] == uid)
    assert (sa["layout_start"], sa["layout_end"]) == (300, 360)   # Alpha 05:00-06:00
    assert (sb["layout_start"], sb["layout_end"]) == (600, 660)   # Beta 10:00-11:00
    # 服务端 UTC 记录不变
    detail = client.get(f"/api/events/{uid}", headers=h).json()["event"]
    assert (detail["start_utc_min"], detail["end_utc_min"]) == (180, 240)


def test_conflicts_are_hints_not_blocks_and_boundary_not_overlap(auth_client):
    client, h, cal_id = auth_client
    r1 = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "会A 09:00-10:00", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-05", 9 * 60), "end": _local("2026-01-05", 10 * 60),
    })
    assert r1.status_code == 201
    # 重叠会：保存成功但返回冲突提示
    r2 = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "会B 09:30-10:30", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-05", 9 * 60 + 30), "end": _local("2026-01-05", 10 * 60 + 30),
    })
    assert r2.status_code == 201
    assert r2.json()["conflict_count"] == 1
    # 首尾相接会：10:00 开始，不算冲突
    r3 = client.post("/api/events", headers=h, json={
        "calendar_id": cal_id, "title": "会C 10:00-11:00", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-05", 10 * 60), "end": _local("2026-01-05", 11 * 60),
    })
    assert r3.status_code == 201
    assert r3.json()["conflict_count"] == 1  # 仍与 B [9:30,10:30) 重叠
    g = client.get("/api/calendar/grid", headers=h, params={
        "zone_id": "FIC-ALPHA", "start_date": "2026-01-05", "days": 1}).json()
    uids = {r1.json()["event"]["uid"], r2.json()["event"]["uid"], r3.json()["event"]["uid"]}
    pairs = {frozenset((p["event_uid_a"], p["event_uid_b"])) for p in g["conflict_pairs"]}
    assert frozenset((r1.json()["event"]["uid"], r2.json()["event"]["uid"])) in pairs
    assert frozenset((r1.json()["event"]["uid"], r3.json()["event"]["uid"])) not in pairs
    assert g["days_payload"][0]["layout_problems"] == []


def test_cannot_access_other_users_calendar(client):
    r1 = client.post("/api/auth/register", json={"username": "user1", "display_name": "U1", "password": "pass1234"})
    h1 = {"Authorization": f"Bearer {r1.json()['token']}"}
    c1 = client.post("/api/calendars", json={"name": "c1"}, headers=h1).json()["calendar"]["id"]
    e = client.post("/api/events", headers=h1, json={
        "calendar_id": c1, "title": "secret", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-06", 9 * 60), "end": _local("2026-01-06", 10 * 60)})
    uid = e.json()["event"]["uid"]

    r2 = client.post("/api/auth/register", json={"username": "user2", "display_name": "U2", "password": "pass1234"})
    h2 = {"Authorization": f"Bearer {r2.json()['token']}"}
    assert client.get(f"/api/events/{uid}", headers=h2).status_code == 404
    assert client.post("/api/events", headers=h2, json={
        "calendar_id": c1, "title": "hack", "created_zone_id": "FIC-ALPHA",
        "start": _local("2026-01-06", 9 * 60), "end": _local("2026-01-06", 10 * 60)}).status_code == 404

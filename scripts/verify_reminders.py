#!/usr/bin/env python3
"""提醒中心端到端验证（对运行中的 FastAPI 服务发真实 HTTP 请求）。

覆盖：提醒登记身份与幂等、发现只生成一次、已读/稍后/完成分离、改期作废旧时间版
并重登记、取消会议作废、安静时段延后（真实接口）、调度器统计、未授权拒绝。

用法：
    .venv/bin/python scripts/verify_reminders.py                # 默认 http://127.0.0.1:8000
    BASE_URL=http://localhost:8080 .venv/bin/python scripts/verify_reminders.py
依赖：httpx（后端 venv 已装）。退出码 0=全部通过；结果追加到 VERIFICATION_REMINDERS.md。
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
REPORT_PATH = Path(__file__).resolve().parents[1] / "VERIFICATION_REMINDERS.md"

results: list[dict] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append({"name": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return bool(ok)


def main() -> int:
    run_user = f"rem_e2e_{uuid.uuid4().hex[:8]}"
    with httpx.Client(base_url=BASE_URL, timeout=15) as api:
        r = api.get("/api/health")
        check("健康检查", r.status_code == 200 and r.json().get("database") == "ok")

        r = api.post("/api/auth/register", json={
            "username": run_user, "display_name": "提醒E2E", "password": "secret123"})
        check("注册临时账号", r.status_code == 200, f"user={run_user}")
        if r.status_code != 200:
            return _finish()
        h = {"Authorization": f"Bearer {r.json()['token']}"}

        r = api.post("/api/calendars", headers=h, json={"name": "提醒E2E日历", "color": "#246"})
        cid = r.json()["calendar"]["id"]

        # 过去时刻的会议（BETA 本地 2026-01-02 10:00 -> UTC 1620）
        r = api.post("/api/events", headers=h, json={
            "calendar_id": cid, "title": "E2E 早会", "created_zone_id": "FIC-BETA",
            "start": {"date": "2026-01-02", "minute_of_day": 600},
            "end": {"date": "2026-01-02", "minute_of_day": 660},
        })
        check("创建过去时刻会议", r.status_code == 201, f"status={r.status_code}")
        ev = r.json()["event"]
        uid = ev["uid"]
        start = ev["start_utc_min"]
        check("事件初始时间版为 1", ev["time_version"] == 1)

        # 提醒登记：身份 (会议号, 时间版, 提前量)，到期=开始-提前量
        bad = api.put(f"/api/events/{uid}/reminders", headers=h, json={"advance_minutes": [-3]})
        check("负提前量被拒绝 422", bad.status_code == 422)
        r = api.put(f"/api/events/{uid}/reminders", headers=h, json={"advance_minutes": [10, 0, 10]})
        got = sorted((x["advance_min"], x["due_utc_min"], x["time_version"]) for x in r.json()["reminders"])
        check("登记提醒（去重，到期=开始-提前量）",
              r.status_code == 200 and got == [(0, start, 1), (10, start - 10, 1)], str(got))
        r = api.put(f"/api/events/{uid}/reminders", headers=h, json={"advance_minutes": [0, 10]})
        check("重复设置同一集合幂等", len(r.json()["reminders"]) == 2)

        # 发现只生成一次
        r = api.post("/api/reminders/discover", headers=h)
        check("手动触发发现 2 条", r.status_code == 200 and r.json()["count"] == 2)
        r = api.post("/api/reminders/discover", headers=h)
        check("重复触发不再生成（发现只生成一次）", r.json()["count"] == 0)

        center = api.get("/api/reminder-center", headers=h).json()
        check("当前待办 2 条且非错过（运行中发现）",
              len(center["todos"]) == 2 and center["missed"] == [])
        t1, t2 = center["todos"][0], center["todos"][1]
        check("待办携带会议详情（逐条一致）",
              t1["event"]["uid"] == uid and t1["event"]["start_utc_min"] == start)

        summary = api.get("/api/reminder-center/summary", headers=h).json()
        check("角标未读数=2", summary["unread"] == 2, str(summary))

        # 已读 != 完成
        r = api.post(f"/api/reminder-todos/{t1['id']}/read", headers=h)
        check("标为已读", r.json()["state"] == "read")
        center = api.get("/api/reminder-center", headers=h).json()
        check("已读不当完成（完成历史仍为空）", center["done"] == [])

        # 稍后：带父提醒身份的新到期记录
        r = api.post(f"/api/reminder-todos/{t2['id']}/snooze", headers=h, json={"minutes": 5})
        sd = r.json()["snooze_due"]
        check("稍后产生带父身份的新到期记录",
              r.json()["state"] == "snoozed" and sd["kind"] == "snooze"
              and sd["parent_todo_id"] == t2["id"] and sd["time_version"] == 1)
        center = api.get("/api/reminder-center", headers=h).json()
        check("稍后到期记录出现在即将到期", any(
            u["kind"] == "snooze" and u["parent_todo_id"] == t2["id"] for u in center["upcoming"]))

        # 完成
        r = api.post(f"/api/reminder-todos/{t1['id']}/done", headers=h)
        check("完成已读待办", r.json()["state"] == "done")
        r = api.post(f"/api/reminder-todos/{t1['id']}/snooze", headers=h, json={"minutes": 5})
        check("已完成不能再稍后（409）", r.status_code == 409)

        # 安静时段设置
        bad = api.put("/api/reminder-settings/quiet-hours", headers=h, json={
            "enabled": True, "zone_id": "FIC-BETA",
            "start_minute_of_day": 100, "end_minute_of_day": 100})
        check("安静时段起止相同被拒绝 422", bad.status_code == 422)
        r = api.put("/api/reminder-settings/quiet-hours", headers=h, json={
            "enabled": True, "zone_id": "FIC-BETA",
            "start_minute_of_day": 22 * 60, "end_minute_of_day": 7 * 60})
        check("设置安静时段 22:00-07:00（BETA）", r.status_code == 200 and r.json()["enabled"])

        # 到期落安静区：构造「下一个未来安静窗口」内的到期（BETA 本地 23:00）
        now_min = api.get("/api/reminder-center/summary", headers=h).json()["now_utc_min"]
        delta = (1380 - (now_min + 420) % 1440) % 1440 or 1440  # 到下一个本地 23:00 的分钟数
        q_due = now_min + delta  # 到期 UTC；本地 (q_due+420)%1440 = 1380 = 23:00（安静区）
        q_expected = q_due + 480  # 下一已确认非安静分钟：本地 07:00（23:00+8h）
        q_local = q_due + 420
        q_date = (datetime(2026, 1, 1) + timedelta(days=q_local // 1440)).date().isoformat()
        r = api.post("/api/events", headers=h, json={
            "calendar_id": cid, "title": "E2E 安静会", "created_zone_id": "FIC-BETA",
            "start": {"date": q_date, "minute_of_day": 23 * 60},
            "end": {"date": q_date, "minute_of_day": 23 * 60 + 30},
        })
        ev_q = r.json()["event"]
        q_uid = ev_q["uid"]
        check("安静会到期落本地 23:00（安静区）", ev_q["start_utc_min"] == q_due,
              f"start={ev_q['start_utc_min']} 预期={q_due}")
        api.put(f"/api/events/{q_uid}/reminders", headers=h, json={"advance_minutes": [0]})
        api.post("/api/reminders/discover", headers=h)
        center = api.get("/api/reminder-center", headers=h).json()
        up = [u for u in center["upcoming"] if u["event_uid"] == q_uid]
        q_todos = [x for x in center["todos"] if x["event_uid"] == q_uid]
        check("安静时段内到期不生成待办（延后到下一非安静分钟）",
              len(q_todos) == 0 and len(up) == 1 and up[0]["quiet_status"] == "deferred"
              and up[0]["expected_discover_utc_min"] == q_expected,
              f"expected={up[0]['expected_discover_utc_min'] if up else None} 预期={q_expected}")
        # 过去时刻到期且落安静区：补查发现时标明原到期与延后原因
        # （BETA 本地 2026-01-02 23:00 -> UTC 2400 落安静区，延后目标 2880 也已过去）
        r = api.post("/api/events", headers=h, json={
            "calendar_id": cid, "title": "E2E 安静补查会", "created_zone_id": "FIC-BETA",
            "start": {"date": "2026-01-02", "minute_of_day": 23 * 60},
            "end": {"date": "2026-01-02", "minute_of_day": 23 * 60 + 30},
        })
        past_q_uid = r.json()["event"]["uid"]
        api.put(f"/api/events/{past_q_uid}/reminders", headers=h, json={"advance_minutes": [0]})
        api.post("/api/reminders/discover", headers=h)
        center = api.get("/api/reminder-center", headers=h).json()
        qt = [x for x in center["todos"] if x["event_uid"] == past_q_uid]
        check("补查发现安静延后项：标明原到期与延后原因",
              len(qt) == 1 and qt[0]["deferred"] and qt[0]["quiet_status"] == "deferred"
              and qt[0]["due_utc_min"] == 2400 and qt[0]["expected_discover_utc_min"] == 2880
              and qt[0]["defer_reason"] and not qt[0]["missed"],
              f"due={qt[0]['due_utc_min'] if qt else None} expected={qt[0]['expected_discover_utc_min'] if qt else None}")

        # 改期：旧时间版未完成提醒作废，完成历史保留，新版按提前量重登记
        r = api.post(f"/api/events/{uid}/move", headers=h, json={"start_utc_min": start + 120})
        check("改期后时间版=2", r.json()["event"]["time_version"] == 2)
        center = api.get("/api/reminder-center", headers=h).json()
        inv_todos = [x for x in center["invalidated"] if x["item_type"] == "todo"]
        inv_sched = [x for x in center["invalidated"] if x["item_type"] == "scheduled"]
        check("改期作废旧时间版未完成待办（含稍后产生的记录）",
              any(x["id"] == t2["id"] and x["invalidate_reason"] == "rescheduled" for x in inv_todos)
              and any(x["kind"] == "snooze" for x in inv_sched))
        check("完成历史保留", [x["id"] for x in center["done"]] == [t1["id"]])
        rr = api.get(f"/api/events/{uid}/reminders", headers=h).json()
        check("新时间版按提前量重登记",
              rr["time_version"] == 2
              and sorted((x["advance_min"], x["due_utc_min"]) for x in rr["reminders"])
              == [(0, start + 120), (10, start + 110)])

        # 取消会议：全部未完成作废
        api.delete(f"/api/events/{uid}", headers=h)
        api.delete(f"/api/events/{q_uid}", headers=h)
        api.delete(f"/api/events/{past_q_uid}", headers=h)
        center = api.get("/api/reminder-center", headers=h).json()
        check("取消会议后无即将到期项，作废含 cancelled",
              center["upcoming"] == [] and any(
                  x["invalidate_reason"] == "cancelled" for x in center["invalidated"]))
        check("取消后完成历史仍保留", [x["id"] for x in center["done"]] == [t1["id"]])

        # 调度器统计与未授权
        r = api.get("/api/reminders/scheduler", headers=h)
        body = r.json()
        check("调度器统计：周期≤45s、保证 60s",
              r.status_code == 200 and body["period_seconds"] <= 45
              and body["discovery_guarantee_seconds"] == 60, str(body))
        r = api.get("/api/reminder-center")
        check("未登录访问提醒中心被拒绝 401", r.status_code == 401)

        # 清理临时日历（事件级联删除；临时账号留库，用户名带随机后缀）
        r = api.delete(f"/api/calendars/{cid}", headers=h)
        check("临时日历清理", r.status_code == 200)

    return _finish()


def _finish() -> int:
    passed = sum(1 for x in results if x["ok"])
    failed = len(results) - passed
    summary = f"SUMMARY: {passed} passed, {failed} failed"
    print(summary)
    lines = [
        "",
        "---",
        "",
        "## HTTP 端到端验证（scripts/verify_reminders.py）",
        "",
        f"- 时间：{datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"- 目标：{BASE_URL}",
        "",
    ]
    for x in results:
        lines.append(f"- [{'x' if x['ok'] else ' '}] {x['name']}" + (f" — {x['detail']}" if x["detail"] else ""))
    lines += ["", summary, ""]
    with REPORT_PATH.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""应用内提醒中心 API。

提醒规则按会议当前时间版登记；发现由服务端常驻扫描（≤45s 周期）与启动恢复
补查驱动，这里另提供手动触发端点便于验收。不发送邮件/系统推送。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import reminder_runtime, reminders
from ..clock import utc_now_min
from ..database import get_db
from ..deps import get_current_user
from ..models import User
from ..schemas import QuietHoursPut, RemindersPut, SnoozeRequest

router = APIRouter(prefix="/api", tags=["reminders"])


@router.get("/events/{uid}/reminders")
def get_event_reminders(uid: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return reminders.event_reminders_payload(db, user, uid)


@router.put("/events/{uid}/reminders")
def put_event_reminders(
    uid: str,
    body: RemindersPut,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """替换该会议当前时间版的提醒集合（幂等；提前量锚定会议开始，与刷新时间无关）。"""
    return reminders.set_event_reminders(db, user, uid, body.advance_minutes, utc_now_min())


@router.get("/reminder-center")
def get_reminder_center(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return reminders.reminder_center(db, user, utc_now_min())


@router.get("/reminder-center/summary")
def get_reminder_summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return reminders.reminder_summary(db, user, utc_now_min())


@router.post("/reminder-todos/{todo_id}/read")
def read_todo(todo_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    todo = reminders.mark_read(db, user, todo_id, utc_now_min())
    return {"ok": True, "id": todo.id, "state": todo.state}


@router.post("/reminder-todos/{todo_id}/done")
def done_todo(todo_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    todo = reminders.mark_done(db, user, todo_id, utc_now_min())
    return {"ok": True, "id": todo.id, "state": todo.state, "done_at_min": todo.done_at_min}


@router.post("/reminder-todos/{todo_id}/snooze")
def snooze_todo(
    todo_id: int,
    body: SnoozeRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    res = reminders.snooze_todo(db, user, todo_id, body.minutes, utc_now_min())
    due = res["snooze_due"]
    return {
        "ok": True,
        "id": res["todo"].id,
        "state": res["todo"].state,
        "snooze_due": {
            "due_id": due.id,
            "rule_id": due.rule_id,
            "kind": due.kind,
            "due_utc_min": due.due_utc_min,
            "parent_todo_id": due.parent_todo_id,
            "time_version": due.time_version,
            "advance_min": due.advance_min,
        },
    }


@router.get("/reminder-settings/quiet-hours")
def get_quiet_hours(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return reminders.quiet_hours_dict(reminders.get_quiet_hours(db, user.id))


@router.put("/reminder-settings/quiet-hours")
def put_quiet_hours(
    body: QuietHoursPut,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    st = reminders.put_quiet_hours(
        db, user,
        enabled=body.enabled,
        zone_id=body.zone_id,
        start_minute_of_day=body.start_minute_of_day,
        end_minute_of_day=body.end_minute_of_day,
        now_min=utc_now_min(),
    )
    return reminders.quiet_hours_dict(st)


@router.post("/reminders/discover")
def discover_now(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """手动触发一次当前账号的到期扫描（进程运行中发现，非恢复补查）。

    常驻扫描周期 ≤45 秒已保证运行中最多 60 秒发现；本端点仅便于立即验收。
    """
    found = reminders.discover_due(db, utc_now_min(), recovery=False, user_id=user.id)
    return {"ok": True, "discovered": [t.id for t in found], "count": len(found)}


@router.get("/reminders/scheduler")
def scheduler_info(user: User = Depends(get_current_user)):
    return reminder_runtime.scheduler_stats()

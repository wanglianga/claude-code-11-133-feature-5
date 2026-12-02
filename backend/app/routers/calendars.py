"""日历的创建、列表、更新、删除。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import calendar_service as svc
from ..database import get_db
from ..deps import get_current_user
from ..models import Calendar, User
from ..schemas import CalendarCreate, CalendarUpdate

router = APIRouter(prefix="/api/calendars", tags=["calendars"])


@router.get("")
def list_calendars(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(
        select(Calendar).where(Calendar.owner_id == user.id).order_by(Calendar.id)
    ).all()
    return {"calendars": [svc.calendar_dict(c) for c in rows]}


@router.post("", status_code=201)
def create_calendar(
    body: CalendarCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    cal = Calendar(owner_id=user.id, name=body.name.strip(), color=body.color)
    db.add(cal)
    db.commit()
    db.refresh(cal)
    return {"calendar": svc.calendar_dict(cal)}


@router.patch("/{calendar_id}")
def update_calendar(
    calendar_id: int,
    body: CalendarUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    cal = svc.get_owned_calendar(db, user, calendar_id)
    if body.name is not None:
        cal.name = body.name.strip()
    if body.color is not None:
        cal.color = body.color
    if body.is_visible is not None:
        cal.is_visible = body.is_visible
    db.commit()
    db.refresh(cal)
    return {"calendar": svc.calendar_dict(cal)}


@router.delete("/{calendar_id}", status_code=200)
def delete_calendar(
    calendar_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    svc.delete_calendar(db, user, calendar_id)  # 先作废其事件的提醒，再级联删除
    return {"ok": True, "deleted_calendar_id": calendar_id}

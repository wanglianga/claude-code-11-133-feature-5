"""日历网格切片（日/周视图）与单日布局报告。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .. import calendar_service as svc
from ..database import get_db
from ..deps import get_current_user
from ..models import User

router = APIRouter(prefix="/api/calendar", tags=["calendar-view"])


@router.get("/grid")
def grid(
    zone_id: str = Query(..., description="显示用虚构时区 id（只改投影，不改事件 UTC 记录）"),
    start_date: str = Query(..., description="起始本地日期 YYYY-MM-DD"),
    days: int = Query(1, ge=1, le=31),
    calendar_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return svc.build_grid(db, user, zone_id, start_date, days, calendar_id)


@router.get("/day-layout")
def day_layout(
    zone_id: str = Query(...),
    date: str = Query(..., description="本地日期 YYYY-MM-DD"),
    calendar_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    grid = svc.build_grid(db, user, zone_id, date, 1, calendar_id)
    day = grid["days_payload"][0]
    return {"zone": grid["zone"], "day": day, "conflict_pairs": grid["conflict_pairs"]}

"""虚构偏移表下发与本地时间反解（供前端即时校验/歧义选择）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from .. import tzengine as tz
from ..deps import get_current_user
from ..models import User
from ..schemas import ResolveLocalRequest

router = APIRouter(prefix="/api/tz", tags=["timezone"])


@router.get("/table")
def get_table(user: User = Depends(get_current_user)):
    """返回随项目提供的唯一虚构偏移表（前端不得使用浏览器时区）。"""
    return tz.load_table()


@router.get("/zones")
def list_zones(user: User = Depends(get_current_user)):
    table = tz.load_table()
    return {"zones": tz.list_zones(table), "epoch_utc": table["epoch_utc"]}


@router.post("/resolve-local")
def resolve_local(
    body: ResolveLocalRequest,
    user: User = Depends(get_current_user),
):
    table = tz.load_table()
    zone = tz.get_zone(table, body.zone_id)
    local_min = tz.local_min_from_date_time(body.date, body.minute_of_day)
    candidates = tz.resolve_local(zone, local_min)
    return {
        "zone_id": body.zone_id,
        "date": body.date,
        "minute_of_day": body.minute_of_day,
        "local_min": local_min,
        "count": len(candidates),
        "solutions": [c.to_dict() for c in candidates],
        "status": "ok" if len(candidates) == 1 else ("ambiguous" if len(candidates) == 2 else "nonexistent"),
    }


@router.get("/utc-to-local")
def utc_to_local(zone_id: str, utc_min: int, user: User = Depends(get_current_user)):
    table = tz.load_table()
    zone = tz.get_zone(table, zone_id)
    return tz.utc_to_local(zone, utc_min)

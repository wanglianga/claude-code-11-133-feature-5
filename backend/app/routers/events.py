"""事件 CRUD 与拖拽移动。所有写操作支持 operation_id 幂等与按号回放。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import calendar_service as svc
from ..database import get_db
from ..deps import get_current_user
from ..models import Calendar, Event, User
from ..operations import finish_operation, prepare_operation
from ..schemas import EventCreate, EventMove, EventUpdate
from ..security import new_operation_id

router = APIRouter(prefix="/api/events", tags=["events"])


def _op_id(body_op: str | None, request: Request) -> str:
    return body_op or request.headers.get("x-operation-id") or new_operation_id()


def _begin(db: Session, user: User, op_id: str, kind: str, payload: dict):
    try:
        return prepare_operation(db, op_id, user.id, kind, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "OPERATION_ID_REUSED_WITH_DIFFERENT_PAYLOAD",
                "message": "同一 operation_id 携带了不同请求体，拒绝执行以避免歧义",
                "operation_id": op_id,
            },
        ) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail={"error": "OPERATION_NOT_FOUND", "message": "操作号不存在"}
        ) from exc


@router.get("")
def list_events(
    calendar_id: int | None = None,
    from_utc_min: int | None = None,
    to_utc_min: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = (
        select(Event)
        .join(Calendar, Event.calendar_id == Calendar.id)
        .where(Calendar.owner_id == user.id)
        .order_by(Event.start_utc_min, Event.id)
    )
    if calendar_id is not None:
        svc.get_owned_calendar(db, user, calendar_id)
        stmt = stmt.where(Event.calendar_id == calendar_id)
    if from_utc_min is not None:
        stmt = stmt.where(Event.end_utc_min > from_utc_min)
    if to_utc_min is not None:
        stmt = stmt.where(Event.start_utc_min < to_utc_min)
    rows = db.scalars(stmt).all()
    return {"events": [svc.event_dict(e) for e in rows]}


@router.get("/{uid}")
def get_event(uid: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ev = svc.get_owned_event(db, user, uid)
    conflicts = svc.find_conflicts(db, user, ev.start_utc_min, ev.end_utc_min, exclude_uid=ev.uid)
    return {"event": svc.event_dict(ev), "conflicts": conflicts}


@router.post("", status_code=201)
def create_event(
    body: EventCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    op_id = _op_id(body.operation_id, request)
    payload = {"path": "POST /api/events", "body": body.model_dump(mode="json")}
    cached, rec = _begin(db, user, op_id, "event.create", payload)
    if cached is not None:
        return cached
    try:
        ev, conflicts = svc.create_event(db, user, body)
    except svc.ApiError as exc:
        detail = exc.to_http().detail
        finish_operation(db, rec, exc.status_code, {"detail": detail})
        raise exc.to_http() from exc
    result = {
        "event": svc.event_dict(ev),
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "operation_id": op_id,
    }
    finish_operation(db, rec, 201, result)
    return result


@router.patch("/{uid}")
def update_event(
    uid: str,
    body: EventUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    op_id = _op_id(body.operation_id, request)
    payload = {"path": f"PATCH /api/events/{uid}", "body": body.model_dump(mode="json")}
    cached, rec = _begin(db, user, op_id, "event.update", payload)
    if cached is not None:
        return cached
    try:
        ev, conflicts = svc.update_event(db, user, uid, body)
    except svc.ApiError as exc:
        detail = exc.to_http().detail
        finish_operation(db, rec, exc.status_code, {"detail": detail})
        raise exc.to_http() from exc
    result = {
        "event": svc.event_dict(ev),
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "operation_id": op_id,
    }
    finish_operation(db, rec, 200, result)
    return result


@router.post("/{uid}/move")
def move_event(
    uid: str,
    body: EventMove,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    op_id = _op_id(body.operation_id, request)
    payload = {"path": f"POST /api/events/{uid}/move", "body": body.model_dump(mode="json")}
    cached, rec = _begin(db, user, op_id, "event.move", payload)
    if cached is not None:
        return cached
    try:
        ev, conflicts = svc.move_event(db, user, uid, body)
    except svc.ApiError as exc:
        detail = exc.to_http().detail
        finish_operation(db, rec, exc.status_code, {"detail": detail})
        raise exc.to_http() from exc
    result = {
        "event": svc.event_dict(ev),
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "operation_id": op_id,
    }
    finish_operation(db, rec, 200, result)
    return result


@router.delete("/{uid}")
def delete_event(
    uid: str,
    request: Request,
    expected_revision: int | None = None,
    operation_id: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    op_id = operation_id or request.headers.get("x-operation-id") or new_operation_id()
    payload = {
        "path": f"DELETE /api/events/{uid}",
        "query": {"expected_revision": expected_revision, "operation_id": operation_id},
    }
    cached, rec = _begin(db, user, op_id, "event.delete", payload)
    if cached is not None:
        return cached
    try:
        svc.delete_event(db, user, uid, expected_revision)
    except svc.ApiError as exc:
        detail = exc.to_http().detail
        finish_operation(db, rec, exc.status_code, {"detail": detail})
        raise exc.to_http() from exc
    result = {"ok": True, "deleted_uid": uid, "operation_id": op_id}
    finish_operation(db, rec, 200, result)
    return result

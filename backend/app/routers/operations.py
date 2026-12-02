"""按操作号查询未知响应：客户端超时/断连后用 operation_id 取回首次结果。"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import OperationRecord, User

router = APIRouter(prefix="/api/operations", tags=["operations"])


@router.get("/{operation_id}")
def get_operation(
    operation_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rec = db.get(OperationRecord, operation_id)
    if rec is None or rec.user_id != user.id:
        raise HTTPException(
            status_code=404,
            detail={"error": "OPERATION_NOT_FOUND", "message": f"操作号 {operation_id} 无记录"},
        )
    response = None
    if rec.response_json:
        try:
            response = json.loads(rec.response_json)
        except json.JSONDecodeError:  # pragma: no cover
            response = rec.response_json
    return {
        "operation_id": rec.operation_id,
        "kind": rec.kind,
        "status_code": rec.status_code,
        "completed": rec.status_code != 0,
        "response": response,
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
    }

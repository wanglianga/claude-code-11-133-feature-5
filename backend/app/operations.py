"""幂等操作记录助手：operation_id 去重、重试回放、按号查询。"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .models import OperationRecord


def request_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def prepare_operation(
    db: Session,
    operation_id: str,
    user_id: int,
    kind: str,
    payload: Any,
) -> tuple[JSONResponse | None, OperationRecord]:
    """返回 (cached_response, record)。

    * 同 operation_id + 同载荷：cached_response 为首次结果，直接回放；
    * 同 operation_id + 不同载荷：抛 ValueError（路由转 409）；
    * 新操作：落一条 status=0 的记录并返回。
    """
    h = request_hash(payload)
    existing = db.get(OperationRecord, operation_id)
    if existing is not None:
        if existing.user_id != user_id:
            # 不泄露他人操作号是否存在
            raise KeyError(operation_id)
        if existing.request_hash != h:
            raise ValueError("OPERATION_ID_REUSED_WITH_DIFFERENT_PAYLOAD")
        body = json.loads(existing.response_json) if existing.response_json else None
        return JSONResponse(status_code=existing.status_code, content=body), existing
    rec = OperationRecord(
        operation_id=operation_id,
        user_id=user_id,
        kind=kind,
        request_hash=h,
        status_code=0,
        response_json="",
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return None, rec


def finish_operation(db: Session, rec: OperationRecord, status_code: int, body: Any) -> None:
    rec.status_code = status_code
    rec.response_json = json.dumps(body, ensure_ascii=False, default=str)
    db.commit()

"""FastAPI 公共依赖：当前登录虚构账号。"""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from .database import get_db
from .models import SessionToken, User


def get_current_user(
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
    db: Session = Depends(get_db),
) -> User:
    token: str | None = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization[len("Bearer ") :].strip()
    elif x_auth_token:
        token = x_auth_token.strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "UNAUTHORIZED", "message": "缺少登录令牌"},
        )
    sess = db.get(SessionToken, token)
    if sess is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "INVALID_TOKEN", "message": "登录已失效，请重新登录"},
        )
    user = db.get(User, sess.user_id)
    if user is None:  # pragma: no cover - 外键保证
        raise HTTPException(status_code=401, detail={"error": "INVALID_TOKEN"})
    return user

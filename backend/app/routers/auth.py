"""本地虚构账号：注册 / 登录 / 当前用户 / 登出。不接真实邮箱。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import Calendar, SessionToken, User
from ..schemas import LoginRequest, RegisterRequest
from ..security import hash_password, new_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _issue_token(db: Session, user: User) -> str:
    token = new_token()
    db.add(SessionToken(token=token, user_id=user.id))
    db.commit()
    return token


def _extract_token(authorization: str | None, x_auth_token: str | None) -> str | None:
    if authorization and authorization.startswith("Bearer "):
        return authorization[len("Bearer ") :].strip()
    if x_auth_token:
        return x_auth_token.strip()
    return None


@router.post("/register")
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    exists = db.scalar(select(User).where(User.username == body.username))
    if exists is not None:
        raise HTTPException(
            status_code=409, detail={"error": "USERNAME_TAKEN", "message": f"账号 {body.username} 已存在"}
        )
    user = User(
        username=body.username,
        display_name=body.display_name,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    # 每个新账号自动获得一个默认日历，开箱即可建会
    db.add(Calendar(owner_id=user.id, name="我的日历", color="#4f6ef7"))
    db.commit()
    token = _issue_token(db, user)
    return {"token": token, "user": {"id": user.id, "username": user.username, "display_name": user.display_name}}


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=401,
            detail={"error": "BAD_CREDENTIALS", "message": "用户名或密码不正确（虚构账号见 README 测试账号）"},
        )
    token = _issue_token(db, user)
    return {"token": token, "user": {"id": user.id, "username": user.username, "display_name": user.display_name}}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "username": user.username, "display_name": user.display_name}


@router.post("/logout")
def logout(
    authorization: str | None = Header(default=None),
    x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
    db: Session = Depends(get_db),
):
    token = _extract_token(authorization, x_auth_token)
    if token:
        sess = db.get(SessionToken, token)
        if sess is not None:
            db.delete(sess)
            db.commit()
    return {"ok": True}

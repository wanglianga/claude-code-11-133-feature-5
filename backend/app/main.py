"""多时区虚构日历应用 —— FastAPI 入口。

启动（本地开发）：
    cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

import asyncio

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from . import calendar_service as svc
from . import reminder_runtime
from .config import settings
from .database import engine, init_db
from .routers import auth, calendars, calendar_view, events, operations, reminders as reminders_router, tz as tz_router
from . import tzengine

app = FastAPI(
    title="Fictional TZ Calendar API",
    description=(
        "跨地区多时区日历：虚构偏移表驱动的本地/UTC 换算、零解拒绝与两解选择、"
        "按显示区本地日切片、区间分栏布局、冲突提示、乐观修订与操作号幂等。"
    ),
    version="1.0.0",
)


@app.exception_handler(svc.ApiError)
async def _api_error_handler(request: Request, exc: svc.ApiError) -> JSONResponse:
    # 统一错误信封为 {"detail": {"error": ..., "message": ..., ...}}，
    # 与路由内抛 HTTPException(detail=...) 的写路径保持一致。
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.to_http().detail})

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(calendars.router)
app.include_router(tz_router.router)
app.include_router(events.router)
app.include_router(calendar_view.router)
app.include_router(operations.router)
app.include_router(reminders_router.router)

_reminder_stop: "asyncio.Event | None" = None
_reminder_task: "asyncio.Task | None" = None


@app.on_event("startup")
def _startup() -> None:
    init_db()
    # 应用恢复：立即补查已到期且未登记者，按到期先后进入错过清单
    reminder_runtime.recover_on_startup()


@app.on_event("startup")
async def _startup_reminder_loop() -> None:
    # 常驻周期扫描（周期 ≤45 秒）：进程持续运行时非安静待发现项最多 60 秒被发现
    global _reminder_stop, _reminder_task
    _reminder_stop = asyncio.Event()
    _reminder_task = asyncio.create_task(reminder_runtime.scan_loop(_reminder_stop))


@app.on_event("shutdown")
async def _shutdown_reminder_loop() -> None:
    global _reminder_stop, _reminder_task
    if _reminder_stop is not None:
        _reminder_stop.set()
    if _reminder_task is not None:
        try:
            await asyncio.wait_for(_reminder_task, timeout=5)
        except (asyncio.TimeoutError, asyncio.CancelledError):  # pragma: no cover
            _reminder_task.cancel()
    _reminder_stop = None
    _reminder_task = None


@app.get("/api/health", tags=["meta"])
def health():
    db_ok = True
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        db_ok = False
        db_error = str(exc)
    else:
        db_error = None
    table = tzengine.load_table()
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "ok" if db_ok else f"error: {db_error}",
        "tz_table_schema": table["schema"],
        "tz_zones": [z["id"] for z in table["zones"]],
        "epoch_utc": table["epoch_utc"],
    }


@app.get("/", tags=["meta"])
def root():
    return {
        "app": "fictional-tz-calendar",
        "docs": "/docs",
        "health": "/api/health",
        "note": "时区仅依据 tz/offset_table.json 虚构偏移表，不使用浏览器时区。",
    }

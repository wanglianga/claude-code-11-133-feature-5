"""应用配置：全部可由环境变量覆盖。"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default)


@dataclass(frozen=True)
class Settings:
    database_url: str = _env(
        "DATABASE_URL",
        "postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/ccdev",
    )
    # 本地开发默认允许 Vite 5173；Docker 内由同源 nginx 提供，无需 CORS。
    cors_origins: tuple[str, ...] = tuple(
        o.strip() for o in _env(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080",
        ).split(",") if o.strip()
    )
    token_ttl_days: int = int(_env("TOKEN_TTL_DAYS", "30"))
    # 提醒中心：常驻扫描周期（秒），硬上限 45（超出会被钳制）
    reminder_scan_seconds: int = int(_env("REMINDER_SCAN_SECONDS", "45"))


settings = Settings()

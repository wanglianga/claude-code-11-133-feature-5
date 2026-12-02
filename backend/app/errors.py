"""统一 API 错误类型（独立模块，避免领域服务间循环导入）。"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException


class ApiError(Exception):
    def __init__(self, status_code: int, error: str, message: str, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.error = error
        self.message = message
        self.extra = extra or {}

    def to_http(self) -> HTTPException:
        detail: dict[str, Any] = {"error": self.error, "message": self.message}
        detail.update(self.extra)
        return HTTPException(status_code=self.status_code, detail=detail)

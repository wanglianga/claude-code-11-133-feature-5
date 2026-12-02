"""请求/响应 Schema。本地时间输入只含日期与当日分钟（无浏览器时区）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LocalTimeInput(BaseModel):
    """作者在某个虚构时区里看到的本地墙钟时间。

    choice 仅在反解出两个实际时刻时使用："earlier"=早一次（UTC 较小），
    "later"=晚一次；也可直接传候选 utc_min 整数。零解时服务端拒绝。
    """

    date: str = Field(description="本地日期 YYYY-MM-DD（虚构偏移表轴）")
    minute_of_day: int = Field(ge=0, lt=1440, description="当日分钟 0..1439")
    choice: Literal["earlier", "later"] | int | None = None


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    display_name: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=6, max_length=200)


class LoginRequest(BaseModel):
    username: str
    password: str


class CalendarCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    color: str = Field(default="#4f6ef7", max_length=16)


class CalendarUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    color: str | None = Field(default=None, max_length=16)
    is_visible: bool | None = None


class EventCreate(BaseModel):
    calendar_id: int
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10000)
    created_zone_id: str
    start: LocalTimeInput
    end: LocalTimeInput
    operation_id: str | None = None


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10000)
    calendar_id: int | None = None
    created_zone_id: str | None = None
    start: LocalTimeInput | None = None
    end: LocalTimeInput | None = None
    # 拖拽调整结束手柄时可直接给 UTC 整数分钟（服务端据此核正时长）；
    # 表单编辑走 start/end 本地反解。二者同时存在时本地字段优先。
    start_utc_min: int | None = None
    end_utc_min: int | None = None
    expected_revision: int | None = None
    operation_id: str | None = None


class EventMove(BaseModel):
    """拖拽移动：给出落点的 UTC 起始分钟；默认保留事件原 UTC 持续分钟。"""

    start_utc_min: int
    duration_min: int | None = None
    expected_revision: int | None = None
    operation_id: str | None = None


class ResolveLocalRequest(BaseModel):
    zone_id: str
    date: str
    minute_of_day: int = Field(ge=0, lt=1440)


class RemindersPut(BaseModel):
    """替换某次会议当前时间版的提醒集合：非负提前分钟数列表（0=会议开始时）。"""

    advance_minutes: list[int] = Field(default_factory=list, max_length=32)


class SnoozeRequest(BaseModel):
    """稍后提醒：以当前时刻 + minutes 产生带父提醒身份的新到期记录。"""

    minutes: int = Field(gt=0, le=1_000_000)


class QuietHoursPut(BaseModel):
    """本地安静时段：依虚构偏移表解释为 UTC 禁打扰区间（支持跨午夜）。"""

    enabled: bool
    zone_id: str = Field(min_length=1, max_length=64)
    start_minute_of_day: int = Field(ge=0, lt=1440)
    end_minute_of_day: int = Field(ge=0, lt=1440)


class OperationQueryResponse(BaseModel):
    operation_id: str
    kind: str
    status_code: int
    response: dict | list | None = None

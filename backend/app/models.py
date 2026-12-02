"""ORM 模型：本地虚构账号、会话、日历、事件、幂等操作记录、应用内提醒中心。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uid() -> str:
    return uuid.uuid4().hex


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    calendars: Mapped[list["Calendar"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )


class SessionToken(Base):
    __tablename__ = "sessions"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Calendar(Base):
    __tablename__ = "calendars"
    __table_args__ = (UniqueConstraint("owner_id", "name", name="uq_calendar_owner_name"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    color: Mapped[str] = mapped_column(String(16), default="#4f6ef7", nullable=False)
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    owner: Mapped[User] = relationship(back_populates="calendars")
    events: Mapped[list["Event"]] = relationship(
        back_populates="calendar", cascade="all, delete-orphan"
    )


class Event(Base):
    """单次会议。时间以 UTC 整数分钟存储；区间左闭右开且 end > start。"""

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("end_utc_min > start_utc_min", name="ck_event_end_after_start"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    uid: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False, default=new_uid)
    calendar_id: Mapped[int] = mapped_column(
        ForeignKey("calendars.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # 创建时作者使用的虚构时区（仅用于详情回显与创作语境；投影随显示区改变）
    created_zone_id: Mapped[str] = mapped_column(String(64), nullable=False)
    start_utc_min: Mapped[int] = mapped_column(BigInteger, nullable=False)
    end_utc_min: Mapped[int] = mapped_column(BigInteger, nullable=False)
    duration_min: Mapped[int] = mapped_column(BigInteger, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 时间版：仅当开始/结束实际 UTC 时刻改变时 +1；提醒身份 (会议号, 时间版, 提前量) 随之作废旧版
    time_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 种子数据的确定性键（普通用户事件为空），保证 seed 幂等
    seed_key: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    calendar: Mapped[Calendar] = relationship(back_populates="events")


class OperationRecord(Base):
    """幂等操作记录：同一 operation_id 的重试返回首次结果；响应未知时可按号查询。"""

    __tablename__ = "operations"

    operation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)  # JSON 字符串
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


# ---------------------------------------------------------------------------
# 应用内提醒中心
# ---------------------------------------------------------------------------

class ReminderRule(Base):
    """提醒登记：身份 = (会议号 event_uid, 时间版 time_version, 提前量 advance_min)。

    到期 UTC = 会议开始 - 提前量。改期（时间版 +1）时旧版规则作废并按同一提前量
    集合在新时间版重新登记；取消会议时全部作废。status: pending | invalidated。
    """

    __tablename__ = "reminder_rules"
    __table_args__ = (
        UniqueConstraint("event_uid", "time_version", "advance_min", name="uq_reminder_identity"),
        CheckConstraint("advance_min >= 0", name="ck_reminder_advance_nonneg"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    event_uid: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    event_id: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 数值会议号（展示/排序）
    time_version: Mapped[int] = mapped_column(Integer, nullable=False)
    advance_min: Mapped[int] = mapped_column(Integer, nullable=False)
    due_utc_min: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 会议开始 - 提前量
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    created_at_min: Mapped[int] = mapped_column(BigInteger, nullable=False)
    invalidated_at_min: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    invalidate_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class ReminderDue(Base):
    """到期记录：一条待发现的到期项，被发现后生成且仅生成一条待办。

    kind=initial 随规则登记创建；kind=snooze 由「稍后提醒」产生，带父提醒身份
    （同一 rule_id，parent_todo_id 指向被稍后的待办）。唯一身份
    (rule_id, kind, due_utc_min) 保证两标签同时补查/稍后也只登记一条。
    status: pending | discovered | invalidated。
    """

    __tablename__ = "reminder_dues"
    __table_args__ = (
        UniqueConstraint("rule_id", "kind", "due_utc_min", name="uq_due_identity"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    rule_id: Mapped[int] = mapped_column(
        ForeignKey("reminder_rules.id", ondelete="CASCADE"), index=True, nullable=False
    )
    event_uid: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    time_version: Mapped[int] = mapped_column(Integer, nullable=False)
    advance_min: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # initial | snooze
    due_utc_min: Mapped[int] = mapped_column(BigInteger, index=True, nullable=False)
    parent_todo_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    discovered_at_min: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    invalidated_at_min: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    invalidate_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class ReminderTodo(Base):
    """待办：到期记录被发现时生成（due_id 唯一 => 发现只生成一次）。

    state: unread | read | snoozed | done | invalidated。
    已读/稍后/完成三者分开：已读不等于完成；稍后产生带父提醒身份的新到期记录，
    本待办进入 snoozed。改期/取消使未完成待办作废；done 历史保留。
    """

    __tablename__ = "reminder_todos"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    due_id: Mapped[int] = mapped_column(
        ForeignKey("reminder_dues.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    rule_id: Mapped[int] = mapped_column(
        ForeignKey("reminder_rules.id", ondelete="CASCADE"), index=True, nullable=False
    )
    event_uid: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    event_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_title: Mapped[str] = mapped_column(String(200), nullable=False)  # 快照（会议取消后仍可展示）
    time_version: Mapped[int] = mapped_column(Integer, nullable=False)
    advance_min: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # initial | snooze
    parent_todo_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    due_utc_min: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 原到期 UTC
    expected_discover_utc_min: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 应发现（安静延后后）
    discovered_at_min: Mapped[int] = mapped_column(BigInteger, nullable=False)  # 实际发现时刻（不伪造准时）
    missed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # 恢复补查进入错过清单
    deferred: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # 安静时段延后
    defer_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    quiet_status: Mapped[str] = mapped_column(String(16), default="not_quiet", nullable=False)
    # quiet_status: not_quiet | deferred | undetermined（偏移表覆盖不够，报无法确定而不猜）
    state: Mapped[str] = mapped_column(String(16), default="unread", nullable=False)
    state_updated_at_min: Mapped[int] = mapped_column(BigInteger, nullable=False)
    done_at_min: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    invalidated_at_min: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    invalidate_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)


class QuietHoursSetting(Base):
    """用户本地安静时段：依虚构偏移表解释为 UTC 禁打扰区间（每用户一条）。"""

    __tablename__ = "quiet_hours_settings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    zone_id: Mapped[str] = mapped_column(String(64), default="FIC-ALPHA", nullable=False)
    start_minute_of_day: Mapped[int] = mapped_column(Integer, default=22 * 60, nullable=False)
    end_minute_of_day: Mapped[int] = mapped_column(Integer, default=7 * 60, nullable=False)
    updated_at_min: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

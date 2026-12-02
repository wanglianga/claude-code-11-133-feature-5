"""应用运行时提醒调度：启动恢复补查 + 常驻周期扫描循环。

采用「周期扫描待提醒时间索引」策略作为运行时形态（常驻任务少、自愈）：
* 进程启动时立即补查一次（recovery=True）：已到期且未登记者按到期先后进入
  错过清单，记录实际发现时刻；
* 之后每 REMINDER_SCAN_SECONDS 秒扫描一次（默认 45，硬上限 45 秒），
  进程持续运行时非安静待发现项最多 60 秒被发现；
* 不发送邮件/系统推送；应用关闭期间不承诺即时通知。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from .clock import utc_now_min
from .config import settings
from .database import SessionLocal
from . import reminders
from .reminder_schedulers import MAX_SCAN_PERIOD_S


@dataclass
class RuntimeMetrics:
    scan_count: int = 0
    discovered_total: int = 0
    recovered_total: int = 0
    last_scan_at_min: int | None = None
    period_seconds: int = field(default_factory=lambda: effective_scan_period())


def effective_scan_period() -> int:
    """扫描周期：配置值钳制到 (0, 45] 秒上限内。"""
    return max(1, min(int(settings.reminder_scan_seconds), int(MAX_SCAN_PERIOD_S)))


METRICS = RuntimeMetrics()


def recover_on_startup() -> int:
    """应用恢复：立即补查已到期且未登记者（进入错过清单）。返回补查条数。"""
    now = utc_now_min()
    with SessionLocal() as db:
        found = reminders.discover_due(db, now, recovery=True)
    METRICS.recovered_total += len(found)
    return len(found)


def scan_once() -> int:
    """单次扫描（进程运行中，recovery=False）。返回新发现条数。"""
    now = utc_now_min()
    with SessionLocal() as db:
        found = reminders.discover_due(db, now, recovery=False)
    METRICS.scan_count += 1
    METRICS.discovered_total += len(found)
    METRICS.last_scan_at_min = now
    return len(found)


async def scan_loop(stop: asyncio.Event) -> None:
    """常驻扫描循环：周期 ≤45 秒，停止事件置位后退出。"""
    period = effective_scan_period()
    METRICS.period_seconds = period
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=period)
        except asyncio.TimeoutError:
            pass
        if stop.is_set():
            break
        try:
            scan_once()
        except Exception:  # pragma: no cover - 循环自愈，下个周期重试
            continue


def scheduler_stats() -> dict:
    return {
        "strategy": "periodic-scan",
        "period_seconds": METRICS.period_seconds,
        "max_scan_period_seconds": int(MAX_SCAN_PERIOD_S),
        "discovery_guarantee_seconds": 60,
        "scan_count": METRICS.scan_count,
        "discovered_total": METRICS.discovered_total,
        "recovered_total": METRICS.recovered_total,
        "last_scan_at_min": METRICS.last_scan_at_min,
    }

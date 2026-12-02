"""两种到期发现调度策略（同步实现，供虚拟时钟驱动对照与运行时参考）。

* ``PersistentTaskScheduler``：为每条到期记录安排**持久到期任务**——任务记录
  落库（reminder_dues），内存定时器只是库中记录的镜像，进程重启后从库重建；
  运行中最接近到期时刻触发，但改期/取消必须使旧任务失效：回调时核时间版与
  状态，旧任务回包不得重建待办（见 discover_one 的 expect_time_version）。
* ``PeriodicScanScheduler``：统一周期（**不得超过 45 秒**）扫描待提醒时间索引；
  常驻任务少（只有一个扫描循环），代价是发现延迟至多一个扫描周期。

两路共同约束（由驱动断言）：
* 进程持续运行时最多 60 秒发现到期（仅适用于非安静时段内待发现项）；
* 查找和登记总模拟耗时不超过 10 秒（SIM_* 成本模型，按次计量）。

模拟成本模型（秒）：一次索引范围查询 SIM_INDEX_QUERY_S + 每扫描行
SIM_ROW_SCAN_S；每条待办登记 SIM_REGISTER_S。查询与登记的模拟耗时计入
``ScheduleMetrics.sim_lookup_register_s``，单次操作不得超过 10 秒。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from . import reminders
from .models import ReminderDue

SIM_INDEX_QUERY_S = 0.2
SIM_ROW_SCAN_S = 0.002
SIM_REGISTER_S = 0.05
SIM_OP_LIMIT_S = 10.0  # 单次「查找+登记」模拟耗时上限

DISCOVERY_GUARANTEE_S = 60.0  # 进程持续运行时最多 60 秒发现到期
MAX_SCAN_PERIOD_S = 45.0  # 扫描周期不得超过 45 秒


@dataclass
class DiscoveryRecord:
    due_id: int
    todo_id: int
    due_utc_min: int
    expected_discover_utc_min: int
    discovered_at_min: int
    latency_s: float  # 发现时刻 - 应发现时刻（虚拟时钟，秒）
    missed: bool


@dataclass
class ScheduleMetrics:
    index_queries: int = 0  # 待提醒时间索引范围查询次数
    timers_created: int = 0  # 持久任务路：重建/注册的内存定时器数
    timers_cancelled: int = 0  # 持久任务路：改期/取消作废的定时器数
    callbacks_fired: int = 0  # 持久任务路：到期回调触发次数
    stale_callbacks: int = 0  # 旧任务回包被核时间版/状态拦截次数
    discoveries: list[DiscoveryRecord] = field(default_factory=list)
    sim_lookup_register_s: float = 0.0  # 查找+登记累计模拟耗时
    max_sim_op_s: float = 0.0  # 单次操作最大模拟耗时

    def charge(self, seconds: float) -> None:
        self.sim_lookup_register_s += seconds
        self.max_sim_op_s = max(self.max_sim_op_s, seconds)


def _floor_min(now_float_min: float) -> int:
    return int(now_float_min // 1)


class PersistentTaskScheduler:
    """持久到期任务路：每条到期记录一个定时任务（库记录为持久形态）。

    tick(now) 由驱动随虚拟时钟调用；到点的任务立即回调发现。改期/取消后
    调用 invalidate_and_rebuild() 使旧任务失效并从库重建。
    """

    def __init__(self, session_factory: sessionmaker, name: str = "task"):
        self._sf = session_factory
        self.name = name
        self.metrics = ScheduleMetrics()
        # due_id -> (fire_min, time_version)，库中 pending 记录的内存镜像
        self._timers: dict[int, tuple[int, int]] = {}
        self.running = False

    def start(self, now_float_min: float) -> None:
        self.running = True
        self.recover(now_float_min)

    def stop(self) -> None:
        self.running = False
        self._timers.clear()

    def recover(self, now_float_min: float) -> None:
        """（恢复时）立即补查已到期且未登记者（进错过清单），再重建定时器。"""
        with self._sf() as db:
            found = reminders.discover_due(db, _floor_min(now_float_min), recovery=True)
        self._record_found(found, now_float_min)
        self.invalidate_and_rebuild()

    def invalidate_and_rebuild(self) -> None:
        """改期/取消/恢复后：从库重建定时器镜像，旧任务全部失效。"""
        with self._sf() as db:
            rows = list(
                db.scalars(
                    select(ReminderDue).where(ReminderDue.status == "pending")
                ).all()
            )
        self.metrics.index_queries += 1
        self.metrics.charge(SIM_INDEX_QUERY_S + SIM_ROW_SCAN_S * len(rows))
        alive = {r.id: (r.due_utc_min, r.time_version) for r in rows}
        cancelled = [k for k in self._timers if k not in alive]
        self.metrics.timers_cancelled += len(cancelled)
        self.metrics.timers_created += sum(1 for k in alive if k not in self._timers)
        self._timers = alive

    def tick(self, now_float_min: float) -> None:
        if not self.running:
            return
        due_now = [k for k, (fire, _v) in self._timers.items() if fire <= now_float_min]
        due_now.sort(key=lambda k: self._timers[k][0])
        for due_id in due_now:
            fire_min, version = self._timers.pop(due_id)
            self.metrics.callbacks_fired += 1
            with self._sf() as db:
                todo = reminders.discover_one(
                    db, due_id, _floor_min(now_float_min), expect_time_version=version
                )
            if todo is None:
                self.metrics.stale_callbacks += 1  # 旧任务回包被拦截/已处理
            else:
                self._record(todo, now_float_min)
                self.metrics.charge(SIM_REGISTER_S)

    def _record(self, todo, now_float_min: float) -> None:
        latency = max(0.0, (now_float_min - todo.expected_discover_utc_min) * 60.0)
        self.metrics.discoveries.append(
            DiscoveryRecord(
                due_id=todo.due_id, todo_id=todo.id, due_utc_min=todo.due_utc_min,
                expected_discover_utc_min=todo.expected_discover_utc_min,
                discovered_at_min=todo.discovered_at_min, latency_s=latency,
                missed=bool(todo.missed),
            )
        )

    def _record_found(self, todos, now_float_min: float) -> None:
        for t in todos:
            self._record(t, now_float_min)
        self.metrics.charge(SIM_REGISTER_S * len(todos))


class PeriodicScanScheduler:
    """周期扫描路：统一周期查询待提醒时间索引（周期 ≤45 秒）。"""

    def __init__(self, session_factory: sessionmaker, period_seconds: float = 45.0, name: str = "scan"):
        if period_seconds > MAX_SCAN_PERIOD_S:
            raise ValueError(f"扫描周期 {period_seconds}s 超过上限 {MAX_SCAN_PERIOD_S}s")
        self._sf = session_factory
        self.period_min = period_seconds / 60.0
        self.name = name
        self.metrics = ScheduleMetrics()
        self._last_scan: float | None = None
        self.running = False

    def start(self, now_float_min: float) -> None:
        self.running = True
        self.recover(now_float_min)

    def stop(self) -> None:
        self.running = False
        self._last_scan = None

    def recover(self, now_float_min: float) -> None:
        """恢复立即补查：已到期且未登记者进错过清单。"""
        with self._sf() as db:
            found = reminders.discover_due(db, _floor_min(now_float_min), recovery=True)
        for t in found:
            latency = max(0.0, (now_float_min - t.expected_discover_utc_min) * 60.0)
            self.metrics.discoveries.append(
                DiscoveryRecord(
                    due_id=t.due_id, todo_id=t.id, due_utc_min=t.due_utc_min,
                    expected_discover_utc_min=t.expected_discover_utc_min,
                    discovered_at_min=t.discovered_at_min, latency_s=latency, missed=True,
                )
            )
        self.metrics.charge(SIM_REGISTER_S * len(found))
        self._last_scan = now_float_min

    def tick(self, now_float_min: float) -> None:
        if not self.running:
            return
        if self._last_scan is not None and now_float_min - self._last_scan < self.period_min:
            return
        self._last_scan = now_float_min
        self.metrics.index_queries += 1
        with self._sf() as db:
            # 索引查询：pending 且到期 <= now（reminders.discover_due 内部）
            pending_rows = db.scalars(
                select(ReminderDue.id).where(ReminderDue.status == "pending")
            ).all()
            found = reminders.discover_due(db, _floor_min(now_float_min), recovery=False)
        # 模拟成本：一次索引查询 + 命中行扫描 + 每条登记
        self.metrics.charge(
            SIM_INDEX_QUERY_S + SIM_ROW_SCAN_S * len(pending_rows) + SIM_REGISTER_S * len(found)
        )
        for t in found:
            latency = max(0.0, (now_float_min - t.expected_discover_utc_min) * 60.0)
            self.metrics.discoveries.append(
                DiscoveryRecord(
                    due_id=t.due_id, todo_id=t.id, due_utc_min=t.due_utc_min,
                    expected_discover_utc_min=t.expected_discover_utc_min,
                    discovered_at_min=t.discovered_at_min, latency_s=latency, missed=False,
                )
            )

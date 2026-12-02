"""时钟抽象：运行时用真实时钟；测试/驱动用虚拟时钟（可拨动、可模拟关闭恢复）。

所有坐标都是「自偏移表 epoch_utc（2026-01-01T00:00Z）起算的 UTC 分钟」，
与 tzengine 的约定一致。领域函数一律显式接收 now_min，不读取全局时钟，
因此关闭/恢复、时间回退等场景都可以在驱动里精确重演。
"""

from __future__ import annotations

from datetime import datetime, timezone

# 与 tz/offset_table.json 的 epoch_utc 对齐（tzengine.format_utc_min 亦用同一基准）
EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


def utc_now_min() -> int:
    """真实时钟：当前时刻自 epoch 起算的 UTC 整数分钟（向下取整）。"""
    delta = datetime.now(timezone.utc) - EPOCH
    return int(delta.total_seconds() // 60)


class VirtualClock:
    """虚拟时钟：浮点分钟坐标，可推进/回拨/定点，供本地驱动模拟关闭与恢复。"""

    def __init__(self, start_min: float = 0.0):
        self._now = float(start_min)

    def now(self) -> float:
        return self._now

    def now_min_floor(self) -> int:
        return int(self._now // 1)

    def advance(self, minutes: float) -> None:
        self._now += minutes

    def set(self, minute: float) -> None:
        self._now = float(minute)

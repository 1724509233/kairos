"""多源触发层：显式意图 / 日程断点 / 节律偏离 / 情绪基线偏离。

设计要点（docs/decisions/2026-12-06-design-decisions.md §一.2）：
- 主通道 = 显式意图 + 日历/任务结构断点 + 节律偏离（surprise）；
- 情绪降权为「相对个体基线的偏离」仅一路——目标用户情绪平坦，
  情绪突变 rarely fires 是特性而非缺陷；
- 情绪基线偏离的检测思路参考 Fairy 的 EmotionCurveTracker
  （D:\\myProject\\Fairy\\fairy\\perception\\mutation\\emotion_curve.py，已冻结只读）：
  预热期只学不触发、EWMA 基线、冷却期防重复。此处用纯 stdlib 简化实现。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from typing import Optional

from ..models import TriggerEvent, WorldState


class Trigger(ABC):
    """触发器基类：每分钟轮询一次现场，至多产出一个事件。"""

    #: 通道名（对应 models.SOURCE_LABELS）
    source: str = "unknown"

    def __init__(self, cooldown_minutes: float = 45.0) -> None:
        self.cooldown = timedelta(minutes=cooldown_minutes)
        self._last_fire: Optional[datetime] = None
        self.fire_count = 0  # 供 demo/统计：该通道实际 fire 次数
        self.suppressed: list[TriggerEvent] = []  # 本应 fire 但被拦下的事件（全漏斗遥测用）

    def _cooled_down(self, now: datetime) -> bool:
        return self._last_fire is None or (now - self._last_fire) >= self.cooldown

    def _fire(self, event: TriggerEvent) -> TriggerEvent:
        self._last_fire = event.timestamp
        self.fire_count += 1
        return event

    def _suppress(self, event: TriggerEvent, reason: str) -> None:
        """记录一个本应 fire 但被抑制的事件（理由入 payload，由 poll_all_detailed 排空收集）。"""
        event.payload["_suppress_reason"] = reason
        self.suppressed.append(event)

    @abstractmethod
    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        """检查现场，返回 TriggerEvent 或 None。"""


# ---------------------------------------------------------------------------
# 注册表：多源汇聚为候选时刻
# ---------------------------------------------------------------------------

class TriggerRegistry:
    """持有全部触发器，逐分钟轮询，汇聚候选时刻列表。"""

    def __init__(self, triggers: list[Trigger]) -> None:
        self.triggers = triggers

    def poll_all(self, world: WorldState) -> list[TriggerEvent]:
        events = []
        for t in self.triggers:
            ev = t.poll(world)
            if ev is not None:
                events.append(ev)
        return events

    def poll_all_detailed(self, world: WorldState) -> tuple[list[TriggerEvent], list[TriggerEvent]]:
        """轮询全部触发器，返回 (fired, suppressed)，并排空各 trigger 的 suppressed 列表。

        suppressed = 本应 fire 但被冷却等拦下的事件——全漏斗遥测的分子来源之一
        （抑制事件也记遥测，但不进校准）。
        """
        fired = self.poll_all(world)
        suppressed: list[TriggerEvent] = []
        for t in self.triggers:
            suppressed.extend(t.suppressed)
            t.suppressed.clear()
        return fired, suppressed
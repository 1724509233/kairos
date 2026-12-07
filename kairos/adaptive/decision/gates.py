"""硬闸门（veto）：安静时段 / 频率预算。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from ..models import CandidateMoment, WorldState


# ---------------------------------------------------------------------------
# 硬闸门（veto）
# ---------------------------------------------------------------------------

class Gate(ABC):
    """硬闸门：返回 None 放行，返回字符串则为否决理由。"""

    name: str = "gate"

    @abstractmethod
    def check(self, moment: CandidateMoment, world: WorldState) -> Optional[str]:
        ...


class QuietHoursGate(Gate):
    """安静时段（默认 22:00–07:30）一律不开口。"""

    name = "quiet_hours"

    def __init__(self, start_hour: int = 22, end_hour: int = 7, end_minute: int = 30) -> None:
        self.start = (start_hour, 0)
        self.end = (end_hour, end_minute)

    def check(self, moment: CandidateMoment, world: WorldState) -> Optional[str]:
        hm = (world.now.hour, world.now.minute)
        in_quiet = hm >= self.start or hm < self.end
        if in_quiet:
            return f"安静时段（{self.start[0]:02d}:00–{self.end[0]:02d}:{self.end[1]:02d}）"
        return None


class FrequencyBudgetGate(Gate):
    """频率预算：每日开口（SPEAK）硬上限。

    注意：预算只约束最重的动作 SPEAK，故其 check 在 judge 之后由
    DecisionEngine 调用 try_speak() 执行（PROBE/DELAY 等轻动作不占预算）。
    """

    name = "frequency_budget"

    def __init__(self, max_spokes_per_day: int = 2) -> None:
        self.max_spokes = max_spokes_per_day
        self.spoken_today = 0

    def check(self, moment: CandidateMoment, world: WorldState) -> Optional[str]:
        return None  # 预算判定延后到 judge 之后（见 try_speak）

    def try_speak(self) -> bool:
        """SPEAK 前调用：还有预算则占用并返回 True，否则 False。"""
        if self.spoken_today < self.max_spokes:
            self.spoken_today += 1
            return True
        return False

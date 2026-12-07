"""触发层：Trigger 基类（冷却/抑制收集）＋ 6 通道 ＋ TriggerRegistry。"""

from .base import Trigger, TriggerRegistry
from .channels import (
    AmbientSignal,
    AmbientSignalTrigger,
    EmotionBaselineTrigger,
    ExplicitIntentTrigger,
    IncomingSignal,
    IncomingSignalTrigger,
    RhythmDeviationTrigger,
    ScheduleBreakpointTrigger,
    ScheduleItem,
)
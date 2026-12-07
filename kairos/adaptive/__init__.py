"""adaptive 内核：「会学习、会决策」的飞轮（触发 → 决策 → 遥测 → 校准）。

纯内核硬边界：只依赖 stdlib，不 import 外层任何包（collect/store/priors/audit/
入口）——飞轮内核可整体搬走/单测，不带任何外层。依赖规则单向向内
（docs/specs/2026-12-08-kairos-architecture-design.md §四）。
"""

from .models import (
    ACTION_LABELS,
    SOURCE_LABELS,
    Action,
    CandidateMoment,
    Decision,
    Importance,
    TelemetryRecord,
    TimeForm,
    TriggerEvent,
    WorldState,
)
from .triggers import Trigger, TriggerRegistry
from .decision import (
    DecisionEngine,
    FrequencyBudgetGate,
    Gate,
    Judge,
    QuietHoursGate,
    compute_importance,
)
from .telemetry import JsonlTelemetry
from .calibration import Calibrator, FeedbackSignal, SyntheticFeedbackSource
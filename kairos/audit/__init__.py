"""审计面：每日归纳＋分诊＋修正闭环＋闸门提案（拉取型，标记不喂校准环）。"""

from .surface import AuditSurface, Correction, main
from .metrics import (
    composite_metric,
    completeness_rate,
    correction_rate,
    probe_response_rate,
    recurrence_rate,
    theater_index,
    veto_trajectory,
)
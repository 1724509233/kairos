"""冷启动先验：提案人审（PriorsStore）＋ 遥测验证（validate）。

治理红线：vault→先验→参数不能自动化——蒸馏产物＝提案（pending），
人审批准（approved）后才生效。
"""

from .store import (
    REVIEW_APPROVED,
    REVIEW_PENDING,
    REVIEW_REJECTED,
    VALID_KINDS,
    VALID_LAYERS,
    PriorEntry,
    PriorsStore,
)
from .validate import (
    domain_expectation,
    rhythm_ranges,
    validate_against_telemetry,
)
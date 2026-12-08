"""探针采集工具 v1（生产侧）：读带锚点遥测 → 起草 A/B 问题 → 记录答案 → 应答率。

权威＝docs/specs/2026-12-08-probe-spec.md（本包实现 §三/四/六/七/八/九 的
采集规格，只做生产侧；不接 Calibrator——真信号随后插可插拔接缝）。
红线（有测试钉住）：

- 反造假（§八治理边界 2）：只产出问题形式＋遥测锚点，绝不预填预期答案/
  标准答案/预期可打断性/预期收益——真值只来自用户真实回答。
- 种子（§七 G4）：judge 冻结阈值导出的规则产物，只当采样优先级（先问哪些），
  不当标签存、不进 Calibrator（出题人不能用自己出的题改自己的答案）。
- veto≠miss（§六/§七 G10）：veto/非 judge-reached 候选不进探针、不产
  over/miss，只喂审计面 gate_proposals()。
- v1 不接校准环（§八）：B 真值记为 FeedbackSignal，不调 observe/update
  （θ 自动更新与人审冲突；接线是后续工作）。
- 隐私（§四/§九 G2）：问题只用元数据锚点（foreground/dwell/locked/event
  payload）；window_title/message/sender 等内容字段不引入；B 只披露内容
  类别；问题与 judge score/reason 分离呈现（防锚定污染）。
- 规则冻结（§八 G12）：不改 judge.py/决策规则/阈值/成本公式（只 import
  其公共阈值常量做采样优先级）。

CLI：python -m kairos.probe {batch|answer|rate}（见 cli.py）。
数据：遥测只读（data/telemetry.jsonl）；台账 data/probes.jsonl（一问一行，
batch 写挂起行、answer 就地填入）；B 反馈信号 data/probe_feedback.jsonl。
"""

from .cli import main
from .questions import (
    BATCH_LIMIT,
    PROBE_TYPE_A,
    PROBE_TYPE_B,
    PROBE_TYPE_C,
    ProbeItem,
    content_category,
    draft_a,
    draft_b,
    make_batch,
)
from .recording import (
    B_ANSWERS,
    PROBE_TYPES,
    asked_keys,
    load_probe_lines,
    record_answer,
    record_batch,
    response_stats,
)
from .sampling import (
    SEED_CLEAR,
    SEED_MAY,
    SEED_MUST,
    SEED_MUST_NOT,
    is_anchored,
    is_must_not,
    prioritize,
    probe_eligible,
    read_telemetry,
    seed_of,
    vetoed_anchored,
)
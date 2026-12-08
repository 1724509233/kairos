"""探针采样：带锚点遥测读取 → judge-reached 候选 → 规则种子（仅采样优先级）。

权威＝docs/specs/2026-12-08-probe-spec.md §六/§七。红线：

- 种子＝由 judge 冻结阈值（SPEAK 0.55／PROBE 0.35／DOWNGRADE 0.12／
  OVERRIDE 0.60）导出的规则产物——只当**采样优先级**（先问哪些候选），
  不当标签存、不进 Calibrator（G4 循环红线：出题人不能用自己出的题改
  自己的答案）。
- veto≠miss（G10）：reached_judge=False 或 vetoed_by 非空的候选 → must-not
  种子——不进 A/B 探针批、不产 over/miss，只喂审计面 gate_proposals()
  人审（防闸门错压重要东西）。
- 带锚点候选＝context.foreground 非空（a518a13 后的新记录；旧遥测
  foreground=None 不算带锚点——不问）。
- A 限 judge-reached（G10：被硬闸门压掉的不问可打断性——同义反复，
  quiet-hours 是用户自己设的边界）。
"""
from __future__ import annotations

import json
from pathlib import Path

# 阈值从 judge 公共面导入（冻结规则单一来源；本包绝不改 judge——G12 规则冻结）
from ..adaptive.decision import (
    DOWNGRADE_THRESHOLD,
    IMPORTANCE_OVERRIDE_THRESHOLD,
    PROBE_THRESHOLD,
    SPEAK_THRESHOLD,
)

# ---------------------------------------------------------------------------
# 三向粒度与规则种子（规格 §六/§七）
# ---------------------------------------------------------------------------

SEED_MUST_NOT = "must-not"   # 硬闸门/veto——只喂 gate_proposals()，不进批
SEED_MAY = "may"             # 模糊带：score 贴分档线 ±0.05 或落 PROBE 档——信息增益最大，优先问
SEED_MUST = "must"           # 重要性压倒（≥0.60，重要必达）——校验「是否真该开口」
SEED_CLEAR = "clear"         # 其余 judge-reached 候选（无种子标记）——采样优先级最低

#: 模糊带操作定义（规格 §十.1：待 2.2 (k) 分层裁决骨架落地后统一）
EDGE_TOLERANCE = 0.05
TIER_THRESHOLDS = (SPEAK_THRESHOLD, PROBE_THRESHOLD, DOWNGRADE_THRESHOLD)

#: 采样优先级：may 最前（G4 信息增益最大）→ must（压倒校验）→ clear
SEED_RANK = {SEED_MAY: 0, SEED_MUST: 1, SEED_CLEAR: 2}


def read_jsonl(path) -> list[dict]:
    """读 JSONL → dict 列表；文件缺失 → []；坏行/非 dict 行跳过。

    与 audit.surface._read_jsonl 同口径（坏行容错）——不跨包 import 私有
    函数（架构 §四：跨包私有 import 是坏味道），故本地同口径实现。
    """
    p = Path(path)
    if not p.exists():
        return []
    out: list[dict] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def read_telemetry(path) -> list[dict]:
    """读带锚点遥测（data/telemetry.jsonl；只读——坏行/缺失容错）。"""
    return read_jsonl(path)


# ---------------------------------------------------------------------------
# 候选筛选与种子
# ---------------------------------------------------------------------------

def is_anchored(rec: dict) -> bool:
    """带锚点候选：context.foreground 非空（前台进程名＝元数据锚点）。"""
    ctx = rec.get("context")
    return bool(isinstance(ctx, dict) and ctx.get("foreground"))


def is_must_not(rec: dict) -> bool:
    """must-not（规格 §六）：硬闸门/veto——reached_judge=False 或 vetoed_by 非空。

    G10 边界澄清：quiet-hours×压倒冲突 → must-not（闸门赢——quiet-hours
    是用户自设硬边界，压倒不绕过它，决策日志 §5.3）。
    """
    return not rec.get("reached_judge") or bool(rec.get("vetoed_by"))


def probe_eligible(rec: dict) -> bool:
    """A/B 探针可问：带锚点＋非 must-not（judge-reached 且未被 veto）＋有 candidate_id。

    A 限 reached_judge=True（G10 同义反复排除）；B 同池——veto≠miss：
    veto 候选不产 over/miss，而 B 真值（truly_important）正是 over/miss
    的判定来源，故 veto 候选必须排除。
    """
    return (is_anchored(rec) and not is_must_not(rec)
            and bool(rec.get("candidate_id")))


def seed_of(rec: dict) -> str:
    """规则种子（仅采样优先级——G4：不当标签存、不进 Calibrator）。

    判定次序（规格 §六）：must-not 先判（闸门赢）→ must（压倒）→
    may（模糊带）→ clear。
    """
    if is_must_not(rec):
        return SEED_MUST_NOT
    imp = rec.get("importance")
    iscore = imp.get("score") if isinstance(imp, dict) else None
    if isinstance(iscore, (int, float)) and iscore >= IMPORTANCE_OVERRIDE_THRESHOLD:
        return SEED_MUST                      # 压倒候选：必打断，校验「是否真该开口」
    if rec.get("action") == "probe":
        return SEED_MAY                       # 落 PROBE 档 → may
    score = rec.get("score")
    if isinstance(score, (int, float)) and any(
            abs(score - t) <= EDGE_TOLERANCE for t in TIER_THRESHOLDS):
        return SEED_MAY                       # score 贴分档线 ±0.05 → may
    return SEED_CLEAR


def _ts(rec: dict) -> str:
    t = rec.get("timestamp")
    return t if isinstance(t, str) else ""


def prioritize(records: list[dict]) -> list[dict]:
    """采样顺序：合格候选按 candidate_id 去重（取轨迹最新状态行），
    种子优先级 may→must→clear，同带内时间戳降序（G3：倾向当日送达，回忆新鲜）。"""
    latest: dict[str, dict] = {}
    for rec in records:
        cid = rec.get("candidate_id")
        if cid:
            latest[cid] = rec                 # 后行覆盖前行 → delay→reeval→expiry 取终态
    pool = [r for r in latest.values() if probe_eligible(r)]
    pool.sort(key=_ts, reverse=True)                 # 新的在前
    pool.sort(key=lambda r: SEED_RANK[seed_of(r)])  # 稳定排序：may→must→clear
    return pool


def vetoed_anchored(records: list[dict]) -> list[dict]:
    """must-not（veto）带锚点候选（按 candidate_id 去重）——CLI 只报计数。

    其种子只喂审计面 gate_proposals()（防闸门错压重要东西）：不进探针、
    不产 over/miss（G10／veto≠miss）。
    """
    latest: dict[str, dict] = {}
    for rec in records:
        cid = rec.get("candidate_id")
        if cid and is_anchored(rec) and is_must_not(rec):
            latest[cid] = rec
    return list(latest.values())
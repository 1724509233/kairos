"""Judge：启发式成本/收益估计 → 分级动作。

阈值/权重＝手调先验（个体化校准暂缓）；可选注入 Calibrator（校准环）——
通道权重/压倒阈值优先读它，无则回退模块级先验（冷启动）。
"""

from __future__ import annotations

from typing import Optional

from ..calibration.core import Calibrator
from ..models import Action, CandidateMoment, Decision, WorldState
from .importance import compute_importance


# 通道权重先验（个体化校准暂缓，先用文献群体先验手调）
SOURCE_WEIGHTS: dict[str, float] = {
    "explicit_intent": 1.0,
    "schedule_breakpoint": 0.85,
    "incoming_signal": 0.80,    # 领导/HR/家人——关系/职业域
    "ambient_signal": 0.45,     # 环境/低优先级信号（重要度谱下半段）
    "rhythm_deviation": 0.6,
    "emotion_baseline": 0.35,   # 情绪降权
}

# 通道不确定性加成（情绪通道噪声最大：感知暂缓 + 基线尚新）
SOURCE_UNCERTAINTY_BONUS: dict[str, float] = {
    "emotion_baseline": 0.20,  # 情绪通道噪声最大：感知暂缓 + 基线尚新 + 合成流
}

# 分级阈值（手调先验，待遥测数据积累后个体化）
SPEAK_THRESHOLD = 0.55
PROBE_THRESHOLD = 0.35
DOWNGRADE_THRESHOLD = 0.12
UNCERTAINTY_DELAY_THRESHOLD = 0.5

# 重要性压倒阈值：importance.score ≥ 此值 → 重要必达（绕过不确定延迟/过期/频率预算）。
# 手调先验：deadline/领导/HR/家人/紧急求助 均越过此线；会议/节律/情绪不越过。
IMPORTANCE_OVERRIDE_THRESHOLD = 0.60


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


# ---------------------------------------------------------------------------
# Judge：启发式成本/收益估计 → 分级动作
# ---------------------------------------------------------------------------

class Judge:
    """启发式 judge（非 LLM，校准学习暂缓）。

    收益 = 通道权重 × 信号强度 × 紧迫度（含断点加成、延迟老化加成）
    成本 = 基础打断成本 ×（专注度加权）
    不确定性 = 可靠度缺口 + 强度缺口 + 通道噪声加成

    参数来源：可选注入 Calibrator（校准环）——通道权重/压倒阈值优先读它，
    无则回退模块级手调先验（冷启动）。
    """

    def __init__(self, calibrator: Optional[Calibrator] = None) -> None:
        self._calibrator = calibrator

    def judge(self, moment: CandidateMoment, world: WorldState,
              age_minutes: float = 0.0, at_breakpoint: bool = False) -> Decision:
        ev = moment.event
        weights = self._calibrator.source_weights if self._calibrator else SOURCE_WEIGHTS
        w = weights.get(ev.source, 0.5)

        # --- 收益 ---
        urgency = 1.5 if ev.payload.get("urgent") else 1.0
        if at_breakpoint:
            urgency *= 1.2                       # 断点处开口更顺
        urgency *= min(2.0, 1.0 + 0.015 * age_minutes)  # 延迟老化：越久越该给说法
        benefit = w * ev.strength * urgency

        # --- 打断成本（专注越深越贵）---
        cost = 0.20 + 0.30 * world.focus
        score = benefit - cost

        # --- 不确定性 ---
        unc = (0.10
               + 0.55 * (1.0 - ev.confidence)
               + 0.25 * (1.0 - ev.strength)
               + SOURCE_UNCERTAINTY_BONUS.get(ev.source, 0.0))
        if at_breakpoint:
            unc *= 0.7                           # 断点提供了上下文，不确定性下降
        unc = _clip(unc)

        suffix = "（断点重评）" if at_breakpoint else ""

        # --- 重要性压倒：重要 → 开口（哪怕不确定），绕过不确定延迟/过期/频率预算 ---
        # 设计指令：重要的事必须说出来，绝不 buried/delayed；闸门不替用户决定沉默。
        imp = compute_importance(ev)
        threshold = (self._calibrator.override_threshold if self._calibrator
                     else IMPORTANCE_OVERRIDE_THRESHOLD)
        if imp.score >= threshold:
            return Decision(
                Action.SPEAK, score, unc,
                f"重要性压倒（目标相关 {imp.goal_relevance:.2f} · 利害 {imp.stakes:.2f}"
                f" · 时间敏感 {imp.time_sensitivity:.2f}，形态 {imp.time_form.value}）："
                f"重要必达，不因不确定而延迟{suffix}",
                importance_override=True)

        # --- 分级规则 ---
        if score <= 0.0:
            return Decision(Action.SILENCE, score, unc,
                             f"收益不足以覆盖打断成本{suffix}")
        if unc >= UNCERTAINTY_DELAY_THRESHOLD:
            return Decision(Action.DELAY, score, unc,
                             f"不确定性过高，默认延迟（排队等断点）{suffix}")
        if score >= SPEAK_THRESHOLD and unc <= 0.30:
            return Decision(Action.SPEAK, score, unc,
                             f"高收益且把握足，直接开口{suffix}")
        if score >= PROBE_THRESHOLD:
            return Decision(Action.PROBE, score, unc,
                             f"收益可观但时机/把握一般，试探（请求许可）{suffix}")
        if score >= DOWNGRADE_THRESHOLD:
            return Decision(Action.DOWNGRADE, score, unc,
                             f"收益一般，降级为外围提示（可一瞥）{suffix}")
        return Decision(Action.DELAY, score, unc,
                         f"收益偏低，延迟观察{suffix}")

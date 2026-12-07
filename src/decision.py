"""决策层：硬闸门（veto）+ 启发式 judge（成本/收益粗估 → 分级动作）。

设计要点（design-decisions §一.1/3/6 + §五）：
- 期望效用是骨架：净期望 = 收益 − 打断成本（NEVA 骨架的粗估，非 LLM）；
- 分级输出：沉默 / 延迟 / 降级 / 试探 / 开口；延迟是一等动作（期权价值）；
- 不确定时默认延迟——但「重要」例外（见下条）；
- 重要性压倒：重要的事（目标相关×利害×时间敏感 越过阈值）必达，哪怕不确定也开口，
  绕过不确定延迟/过期/频率预算；不设「错过风险」闸门（错过与否不可事前预测）；
- 频率预算 + 形态化过期 + quiet hours 防劫持、防打扰；
- 校准学习暂缓：本层只做启发式判断，参数为手调先验。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import replace
from typing import Callable, Optional

from .calibration import Calibrator
from .models import (
    ACTION_LABELS,
    Action,
    CandidateMoment,
    Decision,
    Importance,
    TimeForm,
    TriggerEvent,
    WorldState,
)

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

# 形态化过期窗口（分钟）：延迟队列按候选的时间形态决定多久作废。
# 重要候选已被压倒为开口、不入延迟队列；此处主要约束非重要候选。
EXPIRY_BY_FORM: dict[TimeForm, float] = {
    TimeForm.HARD_DEADLINE: 30.0,
    TimeForm.RESPONSE_EXPECTED: 120.0,
    TimeForm.SOFT_TIMELY: 45.0,
    TimeForm.PRECISE_MOMENT: 15.0,
}


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def compute_importance(ev: TriggerEvent) -> Importance:
    """从触发事件推导重要性（目标相关 × 利害 × 时间敏感）。

    手调先验映射（个体化校准暂缓）：通道的语义承载决定三维取值。
    刻意不读取 confidence / 错过风险——重要性与「把握多大、用户会不会漏」无关
    （错过与否只有过了时间点才知道，不可事前预测，故不作压倒闸门）。
    """
    p = ev.payload
    source = ev.source
    urgent = bool(p.get("urgent"))
    kind = p.get("kind", "")
    category = p.get("category", "")
    relevance = p.get("relevance")   # 事件级相关度提示（可选）

    # --- 事件级相关度提示优先：同一通道、重要度可迥异（环境噪声 vs 领导消息）---
    # 重要度随相关度单调上升，阈值附近即「模棱两可」区——用于检验压倒边界。
    if relevance is not None:
        return Importance(
            goal_relevance=relevance,
            stakes=0.90 * relevance,
            time_sensitivity=0.85 * relevance + (0.20 if urgent else 0.05),
            time_form=TimeForm.RESPONSE_EXPECTED if urgent else TimeForm.SOFT_TIMELY)

    # --- 目标相关：与用户生活域（健康/工作/关系/兴趣/目标）的绑定 ---
    if source == "explicit_intent":
        goal = 0.90            # 用户主动求助/提醒
    elif source == "incoming_signal":
        goal = 0.85            # 领导/HR/家人——关系/职业域
    elif source == "schedule_breakpoint":
        goal = 0.90 if kind == "deadline" else 0.60
    elif source == "rhythm_deviation":
        goal = 0.40            # 节律偏离是 surprise，不一定是承诺
    elif source == "emotion_baseline":
        goal = 0.30            # 情绪降权
    else:
        goal = 0.50

    # --- 利害：错过的真实代价 ---
    if urgent:
        stakes = 0.85
    elif kind == "deadline":
        stakes = 0.80
    elif category == "incoming":
        stakes = 0.80          # 领导/HR/家人消息有真实代价
    elif kind == "meeting":
        stakes = 0.40
    else:
        stakes = 0.50

    # --- 时间敏感 + 时间形态 ---
    if kind == "deadline":
        time_sens, time_form = 0.90, TimeForm.HARD_DEADLINE
    elif urgent:
        time_sens, time_form = 0.70, TimeForm.RESPONSE_EXPECTED
    elif category == "incoming":
        time_sens, time_form = 0.70, TimeForm.RESPONSE_EXPECTED
    elif source == "explicit_intent":
        time_sens, time_form = 0.50, TimeForm.RESPONSE_EXPECTED
    else:
        time_sens, time_form = 0.30, TimeForm.SOFT_TIMELY

    return Importance(goal_relevance=goal, stakes=stakes,
                      time_sensitivity=time_sens, time_form=time_form)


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


# ---------------------------------------------------------------------------
# 决策引擎：闸门 → judge → 预算 → 延迟队列
# ---------------------------------------------------------------------------

class DecisionEngine:
    """串联硬闸门、judge、频率预算与延迟队列。

    延迟队列体现「延迟是一等动作」：候选被延迟后排队，
    下一个断点事件到来时重评（老化加成 + 不确定性下降），
    超过过期时限则作废（过期机制）。
    """

    def __init__(self, gates: Optional[list[Gate]] = None,
                 judge: Optional[Judge] = None,
                 budget: Optional[FrequencyBudgetGate] = None,
                 delay_expiry_minutes: float = 45.0) -> None:
        self.gates = gates if gates is not None else [QuietHoursGate()]
        self.budget = budget if budget is not None else FrequencyBudgetGate()
        self.judge = judge if judge is not None else Judge()
        self.delay_expiry_minutes = delay_expiry_minutes
        self._delay_queue: list[CandidateMoment] = []

    @property
    def delayed_queue(self) -> list[CandidateMoment]:
        return list(self._delay_queue)

    def process(self, moment: CandidateMoment, world: WorldState) -> Decision:
        """处理一个新候选时刻，返回最终决策（不记遥测，由调用方记录）。"""
        # 1) 硬闸门 veto（judge 前 → reached_judge=False，遥测写哨兵值）
        for gate in self.gates:
            reason = gate.check(moment, world)
            if reason is not None:
                return Decision(Action.SILENCE, 0.0, 0.0,
                                 f"被硬闸门否决：{reason}", vetoed_by=gate.name,
                                 reached_judge=False)

        # 2) judge 分级
        decision = self.judge.judge(moment, world)

        # 3) 频率预算只卡 SPEAK；重要性压倒的开口绕过预算（重要必达）
        # 预算 veto 发生在 judge 之后 → reached_judge 保持 True（保留数值分）
        if decision.action == Action.SPEAK and not decision.importance_override:
            if not self.budget.try_speak():
                decision = Decision(
                    Action.SILENCE, decision.score, decision.uncertainty,
                    f"频率预算已用完（今日开口上限 {self.budget.max_spokes}）",
                    vetoed_by=FrequencyBudgetGate.name)

        # 4) 延迟 → 入队等断点
        if decision.action == Action.DELAY:
            self._delay_queue.append(moment)

        return decision

    def flush_delayed(self, world: WorldState) -> list[tuple[CandidateMoment, Decision]]:
        """断点到来：重评延迟队列（老化加成、不确定性下降、形态化过期作废）。"""
        queue, self._delay_queue = self._delay_queue, []
        results: list[tuple[CandidateMoment, Decision]] = []
        for moment in queue:
            age = (world.now - moment.event.timestamp).total_seconds() / 60.0
            imp = compute_importance(moment.event)
            expiry = EXPIRY_BY_FORM.get(imp.time_form, self.delay_expiry_minutes)
            if age > expiry:
                decision = Decision(
                    Action.SILENCE, 0.0, 0.0,
                    f"延迟超过 {expiry:.0f} 分钟已过期（形态 {imp.time_form.value}），作废",
                    vetoed_by="expiry", reeval=True, reached_judge=False)
            else:
                # 普通重评也标 reeval=True（reeval 一致性，决策日志 §6.4：
                # 延迟→重评→过期轨迹靠 reeval 标志闭合，不只靠 reason 文本）
                decision = replace(
                    self.judge.judge(moment, world,
                                     age_minutes=age, at_breakpoint=True),
                    reeval=True)
                if decision.action == Action.SPEAK and not decision.importance_override:
                    if not self.budget.try_speak():
                        decision = Decision(
                            Action.SILENCE, decision.score, decision.uncertainty,
                            "频率预算已用完（今日开口上限 %d）" % self.budget.max_spokes,
                            vetoed_by=FrequencyBudgetGate.name, reeval=True)
                elif decision.action == Action.DELAY:
                    self._delay_queue.append(moment)  # 仍未到说话时机，继续排队
            results.append((moment, decision))
        return results
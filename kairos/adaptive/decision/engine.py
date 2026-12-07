"""决策引擎：闸门 → judge → 预算 → 延迟队列。"""

from __future__ import annotations

from dataclasses import replace
from typing import Optional

from ..models import Action, CandidateMoment, Decision, TimeForm, WorldState
from .gates import FrequencyBudgetGate, QuietHoursGate
from .importance import compute_importance
from .judge import Judge


# 形态化过期窗口（分钟）：延迟队列按候选的时间形态决定多久作废。
# 重要候选已被压倒为开口、不入延迟队列；此处主要约束非重要候选。
EXPIRY_BY_FORM: dict[TimeForm, float] = {
    TimeForm.HARD_DEADLINE: 30.0,
    TimeForm.RESPONSE_EXPECTED: 120.0,
    TimeForm.SOFT_TIMELY: 45.0,
    TimeForm.PRECISE_MOMENT: 15.0,
}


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

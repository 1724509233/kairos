"""反馈信号与合成反馈源（可插拔接缝：未来真信号源插这里）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from ..models import TriggerEvent


@dataclass
class FeedbackSignal:
    """一条反馈：PA 对某候选时刻的动作对不对。

    由反馈源生成（本次合成，按事件真实重要性）；接口与来源解耦。
    """

    source: str            # 通道
    was_spoken: bool       # PA 是否开口
    truly_important: bool  # 是否真重要（用户实际在意的程度）


class SyntheticFeedbackSource:
    """合成反馈源（provisional）：按事件固定"真实重要性"生成反馈。

    ⚠️ 这是"假靶子"——演示机制会学，不是真校准。真反馈信号（决策日志 §二.1：
    隐性行为/稀疏探针/混合）随后插，替换本源即可，不动 Calibrator。

    "真实重要性"是事件的固定属性（代表用户实际在意的程度），手调先验，
    与 judge 当前参数解耦——这样反馈才独立于 judge、校准才有东西可学。
    """

    def true_importance(self, ev: TriggerEvent) -> float:
        """事件的"真实重要性"（0..1，固定属性）。按通道语义手调。"""
        p = ev.payload
        source = ev.source
        kind = p.get("kind", "")
        if source == "schedule_breakpoint":
            return 0.85 if kind == "deadline" else 0.30   # 死线重要，会议次要
        if source == "incoming_signal":
            return 0.85                                    # 领导/HR/家人
        if source == "explicit_intent":
            return 0.85 if p.get("urgent") else 0.55      # 紧急求助高，一般提醒中
        if source == "ambient_signal":
            return p.get("relevance", 0.3)                # 用事件自带相关度
        if source == "rhythm_deviation":
            return 0.25
        if source == "emotion_baseline":
            return 0.20
        return 0.40

    def feedback(self, ev: TriggerEvent, was_spoken: bool,
                 reached_judge: bool = True) -> Optional[FeedbackSignal]:
        """生成反馈。reached_judge=False（被 veto）→ None，不算漏说。"""
        if not reached_judge:
            return None
        return FeedbackSignal(
            source=ev.source,
            was_spoken=was_spoken,
            truly_important=self.true_importance(ev) >= 0.5,
        )

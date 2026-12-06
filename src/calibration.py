"""校准环：FeedbackSignal + Calibrator（有界在线更新决策参数）。

设计见 docs/specs/2026-12-06-calibration-loop-design.md。
闭合飞轮 `触发→决策→遥测→校准→决策`：Calibrator 持有当前决策参数，
从反馈累积做有界在线调整（对升错降、钳区间），供 Judge 读取。

本次反馈用合成弱反馈（SyntheticFeedbackSource，见下）；接口可插拔，
真信号（决策日志 §二.1）随后插，不动 Calibrator 主体。
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Optional

from .models import TriggerEvent


@dataclass
class FeedbackSignal:
    """一条反馈：PA 对某候选时刻的动作对不对。

    由反馈源生成（本次合成，按事件真实重要性）；接口与来源解耦。
    """

    source: str            # 通道
    was_spoken: bool       # PA 是否开口
    truly_important: bool  # 是否真重要（用户实际在意的程度）


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


class Calibrator:
    """有界在线校准：从反馈累积调整决策参数（通道权重 + 压倒阈值）。

    冷启动 = 手调先验；每次 ``update()`` 按累积反馈做有界调整。
    参数变化记入 ``self.updates`` 供遥测/复盘。

    累积口径：``observe`` 累计、``update`` 不重置（running 口径）；
    η 取小值，参数随反馈渐进演化、始终钳在区间内（见 spec §四.2 / §七）。
    """

    def __init__(
        self,
        source_weights: dict[str, float],
        override_threshold: float,
        eta_w: float = 0.05,
        eta_theta: float = 0.02,
        w_bounds: tuple[float, float] = (0.1, 1.0),
        theta_bounds: tuple[float, float] = (0.3, 0.85),
    ) -> None:
        self.source_weights = dict(source_weights)
        self.override_threshold = override_threshold
        self.eta_w = eta_w
        self.eta_theta = eta_theta
        self.w_bounds = w_bounds
        self.theta_bounds = theta_bounds
        self._spoke: Counter = Counter()
        self._helpful: Counter = Counter()
        self._over = 0
        self._miss = 0
        self._total = 0
        self.updates: list[dict] = []

    def observe(self, fb: FeedbackSignal) -> None:
        """累积一条反馈。"""
        self._total += 1
        if fb.was_spoken:
            self._spoke[fb.source] += 1
            if fb.truly_important:
                self._helpful[fb.source] += 1
        if fb.was_spoken and not fb.truly_important:
            self._over += 1
        elif not fb.was_spoken and fb.truly_important:
            self._miss += 1

    def update(self) -> None:
        """有界在线更新：通道权重按开口有用率、阈值按过说/漏说平衡。"""
        changed = False
        # 通道权重：spoke>0 才更新（无开口保持先验，避免除零）
        for c, spoke in self._spoke.items():
            if spoke == 0:
                continue
            rate = self._helpful[c] / spoke
            new_w = _clip(self.source_weights[c] + self.eta_w * (rate - 0.5),
                          *self.w_bounds)
            if new_w != self.source_weights[c]:
                self.source_weights[c] = new_w
                changed = True
        # 压倒阈值：过说多→升（更克制），漏多→降（更易压倒）
        if self._total > 0:
            over_rate = self._over / self._total
            miss_rate = self._miss / self._total
            new_theta = _clip(
                self.override_threshold + self.eta_theta * (over_rate - miss_rate),
                *self.theta_bounds)
            if new_theta != self.override_threshold:
                self.override_threshold = new_theta
                changed = True
        if changed:
            self.updates.append({
                "n": len(self.updates),
                "source_weights": dict(self.source_weights),
                "theta": self.override_threshold,
            })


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
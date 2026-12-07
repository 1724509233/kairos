"""多源触发层：显式意图 / 日程断点 / 节律偏离 / 情绪基线偏离。

设计要点（docs/decisions/2026-12-06-design-decisions.md §一.2）：
- 主通道 = 显式意图 + 日历/任务结构断点 + 节律偏离（surprise）；
- 情绪降权为「相对个体基线的偏离」仅一路——目标用户情绪平坦，
  情绪突变 rarely fires 是特性而非缺陷；
- 情绪基线偏离的检测思路参考 Fairy 的 EmotionCurveTracker
  （D:\\myProject\\Fairy\\fairy\\perception\\mutation\\emotion_curve.py，已冻结只读）：
  预热期只学不触发、EWMA 基线、冷却期防重复。此处用纯 stdlib 简化实现。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from .models import TriggerEvent, WorldState


class Trigger(ABC):
    """触发器基类：每分钟轮询一次现场，至多产出一个事件。"""

    #: 通道名（对应 models.SOURCE_LABELS）
    source: str = "unknown"

    def __init__(self, cooldown_minutes: float = 45.0) -> None:
        self.cooldown = timedelta(minutes=cooldown_minutes)
        self._last_fire: Optional[datetime] = None
        self.fire_count = 0  # 供 demo/统计：该通道实际 fire 次数
        self.suppressed: list[TriggerEvent] = []  # 本应 fire 但被拦下的事件（全漏斗遥测用）

    def _cooled_down(self, now: datetime) -> bool:
        return self._last_fire is None or (now - self._last_fire) >= self.cooldown

    def _fire(self, event: TriggerEvent) -> TriggerEvent:
        self._last_fire = event.timestamp
        self.fire_count += 1
        return event

    def _suppress(self, event: TriggerEvent, reason: str) -> None:
        """记录一个本应 fire 但被抑制的事件（理由入 payload，由 poll_all_detailed 排空收集）。"""
        event.payload["_suppress_reason"] = reason
        self.suppressed.append(event)

    @abstractmethod
    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        """检查现场，返回 TriggerEvent 或 None。"""


# ---------------------------------------------------------------------------
# 1. 显式意图（最强、最便宜、最不会错的主通道）
# ---------------------------------------------------------------------------

class ExplicitIntentTrigger(Trigger):
    """用户显式消息（@kairos / 求助 / 提醒请求）→ 立即成为候选。"""

    source = "explicit_intent"

    KEYWORDS = ("kairos", "帮", "提醒", "汇报", "看看")
    URGENT_HINTS = ("报错", "急", "快", "马上")

    def __init__(self) -> None:
        super().__init__(cooldown_minutes=0)

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        for msg in world.user_messages:
            if any(k in msg for k in self.KEYWORDS):
                urgent = any(h in msg for h in self.URGENT_HINTS)
                return self._fire(TriggerEvent(
                    source=self.source,
                    timestamp=world.now,
                    strength=1.0,
                    confidence=1.0,
                    payload={"message": msg, "urgent": urgent},
                ))
        return None


# ---------------------------------------------------------------------------
# 2. 日历/任务结构断点（会议结束、任务截止等「可开口状态」）
# ---------------------------------------------------------------------------

@dataclass
class ScheduleItem:
    label: str
    start: datetime
    end: datetime
    kind: str = "meeting"   # meeting | deadline


class ScheduleBreakpointTrigger(Trigger):
    """日程/任务到达断点（结束/截止）→ 候选时刻，且标记 is_breakpoint，
    供决策层在断点处重评延迟队列（延迟的期权价值在此兑现）。"""

    source = "schedule_breakpoint"

    def __init__(self, items: list[ScheduleItem], fire_window_minutes: int = 2) -> None:
        super().__init__(cooldown_minutes=0)
        self.items = items
        self.fire_window = timedelta(minutes=fire_window_minutes)
        self._fired: set[str] = set()

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        for item in self.items:
            key = f"{item.label}@{item.end.isoformat()}"
            if key in self._fired:
                continue
            if item.end <= world.now < item.end + self.fire_window:
                self._fired.add(key)
                strength = 0.9 if item.kind == "deadline" else 0.8
                return self._fire(TriggerEvent(
                    source=self.source,
                    timestamp=world.now,
                    strength=strength,
                    confidence=0.95,
                    payload={
                        "label": item.label,
                        "kind": item.kind,
                        "urgent": item.kind == "deadline",
                    },
                    is_breakpoint=True,
                ))
        return None


# ---------------------------------------------------------------------------
# 3. 节律偏离（surprise：行为模式相对个体例行节律的偏离）
# ---------------------------------------------------------------------------

class RhythmDeviationTrigger(Trigger):
    """维护「小时 → 活动水平」的个体节律基线（先验初始化 + 在线 EWMA 学习），
    当前活动显著偏离基线时触发（如深夜还在工作、异常长时间静默）。"""

    source = "rhythm_deviation"

    #: 文献群体先验（n=1 策略：群体先验打底，个体历史在线覆盖）
    PRIOR_BASELINE: dict[int, float] = {
        8: 0.20, 9: 0.55, 10: 0.55, 11: 0.55, 12: 0.35, 13: 0.40,
        14: 0.55, 15: 0.55, 16: 0.55, 17: 0.55, 18: 0.20, 19: 0.20,
        20: 0.20, 21: 0.20, 22: 0.10, 23: 0.05,
    }

    def __init__(self, learn_alpha: float = 0.02, deviation_threshold: float = 0.35) -> None:
        super().__init__(cooldown_minutes=60)
        self.learn_alpha = learn_alpha
        self.threshold = deviation_threshold
        self._baseline: dict[int, float] = dict(self.PRIOR_BASELINE)

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        hour = world.now.hour
        base = self._baseline.get(hour, 0.3)
        dev = world.activity - base
        # 先判偏离，再学习（避免把突变吸收进基线）
        if abs(dev) >= self.threshold:
            event = TriggerEvent(
                source=self.source,
                timestamp=world.now,
                strength=min(1.0, abs(dev) / 0.6),
                confidence=0.8,
                payload={"hour": hour, "deviation": round(dev, 3),
                         "baseline": round(base, 3)},
            )
            if self._cooled_down(world.now):
                return self._fire(event)
            # 超阈但冷却中 → 抑制（本应 fire 的事件也进遥测，全漏斗口径）
            self._suppress(event, "冷却抑制")
        # 在线学习个体节律
        self._baseline[hour] = base + self.learn_alpha * (world.activity - base)
        return None


# ---------------------------------------------------------------------------
# 4. 情绪基线偏离（降权的一路：相对个体基线，而非绝对情绪水平）
# ---------------------------------------------------------------------------

class EmotionBaselineTrigger(Trigger):
    """情绪 = 相对个体基线的偏离。对平坦用户（情绪基线稳、方差小），
    该通道应极少 fire——这正是设计预期。

    机制借鉴 Fairy EmotionCurveTracker（只读参考）：预热期只学不触发、
    EWMA 均值/方差建模背景、冷却期防重复；简化为标量情绪强度 + 纯 stdlib。
    检测用「原始值 vs 学习基线」的偏离（min_threshold=0.10 即 5σ，
    平坦用户的噪声几乎不可能越过，无需额外平滑）。
    """

    source = "emotion_baseline"

    def __init__(self, alpha: float = 0.05, warmup_samples: int = 30,
                 sigma_floor: float = 0.03, k_sigma: float = 3.0,
                 min_threshold: float = 0.10) -> None:
        super().__init__(cooldown_minutes=45)
        self.alpha = alpha
        self.warmup = warmup_samples
        self.sigma_floor = sigma_floor
        self.k_sigma = k_sigma
        self.min_threshold = min_threshold
        self._mean: Optional[float] = None
        self._var: Optional[float] = None
        self._n = 0

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        x = world.emotion
        if x is None:
            return None

        if self._mean is None:
            self._mean = x
            self._var = 0.0
            self._n = 1
            return None

        # EWMA 均值/方差更新（先判后学，避免把突变吸收进基线）
        delta = x - self._mean
        sigma = max(self._var ** 0.5, self.sigma_floor)
        threshold = max(self.k_sigma * sigma, self.min_threshold)

        self._mean += self.alpha * delta
        self._var = (1 - self.alpha) * (self._var + self.alpha * delta * delta)
        self._n += 1

        if self._n <= self.warmup:
            return None  # 预热期：只学不触发

        if abs(delta) >= threshold:
            event = TriggerEvent(
                source=self.source,
                timestamp=world.now,
                strength=min(1.0, abs(delta) / (2 * threshold)),
                confidence=0.7,  # 情绪通道噪声大、感知暂缓 → 可靠度打折
                payload={"deviation": round(delta, 3), "baseline": round(self._mean, 3),
                         "direction": "above" if delta > 0 else "below"},
            )
            if self._cooled_down(world.now):
                return self._fire(event)
            # 超阈但冷却中 → 抑制（本应 fire 的事件也进遥测，全漏斗口径）
            self._suppress(event, "冷却抑制")
        return None


# ---------------------------------------------------------------------------
# 4. 待响应信号（领导/HR/家人等外部来件——关系/职业域，期望及时回应）
# ---------------------------------------------------------------------------

@dataclass
class IncomingSignal:
    """一条外部来件（领导/HR/家人消息、面试通知等）。

    confidence 刻意压低（识别未必可靠）——用于演示「重要但不确定」仍被重要性压倒。
    """

    label: str
    timestamp: datetime
    sender: str
    strength: float = 0.8
    confidence: float = 0.5   # 识别/转述未必可靠 → 高不确定，考验压倒逻辑


class IncomingSignalTrigger(Trigger):
    """外部来件到达 → 候选时刻。

    这类事件目标相关/利害高（关系·职业域），但识别置信度常不足；
    重要性压倒确保它们不因不确定而被延迟/淹没（重要必达）。
    """

    source = "incoming_signal"

    def __init__(self, signals: list[IncomingSignal], fire_window_minutes: int = 2) -> None:
        super().__init__(cooldown_minutes=0)
        self.signals = signals
        self.fire_window = timedelta(minutes=fire_window_minutes)
        self._fired: set[str] = set()

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        for sig in self.signals:
            key = f"{sig.label}@{sig.timestamp.isoformat()}"
            if key in self._fired:
                continue
            if sig.timestamp <= world.now < sig.timestamp + self.fire_window:
                self._fired.add(key)
                return self._fire(TriggerEvent(
                    source=self.source,
                    timestamp=world.now,
                    strength=sig.strength,
                    confidence=sig.confidence,
                    payload={"label": sig.label, "sender": sig.sender,
                             "category": "incoming"},
                ))
        return None


# ---------------------------------------------------------------------------
# 5. 环境/低优先级信号（促销、资讯、群消息、同事闲 ping——重要度谱的下半段）
# ---------------------------------------------------------------------------

@dataclass
class AmbientSignal:
    """一条环境/低优先级信号。

    relevance: 与用户生活域的绑定（0..1），驱动重要性——
    低（~0.1–0.25）= 不重要；中（~0.6 上下）= 模棱两可，检验压倒边界。
    """

    label: str
    timestamp: datetime
    relevance: float
    strength: float = 0.5
    confidence: float = 0.7
    urgent: bool = False


class AmbientSignalTrigger(Trigger):
    """环境/低优先级信号到达 → 候选时刻。

    重要度由 relevance 驱动：不重要的应被正常分级拦下（沉默/降级）；
    模棱两可的落在压倒阈值附近，用以检验管道规则的分界。
    """

    source = "ambient_signal"

    def __init__(self, signals: list[AmbientSignal], fire_window_minutes: int = 2) -> None:
        super().__init__(cooldown_minutes=0)
        self.signals = signals
        self.fire_window = timedelta(minutes=fire_window_minutes)
        self._fired: set[str] = set()

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        for sig in self.signals:
            key = f"{sig.label}@{sig.timestamp.isoformat()}"
            if key in self._fired:
                continue
            if sig.timestamp <= world.now < sig.timestamp + self.fire_window:
                self._fired.add(key)
                return self._fire(TriggerEvent(
                    source=self.source,
                    timestamp=world.now,
                    strength=sig.strength,
                    confidence=sig.confidence,
                    payload={"label": sig.label, "relevance": sig.relevance,
                             "urgent": sig.urgent, "category": "ambient"},
                ))
        return None


# ---------------------------------------------------------------------------
# 注册表：多源汇聚为候选时刻
# ---------------------------------------------------------------------------

class TriggerRegistry:
    """持有全部触发器，逐分钟轮询，汇聚候选时刻列表。"""

    def __init__(self, triggers: list[Trigger]) -> None:
        self.triggers = triggers

    def poll_all(self, world: WorldState) -> list[TriggerEvent]:
        events = []
        for t in self.triggers:
            ev = t.poll(world)
            if ev is not None:
                events.append(ev)
        return events

    def poll_all_detailed(self, world: WorldState) -> tuple[list[TriggerEvent], list[TriggerEvent]]:
        """轮询全部触发器，返回 (fired, suppressed)，并排空各 trigger 的 suppressed 列表。

        suppressed = 本应 fire 但被冷却等拦下的事件——全漏斗遥测的分子来源之一
        （抑制事件也记遥测，但不进校准）。
        """
        fired = self.poll_all(world)
        suppressed: list[TriggerEvent] = []
        for t in self.triggers:
            suppressed.extend(t.suppressed)
            t.suppressed.clear()
        return fired, suppressed
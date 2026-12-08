"""核心数据模型：触发事件 / 世界状态 / 候选时刻 / 决策 / 遥测记录。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class Action(str, Enum):
    """分级动作空间（延迟是一等动作，有期权价值）。"""

    SILENCE = "silence"      # 沉默
    DELAY = "delay"          # 延迟（排队等断点）
    DOWNGRADE = "downgrade"  # 降级（外围、可一瞥）
    PROBE = "probe"          # 试探（请求许可）
    SPEAK = "speak"          # 开口


ACTION_LABELS: dict[Action, str] = {
    Action.SILENCE: "沉默",
    Action.DELAY: "延迟",
    Action.DOWNGRADE: "降级",
    Action.PROBE: "试探",
    Action.SPEAK: "开口",
}

# 触发通道中文名（主通道前三，情绪降权为一路）
SOURCE_LABELS: dict[str, str] = {
    "explicit_intent": "显式意图",
    "schedule_breakpoint": "日程/任务断点",
    "rhythm_deviation": "作息偏移",
    "emotion_baseline": "情绪基线偏离",
    "incoming_signal": "待响应信号",
    "ambient_signal": "环境信号",
}


class TimeForm(str, Enum):
    """时间形态：决定「何时说」与延迟队列的过期窗口（形态化时机）。"""

    HARD_DEADLINE = "hard_deadline"            # 硬窗口：吃药/死线/炖汤——错过即失
    RESPONSE_EXPECTED = "response_expected"    # 期望回复：HR/领导/家人消息
    SOFT_TIMELY = "soft_timely"                # 软时效：领域事件（如 HF 新模型发布）
    PRECISE_MOMENT = "precise_moment"          # 精确卡点：定时抢票开售瞬间


@dataclass
class Importance:
    """重要性（用户相对、多维）。

    定义（design-decisions §五）：与用户生活域（健康/工作/关系/兴趣/目标）高度相关、
    错过有真实代价、且常带时间敏感的事件/信号/承诺。

    刻意不含「错过风险」维度——错过与否只有过了那个时间点才知道，无法事前预测，
    故不作为压倒闸门（详见决策日志 §五）。
    """

    goal_relevance: float    # 目标相关：与用户生活域的绑定强度
    stakes: float            # 利害：错过的真实代价
    time_sensitivity: float  # 时间敏感：时间 critical 程度
    time_form: TimeForm      # 时间形态

    @property
    def score(self) -> float:
        """综合重要性（手调权重先验，待遥测数据积累后个体化）。"""
        return max(0.0, min(1.0,
            0.40 * self.goal_relevance
            + 0.35 * self.stakes
            + 0.25 * self.time_sensitivity))


@dataclass
class TriggerEvent:
    """某个触发通道产出的原始事件。"""

    source: str                    # 通道名，见 SOURCE_LABELS
    timestamp: datetime
    strength: float                # 0..1 信号强度
    confidence: float = 1.0        # 0..1 信号可靠度（影响不确定性）
    payload: dict = field(default_factory=dict)
    is_breakpoint: bool = False    # 是否为「断点」事件（可触发延迟队列重评）


@dataclass
class WorldState:
    """某一分钟的现场快照（决策的上下文输入）。"""

    now: datetime
    focus: float = 0.3                          # 0..1 专注度，越高打断成本越高
    activity: float = 0.0                      # 0..1 当前活动水平（节律检测用）
    emotion: Optional[float] = None            # 当前帧情绪强度（合成流输入）
    user_messages: list[str] = field(default_factory=list)  # 本分钟收到的显式消息
    # 探针锚点（只存不决策）：前台进程名/锁屏状态＝元数据（可存）；窗口
    # 标题/消息内容＝内容字段（需授权，不入 WorldState）。judge 不消费这些
    # 字段——不改决策规则。
    foreground: Optional[str] = None           # 前台进程名（如 "Safari"）
    dwell_minutes: Optional[float] = None      # 当前前台应用已驻留分钟数
    locked: Optional[bool] = None             # 锁屏/屏保状态（None=未观察）


@dataclass
class CandidateMoment:
    """一次候选时刻 = 触发事件 + 当时的现场。"""

    event: TriggerEvent
    world: WorldState
    candidate_id: str = ""   # 首次遥测记录时惰性赋值；延迟→重评→过期共享同一条轨迹


@dataclass
class Decision:
    """judge 的分级输出（非二值）。"""

    action: Action
    score: float              # 净期望值（收益 − 打断成本），NEVA 骨架的粗估
    uncertainty: float        # 0..1 不确定性
    reason: str
    vetoed_by: Optional[str] = None   # 被哪个硬闸门否决
    reeval: bool = False              # 是否为延迟候选在断点处的重评
    importance_override: bool = False  # 是否由「重要性压倒」触发（重要必达，绕过延迟/过期/预算）
    reached_judge: bool = True        # False=judge 前被 veto（硬闸门/过期）；True=judge 已打分（含预算 veto）


@dataclass
class TelemetryRecord:
    """一条遥测记录：所有候选时刻都记（含考虑过没说的）。"""

    timestamp: str
    source: str
    source_label: str
    strength: float
    confidence: float
    action: str
    action_label: str
    score: Optional[float]    # None=veto 哨兵（reached_judge=False，不污染分布）
    uncertainty: Optional[float]
    reason: str
    vetoed_by: Optional[str]
    reeval: bool
    context: dict
    counterfactual: dict   # 反事实代理（24h 行为的启发式估计，非真值）
    candidate_id: str = ""
    reached_judge: bool = True
    stage: str = "judge"            # "judge" | "trigger_suppressed"
    importance: Optional[dict] = None   # 五键 dict；抑制记录为 None
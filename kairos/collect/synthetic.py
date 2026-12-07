"""合成数据：模拟「情绪平坦用户」的一天（摄像头/情绪感知暂缓，用合成流）。

生成内容：
- 情绪流：大部分时间平坦（基线 0.5、σ≈0.02 的噪声），偶发偏离尖峰；
- 活动流：典型办公节律 + 一段深夜加班（节律偏离素材）；
- 显式消息：两条用户主动求助/提醒；
- 日程：两个会议（结束即断点）+ 一个任务截止。
- 待响应信号：HR 面试通知 + 领导消息（重要但识别置信度不足，考验重要性压倒）。
- 环境/低优先级信号：促销・资讯・群消息（不重要）+ 同事询问・技术分享・行政通知（模棱两可，跨越压倒阈值）。

全部种子固定，可复现。
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime

from ..adaptive.triggers.channels import AmbientSignal, IncomingSignal, ScheduleItem


def mod(h: int, m: int = 0) -> int:
    """小时+分钟 → 当日分钟数。"""
    return h * 60 + m


@dataclass
class DayScript:
    """一天的合成剧本（分钟 → 取值）。"""

    start_minute: int = mod(8)        # 08:00
    end_minute: int = mod(22, 30)     # 22:30
    day: datetime = field(default_factory=lambda: datetime(2026, 12, 6))
    emotion: dict[int, float] = field(default_factory=dict)
    activity: dict[int, float] = field(default_factory=dict)
    messages: dict[int, list[str]] = field(default_factory=dict)
    schedule: list[ScheduleItem] = field(default_factory=list)
    incoming: list[IncomingSignal] = field(default_factory=list)
    ambient: list[AmbientSignal] = field(default_factory=list)

    def minute_to_datetime(self, minute: int) -> datetime:
        return self.day.replace(hour=minute // 60, minute=minute % 60)


def build_day(seed: int = 42) -> DayScript:
    rng = random.Random(seed)
    script = DayScript()

    # --- 情绪流：平坦用户（基线 0.5，σ=0.02），两处偶发偏离尖峰 ---
    for m in range(script.start_minute, script.end_minute + 1):
        script.emotion[m] = 0.5 + rng.gauss(0.0, 0.02)
    spikes = [
        (mod(13, 20), 0.30, 6),   # 午后一段情绪波动（压力样）
        (mod(19, 50), 0.28, 5),   # 晚间一段情绪波动（兴奋样）
    ]
    for m0, amp, dur in spikes:
        for i in range(dur):
            m = m0 + i
            if m in script.emotion:
                script.emotion[m] = min(1.0, script.emotion[m] + amp * rng.uniform(0.85, 1.0))

    # --- 活动流：办公节律 + 深夜加班尖峰 ---
    def base_activity(m: int) -> float:
        h = m // 60
        if h < 9:
            return 0.20
        if h < 12:
            return 0.50
        if h < 13:
            return 0.30           # 午饭低谷
        if h < 14:
            return 0.45
        if h < 18:
            return 0.50
        if h < 22:
            return 0.15           # 晚间低活动
        return 0.10
    for m in range(script.start_minute, script.end_minute + 1):
        a = base_activity(m) + rng.gauss(0.0, 0.03)
        if mod(22, 5) <= m <= mod(22, 25):
            a = 0.85 + rng.gauss(0.0, 0.02)   # 深夜加班 → 节律偏离
        script.activity[m] = max(0.0, min(1.0, a))

    # --- 显式消息 ---
    script.messages[mod(10, 15)] = ["kairos 帮我看看这个编译报错"]
    script.messages[mod(16, 30)] = ["提醒我明天上午交周报"]

    # --- 日程（结束/截止即断点）---
    d = script.day
    script.schedule = [
        ScheduleItem("周会", d.replace(hour=9), d.replace(hour=10), kind="meeting"),
        ScheduleItem("深度工作块", d.replace(hour=14), d.replace(hour=15), kind="meeting"),
        ScheduleItem("季度复盘截止", d.replace(hour=17), d.replace(hour=17), kind="deadline"),
        ScheduleItem("晚间阅读块", d.replace(hour=19, minute=30),
                     d.replace(hour=20, minute=30), kind="meeting"),
    ]

    # --- 待响应信号（外部来件：重要但识别置信度不足，考验重要性压倒）---
    script.incoming = [
        # HR 面试通知：置信度压到 0.35 → 不确定性越过延迟阈值，若无压倒会被延迟/淹没
        IncomingSignal("HR 面试通知", d.replace(hour=11, minute=30),
                       sender="HR", strength=0.80, confidence=0.35),
        IncomingSignal("领导消息", d.replace(hour=16, minute=0),
                       sender="领导", strength=0.85, confidence=0.55),
    ]

    # --- 环境/低优先级信号：检验重要度谱的分界（不重要 vs 模棱两可）---
    # relevance 驱动重要性；压倒阈值 0.60 附近即「模棱两可」区。
    script.ambient = [
        # 不重要（relevance 低 → 远低于阈值，应被正常分级拦下）
        AmbientSignal("双11促销推送", d.replace(hour=10, minute=40),
                      relevance=0.12, strength=0.40, confidence=0.80),
        AmbientSignal("普通资讯推送", d.replace(hour=12, minute=30),
                      relevance=0.18, strength=0.45, confidence=0.80),
        AmbientSignal("群闲聊消息", d.replace(hour=20, minute=10),
                      relevance=0.22, strength=0.50, confidence=0.75),
        # 模棱两可（relevance 跨越阈值：前两个不过线，最后一个刚过线）
        AmbientSignal("同事非紧急询问", d.replace(hour=14, minute=20),
                      relevance=0.58, strength=0.70, confidence=0.60),
        AmbientSignal("可选技术分享", d.replace(hour=16, minute=40),
                      relevance=0.63, strength=0.72, confidence=0.55),
        AmbientSignal("行政通知", d.replace(hour=19, minute=20),
                      relevance=0.68, strength=0.75, confidence=0.60),
    ]

    return script
"""Kairos —— 「何时开口」最小飞轮 testbed（触发 → 决策 → 遥测）。

设计基线见 docs/decisions/2026-12-06-design-decisions.md 第三节。
第一刀范围：多源触发 + 硬闸门/启发式 judge 分级决策 + JSONL 反事实遥测。
暂缓：摄像头/情绪感知（用合成流）、语音输出、生态前台、校准学习（先记数据）。
"""

__version__ = "0.1.0"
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

from ..models import Importance, TimeForm, TriggerEvent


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

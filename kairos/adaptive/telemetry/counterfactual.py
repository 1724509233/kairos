"""反事实代理：对「如果说了，用户 24h 内会如何反应」的启发式估计。"""

from __future__ import annotations

from ..models import CandidateMoment, Decision


def counterfactual_proxy(moment: CandidateMoment, decision: Decision) -> dict:
    """反事实代理：启发式估计「若开口，24h 内用户行为」。

    非真值、非学习产物——只是把 judge 的分数/不确定性翻译成一个
    可积累的预测字段，供未来与真实事后信号对照。
    """
    p_adopt = max(0.02, min(0.98, 0.5 + 0.6 * decision.score - 0.3 * decision.uncertainty))
    if p_adopt >= 0.6:
        predicted = "adopt"      # 预计会采纳/回应
    elif p_adopt >= 0.35:
        predicted = "ignore"     # 预计会无视
    else:
        predicted = "negative"   # 预计会引起反感
    return {
        "predicted_24h_response": predicted,
        "p_adopt_proxy": round(p_adopt, 3),
        "is_ground_truth": False,
        "note": "反事实代理（启发式估计，非真实 24h 行为）；校准学习暂缓，先积累数据",
    }

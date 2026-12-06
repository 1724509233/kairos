"""遥测层：JSONL 记录所有候选时刻（含考虑过没说的）+ 分数/不确定性 + 反事实代理。

设计要点（design-decisions §一.4）：
- 记所有候选时刻，包括被否决/沉默/延迟的——这是任何校准的前提；
- 分数与不确定性是非二值的；
- 反事实代理 = 对「如果说了，用户 24h 内会如何反应」的启发式估计，
  明确标注非真值（真值需要稀疏事后探针，属后续分歧实验，暂缓）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .models import (
    ACTION_LABELS,
    SOURCE_LABELS,
    CandidateMoment,
    Decision,
    TelemetryRecord,
    WorldState,
)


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


class JsonlTelemetry:
    """JSONL 追加式遥测记录器。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.count = 0
        self.records: list[TelemetryRecord] = []

    def record(self, moment: CandidateMoment, decision: Decision,
               world: WorldState) -> TelemetryRecord:
        ev = moment.event
        rec = TelemetryRecord(
            timestamp=world.now.isoformat(),
            source=ev.source,
            source_label=SOURCE_LABELS.get(ev.source, ev.source),
            strength=round(ev.strength, 3),
            confidence=ev.confidence,
            action=decision.action.value,
            action_label=ACTION_LABELS[decision.action],
            score=round(decision.score, 3),
            uncertainty=round(decision.uncertainty, 3),
            reason=decision.reason,
            vetoed_by=decision.vetoed_by,
            reeval=decision.reeval,
            context={
                "hour": world.now.hour,
                "minute": world.now.minute,
                "focus": round(world.focus, 2),
                "activity": round(world.activity, 2),
            },
            counterfactual=counterfactual_proxy(moment, decision),
        )
        self.records.append(rec)
        self.count += 1
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec.__dict__, ensure_ascii=False) + "\n")
        return rec
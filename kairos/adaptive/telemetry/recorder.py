"""遥测层：JSONL 记录所有候选时刻（含考虑过没说的）+ 分数/不确定性 + 反事实代理。

设计要点（design-decisions §一.4）：
- 记所有候选时刻，包括被否决/沉默/延迟的——这是任何校准的前提；
- 分数与不确定性是非二值的；
- 反事实代理 = 对「如果说了，用户 24h 内会如何反应」的启发式估计，
  明确标注非真值（真值需要稀疏事后探针，属后续分歧实验，暂缓）。
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from ..decision.importance import compute_importance
from ..models import (
    ACTION_LABELS,
    SOURCE_LABELS,
    CandidateMoment,
    Decision,
    TelemetryRecord,
    TriggerEvent,
    WorldState,
)
from .counterfactual import counterfactual_proxy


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
        # candidate_id 惰性赋值：延迟队列持有同一 moment 对象 → 重评/过期自然共享
        if not moment.candidate_id:
            moment.candidate_id = uuid.uuid4().hex[:12]
        imp = compute_importance(ev)
        reached = decision.reached_judge
        rec = TelemetryRecord(
            timestamp=world.now.isoformat(),
            source=ev.source,
            source_label=SOURCE_LABELS.get(ev.source, ev.source),
            strength=round(ev.strength, 3),
            confidence=ev.confidence,
            action=decision.action.value,
            action_label=ACTION_LABELS[decision.action],
            # veto 哨兵：judge 前被否决 → null（不用 -1 等魔法数，不污染分布）
            score=round(decision.score, 3) if reached else None,
            uncertainty=round(decision.uncertainty, 3) if reached else None,
            reason=decision.reason,
            vetoed_by=decision.vetoed_by,
            reeval=decision.reeval,
            context={
                "hour": world.now.hour,
                "minute": world.now.minute,
                "focus": round(world.focus, 2),
                "activity": round(world.activity, 2),
                # 探针锚点（只存不决策）：前台应用＋驻留＋锁屏（均为元数据；
                # 窗口标题/消息=内容字段需授权，不入遥测）
                "foreground": world.foreground,
                "dwell_minutes": (round(world.dwell_minutes, 1)
                                  if world.dwell_minutes is not None else None),
                "locked": world.locked,
                # 触发事件 payload 整体嵌套为子 dict（不摊平——rhythm 的
                # "hour" 等键会与 context 顶层撞键）：断点细节/日历上下文/
                # 节律偏离等采集上下文随遥测入库（probe/audit 的记忆锚点）
                "event": ev.payload,
            },
            counterfactual=counterfactual_proxy(moment, decision),
            candidate_id=moment.candidate_id,
            reached_judge=reached,
            stage="judge",
            importance={
                "goal_relevance": imp.goal_relevance,
                "stakes": imp.stakes,
                "time_sensitivity": imp.time_sensitivity,
                "score": imp.score,
                "time_form": imp.time_form.value,
            },
        )
        self.records.append(rec)
        self.count += 1
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec.__dict__, ensure_ascii=False) + "\n")
        return rec

    def record_suppressed(self, event: TriggerEvent, world: WorldState,
                          reason: str) -> TelemetryRecord:
        """触发层抑制记录（全漏斗口径）：本应 fire 但被冷却等拦下的事件。

        非 judge 候选（reached_judge=False），不进校准；candidate_id 照常赋值
        （独立 id——不赋在 TriggerEvent 上，与 judge 轨迹互不干扰）。
        """
        rec = TelemetryRecord(
            timestamp=world.now.isoformat(),
            source=event.source,
            source_label=SOURCE_LABELS.get(event.source, event.source),
            strength=round(event.strength, 3),
            confidence=event.confidence,
            action="trigger_suppressed",
            action_label="触发抑制",
            score=None,
            uncertainty=None,
            reason=reason,
            vetoed_by=None,
            reeval=False,
            context={
                "hour": world.now.hour,
                "minute": world.now.minute,
                "focus": round(world.focus, 2),
                "activity": round(world.activity, 2),
                "source": event.source,
                # 探针锚点（只存不决策）：与 record() 同口径
                "foreground": world.foreground,
                "dwell_minutes": (round(world.dwell_minutes, 1)
                                  if world.dwell_minutes is not None else None),
                "locked": world.locked,
                # 被抑制事件的 payload 整体嵌套（含 _suppress_reason 内部
                # 标记；不摊平避免与顶层 hour 等撞键）
                "event": event.payload,
            },
            counterfactual={},   # 未到 judge，无反事实可言
            candidate_id=uuid.uuid4().hex[:12],
            reached_judge=False,
            stage="trigger_suppressed",
            importance=None,
        )
        self.records.append(rec)
        self.count += 1
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec.__dict__, ensure_ascii=False) + "\n")
        return rec

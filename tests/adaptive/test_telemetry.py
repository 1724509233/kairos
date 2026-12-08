"""遥测 schema 补全单测（阶段 1 Task 1）。

钉住契约（docs/plans/2026-12-07-phase1-silent-foundation.md Task 1）：
1. 硬闸门 veto 记录：reached_judge=False，score/uncertainty 为 None（哨兵值）；
2. 预算 veto（judge 后）：reached_judge=True，保留数值分；
3. 过期 veto：reached_judge=False、reeval=True、score None；
4. 轨迹串联：DELAY 入队 → flush 重评，两条记录 candidate_id 相同且非空；
5. importance 五键齐全，score 与 Importance.score 一致；
6. record_suppressed：stage/action/score/importance 契约；连续两条 id 不同；
7. 抑制事件经 poll_all_detailed 能被取出（冷却场景）。
8. 探针锚点：record/record_suppressed 的 context 含 foreground+dwell_minutes
   ＋locked＋event（payload 整体嵌套不摊平；只存不决策；None 容错；
   judge 不消费——见 test_decision.py）。
"""
import json
from datetime import datetime

import pytest

from kairos.adaptive.decision import (
    DecisionEngine,
    FrequencyBudgetGate,
    Judge,
    QuietHoursGate,
    compute_importance,
)
from kairos.adaptive.models import Action, CandidateMoment, Decision, TriggerEvent, WorldState
from kairos.adaptive.telemetry import JsonlTelemetry
from kairos.adaptive.triggers import EmotionBaselineTrigger, RhythmDeviationTrigger, TriggerRegistry


@pytest.fixture
def tel(tmp_path):
    return JsonlTelemetry(tmp_path / "telemetry.jsonl")


def _world(hour=12, minute=0, focus=0.3, activity=0.5, emotion=None):
    return WorldState(now=datetime(2026, 12, 7, hour, minute),
                      focus=focus, activity=activity, emotion=emotion)


def _ev(source="rhythm_deviation", ts=None, strength=0.5, confidence=0.8, payload=None):
    return TriggerEvent(source=source,
                        timestamp=ts or datetime(2026, 12, 7, 12, 0),
                        strength=strength, confidence=confidence,
                        payload=payload if payload is not None else {})


# --- 桩 judge：钉住特定决策路径，不依赖手调参数的微妙平衡 ---

class _SpeakJudge(Judge):
    """恒 SPEAK（非压倒）：测 judge 之后的预算 veto 路径。"""

    def judge(self, moment, world, age_minutes=0.0, at_breakpoint=False):
        return Decision(Action.SPEAK, 0.70, 0.20, "桩：开口")


class _DelayJudge(Judge):
    """恒 DELAY：入队后测过期重评。"""

    def judge(self, moment, world, age_minutes=0.0, at_breakpoint=False):
        return Decision(Action.DELAY, 0.30, 0.60, "桩：延迟")


class _SeqJudge(Judge):
    """首次 DELAY（入队），断点重评给 PROBE：测轨迹串联。"""

    def __init__(self):
        self.calls = 0

    def judge(self, moment, world, age_minutes=0.0, at_breakpoint=False):
        self.calls += 1
        if self.calls == 1:
            return Decision(Action.DELAY, 0.30, 0.60, "桩：延迟")
        return Decision(Action.PROBE, 0.50, 0.30, "桩：重评试探")


# --- 1. 硬闸门 veto：哨兵值 ---

def test_hard_gate_veto_record_has_null_sentinel(tel):
    engine = DecisionEngine(gates=[QuietHoursGate()], budget=FrequencyBudgetGate())
    world = _world(hour=23)  # 安静时段
    m = CandidateMoment(event=_ev("explicit_intent", ts=world.now,
                                  strength=1.0, confidence=1.0,
                                  payload={"message": "帮我看", "urgent": False}),
                        world=world)
    decision = engine.process(m, world)
    assert decision.vetoed_by == "quiet_hours"
    rec = tel.record(m, decision, world)
    assert rec.reached_judge is False      # judge 前被 veto
    assert rec.score is None              # 哨兵值：不污染分布
    assert rec.uncertainty is None
    assert rec.stage == "judge"
    assert rec.vetoed_by == "quiet_hours"


# --- 2. 预算 veto（judge 后）：保留数值分 ---

def test_budget_veto_keeps_numeric_score(tel):
    engine = DecisionEngine(gates=[], judge=_SpeakJudge(),
                            budget=FrequencyBudgetGate(max_spokes_per_day=0))
    world = _world()
    m = CandidateMoment(event=_ev(), world=world)
    decision = engine.process(m, world)
    assert decision.vetoed_by == "frequency_budget"
    rec = tel.record(m, decision, world)
    assert rec.reached_judge is True      # judge 已打分 → 保留数值
    assert rec.score == 0.70
    assert rec.uncertainty == 0.20


# --- 3. 过期 veto：reached_judge=False + reeval=True ---

def test_expiry_veto_marks_reeval_and_null(tel):
    engine = DecisionEngine(gates=[], judge=_DelayJudge(),
                            budget=FrequencyBudgetGate())
    t0 = _world(hour=12)
    m = CandidateMoment(event=_ev(ts=t0.now), world=t0)
    engine.process(m, t0)
    assert engine.delayed_queue           # 已入延迟队列
    t1 = _world(hour=13)                  # 60 分钟后 > SOFT_TIMELY 45 分钟过期窗
    results = engine.flush_delayed(t1)
    assert len(results) == 1
    moment, decision = results[0]
    assert decision.vetoed_by == "expiry"
    rec = tel.record(moment, decision, t1)
    assert rec.reached_judge is False
    assert rec.reeval is True
    assert rec.score is None
    assert rec.uncertainty is None


# --- 4. 轨迹串联：延迟 → 重评共享 candidate_id ---

def test_delay_then_reeval_share_candidate_id(tel):
    engine = DecisionEngine(gates=[], judge=_SeqJudge(),
                            budget=FrequencyBudgetGate())
    t0 = _world(hour=12)
    m = CandidateMoment(event=_ev(ts=t0.now), world=t0)
    d1 = engine.process(m, t0)
    assert d1.action == Action.DELAY
    rec1 = tel.record(m, d1, t0)
    assert rec1.candidate_id              # 首次记录惰性赋值，非空
    assert m.candidate_id == rec1.candidate_id  # 赋在 moment 上 → 重评共享
    t1 = _world(hour=12, minute=5)        # 5 分钟后，未过期
    results = engine.flush_delayed(t1)
    assert len(results) == 1
    moment, d2 = results[0]
    assert moment is m                    # 延迟队列持有同一对象
    rec2 = tel.record(moment, d2, t1)
    assert rec2.candidate_id == rec1.candidate_id  # 同一条轨迹
    assert rec1.action == "delay" and rec2.action == "probe"
    assert rec2.reeval is True   # 普通重评也标 reeval（一致性修复钉住）


# --- 5. importance 五键 dict ---

def test_importance_dict_five_keys(tel):
    world = _world()
    ev = _ev("incoming_signal", strength=0.8, confidence=0.5,
             payload={"category": "incoming"})
    m = CandidateMoment(event=ev, world=world)
    decision = Decision(Action.PROBE, 0.40, 0.30, "桩")
    rec = tel.record(m, decision, world)
    imp = compute_importance(ev)
    assert set(rec.importance) == {"goal_relevance", "stakes",
                                   "time_sensitivity", "score", "time_form"}
    assert rec.importance["score"] == imp.score          # 与 Importance.score 一致
    assert rec.importance["time_form"] == imp.time_form.value


# --- 6. record_suppressed 契约 ---

def test_record_suppressed_contract(tel):
    world = _world(hour=14, minute=30, focus=0.9, activity=0.2)
    ev = _ev("rhythm_deviation", ts=world.now,
             payload={"hour": 14, "deviation": 0.4})
    rec = tel.record_suppressed(ev, world, "冷却抑制")
    assert rec.stage == "trigger_suppressed"
    assert rec.action == "trigger_suppressed"
    assert rec.action_label == "触发抑制"
    assert rec.reached_judge is False    # 非 judge 候选
    assert rec.score is None
    assert rec.uncertainty is None
    assert rec.importance is None
    assert rec.vetoed_by is None
    assert rec.reason == "冷却抑制"
    assert rec.candidate_id              # 照常赋值
    ctx = rec.context
    assert ctx["hour"] == 14 and ctx["minute"] == 30
    assert ctx["focus"] == 0.9 and ctx["activity"] == 0.2
    assert ctx["source"] == "rhythm_deviation"
    # 连续两条抑制记录 id 不同（各自独立轨迹）
    rec2 = tel.record_suppressed(_ev("rhythm_deviation", ts=world.now),
                                 world, "冷却抑制")
    assert rec2.candidate_id != rec.candidate_id
    # JSONL 落盘行数与记录数一致
    assert tel.count == 2
    lines = tel.path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2


# --- 7. poll_all_detailed 取出抑制事件（冷却场景）---

def test_poll_all_detailed_collects_cooldown_suppression():
    trig = RhythmDeviationTrigger()      # 冷却 60 分钟
    registry = TriggerRegistry([trig])
    # 22:00 基线 0.10，activity 0.9 → 偏离 0.8 ≥ 0.35 → 首次 fire
    w1 = _world(hour=22, minute=0, activity=0.9)
    fired, suppressed = registry.poll_all_detailed(w1)
    assert len(fired) == 1 and not suppressed
    assert "_suppress_reason" not in fired[0].payload
    # 22:10 偏离仍超阈但冷却未过 → 抑制（本应 fire 的事件被收集）
    w2 = _world(hour=22, minute=10, activity=0.9)
    fired, suppressed = registry.poll_all_detailed(w2)
    assert not fired
    assert len(suppressed) == 1
    assert suppressed[0].payload["_suppress_reason"] == "冷却抑制"
    # suppressed 列表被排空：下一次轮询不再重复取出
    w3 = _world(hour=22, minute=20, activity=0.12)
    fired, suppressed = registry.poll_all_detailed(w3)
    assert not fired and not suppressed


def test_poll_all_stays_compatible():
    """poll_all 兼容：只返回 fired，抑制事件不进返回值。"""
    registry = TriggerRegistry([RhythmDeviationTrigger()])
    w1 = _world(hour=22, minute=0, activity=0.9)
    assert len(registry.poll_all(w1)) == 1
    w2 = _world(hour=22, minute=10, activity=0.9)
    assert registry.poll_all(w2) == []   # 冷却中 → 无 fire（抑制走 suppressed 列表）


def test_emotion_cooldown_suppression():
    """情绪通道同样收集冷却抑制（契约：Rhythm/Emotion 两处）。"""
    trig = EmotionBaselineTrigger(alpha=0.05, warmup_samples=5)
    registry = TriggerRegistry([trig])
    for i in range(6):                   # 预热期：喂平坦情绪
        trig.poll(_world(hour=10, minute=i, emotion=0.5))
    wf = _world(hour=10, minute=10, emotion=0.9)   # 跳变超阈 → fire
    fired, suppressed = registry.poll_all_detailed(wf)
    assert len(fired) == 1 and not suppressed
    ws = _world(hour=10, minute=15, emotion=0.1)   # 再跳变但冷却（45 分钟）未过
    fired, suppressed = registry.poll_all_detailed(ws)
    assert not fired and len(suppressed) == 1
    assert suppressed[0].payload["_suppress_reason"] == "冷却抑制"


# --- 8. 探针锚点：context 含 foreground+dwell_minutes（只存不决策） ---

def test_record_context_includes_foreground_and_dwell(tel):
    world = _world()
    world.foreground = "TestApp"
    world.dwell_minutes = 12.34
    m = CandidateMoment(event=_ev(), world=world)
    rec = tel.record(m, Decision(Action.PROBE, 0.40, 0.30, "桩"), world)
    assert rec.context["foreground"] == "TestApp"
    assert rec.context["dwell_minutes"] == 12.3   # round 1 位小数
    # 落盘行同样携带（探针/审计读 telemetry.jsonl）
    line = json.loads(tel.path.read_text(encoding="utf-8").splitlines()[0])
    assert line["context"]["foreground"] == "TestApp"
    assert line["context"]["dwell_minutes"] == 12.3
    # 向后兼容：未设 foreground/dwell 的 WorldState → context 里为 None
    w2 = _world()
    rec2 = tel.record(CandidateMoment(event=_ev(), world=w2),
                      Decision(Action.PROBE, 0.40, 0.30, "桩"), w2)
    assert rec2.context["foreground"] is None
    assert rec2.context["dwell_minutes"] is None


def test_record_suppressed_context_includes_foreground_and_dwell(tel):
    world = _world(hour=14)
    world.foreground = "TestApp"
    world.dwell_minutes = 3.0
    rec = tel.record_suppressed(_ev("rhythm_deviation", ts=world.now),
                                world, "冷却抑制")
    assert rec.context["foreground"] == "TestApp"
    assert rec.context["dwell_minutes"] == 3.0
    # None 容错：未设字段 → None
    w2 = _world(hour=15)
    rec2 = tel.record_suppressed(_ev("rhythm_deviation", ts=w2.now), w2, "冷却抑制")
    assert rec2.context["foreground"] is None
    assert rec2.context["dwell_minutes"] is None


def test_record_context_includes_locked_and_event_payload(tel):
    """context 含 locked＋event：payload 整体嵌套成子 dict（不摊平——
    rhythm payload 的 "hour" 若摊平会与 context 顶层 "hour" 撞键）。"""
    world = _world()  # hour=12
    world.locked = True
    payload = {"hour": 22, "deviation": 0.4, "baseline": 0.1}  # 节律偏离样式
    m = CandidateMoment(event=_ev("rhythm_deviation", payload=payload), world=world)
    rec = tel.record(m, Decision(Action.PROBE, 0.40, 0.30, "桩"), world)
    assert rec.context["locked"] is True
    assert rec.context["event"] == payload        # 整个 payload 嵌套，键齐
    assert rec.context["event"]["hour"] == 22     # payload 的 hour 在 event 内
    assert rec.context["hour"] == 12              # 顶层 hour 未被撞掉（嵌套理由）
    # 落盘行同样携带（探针/审计读 telemetry.jsonl）
    line = json.loads(tel.path.read_text(encoding="utf-8").splitlines()[0])
    assert line["context"]["locked"] is True
    assert line["context"]["event"] == payload


def test_record_suppressed_context_includes_locked_and_event(tel):
    world = _world(hour=14)
    world.locked = False
    payload = {"kind": "task_breakpoint", "prev_app": "code.exe",
               "new_app": "chrome.exe", "detail": "code.exe → chrome.exe（驻留 14 分钟）",
               "_suppress_reason": "冷却抑制"}
    rec = tel.record_suppressed(_ev("schedule_breakpoint", ts=world.now,
                                    payload=payload),
                                world, "冷却抑制")
    assert rec.context["locked"] is False
    assert rec.context["event"] == payload        # 含内部标记，整体嵌套
    # None 容错：未设 locked → None；空 payload → 嵌套空 dict
    w2 = _world(hour=15)
    rec2 = tel.record_suppressed(_ev("rhythm_deviation", ts=w2.now), w2, "冷却抑制")
    assert rec2.context["locked"] is None
    assert rec2.context["event"] == {}
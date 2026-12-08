"""接线单测：Judge 从 Calibrator 读参（Task 3）＋ judge 不消费探针锚点。"""
from datetime import datetime

from kairos.adaptive.calibration import Calibrator
from kairos.adaptive.decision import Judge
from kairos.adaptive.models import Action, CandidateMoment, TriggerEvent, WorldState


def _moment(source="incoming_signal", conf=0.35, strength=0.8):
    ev = TriggerEvent(source=source, timestamp=datetime(2026, 12, 6, 12, 0),
                      strength=strength, confidence=conf,
                      payload={"category": "incoming"})
    w = WorldState(now=datetime(2026, 12, 6, 12, 0), focus=0.3)
    return CandidateMoment(event=ev, world=w)


def test_judge_uses_calibrator_threshold():
    # 阈值抬到 0.99 → 重要候选（imp≈0.80）不再压倒 → 不走压倒式开口
    cal = Calibrator({"incoming_signal": 0.8}, 0.60)
    cal.override_threshold = 0.99
    j = Judge(calibrator=cal)
    m = _moment()
    d = j.judge(m, m.world)
    assert not d.importance_override  # 用的是 calibrator 的 0.99，非先验 0.60


def test_judge_without_calibrator_uses_priors():
    j = Judge()  # 无 calibrator → 回退先验，行为同现状
    m = _moment()
    d = j.judge(m, m.world)
    assert d.importance_override  # incoming（imp≈0.80 ≥ 先验阈值 0.60）仍压倒


def test_judge_uses_calibrator_weights():
    # 非压倒事件（会议 imp≈0.455 < 0.60）：通道权重影响 benefit→score。
    # 钉住 weights 路径——否则 judge 可能悄悄无视 calibrator 的权重（半盲）。
    ev = TriggerEvent(source="schedule_breakpoint", timestamp=datetime(2026, 12, 6, 10, 0),
                      strength=0.8, confidence=0.95,
                      payload={"label": "周会", "kind": "meeting", "urgent": False})
    w = WorldState(now=datetime(2026, 12, 6, 10, 0), focus=0.3)
    m = CandidateMoment(event=ev, world=w)
    d_low = Judge(calibrator=Calibrator({"schedule_breakpoint": 0.1}, 0.60)).judge(m, w)
    d_high = Judge(calibrator=Calibrator({"schedule_breakpoint": 0.85}, 0.60)).judge(m, w)
    assert not d_low.importance_override          # 会议非压倒
    assert d_low.score != d_high.score           # 权重不同 → score 不同（weights 路径被走到）


def test_judge_ignores_foreground_and_dwell():
    """红线钉住「只存不改规则」：foreground/dwell_minutes 只是探针锚点——
    同一 CandidateMoment，WorldState 设不设这两字段，judge 输出必须完全一致。"""
    ev = TriggerEvent(source="schedule_breakpoint", timestamp=datetime(2026, 12, 6, 10, 0),
                      strength=0.8, confidence=0.9,
                      payload={"kind": "task_breakpoint", "prev_app": "a", "new_app": "b"})
    w_plain = WorldState(now=datetime(2026, 12, 6, 10, 0), focus=0.3)
    w_anchor = WorldState(now=datetime(2026, 12, 6, 10, 0), focus=0.3,
                          foreground="TestApp", dwell_minutes=15.0)
    j = Judge()
    d_plain = j.judge(CandidateMoment(event=ev, world=w_plain), w_plain)
    d_anchor = j.judge(CandidateMoment(event=ev, world=w_anchor), w_anchor)
    assert d_plain == d_anchor   # action/score/uncertainty/reason 全同


def test_judge_ignores_locked():
    """红线钉住「只存不改规则」：locked 只是探针锚点——同一 CandidateMoment，
    WorldState 设不设 locked，judge 输出必须完全一致（event payload 挂在
    moment 上，judge 对其的消费维持既有规则，本次未新增任何消费）。"""
    ev = TriggerEvent(source="schedule_breakpoint", timestamp=datetime(2026, 12, 6, 10, 0),
                      strength=0.8, confidence=0.9,
                      payload={"kind": "task_breakpoint", "prev_app": "a", "new_app": "b"})
    w_plain = WorldState(now=datetime(2026, 12, 6, 10, 0), focus=0.3)
    w_locked = WorldState(now=datetime(2026, 12, 6, 10, 0), focus=0.3, locked=True)
    j = Judge()
    d_plain = j.judge(CandidateMoment(event=ev, world=w_plain), w_plain)
    d_locked = j.judge(CandidateMoment(event=ev, world=w_locked), w_locked)
    assert d_plain == d_locked   # action/score/uncertainty/reason 全同
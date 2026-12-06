"""接线单测：Judge 从 Calibrator 读参（Task 3）。"""
from datetime import datetime

from src.calibration import Calibrator
from src.decision import Judge
from src.models import Action, CandidateMoment, TriggerEvent, WorldState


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
"""校准环单测：Calibrator（Task 1）+ SyntheticFeedbackSource（Task 2）。"""
from datetime import datetime

from kairos.adaptive.calibration import Calibrator, FeedbackSignal, SyntheticFeedbackSource
from kairos.adaptive.models import TriggerEvent

PRIORS = {"explicit_intent": 1.0, "incoming_signal": 0.8, "ambient_signal": 0.45}


def test_cold_start_update_is_noop():
    c = Calibrator(dict(PRIORS), 0.60)
    c.update()  # 零反馈
    assert c.source_weights == PRIORS and c.override_threshold == 0.60


def test_helpful_channel_weight_rises():
    c = Calibrator(dict(PRIORS), 0.60)
    for _ in range(10):
        c.observe(FeedbackSignal("incoming_signal", was_spoken=True, truly_important=True))
    c.update()
    assert c.source_weights["incoming_signal"] > PRIORS["incoming_signal"]


def test_over_spoken_channel_weight_falls():
    c = Calibrator(dict(PRIORS), 0.60)
    for _ in range(10):
        c.observe(FeedbackSignal("ambient_signal", was_spoken=True, truly_important=False))
    c.update()
    assert c.source_weights["ambient_signal"] < PRIORS["ambient_signal"]


def test_params_stay_clamped():
    c = Calibrator(dict(PRIORS), 0.60, eta_w=0.5, eta_theta=0.5)
    for _ in range(50):
        c.observe(FeedbackSignal("incoming_signal", True, True))
        c.observe(FeedbackSignal("ambient_signal", True, False))
        c.update()
    assert all(0.1 <= w <= 1.0 for w in c.source_weights.values())
    assert 0.3 <= c.override_threshold <= 0.85


def test_zero_speak_channel_keeps_prior():
    c = Calibrator(dict(PRIORS), 0.60)
    c.observe(FeedbackSignal("explicit_intent", was_spoken=False, truly_important=True))
    c.update()
    assert c.source_weights["explicit_intent"] == PRIORS["explicit_intent"]  # 无开口→不更新


# --- Task 2: SyntheticFeedbackSource（合成反馈源）---

def _ev(source, **payload):
    return TriggerEvent(source=source, timestamp=datetime(2026, 12, 6, 12, 0),
                        strength=0.8, confidence=0.8, payload=payload)


def test_deadline_is_truly_important():
    s = SyntheticFeedbackSource()
    assert s.true_importance(_ev("schedule_breakpoint", kind="deadline")) >= 0.5


def test_promo_is_not_truly_important():
    s = SyntheticFeedbackSource()
    assert s.true_importance(_ev("ambient_signal", relevance=0.12)) < 0.5


def test_true_importance_boundary_inclusive():
    s = SyntheticFeedbackSource()
    ev = _ev("ambient_signal", relevance=0.5)
    assert s.true_importance(ev) == 0.5
    assert s.feedback(ev, was_spoken=True).truly_important is True  # >=0.5 取真


def test_feedback_labels_over_and_miss():
    s = SyntheticFeedbackSource()
    imp = _ev("schedule_breakpoint", kind="deadline")     # 真重要
    promo = _ev("ambient_signal", relevance=0.12)        # 真不重要
    assert s.feedback(imp, was_spoken=False).truly_important is True   # 漏说
    assert s.feedback(promo, was_spoken=True).truly_important is False # 过说


def test_vetoed_candidate_returns_no_feedback():
    s = SyntheticFeedbackSource()
    imp = _ev("schedule_breakpoint", kind="deadline")
    # 被 veto（未到 judge）→ 无反馈（None），demo 据此不 observe → 不算漏说
    assert s.feedback(imp, was_spoken=False, reached_judge=False) is None
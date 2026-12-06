"""校准核心单测：Calibrator 有界在线更新（Task 1）。"""
from src.calibration import Calibrator, FeedbackSignal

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
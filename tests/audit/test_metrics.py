"""指标最小集 3 单测（阶段 1 Task 5）。

钉住契约（docs/plans/2026-12-07-phase1-silent-foundation.md Task 5 / Review Focus）：
1. 完整率：emitted=0 → None；重评行（同 candidate_id 轨迹附加行）不重复计分子；
2. veto 轨迹：DELAY 且 reached_judge 的候选须有后续 reeval/expiry 记录，断链检出；
3. 剧场指数：0 消费 → 1.0，全消费 → 0.0，total=0 → None；
4. 复发率：窗口内/外、无修正 → None；
5. composite：任一 None → None。
"""
from datetime import datetime, timedelta

import pytest

from kairos.audit.metrics import (
    composite_metric,
    completeness_rate,
    correction_rate,
    probe_response_rate,
    recurrence_rate,
    theater_index,
    veto_trajectory,
)


def _rec(cid, *, stage="judge", action="speak", reached=True, reeval=False,
         vetoed_by=None, ts="2026-12-07T10:00:00", source="ambient_signal",
         source_label="环境信号", score=0.5, confidence=0.8, importance=None):
    """桩遥测记录（dict，与 TelemetryRecord 序列化形状一致）。"""
    return {
        "timestamp": ts, "source": source, "source_label": source_label,
        "strength": 0.5, "confidence": confidence, "action": action,
        "action_label": action, "score": score, "uncertainty": 0.2,
        "reason": "桩", "vetoed_by": vetoed_by, "reeval": reeval,
        "context": {"hour": 10}, "counterfactual": {},
        "candidate_id": cid, "reached_judge": reached, "stage": stage,
        "importance": importance,
    }


# ---------------------------------------------------------------- 完整率

def test_completeness_zero_emitted_returns_none():
    """emitted=0 → None（无数据不记 1.0）。"""
    assert completeness_rate(0, []) is None
    assert completeness_rate(0, [_rec("a")]) is None


def test_completeness_full_funnel_and_reeval_not_double_counted():
    """全漏斗口径：分子＝唯一 judge id＋抑制行；重评行不重复计。"""
    records = [
        _rec("aaa", action="delay"),                       # 轨迹第 1 行
        _rec("aaa", action="speak", reeval=True),         # 重评行（同 id，不重复计）
        _rec("bbb"),                                       # 另一候选
        _rec("ccc", stage="trigger_suppressed", action="trigger_suppressed"),
    ]
    # 分子＝唯一 judge id {aaa, bbb} ＋ 抑制 1 ＝ 3；分母 4 → 0.75
    assert completeness_rate(4, records) == 0.75
    # 重评行再多也不重复计分子
    records.append(_rec("aaa", action="silence", reeval=True))
    assert completeness_rate(4, records) == 0.75


def test_completeness_all_recorded():
    records = [_rec("a"), _rec("b", stage="trigger_suppressed")]
    assert completeness_rate(2, records) == 1.0


# ---------------------------------------------------------------- veto 轨迹

def test_veto_trajectory_empty_is_trivially_complete():
    rate, broken = veto_trajectory([])
    assert rate == 1.0 and broken == []


def test_veto_trajectory_complete_with_reeval():
    records = [
        _rec("a", action="delay"),
        _rec("a", action="speak", reeval=True),
    ]
    rate, broken = veto_trajectory(records)
    assert rate == 1.0 and broken == []


def test_veto_trajectory_complete_with_expiry():
    """过期 veto：reeval=True＋vetoed_by="expiry"（reached_judge=False）也算闭合。"""
    records = [
        _rec("a", action="delay"),
        _rec("a", action="silence", reeval=True, reached=False,
             vetoed_by="expiry", score=None),
    ]
    rate, broken = veto_trajectory(records)
    assert rate == 1.0 and broken == []


def test_veto_trajectory_broken_detected():
    """延迟后有后续记录但均非 reeval/expiry → 断链检出。"""
    records = [
        _rec("a", action="delay"),
        _rec("a", action="speak"),          # 后续但非 reeval/expiry → 断链
    ]
    rate, broken = veto_trajectory(records)
    assert broken == ["a"]
    assert rate == 0.0


def test_veto_trajectory_open_not_penalized():
    """延迟记录是最后一条 → 可能仍在队列（open），不计断链。"""
    records = [_rec("a", action="delay")]
    rate, broken = veto_trajectory(records)
    assert broken == [] and rate == 1.0


def test_veto_trajectory_ignores_unreached_delay():
    """只看 DELAY 且 reached_judge 的候选。"""
    records = [_rec("a", action="delay", reached=False)]
    rate, broken = veto_trajectory(records)
    assert rate == 1.0 and broken == []


# ---------------------------------------------------------------- 剧场指数

def test_theater_index_edges():
    """两端＋零数据：0 消费→1.0，全消费→0.0，total=0→None。"""
    assert theater_index(0, 0) is None
    assert theater_index(4, 0) == 1.0
    assert theater_index(4, 4) == 0.0
    assert theater_index(4, 1) == 0.75


# ---------------------------------------------------------------- 修正率

def test_correction_rate():
    assert correction_rate(3, 0) is None
    assert correction_rate(2, 4) == 0.5


# ---------------------------------------------------------------- 复发率

def _corr(cid, ts):
    """桩修正条目（无显式签名字段 → 按 candidate_id 查记录取签名）。"""
    return {"candidate_id": cid, "verdict": "unimportant", "note": "", "ts": ts}


def test_recurrence_no_corrections_returns_none():
    assert recurrence_rate([], [_rec("a")]) is None


def test_recurrence_within_window():
    """修正签名在窗口内再现 → 复发。"""
    t0 = "2026-12-01T10:00:00"
    corrections = [_corr("a", t0)]
    records = [
        _rec("a", ts=t0),                                   # 修正自身记录（不算）
        _rec("a", ts="2026-12-03T10:00:00"),               # 窗口内再现 → 复发
    ]
    assert recurrence_rate(corrections, records) == 1.0


def test_recurrence_outside_window():
    t0 = "2026-12-01T10:00:00"
    corrections = [_corr("a", t0)]
    records = [
        _rec("a", ts=t0),
        _rec("a", ts="2026-12-10T10:00:01"),               # > 7 天 → 窗外
    ]
    assert recurrence_rate(corrections, records) == 0.0


def test_recurrence_window_boundary_inclusive():
    """窗口右端点（恰好 +7 天）计入复发。"""
    t0 = datetime(2026, 12, 1, 10, 0, 0)
    horizon = (t0 + timedelta(days=7)).isoformat()
    corrections = [_corr("a", t0.isoformat())]
    records = [_rec("a", ts=horizon)]
    assert recurrence_rate(corrections, records) == 1.0


def test_recurrence_own_record_only_is_not_recurrence():
    corrections = [_corr("a", "2026-12-05T10:00:00")]
    records = [_rec("a", ts="2026-12-05T10:00:00")]
    assert recurrence_rate(corrections, records) == 0.0


def test_recurrence_unknown_signature_not_recurred():
    """修正指向的记录不存在且无显式签名 → 无法判定，计为未复发（仍在分母）。"""
    corrections = [_corr("zzz", "2026-12-05T10:00:00")]
    records = [_rec("a")]
    assert recurrence_rate(corrections, records) == 0.0


def test_recurrence_explicit_signature_keys():
    """修正自带 source/label 键时优先于记录查询。"""
    corrections = [{
        "candidate_id": "x", "verdict": "unimportant", "note": "",
        "ts": "2026-12-01T10:00:00",
        "source": "rhythm_deviation", "label": "节律偏离",
    }]
    records = [
        _rec("x", ts="2026-12-01T10:00:00", source="rhythm_deviation",
             source_label="节律偏离"),
        _rec("y", ts="2026-12-02T10:00:00", source="rhythm_deviation",
             source_label="节律偏离"),
    ]
    assert recurrence_rate(corrections, records) == 1.0


# ---------------------------------------------------------------- composite

def test_composite_any_none_returns_none():
    assert composite_metric(None, 0.5) is None
    assert composite_metric(0.5, None) is None
    assert composite_metric(0.5, 0.4) == 0.2


# ---------------------------------------------------------------- 探针应答率（G9）

def test_probe_response_rate():
    """已答/已问；无探针行 → None（无数据不记 0/1，与剧场指数同口径）。"""
    assert probe_response_rate([]) is None
    # 缺 candidate_id/probe_type 的行不计
    assert probe_response_rate([{"answer": "x"}, {"candidate_id": "a"}]) is None
    lines = [
        {"candidate_id": "a", "probe_type": "A", "answer": None},
        {"candidate_id": "a", "probe_type": "B", "answer": "值得知晓"},
        {"candidate_id": "b", "probe_type": "A", "answer": "能接受"},
    ]
    assert probe_response_rate(lines) == pytest.approx(2 / 3)
    # 去重取最新状态：同 (cid,type) 后行已答 → 该问计入已答（分母不重复计）
    lines.append({"candidate_id": "a", "probe_type": "A", "answer": "能接受"})
    assert probe_response_rate(lines) == pytest.approx(1.0)
    # 新挂起问题 → 3/4
    lines.append({"candidate_id": "c", "probe_type": "A", "answer": None})
    assert probe_response_rate(lines) == pytest.approx(3 / 4)
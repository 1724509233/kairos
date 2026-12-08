"""审计面 v0 单测（阶段 1 Task 5）。

钉住契约（docs/plans/2026-12-07-phase1-silent-foundation.md Task 5）：
1. 分诊归属：低置信/score 距分级阈值 ±0.05/importance 距 0.60 ±0.05/先验冲突
   入必看；veto 全入 vetoed；抽查按日期确定性抽样；
2. digest 含「今日被压 N 条」＋指标区＋解释；空数据不崩溃；
3. mark 即时落盘＋结构上不持有 Calibrator（不喂校准环）；
4. gate_proposals 只对 veto×important 修正出提案；
5. reviewed_ids 随 mark 增长（剧场指数消费者闭环）。
"""
import json
from datetime import datetime
from pathlib import Path

import pytest

from kairos.audit import AuditSurface, Correction, main
from kairos.priors import PriorEntry


def _rec(cid, *, ts="2026-12-06T10:00:00", source="ambient_signal",
         source_label="环境信号", action="speak", action_label="开口",
         confidence=0.9, score=0.7, importance_score=0.4,
         vetoed_by=None, reached=True, reeval=False, stage="judge",
         hour=10):
    """桩遥测记录（dict，与 TelemetryRecord 序列化形状一致）。"""
    return {
        "timestamp": ts, "source": source, "source_label": source_label,
        "strength": 0.5, "confidence": confidence, "action": action,
        "action_label": action_label, "score": score, "uncertainty": 0.2,
        "reason": "桩", "vetoed_by": vetoed_by, "reeval": reeval,
        "context": {"hour": hour, "minute": 0, "focus": 0.3, "activity": 0.5},
        "counterfactual": {}, "candidate_id": cid, "reached_judge": reached,
        "stage": stage,
        "importance": None if importance_score is None else {
            "goal_relevance": 0.4, "stakes": 0.3, "time_sensitivity": 0.3,
            "score": importance_score, "time_form": "soft_timely"},
    }


@pytest.fixture
def corr_path(tmp_path):
    return tmp_path / "corrections.jsonl"


def _surface(records, corr_path, priors=None, now=None, probe_records=None):
    return AuditSurface(records, corr_path, priors=priors,
                        now=now or datetime(2026, 12, 7),
                        probe_records=probe_records)


# ---------------------------------------------------------------- 分诊

def test_triage_low_confidence_must_see(corr_path):
    s = _surface([_rec("low", confidence=0.4)], corr_path)
    t = s.triage()
    assert [r["candidate_id"] for r in t["must_see"]] == ["low"]
    assert any("置信" in why for why in t["must_see"][0]["reasons"])
    assert t["vetoed"] == []


def test_triage_score_near_tier_threshold_must_see(corr_path):
    """score 距分级阈值（0.55/0.35/0.12）±0.05 → 必看。"""
    s = _surface([_rec("edge", score=0.53)], corr_path)
    t = s.triage()
    assert "edge" in [r["candidate_id"] for r in t["must_see"]]


def test_triage_score_far_from_thresholds_not_must_see(corr_path):
    s = _surface([_rec("far", score=0.70)], corr_path)
    t = s.triage()
    assert all(r["candidate_id"] != "far" for r in t["must_see"])


def test_triage_importance_near_060_must_see(corr_path):
    s = _surface([_rec("imp", importance_score=0.58)], corr_path)
    t = s.triage()
    assert "imp" in [r["candidate_id"] for r in t["must_see"]]


def test_triage_vetoed_bucket(corr_path):
    """veto 记录全入 vetoed（带原因），不再进必看。"""
    s = _surface([_rec("v", vetoed_by="quiet_hours", reached=False, score=None)],
                 corr_path)
    t = s.triage()
    assert [r["candidate_id"] for r in t["vetoed"]] == ["v"]
    assert all(r["candidate_id"] != "v" for r in t["must_see"])


def test_triage_spot_check_deterministic(corr_path):
    """抽查按日期确定性抽样：同种子同结果，且不含必看/vetoed。"""
    records = [_rec(f"c{i}", score=0.70) for i in range(14)]
    now = datetime(2026, 12, 7)
    t1 = _surface(records, corr_path, now=now).triage()
    t2 = _surface(records, corr_path, now=now).triage()
    ids1 = [r["candidate_id"] for r in t1["spot_check"]]
    ids2 = [r["candidate_id"] for r in t2["spot_check"]]
    assert ids1 == ids2
    assert len(ids1) == 2  # 周抽样≈1/7：ceil(14/7)=2
    assert not set(ids1) & {r["candidate_id"] for r in t1["must_see"]}


def test_triage_prior_conflict_must_see(corr_path):
    """先验冲突（rhythm：观测小时全在区间外）→ 相关记录入必看。"""
    prior = PriorEntry(key="rhythm.workhours", layer="world", kind="rhythm",
                       value={"hours": [[9, 18]]}, as_of="2026-11",
                       source_ref="vault", review="approved")
    records = [_rec(f"n{i}", hour=23) for i in range(5)]  # 5 样本 → conflict
    s = _surface(records, corr_path, priors=[prior])
    t = s.triage()
    must_ids = [r["candidate_id"] for r in t["must_see"]]
    assert set(must_ids) == {f"n{i}" for i in range(5)}
    assert any("先验冲突" in why
               for r in t["must_see"] for why in r["reasons"])


def test_triage_suppressed_goes_browsable(corr_path):
    """触发层抑制记录：不进必看/抽查，归入可浏览。"""
    s = _surface([_rec("s1", stage="trigger_suppressed", action="trigger_suppressed",
                       action_label="触发抑制", confidence=0.1, score=None,
                       importance_score=None)], corr_path)
    t = s.triage()
    assert t["must_see"] == [] and t["spot_check"] == []
    assert [r["candidate_id"] for r in t["browsable"]] == ["s1"]


# ---------------------------------------------------------------- digest

def test_digest_contains_suppressed_count_and_metrics(corr_path):
    records = [
        _rec("v1", vetoed_by="quiet_hours", reached=False, score=None),
        _rec("n1"),
        _rec("n2", ts="2026-12-06T11:00:00"),
        _rec("s1", ts="2026-12-06T12:00:00", stage="trigger_suppressed",
             action="trigger_suppressed", action_label="触发抑制",
             score=None, importance_score=None),
    ]
    digest = _surface(records, corr_path).daily_digest("2026-12-06")
    assert "今日被压 1 条" in digest          # vetoed 是「被压」数据源
    assert "## 指标" in digest                # 指标区（指标 3 的消费者）
    assert "剧场指数" in digest
    assert "修正率" in digest
    assert "为什么值得看" in digest or "## 必看" in digest


def test_digest_probe_rate_line_optional(corr_path):
    """探针应答率入健康指标（与剧场指数并列 · G9）——probe_records 注入才显示
    （audit 结构上不依赖 probe 包，纯 dict 数据注入；不注入 → 不显示，非破坏）。"""
    records = [_rec("n1")]
    probes = [
        {"candidate_id": "p1", "probe_type": "A", "answer": None},
        {"candidate_id": "p1", "probe_type": "B", "answer": "值得知晓"},
    ]
    d_with = _surface(records, corr_path, probe_records=probes).daily_digest("2026-12-06")
    assert "探针应答率" in d_with and "0.50" in d_with   # 1/2 已答
    assert "剧场指数" in d_with                           # 与剧场指数并列（指标区）
    d_without = _surface(records, corr_path).daily_digest("2026-12-06")
    assert "探针应答率" not in d_without


def test_digest_empty_records_no_crash(corr_path):
    digest = _surface([], corr_path).daily_digest("2026-12-06")
    assert isinstance(digest, str) and digest
    assert "今日被压 0 条" in digest


def test_digest_other_date_excluded(corr_path):
    records = [_rec("today"), _rec("yesterday", ts="2026-12-05T10:00:00")]
    digest = _surface(records, corr_path).daily_digest("2026-12-06")
    assert "候选 1 个" in digest


# ---------------------------------------------------------------- mark

def test_mark_writes_immediately(corr_path):
    s = _surface([_rec("c1")], corr_path)
    c = s.mark("c1", "important", "确实重要")
    assert isinstance(c, Correction)
    assert c.candidate_id == "c1" and c.verdict == "important" and c.note == "确实重要"
    assert c.ts  # 即时时间戳
    lines = corr_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    d = json.loads(lines[0])
    assert d["candidate_id"] == "c1" and d["verdict"] == "important"
    # 再次 mark → 追加一行
    s.mark("c1", "unimportant", "改主意")
    lines = corr_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2


def test_mark_invalid_verdict_raises(corr_path):
    s = _surface([], corr_path)
    with pytest.raises(ValueError):
        s.mark("c1", "maybe")


def test_mark_does_not_hold_calibrator(corr_path):
    """结构隔离：构造参数里没有 Calibrator——标记不喂校准环。"""
    s = _surface([], corr_path)
    assert not hasattr(s, "calibrator")
    with pytest.raises(TypeError):
        AuditSurface([], corr_path, calibrator=object())


def test_reviewed_ids_grows_with_mark(corr_path):
    """剧场指数消费者闭环：mark 后 reviewed_ids 增长。"""
    s = _surface([_rec("c1"), _rec("c2")], corr_path)
    assert s.reviewed_ids() == set()
    s.mark("c1", "important")
    assert s.reviewed_ids() == {"c1"}
    s.mark("c2", "unimportant")
    assert s.reviewed_ids() == {"c1", "c2"}


def test_corrections_loaded_from_existing_file(corr_path):
    """已存在的 corrections.jsonl 在构造时载入（reviewed_ids/gate_proposals 可用）。"""
    corr_path.write_text(
        json.dumps({"candidate_id": "old", "verdict": "important",
                    "note": "", "ts": "2026-12-06T10:00:00"},
                   ensure_ascii=False) + "\n", encoding="utf-8")
    s = _surface([], corr_path)
    assert s.reviewed_ids() == {"old"}


# ---------------------------------------------------------------- gate_proposals

def test_gate_proposals_only_veto_important(corr_path):
    records = [
        _rec("v1", vetoed_by="quiet_hours", reached=False, score=None),
        _rec("v2", vetoed_by="quiet_hours", reached=False, score=None),
        _rec("v3", vetoed_by="frequency_budget", reached=True, score=0.6),
        _rec("n1"),  # 非 veto
    ]
    s = _surface(records, corr_path)
    s.mark("v1", "important")
    s.mark("v2", "important")
    s.mark("v3", "unimportant")   # veto 但非 important → 不出提案
    s.mark("n1", "important")     # important 但非 veto → 不出提案
    proposals = s.gate_proposals()
    assert len(proposals) == 1
    p = proposals[0]
    assert p["gate"] == "quiet_hours"
    assert p["n_corrections"] == 2
    assert p["proposal"]


def test_gate_proposals_empty_without_corrections(corr_path):
    s = _surface([_rec("v1", vetoed_by="quiet_hours", reached=False, score=None)],
                 corr_path)
    assert s.gate_proposals() == []


# ---------------------------------------------------------------- CLI

def test_cli_main_missing_files_no_crash(tmp_path, capsys):
    """文件缺失 → 空数据归纳，不崩溃，返回 0。"""
    rc = main([
        "--telemetry", str(tmp_path / "nope.jsonl"),
        "--corrections", str(tmp_path / "no_corr.jsonl"),
        "--priors", str(tmp_path / "no_priors.json"),
        "--date", "2026-12-06",
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "## 指标" in out and "今日被压 0 条" in out


def test_cli_main_with_data_and_out(tmp_path, capsys):
    tel = tmp_path / "telemetry.jsonl"
    records = [
        _rec("v1", vetoed_by="quiet_hours", reached=False, score=None),
        _rec("n1"),
    ]
    tel.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records),
                   encoding="utf-8")
    out_file = tmp_path / "digest.md"
    rc = main([
        "--telemetry", str(tel),
        "--corrections", str(tmp_path / "corr.jsonl"),
        "--priors", str(tmp_path / "priors.json"),
        "--date", "2026-12-06",
        "--out", str(out_file),
    ])
    assert rc == 0
    assert "今日被压 1 条" in capsys.readouterr().out
    assert out_file.exists()
    assert "## 指标" in out_file.read_text(encoding="utf-8")
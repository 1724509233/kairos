"""Task 4 单测：PriorEntry / PriorsStore（提案人审红线）/ validate_against_telemetry。

治理红线钉住点：未批准（pending/rejected）的先验绝不进入 effective()；
propose 强制 review="pending"；approve/reject 只改 review 字段。
"""
import json
from datetime import datetime

import pytest

from kairos.priors import PriorEntry, PriorsStore, validate_against_telemetry


def _entry(key="pref.concise", *, layer="identity", kind="param_hint", value="简洁直接",
           as_of="2026-11-17", source_ref="vault/个人记忆", half_life_days=180,
           review="pending"):
    return PriorEntry(key=key, layer=layer, kind=kind, value=value, as_of=as_of,
                      source_ref=source_ref, half_life_days=half_life_days, review=review)


# ---------------------------------------------------------------- 基础契约

def test_prior_entry_defaults():
    e = PriorEntry(key="k", layer="identity", kind="fact", value=1,
                   as_of="2026-11", source_ref="s")
    assert e.half_life_days == 180
    assert e.review == "pending"


def test_load_missing_file_returns_empty(tmp_path):
    store = PriorsStore(tmp_path / "priors.json")
    assert store.load() == []


def test_load_bad_json_raises_clear_error(tmp_path):
    p = tmp_path / "priors.json"
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError) as exc_info:
        PriorsStore(p).load()
    assert "priors.json" in str(exc_info.value)  # 报错指明文件


def test_save_load_roundtrip(tmp_path):
    store = PriorsStore(tmp_path / "sub" / "priors.json")  # 父目录自动创建
    entries = [
        _entry(),
        _entry(key="domain.work", layer="world", kind="domain_map",
               value={"expected_score": 0.6}),
    ]
    store.save(entries)
    assert store.load() == entries
    raw = json.loads(store.path.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert "vault/个人记忆" in raw["built_from"]


# ---------------------------------------------------------------- 人审红线

def test_propose_forces_pending(tmp_path):
    """蒸馏产物＝提案：即使传入 review="approved" 也强制回 pending。"""
    store = PriorsStore(tmp_path / "priors.json")
    store.propose([_entry(review="approved")])
    assert store.load()[0].review == "pending"


def test_propose_merges_by_key(tmp_path):
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", review="approved")])
    store.propose([_entry(key="a", value="新值"), _entry(key="b")])
    loaded = {e.key: e for e in store.load()}
    assert loaded["a"].review == "pending"  # 重新提案重置为 pending（保守，红线方向）
    assert loaded["a"].value == "新值"
    assert loaded["b"].review == "pending"


def test_effective_excludes_unapproved(tmp_path):
    """治理红线：pending/rejected 先验不生效。"""
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", review="pending"), _entry(key="b", review="rejected")])
    assert store.effective(datetime(2026, 11, 20)) == []


def test_approve_then_effective_with_decay_weight(tmp_path):
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", as_of="2026-11-17", half_life_days=180)])
    assert store.approve("a") is True
    eff = store.effective(datetime(2026, 11, 27))  # age=10 天
    assert len(eff) == 1
    entry, weight = eff[0]
    assert entry.key == "a"
    assert weight == pytest.approx(0.5 ** (10 / 180))


def test_reject_never_effective(tmp_path):
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a")])
    assert store.reject("a") is True
    assert store.effective(datetime(2026, 12, 1)) == []
    assert store.approve("不存在") is False
    assert store.reject("不存在") is False


def test_approve_reject_only_change_review(tmp_path):
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", value={"x": 1}, as_of="2026-10", source_ref="vault/x")])
    store.approve("a")
    (loaded,) = store.load()
    assert loaded.review == "approved"
    assert loaded.value == {"x": 1}
    assert loaded.as_of == "2026-10"
    assert loaded.source_ref == "vault/x"


# ---------------------------------------------------------------- 新鲜度/过期

def test_decay_weight_monotonic_and_half_life(tmp_path):
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", as_of="2026-01-01", half_life_days=30, review="approved")])
    w0 = store.effective(datetime(2026, 1, 1))[0][1]    # age=0
    w1 = store.effective(datetime(2026, 1, 31))[0][1]   # age=30=half_life
    w2 = store.effective(datetime(2026, 2, 10))[0][1]   # age=40
    assert w0 == pytest.approx(1.0)
    assert w1 == pytest.approx(0.5)
    assert w0 > w1 > w2  # 单调降


def test_future_as_of_weight_capped_at_one(tmp_path):
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", as_of="2027-01-01", review="approved")])
    (_, w) = store.effective(datetime(2026, 12, 1))[0]
    assert w == 1.0  # 未来 as_of 不倒扣


def test_as_of_month_granularity(tmp_path):
    """'2026-11' 按当月 1 日算：now=2026-12-01 → age=30 天，hl=30 → 权重 0.5。"""
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", as_of="2026-11", half_life_days=30, review="approved")])
    (_, weight) = store.effective(datetime(2026, 12, 1))[0]
    assert weight == pytest.approx(0.5)


def test_effective_bad_as_of_raises(tmp_path):
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", as_of="上个月", review="approved")])
    with pytest.raises(ValueError):
        store.effective(datetime(2026, 12, 1))


def test_stale_boundary(tmp_path):
    """age == 2×half_life 不算 stale（严格大于）；超出才算。"""
    store = PriorsStore(tmp_path / "priors.json")
    store.save([_entry(key="a", as_of="2026-10-01", half_life_days=30)])  # 2×hl=60 天
    assert store.stale(datetime(2026, 11, 30)) == []   # age=60，恰在边界
    assert [e.key for e in store.stale(datetime(2026, 12, 1))] == ["a"]  # age=61


# ---------------------------------------------------------------- 遥测验证

def _rec(hour=None, source="work", score=None):
    r = {"source": source}
    if hour is not None:
        r["context"] = {"hour": hour}
    if score is not None:
        r["importance"] = {"score": score}
    return r


def _rhythm_entry():
    return _entry(key="rhythm.workhours", layer="world", kind="rhythm",
                  value={"hours": [[9, 18]]})


def test_validate_zero_records_all_insufficient():
    entries = [
        _rhythm_entry(),
        _entry(key="domain.work", layer="world", kind="domain_map",
               value={"expected_score": 0.6}),
    ]
    results = validate_against_telemetry(entries, [])
    assert len(results) == 2
    assert all(r["verdict"] == "insufficient_data" for r in results)
    assert all(set(r) == {"key", "prior", "observed", "verdict", "note"} for r in results)


def test_validate_rhythm_confirmed():
    records = [_rec(hour=h) for h in (10, 11, 14, 15, 16, 17)]
    (result,) = validate_against_telemetry([_rhythm_entry()], records)
    assert result["verdict"] == "confirmed"
    assert result["observed"]["coverage"] == 1.0


def test_validate_rhythm_conflict():
    records = [_rec(hour=h) for h in (22, 23, 0, 1, 2, 3)]
    (result,) = validate_against_telemetry([_rhythm_entry()], records)
    assert result["verdict"] == "conflict"


def test_validate_rhythm_insufficient_samples():
    records = [_rec(hour=10), _rec(hour=11)]  # < 最小样本数
    (result,) = validate_against_telemetry([_rhythm_entry()], records)
    assert result["verdict"] == "insufficient_data"


def test_run_validate_only_validates_approved(tmp_path):
    """治理红线：run_validate 只检验 approved 先验（rejected/pending 不消费）。

    钉住 review.py 的过滤——否则已撤销（rejected）先验仍被检验并报
    confirmed，与审计面（surface 过滤 approved）＋「只有 approved 生效」红线矛盾。
    """
    from kairos.priors.review import run_validate
    live = PriorsStore(tmp_path / "live.json")
    live.save([
        _entry(key="r-appr", layer="world", kind="rhythm",
               value={"hours": [[9, 18]]}, review="approved"),
        _entry(key="r-rej", layer="world", kind="rhythm",
               value={"hours": [[9, 18]]}, review="rejected"),
        _entry(key="r-pend", layer="world", kind="rhythm",
               value={"hours": [[9, 18]]}, review="pending"),
    ])
    records = [_rec(hour=h) for h in (10, 11, 14, 15, 16, 17)]  # ≥5 且全落 9-18
    summary = run_validate(live, records)
    assert summary["n_priors"] == 1                    # rejected/pending 未被检验
    assert [h["key"] for h in summary["hits"]] == ["r-appr"]


def test_validate_domain_confirmed_and_conflict():
    entry = _entry(key="domain.work", layer="world", kind="domain_map",
                   value={"expected_score": 0.6})
    ok = validate_against_telemetry([entry], [_rec(score=0.6) for _ in range(6)])
    assert ok[0]["verdict"] == "confirmed"
    bad = validate_against_telemetry([entry], [_rec(score=0.1) for _ in range(6)])
    assert bad[0]["verdict"] == "conflict"


def test_validate_domain_sources_restriction():
    """value.sources 限定只看指定 source 的 importance.score 均值。"""
    entry = _entry(key="domain.work", layer="world", kind="domain_map",
                   value={"expected_score": 0.6, "sources": ["work"]})
    records = ([_rec(source="work", score=0.6) for _ in range(3)]
               + [_rec(source="game", score=0.1) for _ in range(3)])
    (result,) = validate_against_telemetry([entry], records)
    assert result["verdict"] == "confirmed"  # game 源的低分不参与
    assert result["observed"]["observed_mean"] == pytest.approx(0.6)


def test_validate_tolerates_flat_keys_and_missing_fields():
    """.get 容错：扁平点号键可用；缺 context/importance 的记录不崩溃。"""
    records = [
        {"context.hour": 10, "importance.score": 0.5, "source": "work"},
        {"context.hour": 11, "importance.score": 0.5, "source": "work"},
        {"source": "work"},  # 无 context / importance
        {"context.hour": 15, "importance.score": 0.5, "source": "work"},
        {"context.hour": 16, "importance.score": 0.5, "source": "work"},
        {"context.hour": 17, "importance.score": 0.5, "source": "work"},
    ]
    (result,) = validate_against_telemetry([_rhythm_entry()], records)
    assert result["verdict"] == "confirmed"
    assert result["observed"]["n_hours"] == 5


def test_validate_unsupported_kind_insufficient():
    entry = _entry(key="env.devices", kind="fact", value="MacBook")
    (result,) = validate_against_telemetry([entry], [_rec(score=0.5) for _ in range(6)])
    assert result["verdict"] == "insufficient_data"
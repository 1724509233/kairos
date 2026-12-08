"""先验人审 CLI 单测（kairos/priors/review.py ＋ __main__）。

红线钉住点：sync 只把 approved 迁入生效库（user_priors.json）；pending
绝不触碰生效库；rejected 撤销生效库同 key（原生效→停止生效）；审阅动作
只改 review 字段，不动其余字段。
"""
import pytest

from kairos.priors import PriorEntry, PriorsStore
from kairos.priors.review import (
    interactive_review,
    main,
    render_entries,
    set_review,
    sync_priors,
)
from kairos.priors.store import REVIEW_APPROVED, REVIEW_PENDING, REVIEW_REJECTED


def _entry(key, review=REVIEW_PENDING, **kw):
    defaults = dict(layer="identity", kind="param_hint", value="v",
                    as_of="2026-11", source_ref="vault:test", half_life_days=180)
    defaults.update(kw)
    return PriorEntry(key=key, review=review, **defaults)


@pytest.fixture
def stores(tmp_path):
    """（提案库, 生效库）一对，路径命名与 StorageConfig 约定一致。"""
    return (PriorsStore(tmp_path / "priors.proposed.json"),
            PriorsStore(tmp_path / "user_priors.json"))


# ---------------------------------------------------------------- set_review

def test_set_review_approve_reject_and_missing(stores):
    proposed, _ = stores
    proposed.propose([_entry("a"), _entry("b"), _entry("c")])
    ok, missing = set_review(proposed, ["a", "zz"], REVIEW_APPROVED)
    assert ok == ["a"] and missing == ["zz"]
    ok, missing = set_review(proposed, ["b"], REVIEW_REJECTED)
    assert ok == ["b"] and missing == []
    states = {e.key: e.review for e in proposed.load()}
    assert states == {"a": REVIEW_APPROVED, "b": REVIEW_REJECTED, "c": REVIEW_PENDING}


def test_set_review_rejects_unknown_review_value(stores):
    proposed, _ = stores
    proposed.propose([_entry("a")])
    with pytest.raises(ValueError):
        set_review(proposed, ["a"], REVIEW_PENDING)  # 审阅只能 approved/rejected


# ---------------------------------------------------------------- sync

def test_sync_promotes_approved_only(stores):
    proposed, live = stores
    # 注意：propose() 强制 pending（治理红线）——已审状态用 save() 置入
    proposed.save([_entry("a", REVIEW_APPROVED), _entry("b"),
                   _entry("c", REVIEW_REJECTED)])
    result = sync_priors(proposed, live)
    assert result["promoted"] == ["a"]
    assert result["revoked"] == []
    assert [(e.key, e.review) for e in live.load()] == [("a", REVIEW_APPROVED)]


def test_sync_revokes_rejected_existing_in_live(stores):
    proposed, live = stores
    live.save([_entry("a", REVIEW_APPROVED)])
    proposed.save([_entry("a", REVIEW_REJECTED)])
    result = sync_priors(proposed, live)
    assert result["revoked"] == ["a"]
    assert live.load()[0].review == REVIEW_REJECTED


def test_sync_merge_keeps_unrelated_live_entries(stores):
    proposed, live = stores
    live.save([_entry("old", REVIEW_APPROVED)])
    proposed.save([_entry("new", REVIEW_APPROVED)])
    result = sync_priors(proposed, live)
    assert {e.key: e.review for e in live.load()} == {
        "old": REVIEW_APPROVED, "new": REVIEW_APPROVED}
    assert result["promoted"] == ["new"]


def test_sync_noop_does_not_create_live_file(stores):
    proposed, live = stores
    proposed.propose([_entry("a")])  # 全 pending
    result = sync_priors(proposed, live)
    assert result["promoted"] == [] and result["revoked"] == []
    assert not live.path.exists()  # 无变化不写盘


# ---------------------------------------------------------------- 渲染与交互

def test_render_entries_shows_key_value_source(stores):
    text = render_entries([_entry("pref.x", value="简洁直接")])
    assert "pref.x" in text and "简洁直接" in text and "vault:test" in text


def test_render_entries_dict_value_readable(stores):
    text = render_entries([_entry("domain.health", kind="domain_map",
                                  value={"structural_gap": True})])
    assert "structural_gap" in text


def test_interactive_review_y_n_s_q(stores, capsys):
    proposed, _ = stores
    proposed.propose([_entry("a"), _entry("b"), _entry("c")])
    answers = iter(["y", "n", "s"])
    result = interactive_review(proposed, input_fn=lambda _p: next(answers))
    assert result == {"approved": ["a"], "rejected": ["b"], "skipped": 1}
    states = {e.key: e.review for e in proposed.load()}
    assert states == {"a": REVIEW_APPROVED, "b": REVIEW_REJECTED,
                      "c": REVIEW_PENDING}


def test_interactive_review_quit_keeps_rest_pending(stores):
    proposed, _ = stores
    proposed.propose([_entry("a"), _entry("b"), _entry("c")])
    answers = iter(["y", "q"])
    interactive_review(proposed, input_fn=lambda _p: next(answers))
    states = {e.key: e.review for e in proposed.load()}
    assert states == {"a": REVIEW_APPROVED, "b": REVIEW_PENDING,
                      "c": REVIEW_PENDING}


def test_interactive_review_no_pending(stores, capsys):
    proposed, _ = stores
    proposed.save([_entry("a", REVIEW_APPROVED)])
    result = interactive_review(proposed, input_fn=lambda _p: "q")
    assert result["approved"] == [] and "无 pending" in capsys.readouterr().out


# ---------------------------------------------------------------- CLI 端到端

def test_main_end_to_end(tmp_path):
    data = str(tmp_path)
    proposed = PriorsStore(tmp_path / "priors.proposed.json")
    proposed.propose([_entry("a"), _entry("b")])
    assert main(["--data-dir", data, "list"]) == 0
    assert main(["--data-dir", data, "approve", "a"]) == 0
    assert main(["--data-dir", data, "sync"]) == 0
    live = PriorsStore(tmp_path / "user_priors.json")
    assert [e.key for e in live.load()] == ["a"]
    assert main(["--data-dir", data, "approve", "nope"]) == 1  # 缺 key → 非零


# ---------------------------------------------------------------- validate

def test_validate_confirmed_and_log(tmp_path, capsys):
    import json as _json
    live = PriorsStore(tmp_path / "user_priors.json")
    live.save([_entry("r1", REVIEW_APPROVED, kind="rhythm",
                      value={"hours": [[9, 18]]})])
    recs = [{"context": {"hour": 10}} for _ in range(6)]  # 全覆盖 → confirmed
    (tmp_path / "telemetry.jsonl").write_text(
        "\n".join(_json.dumps(r) for r in recs), encoding="utf-8")
    assert main(["--data-dir", str(tmp_path), "validate", "--log"]) == 0
    out = capsys.readouterr().out
    assert "confirmed" in out and "r1" in out
    line = _json.loads((tmp_path / "validation.log").read_text(encoding="utf-8"))
    assert line["n_records"] == 6 and line["hits"][0]["key"] == "r1"


def test_validate_missing_telemetry_is_graceful(tmp_path, capsys):
    live = PriorsStore(tmp_path / "user_priors.json")
    live.save([_entry("r1", REVIEW_APPROVED, kind="rhythm",
                      value={"hours": [[9, 18]]})])
    # 无遥测文件 → 不崩溃，全 insufficient_data，退出 0
    assert main(["--data-dir", str(tmp_path), "validate"]) == 0
    out = capsys.readouterr().out
    assert "遥测文件缺失" in out and "无新 verdict" in out


def test_main_default_command_is_list(tmp_path, capsys):
    proposed = PriorsStore(tmp_path / "priors.proposed.json")
    proposed.save([_entry("aaa", REVIEW_APPROVED), _entry("bbb")])
    assert main(["--data-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "bbb" in out and "aaa" not in out  # 默认只列 pending
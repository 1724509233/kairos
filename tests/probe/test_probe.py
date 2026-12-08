"""探针采集工具 v1 单测（生产侧）——全部合成夹具，不碰真实遥测/data/。

钉住契约（docs/specs/2026-12-08-probe-spec.md §三/四/六/七/八/九）：
1. 带锚点筛选：context.foreground 非空＋reached_judge＋非 veto（G10）；
   旧记录（foreground=None）不算带锚点；
2. 采样优先级：may 模糊带最前（G4 信息增益）；veto → must-not 排除
   （只喂 gate_proposals）；轨迹按 candidate_id 去重取最新状态；
3. A/B 起草：A 锚定情境不问内容；B 反事实＋二元＋只披露内容类别
   （G1/G2/G8）；分离呈现——问题不带 score/reason（G2）；
4. 每批 ≤5（G9）；台账不再问（exclude）；
5. 答案记录：probes.jsonl schema；FeedbackSignal（was_spoken=action 代理
   G1、truly_important=用户回答 G8）；
6. 反造假钉：不预填预期答案；ProbeItem/台账无种子/预期字段（G4/§八）；
7. 应答率＝已答/已问（G9）；
8. v1 不接校准环：probe 包不引用 Calibrator（§八）。
"""
import dataclasses
import json
from pathlib import Path

import pytest

from kairos.adaptive.calibration import FeedbackSignal
from kairos.audit.metrics import probe_response_rate
from kairos.probe import (
    BATCH_LIMIT,
    SEED_CLEAR,
    SEED_MAY,
    SEED_MUST,
    SEED_MUST_NOT,
    ProbeItem,
    asked_keys,
    content_category,
    draft_a,
    draft_b,
    is_anchored,
    is_must_not,
    load_probe_lines,
    make_batch,
    prioritize,
    probe_eligible,
    record_answer,
    record_batch,
    response_stats,
    seed_of,
    vetoed_anchored,
)
from kairos.probe.cli import main

BASE_TS = "2026-12-08T10:36:00"
REASON = "收益一般，降级为外围提示（可一瞥）"


def _rec(cid, *, ts=BASE_TS, source="rhythm_deviation", source_label="节律偏离",
         action="downgrade", action_label="降级", score=0.15, importance_score=0.4,
         foreground="Safari", dwell=15.0, locked=False, activity=0.8,
         hour=10, minute=36, reached=True, vetoed_by=None, event=None,
         stage="judge", confidence=0.8):
    """合成遥测记录（dict，与 TelemetryRecord 序列化形状一致，
    context 含 a518a13/c774894 后的 foreground/dwell/locked/event）。"""
    ctx = {"hour": hour, "minute": minute, "focus": 0.3, "activity": activity,
           "foreground": foreground, "dwell_minutes": dwell, "locked": locked}
    if event is not None:
        ctx["event"] = event
    return {
        "timestamp": ts, "source": source, "source_label": source_label,
        "strength": 0.6, "confidence": confidence, "action": action,
        "action_label": action_label, "score": score, "uncertainty": 0.3,
        "reason": REASON, "vetoed_by": vetoed_by, "reeval": False,
        "context": ctx, "counterfactual": {}, "candidate_id": cid,
        "reached_judge": reached, "stage": stage,
        "importance": None if importance_score is None else {
            "goal_relevance": 0.4, "stakes": 0.3, "time_sensitivity": 0.3,
            "score": importance_score, "time_form": "soft_timely"},
    }


def _write_jsonl(path: Path, records: list[dict]) -> Path:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False)
                              for r in records) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 1. 带锚点筛选（foreground 非空＋reached_judge；G10 veto 排除）
# ---------------------------------------------------------------------------

def test_anchored_requires_nonempty_foreground():
    assert is_anchored(_rec("a1"))                      # foreground="Safari"
    assert not is_anchored(_rec("old", foreground=None))   # 旧记录：不算带锚点
    rec = _rec("nokey")
    del rec["context"]["foreground"]                   # 键都没有：不算
    assert not is_anchored(rec)
    assert not is_anchored({"context": None})
    assert not is_anchored({})


def test_must_not_covers_veto_and_non_reached():
    assert is_must_not(_rec("v", reached=False, vetoed_by=None, score=None))
    assert is_must_not(_rec("bv", vetoed_by="frequency_budget"))  # 预算 veto 也 must-not
    assert not is_must_not(_rec("ok"))


def test_probe_eligible_filter():
    assert probe_eligible(_rec("a1"))
    assert not probe_eligible(_rec("old", foreground=None))       # 无锚点
    assert not probe_eligible(_rec("v", reached=False, score=None))  # 非 judge-reached
    assert not probe_eligible(_rec("s", reached=False, stage="trigger_suppressed",
                                   score=None))                   # 抑制记录
    assert not probe_eligible(_rec("bv", vetoed_by="quiet_hours"))  # veto（G10）
    assert not probe_eligible(_rec(""))                          # 无 candidate_id 无法系答案


# ---------------------------------------------------------------------------
# 2. 规则种子与采样优先级（G4：may 最前；veto 排除；种子仅排序用）
# ---------------------------------------------------------------------------

def test_seed_bands_from_frozen_thresholds():
    # may：落 PROBE 档
    assert seed_of(_rec("m1", action="probe", score=0.45)) == SEED_MAY
    # may：score 贴分档线 ±0.05（0.55/0.35/0.12）
    assert seed_of(_rec("m2", score=0.53, action="speak")) == SEED_MAY
    assert seed_of(_rec("m3", score=0.36, action="probe")) == SEED_MAY
    assert seed_of(_rec("m4", score=0.10, action="downgrade")) == SEED_MAY
    # must：重要性压倒（≥0.60）
    assert seed_of(_rec("mu", score=0.70, action="speak",
                        importance_score=0.65)) == SEED_MUST
    # clear：其余 judge-reached
    assert seed_of(_rec("c", score=0.70, action="downgrade",
                        importance_score=0.4)) == SEED_CLEAR
    # must-not：veto/非 judge-reached（G10：quiet-hours×压倒冲突 → 闸门赢）
    assert seed_of(_rec("v", reached=False, vetoed_by="quiet_hours")) == SEED_MUST_NOT
    assert seed_of(_rec("v2", reached=False, vetoed_by="quiet_hours",
                        importance_score=0.9)) == SEED_MUST_NOT


def test_prioritize_may_first_newer_first_veto_excluded_dedup_latest():
    records = [
        _rec("clear1", ts="2026-12-08T09:00:00", score=0.70, action="downgrade"),
        _rec("may1", ts="2026-12-08T10:00:00", action="probe", score=0.40),
        _rec("veto1", reached=False, vetoed_by="quiet_hours", score=None),
        _rec("must1", ts="2026-12-08T08:00:00", score=0.70, action="speak",
             importance_score=0.7),
        _rec("old", foreground=None),                       # 无锚点 → 排除
        # 轨迹：同 cid 两行（delay→reeval）→ 去重取最新状态（probe → may）
        _rec("dup", ts="2026-12-08T11:00:00", action="delay", score=0.30),
        _rec("dup", ts="2026-12-08T12:00:00", action="probe", score=0.40),
    ]
    order = [r["candidate_id"] for r in prioritize(records)]
    assert "veto1" not in order and "old" not in order      # must-not/无锚点排除
    # may 带最前（G4 信息增益），带内新者优先：dup(12:00) → may1(10:00)
    assert order[:2] == ["dup", "may1"]
    assert order.index("dup") < order.index("must1") < order.index("clear1")
    dup = next(r for r in prioritize(records) if r["candidate_id"] == "dup")
    assert dup["action"] == "probe"                          # 取轨迹最新行


def test_vetoed_anchored_dedup_for_gate_review():
    records = [
        _rec("v1", reached=False, vetoed_by="quiet_hours"),
        _rec("v1", ts="2026-12-08T11:00:00", reached=False,
             vetoed_by="quiet_hours"),                       # 同 cid 去重
        _rec("v2", foreground=None, reached=False),          # 无锚点不计
        _rec("ok"),                                          # 非 veto 不计
    ]
    assert [r["candidate_id"] for r in vetoed_anchored(records)] == ["v1"]


def test_read_jsonl_tolerates_bad_lines(tmp_path):
    from kairos.probe.sampling import read_jsonl
    p = tmp_path / "t.jsonl"
    p.write_text('{"a": 1}\nnot-json\n{"b": 2}\n[1,2]\n\n', encoding="utf-8")
    assert read_jsonl(p) == [{"a": 1}, {"b": 2}]             # 坏行/非 dict 跳过
    assert read_jsonl(tmp_path / "missing.jsonl") == []      # 缺失 → []


# ---------------------------------------------------------------------------
# 3. A/B 问题起草（锚点嵌入／反事实＋二元＋内容类别／不泄露 score/reason）
# ---------------------------------------------------------------------------

def test_draft_a_embeds_situational_anchors_no_content():
    rec = _rec("a1", source="incoming_signal",
               event={"label": "老板来件", "sender": "张总", "category": "incoming"})
    item = draft_a(rec)
    assert item.probe_type == "A" and item.candidate_id == "a1"
    # 情境锚嵌入（时段/前台/驻留/键鼠——任务示例形态）
    assert "10:36" in item.question
    assert "你在 [Safari]" in item.question
    assert "驻留 [15] 分钟" in item.question
    assert "键鼠活跃" in item.question
    assert "若此刻被打断，能接受吗" in item.question          # 问可打断性
    # A 不问内容：sender/label/内容类别都不出现
    assert "张总" not in item.question and "老板来件" not in item.question
    assert "值得知晓" not in item.question
    # 分离呈现（G2）：不带 score/reason
    assert "0.15" not in item.question and "降级" not in item.question
    # 锚点＝元数据键集合
    assert set(item.anchors) <= {"hour", "minute", "foreground", "dwell_minutes",
                                 "locked", "activity"}


def test_draft_a_variants_dwell_locked_activity():
    # dwell=None（首 tick 未建档）→ 省略驻留 clause；locked=True → 「屏幕锁定」
    rec = _rec("a2", dwell=None, locked=True, activity=0.2)
    q = draft_a(rec).question
    assert "驻留" not in q and "屏幕锁定" in q and "键鼠空闲较多" in q
    # locked=None（旧记录无此键）→ 不提锁屏
    rec2 = _rec("a3", locked=False)
    del rec2["context"]["locked"]
    assert "锁定" not in draft_a(rec2).question


def test_draft_b_counterfactual_binary_category_only():
    rec = _rec("b1", source="schedule_breakpoint", source_label="日程断点",
               event={"label": "calendar@12-08 10:00", "kind": "meeting",
                      "urgent": False})
    item = draft_b(rec)
    assert item.probe_type == "B"
    assert "若 Kairos 此刻" in item.question                  # 反事实（G1）
    assert "值得知晓吗" in item.question
    assert "（值得知晓／不值得）" in item.question             # 二元（G8）
    assert "[一场会议提醒]" in item.question                   # 内容类别（元数据级）
    assert "calendar@12-08 10:00" not in item.question        # label 不披露（G2 隐私）
    assert item.anchors["content_category"] == "一场会议提醒"
    # 分离呈现：不带 score/reason
    assert "0.15" not in item.question and REASON not in item.question


def test_content_category_only_metadata():
    # 断点亚类按 payload 键名（元数据）区分
    assert content_category(_rec("x", source="schedule_breakpoint", event={
        "kind": "task_breakpoint", "prev_app": "code.exe",
        "new_app": "chrome.exe", "detail": "code.exe → chrome.exe（驻留 14 分钟）",
    })) == "应用切换提醒"
    assert content_category(_rec("x", source="schedule_breakpoint", event={
        "kind": "task_breakpoint", "idle_minutes": 45.0,
        "detail": "空闲 45 分钟后回到任务",
    })) == "空闲回归提醒"
    assert content_category(_rec("x", source="schedule_breakpoint", event={
        "kind": "task_breakpoint", "locked_duration_minutes": 12.0,
        "detail": "锁屏 12 分钟后解锁",
    })) == "锁屏解锁提醒"
    assert content_category(_rec("x", source="schedule_breakpoint",
                                 event={"kind": "deadline", "label": "L",
                                        "urgent": True})) == "一个截止提醒"
    # source 级类别；内容字段（sender/message）永不进类别
    assert content_category(_rec("x", source="incoming_signal", event={
        "sender": "张总", "label": "机密项目", "category": "incoming",
    })) == "他人的来件"
    assert content_category(_rec("x", source="rhythm_deviation", event={
        "hour": 22, "deviation": 0.4, "baseline": 0.1,
    })) == "节律偏离提醒"
    assert content_category({"source": "weird"}) == "某类内容"   # 兜底
    # 无 event（c774894 前的旧锚点记录）→ source 级兜底仍工作
    assert content_category(_rec("x", source="emotion_baseline")) == "情绪状态提醒"


def test_probe_item_has_no_expected_or_seed_fields():
    """反造假钉：ProbeItem 结构上无 score/reason/seed/expected 任何字段。"""
    fields = {f.name for f in dataclasses.fields(ProbeItem)}
    assert fields == {"candidate_id", "probe_type", "question", "anchors"}


# ---------------------------------------------------------------------------
# 4. 批组装（G9 ≤5；每候选先 A 后 B；exclude 不再问）
# ---------------------------------------------------------------------------

def test_make_batch_cap_five_and_order():
    records = [_rec(f"c{i}", ts=f"2026-12-08T1{i}:00:00", action="probe",
                    score=0.40) for i in range(4)]     # 4 候选 ×2 问 = 8 > 5
    items, remaining = make_batch(records, limit=BATCH_LIMIT)
    assert len(items) == 5 <= BATCH_LIMIT              # G9 每批 ≤5
    # 每候选先 A 后 B（三量分离不共享问题）
    assert [(it.candidate_id, it.probe_type) for it in items[:4]] == [
        ("c3", "A"), ("c3", "B"), ("c2", "A"), ("c2", "B")]   # 新者优先（may 带内）
    assert remaining == 2                              # c1 缺 B、c0 全缺 → 2 个候选未问满


def test_make_batch_exclude_skips_already_asked():
    records = [_rec("c0"), _rec("c1")]
    items, _ = make_batch(records, limit=5,
                          exclude=frozenset({("c0", "A"), ("c0", "B")}))
    keys = [(it.candidate_id, it.probe_type) for it in items]
    assert ("c0", "A") not in keys and ("c0", "B") not in keys
    assert keys[0] == ("c1", "A")


# ---------------------------------------------------------------------------
# 5. 答案记录（probes.jsonl＋FeedbackSignal；was_spoken=action 代理）
# ---------------------------------------------------------------------------

def test_record_batch_writes_pending_lines_no_prefill(tmp_path):
    p = tmp_path / "probes.jsonl"
    rec = _rec("x1")
    items = [draft_a(rec), draft_b(rec)]
    assert record_batch(items, p) == 2
    lines = load_probe_lines(p)
    assert set(lines[0]) == {"candidate_id", "probe_type", "question", "anchors",
                             "answer", "ts", "answered_ts"}
    # 反造假钉：挂起行 answer=None——绝不预填预期答案
    assert all(ln["answer"] is None and ln["answered_ts"] is None for ln in lines)
    # 台账不再问：同批重放 → 0 新增；新类型 → 只补新增
    assert record_batch(items, p) == 0
    assert record_batch([draft_a(_rec("x2"))], p) == 1
    assert len(load_probe_lines(p)) == 3


def test_record_answer_a_fills_in_place(tmp_path):
    p = tmp_path / "probes.jsonl"
    rec = _rec("x1")
    record_batch([draft_a(rec), draft_b(rec)], p)
    result = record_answer(p, [rec], "x1", "A", "能接受")
    line = result["line"]
    assert line["answer"] == "能接受" and line["answered_ts"]
    # question/anchors 原样保留（台账＝问题＋真实回答）
    assert line["question"] == draft_a(rec).question
    # A 不产 FeedbackSignal
    assert "signal" not in result
    # 落盘：就地填入，其余行不动
    lines = load_probe_lines(p)
    a_line = next(r for r in lines if r["probe_type"] == "A")
    assert a_line["answer"] == "能接受"
    assert next(r for r in lines if r["probe_type"] == "B")["answer"] is None


def test_record_answer_b_writes_feedback_signal(tmp_path):
    p = tmp_path / "probes.jsonl"
    fb = tmp_path / "probe_feedback.jsonl"
    rec_speak = _rec("x1", action="speak", action_label="开口")   # 本会开口
    record_batch([draft_b(rec_speak)], p)
    result = record_answer(p, [rec_speak], "x1", "B", "值得知晓",
                           feedback_path=fb)
    sig = result["signal"]
    assert isinstance(sig, FeedbackSignal)
    assert sig.source == "rhythm_deviation"
    assert sig.was_spoken is True                # G1：action==SPEAK「本会开口」代理
    assert sig.truly_important is True           # G8：来自用户回答
    d = json.loads(fb.read_text(encoding="utf-8").strip())
    assert d["candidate_id"] == "x1" and d["ts"] and d["source"] == "rhythm_deviation"
    assert d["was_spoken"] is True and d["truly_important"] is True
    # 「不值得」→ False；action≠speak → was_spoken False
    rec_silent = _rec("x2", action="delay", action_label="延迟")
    record_batch([draft_b(rec_silent)], p)
    r2 = record_answer(p, [rec_silent], "x2", "B", "不值得", feedback_path=fb)
    assert r2["signal"].was_spoken is False
    assert r2["signal"].truly_important is False


def test_record_answer_validations(tmp_path):
    p = tmp_path / "probes.jsonl"
    rec = _rec("x1")
    record_batch([draft_a(rec), draft_b(rec)], p)
    # B 必须二元（G8——序数/模糊回答拒绝，避免未审隐藏 cutoff）
    with pytest.raises(ValueError, match="二元"):
        record_answer(p, [rec], "x1", "B", "有点值得")
    # A/C 答案非空
    with pytest.raises(ValueError):
        record_answer(p, [rec], "x1", "A", "   ")
    # 非法 probe_type
    with pytest.raises(ValueError):
        record_answer(p, [rec], "x1", "Z", "x")
    # 无挂起问题 → KeyError（先跑 batch）
    with pytest.raises(KeyError):
        record_answer(p, [rec], "nope", "A", "能接受")


def test_record_answer_keeps_bad_lines(tmp_path):
    """台账就地重写不丢坏行（坏行原样保留）。"""
    p = tmp_path / "probes.jsonl"
    rec = _rec("x1")
    record_batch([draft_a(rec)], p)
    with p.open("a", encoding="utf-8") as f:
        f.write("corrupt-line\n")
    record_answer(p, [rec], "x1", "A", "能接受")
    raw = p.read_text(encoding="utf-8").splitlines()
    assert "corrupt-line" in raw                 # 坏行原样
    assert len(raw) == 2


# ---------------------------------------------------------------------------
# 6. 反造假总钉＋不接校准环
# ---------------------------------------------------------------------------

def test_no_prefilled_answers_anywhere(tmp_path):
    """起草问题＋台账全文：无预期答案/标准答案/种子标签/分数理由字段。"""
    p = tmp_path / "probes.jsonl"
    recs = [_rec(f"c{i}", action="probe", score=0.40) for i in range(2)]
    items, _ = make_batch(recs)
    record_batch(items, p)
    record_answer(p, recs, "c0", "A", "能接受")
    text = p.read_text(encoding="utf-8")
    for banned in ("预期", "expected", "标准答案", "seed", "标签", "may", "must"):
        assert banned not in text
    # 问题文本不含 judge 输出（G2 分离呈现）
    for it in items:
        assert REASON not in it.question
        assert "0.4" not in it.question


def test_probe_package_does_not_wire_calibrator():
    """v1 红线：probe 包源码不引用 Calibrator/observe/update（只记 FeedbackSignal）。"""
    import kairos.probe
    pkg_dir = Path(kairos.probe.__file__).parent
    for py in sorted(pkg_dir.glob("*.py")):
        text = py.read_text(encoding="utf-8")
        assert "calibration.core" not in text, f"{py.name} 引用了校准核"
        assert ".observe(" not in text and ".update(" not in text, \
            f"{py.name} 调用了 Calibrator 更新"


# ---------------------------------------------------------------------------
# 7. 应答率（G9：已答/已问）
# ---------------------------------------------------------------------------

def test_probe_response_rate():
    assert probe_response_rate([]) is None        # 无数据不记 0/1
    lines = [
        {"candidate_id": "a", "probe_type": "A", "answer": None},
        {"candidate_id": "a", "probe_type": "B", "answer": "值得知晓"},
        {"candidate_id": "b", "probe_type": "A", "answer": "不能接受"},
    ]
    assert probe_response_rate(lines) == pytest.approx(2 / 3)
    # 去重取最新状态：同 (cid,type) 后行已答 → 该问计入已答（分母不重复计）
    lines.append({"candidate_id": "a", "probe_type": "A", "answer": "能接受"})
    assert probe_response_rate(lines) == pytest.approx(1.0)
    # 新挂起问题 → 3/4；response_stats（probe 包内口径）一致
    lines.append({"candidate_id": "c", "probe_type": "A", "answer": None})
    assert probe_response_rate(lines) == pytest.approx(3 / 4)
    answered, asked = response_stats(lines)
    assert (answered, asked) == (3, 4)


# ---------------------------------------------------------------------------
# 8. CLI（batch/answer/rate；输出不带 score/reason——G2）
# ---------------------------------------------------------------------------

def test_cli_batch_writes_ledger_and_prints_questions(tmp_path, capsys):
    tel = _write_jsonl(tmp_path / "telemetry.jsonl", [
        _rec("c0", action="probe", score=0.40),
        _rec("c1", action="probe", score=0.41),
        _rec("v", reached=False, vetoed_by="quiet_hours", score=None),
        _rec("old", foreground=None),
    ])
    probes = tmp_path / "probes.jsonl"
    rc = main(["batch", "--telemetry", str(tel), "--probes", str(probes)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "探针批" in out and "2 个带锚点候选" in out
    assert "能接受吗" in out and "值得知晓吗" in out
    # G2 分离呈现：输出不泄露 judge score/reason
    assert "0.4" not in out and "降级" not in out and REASON not in out
    # veto 提示（只喂闸门提案，不问）
    assert "must-not" in out and "gate_proposals" in out
    lines = load_probe_lines(probes)
    assert len(lines) == 4 and asked_keys(lines) == {
        ("c0", "A"), ("c0", "B"), ("c1", "A"), ("c1", "B")}
    # 重跑：台账不再问 → 走「均已问过」分支（不是「无候选」）
    capsys.readouterr()
    rc = main(["batch", "--telemetry", str(tel), "--probes", str(probes)])
    out2 = capsys.readouterr().out
    assert rc == 0 and "均已问过" in out2 and "本批无新问题" in out2


def test_cli_batch_no_anchored_candidates_says_so(tmp_path, capsys):
    tel = _write_jsonl(tmp_path / "telemetry.jsonl",
                       [_rec("old", foreground=None),
                        _rec("v", reached=False, vetoed_by="quiet_hours")])
    probes = tmp_path / "probes.jsonl"
    rc = main(["batch", "--telemetry", str(tel), "--probes", str(probes)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "无可问的带锚点候选" in out            # 明说
    assert "foreground=None" in out               # 旧记录不算带锚点
    assert not probes.exists()                    # 无批不写台账
    # 遥测文件缺失同样明说、不崩溃
    rc = main(["batch", "--telemetry", str(tmp_path / "nope.jsonl"),
               "--probes", str(probes)])
    assert rc == 0 and "无可问的带锚点候选" in capsys.readouterr().out


def test_cli_answer_flow(tmp_path, capsys):
    tel = _write_jsonl(tmp_path / "telemetry.jsonl",
                       [_rec("c0", action="speak", action_label="开口")])
    probes = tmp_path / "probes.jsonl"
    fb = tmp_path / "probe_feedback.jsonl"
    main(["batch", "--telemetry", str(tel), "--probes", str(probes)])
    capsys.readouterr()
    # A：--probe-type 明示
    rc = main(["answer", "--candidate-id", "c0", "--probe-type", "A",
               "--answer", "能接受", "--telemetry", str(tel),
               "--probes", str(probes)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "已记录" in out
    # G2：answer 输出也不泄露 judge score/reason
    assert "0.15" not in out and REASON not in out
    # B：--probe-type 省略（仅一类挂起）＋反馈信号
    rc = main(["answer", "--candidate-id", "c0", "--answer", "值得知晓",
               "--telemetry", str(tel), "--probes", str(probes),
               "--feedback", str(fb)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "truly_important=True" in out and "was_spoken=True" in out
    assert "不接校准环" in out or "observe/update" in out
    # 台账两行均已填
    lines = load_probe_lines(probes)
    assert all(ln["answer"] is not None for ln in lines)
    assert json.loads(fb.read_text(encoding="utf-8").strip())["was_spoken"] is True


def test_cli_answer_errors_exit_2(tmp_path, capsys):
    tel = _write_jsonl(tmp_path / "telemetry.jsonl", [_rec("c0")])
    probes = tmp_path / "probes.jsonl"
    main(["batch", "--telemetry", str(tel), "--probes", str(probes)])
    capsys.readouterr()
    # 未知候选 → 2
    rc = main(["answer", "--candidate-id", "nope", "--answer", "x",
               "--telemetry", str(tel), "--probes", str(probes)])
    assert rc == 2 and "无挂起问题" in capsys.readouterr().out
    # B 非二元 → 2
    rc = main(["answer", "--candidate-id", "c0", "--probe-type", "B",
               "--answer", "也许", "--telemetry", str(tel),
               "--probes", str(probes)])
    assert rc == 2 and "二元" in capsys.readouterr().out


def test_cli_rate(tmp_path, capsys):
    probes = tmp_path / "probes.jsonl"
    rc = main(["rate", "--probes", str(probes)])
    assert rc == 0 and "无探针记录" in capsys.readouterr().out
    tel = _write_jsonl(tmp_path / "telemetry.jsonl", [_rec("c0", action="probe")])
    main(["batch", "--telemetry", str(tel), "--probes", str(probes)])
    capsys.readouterr()
    main(["answer", "--candidate-id", "c0", "--probe-type", "A",
          "--answer", "能接受", "--telemetry", str(tel), "--probes", str(probes)])
    capsys.readouterr()
    rc = main(["rate", "--probes", str(probes)])
    out = capsys.readouterr().out
    assert rc == 0 and "1/2" in out and "0.50" in out    # 2 问（A+B）1 答
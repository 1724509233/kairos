"""答案记录（规格 §八）：A/C → data/probes.jsonl 原始探针记录；B → FeedbackSignal。

- probes.jsonl 台账：一问一行——batch 写入挂起行（answer=None，反造假：
  不预填预期答案）；answer 命令把用户真实回答就地填入。schema：
  {candidate_id, probe_type, question, anchors, answer, ts, answered_ts}
  （规格 §八示例 {candidate_id, probe_type, question, anchors, answer, ts}
  的超集——answered_ts 供应答率/审计）。
- B 另生成 FeedbackSignal（calibration/feedback.py：source/was_spoken/
  truly_important）：was_spoken :=「本会开口」代理（该候选最新遥测
  action==SPEAK，§四 G1——静默期没有嘴，「实际开口了没」恒 False）；
  truly_important := 用户 B 回答（二元「值得知晓」→ True，G8）。落盘
  data/probe_feedback.jsonl（真信号插校准环可插拔接缝的供料）。
- v1 只记录、不接校准环：不调 Calibrator.observe/update（θ 自动更新与
  §八人审红线冲突；真信号替换 SyntheticFeedbackSource 是后续工作——
  feedback.py docstring）。
"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

from ..adaptive.calibration import FeedbackSignal
from .sampling import read_jsonl

#: 合法探针类型（C 结构性休眠——轨 A 静默期无真实介入，§五 G7）
PROBE_TYPES = ("A", "B", "C")

#: G8：B 答案直接二元（序数→布尔的隐藏 cutoff 不可接受；若将来用序数须走用户审）
B_ANSWERS = ("值得知晓", "不值得")


def load_probe_lines(path) -> list[dict]:
    """读 probes.jsonl 台账（坏行/缺失容错 → []；与 sampling.read_jsonl 同口径）。"""
    return read_jsonl(path)


def asked_keys(lines: list[dict]) -> set:
    """已问问题台账：(candidate_id, probe_type) 集合——batch 不再问（防问卷疲劳）。"""
    return {(r.get("candidate_id"), r.get("probe_type")) for r in lines
            if r.get("candidate_id") and r.get("probe_type")}


def response_stats(lines: list[dict]) -> tuple[int, int]:
    """(已答, 已问)：按 (candidate_id, probe_type) 去重取最新行；已答＝answer 非 None。"""
    latest: dict = {}
    for r in lines:
        cid, ptype = r.get("candidate_id"), r.get("probe_type")
        if cid and ptype:
            latest[(cid, ptype)] = r          # 后行覆盖前行 → 最新状态
    answered = sum(1 for r in latest.values() if r.get("answer") is not None)
    return answered, len(latest)


def record_batch(items, probes_path, now: Optional[datetime] = None) -> int:
    """把本批起草问题写入台账为挂起行（answer=None——绝不预填预期答案）。

    (candidate_id, probe_type) 已在台账的跳过（不再问）。返回新增行数。
    """
    existing = asked_keys(load_probe_lines(probes_path))
    ts = (now or datetime.now()).isoformat(timespec="seconds")
    path = Path(probes_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with path.open("a", encoding="utf-8") as f:
        for item in items:
            key = (item.candidate_id, item.probe_type)
            if key in existing:
                continue
            existing.add(key)
            f.write(json.dumps({
                "candidate_id": item.candidate_id,
                "probe_type": item.probe_type,
                "question": item.question,
                "anchors": dict(item.anchors),
                "answer": None,            # 反造假：预期答案绝不预填——只来自用户真实回答
                "ts": ts,
                "answered_ts": None,
            }, ensure_ascii=False) + "\n")
            written += 1
    return written


def _read_raw_lines(path: Path) -> list:
    """原始行读取：坏行原样保留（台账就地重写时不丢数据）。"""
    if not path.exists():
        return []
    out: list = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append(line)               # 坏行保留原文
    return out


def _latest_record(records: list[dict], cid: str) -> Optional[dict]:
    out = None
    for r in records:
        if r.get("candidate_id") == cid:
            out = r                        # 轨迹最新状态行
    return out


def record_answer(probes_path, telemetry_records: list[dict], candidate_id: str,
                  probe_type: str, answer: str,
                  feedback_path: Union[str, Path, None] = None,
                  now: Optional[datetime] = None) -> dict:
    """记录用户真实回答（真值的唯一来源——反造假红线，§八治理边界 2）。

    A/C：probes.jsonl 挂起行就地填入（question/anchors 原样保留）。
    B：另生成 FeedbackSignal 写 feedback_path——was_spoken := action==SPEAK
    代理（G1）；truly_important := 回答=="值得知晓"（G8）。
    不调 Calibrator.observe/update（v1 只记录，接线是后续）。
    """
    if probe_type not in PROBE_TYPES:
        raise ValueError(f"probe_type 非法：{probe_type!r}（合法：{PROBE_TYPES}）")
    if probe_type == "B":
        if answer not in B_ANSWERS:
            raise ValueError(
                f"B 探针答案必须二元：{B_ANSWERS}（G8——避免未审隐藏 cutoff）")
    elif not (isinstance(answer, str) and answer.strip()):
        raise ValueError("A/C 探针答案不得为空")

    path = Path(probes_path)
    lines = _read_raw_lines(path)
    target = None
    for r in lines:
        if (isinstance(r, dict) and r.get("candidate_id") == candidate_id
                and r.get("probe_type") == probe_type and r.get("answer") is None):
            target = r                     # 多条挂起取最后一条
    if target is None:
        raise KeyError(
            f"[{candidate_id}]（{probe_type}）无挂起问题——先跑 batch 起草问题入台账")
    target["answer"] = answer
    target["answered_ts"] = (now or datetime.now()).isoformat(timespec="seconds")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:   # 就地填入：台账小文件全量重写（一问一行）
        for r in lines:
            f.write((json.dumps(r, ensure_ascii=False)
                     if isinstance(r, dict) else str(r)) + "\n")

    result: dict = {"line": target}
    if probe_type == "B" and feedback_path is not None:
        rec = _latest_record(telemetry_records or [], candidate_id) or {}
        sig = FeedbackSignal(
            source=rec.get("source", ""),
            was_spoken=rec.get("action") == "speak",   # G1：「本会开口」代理
            truly_important=(answer == "值得知晓"),
        )
        fb = Path(feedback_path)
        fb.parent.mkdir(parents=True, exist_ok=True)
        with fb.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"candidate_id": candidate_id,
                                "ts": target["answered_ts"],
                                **asdict(sig)}, ensure_ascii=False) + "\n")
        result["signal"] = sig
    return result
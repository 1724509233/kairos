"""探针采集工具 CLI（生产侧 v1）：batch / answer / rate。

分离呈现（G2/§九）：batch/answer 输出永不携带 judge 的 score/reason——
问题挂起时防锚定污染（B 的真值必须独立）。反造假：输出与台账均无预期
答案/标准答案/种子标签——真值只来自用户真实回答（§八治理边界 2）。

隐私：问题只用元数据锚点（foreground/dwell/locked/event payload）；
window_title/message/sender 等内容字段不引入；B 只披露内容类别。
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional

from ..audit.metrics import probe_response_rate
from .questions import BATCH_LIMIT, PROBE_TYPE_A, make_batch
from .recording import (
    asked_keys,
    load_probe_lines,
    record_answer,
    record_batch,
    response_stats,
)
from .sampling import prioritize, read_telemetry, vetoed_anchored


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m kairos.probe",
        description="Kairos 探针采集（生产侧 v1）：带锚点遥测 → A/B 问题 → 答案记录"
                    " → 应答率（规格：docs/specs/2026-12-08-probe-spec.md；"
                    "v1 只记录，不接校准环）")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("batch",
                       help=f"起草一批带锚点探针问题（≤{BATCH_LIMIT}/批 · G9）并入台账")
    p.add_argument("--telemetry", default="data/telemetry.jsonl",
                   help="遥测 JSONL 路径（只读）")
    p.add_argument("--probes", default="data/probes.jsonl",
                   help="探针台账路径（probes.jsonl）")
    p.add_argument("--limit", type=int, default=BATCH_LIMIT,
                   help=f"每批问题上限（默认 {BATCH_LIMIT} · G9 可调）")

    p = sub.add_parser("answer",
                       help="记录用户真实回答（台账行就地填入；B 另写 FeedbackSignal）")
    p.add_argument("--candidate-id", required=True, help="候选 ID（batch 输出所示）")
    p.add_argument("--probe-type", default=None, choices=["A", "B", "C"],
                   help="A（成本侧）/B（收益侧）/C（休眠）；该候选仅一类挂起问题时可省")
    p.add_argument("--answer", required=True,
                   help="A/C：自由文本；B：值得知晓/不值得（二元 · G8）")
    p.add_argument("--telemetry", default="data/telemetry.jsonl",
                   help="遥测 JSONL 路径（B 的 was_spoken 代理来源，只读）")
    p.add_argument("--probes", default="data/probes.jsonl", help="探针台账路径")
    p.add_argument("--feedback", default="data/probe_feedback.jsonl",
                   help="B 反馈信号路径（FeedbackSignal 记录；v1 只记录不接校准环）")

    p = sub.add_parser("rate", help="探针应答率（已答/已问 · G9 健康指标）")
    p.add_argument("--probes", default="data/probes.jsonl", help="探针台账路径")
    return parser


def _print_rate(probes_path: str) -> None:
    lines = load_probe_lines(probes_path)
    answered, asked = response_stats(lines)
    if asked == 0:
        print("[probe] 应答率：无探针记录（台账缺失/为空）")
        return
    rate = probe_response_rate(lines)
    print(f"[probe] 应答率：{answered}/{asked} = {rate:.2f}（已答/已问 · G9）")


def _cmd_batch(args: argparse.Namespace) -> int:
    if args.limit < 1:
        print("[probe] --limit 须 ≥ 1")
        return 2
    records = read_telemetry(args.telemetry)
    asked = frozenset(asked_keys(load_probe_lines(args.probes)))
    items, remaining = make_batch(records, limit=args.limit, exclude=asked)
    if not items:
        if prioritize(records):
            # 有带锚点候选但台账已全部问过——不再问（防问卷疲劳），也不是「无候选」
            print(f"[probe] 带锚点候选均已问过（台账 {len(asked)} 条）——本批无新问题。")
            print("[probe] 探针稀疏（ROADMAP 2.3）：等新的带锚点候选，或人工复核台账。")
            _print_rate(args.probes)
            return 0
        n_veto = len(vetoed_anchored(records))
        print("[probe] 无可问的带锚点候选——无法起草探针批。")
        print("  带锚点＝context.foreground 非空（a518a13 后新记录）且 reached_judge=True、"
              "未被 veto（G10）；")
        print("  旧遥测（foreground=None）不算；被压/被抑制候选不进探针（veto≠miss）。")
        if n_veto:
            print(f"  另：must-not（veto）带锚点候选 {n_veto} 条——种子只喂审计面 "
                  f"gate_proposals() 人审，不问。")
        return 0
    written = record_batch(items, args.probes)
    print(f"[probe] 探针批 · {len(items)} 问（上限 {args.limit}/批 · G9）——"
          f"来自 {len(prioritize(records))} 个带锚点候选")
    print("[probe] 分离呈现（G2）：问题不携带 score/reason——请只回答问题本身")
    print()
    for i, item in enumerate(items, 1):
        side = "成本侧 · 可打断性" if item.probe_type == PROBE_TYPE_A else "收益侧 · 值得知"
        print(f"[{i}] {item.probe_type} · {side} · 候选 {item.candidate_id}")
        print(f"    {item.question}")
        print("    锚点（元数据）: "
              + " · ".join(f"{k}={v}" for k, v in item.anchors.items()))
    print()
    if remaining:
        print(f"—— 另有 {remaining} 个带锚点候选未问满（采样顺序：模糊带/may 优先 · G4）")
    n_veto = len(vetoed_anchored(records))
    if n_veto:
        print(f"—— must-not（veto）带锚点候选 {n_veto} 条：不问、不产 over/miss，"
              f"种子只喂审计面 gate_proposals() 人审（veto≠miss · G10）")
    print(f"[ok] 挂起问题已写入 {args.probes}（本批新增 {written} 条；已问过的不再问）")
    _print_rate(args.probes)
    return 0


def _cmd_answer(args: argparse.Namespace) -> int:
    lines = load_probe_lines(args.probes)
    ptype = args.probe_type
    if ptype is None:
        pending = sorted({r.get("probe_type") for r in lines
                          if r.get("candidate_id") == args.candidate_id
                          and r.get("answer") is None})
        if not pending:
            raise KeyError(
                f"[{args.candidate_id}] 无挂起问题——先跑 batch 起草问题")
        if len(pending) > 1:
            raise ValueError(
                f"[{args.candidate_id}] 有 {len(pending)} 类挂起问题"
                f"（{'/'.join(pending)}），请指定 --probe-type")
        ptype = pending[0]
    records = read_telemetry(args.telemetry)
    result = record_answer(args.probes, records, args.candidate_id, ptype,
                           args.answer, feedback_path=args.feedback)
    print(f"[ok] 已记录：[{args.candidate_id}] {ptype} 探针 → {args.probes}"
          f"（真实回答就地填入）")
    sig = result.get("signal")
    if sig is not None:
        print(f"[ok] B 反馈信号 → {args.feedback}：source={sig.source} · "
              f"was_spoken={sig.was_spoken}（本会开口代理） · "
              f"truly_important={sig.truly_important}（来自你的回答）")
        print("[probe] v1 只记录：不调 Calibrator.observe/update——真信号插校准环是后续工作（§八）")
    return 0


def _cmd_rate(args: argparse.Namespace) -> int:
    _print_rate(args.probes)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    """CLI 入口：batch/answer/rate。参数/台账错误 → 退出码 2（清晰报错）。"""
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "batch":
            return _cmd_batch(args)
        if args.command == "answer":
            return _cmd_answer(args)
        return _cmd_rate(args)
    except KeyError as exc:
        print(f"[probe] {exc.args[0]}")
        return 2
    except ValueError as exc:
        print(f"[probe] {exc}")
        return 2
"""先验人审 CLI（阶段 1 出口闸门 4 的人审通道）。

治理红线（ROADMAP §六.1）：vault→先验→参数不能自动化。本模块只做三件事：
① 列提案（pending 为主）；② 逐条定夺（approve/reject 只改 review 字段）；
③ sync——把 approved 迁入生效库（user_priors.json），rejected 撤销生效库
同 key（原生效→停止生效）。pending 绝不触碰生效库；生效库里未被提案触及
的条目原样保留（合并语义，不整体替换）。

运行（仓库根目录）：
    python -m kairos.priors [--data-dir data] list|approve|reject|sync|review|validate

- list（默认）：列 pending 条目全文（--all 含已审）；
- approve/reject <key>...：定夺（缺 key → 退出码 1）；
- sync：approved→生效库（审计面 `python -m kairos.audit` 默认消费
  data/user_priors.json）；
- review：交互逐条审（y 批准 / n 否决 / 其他跳过 / q 退出或 EOF）；
- validate：生效先验 vs 遥测（validate_against_telemetry），打印 verdict；
  --log 追加 JSON 摘要到 data/validation.log（闸门 4 证据积累）。
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from .store import (
    REVIEW_APPROVED,
    REVIEW_PENDING,
    REVIEW_REJECTED,
    PriorEntry,
    PriorsStore,
)
from .validate import validate_against_telemetry

_REVIEWABLE = (REVIEW_APPROVED, REVIEW_REJECTED)


# ---------------------------------------------------------------- 状态变更

def set_review(store: PriorsStore, keys: list[str], review: str) -> tuple[list[str], list[str]]:
    """把 keys 的 review 置为 approved/rejected（只改 review 字段）。

    返回 (命中 keys, 缺失 keys)；缺失不报错但由调用方决定退出码。
    只允许 approved/rejected——pending 是蒸馏产物的初始态，不是审阅结果。
    """
    if review not in _REVIEWABLE:
        raise ValueError(f"review 只允许 approved/rejected：{review!r}")
    entries = store.load()
    by_key = {e.key: e for e in entries}
    ok: list[str] = []
    missing: list[str] = []
    for key in keys:
        if key in by_key:
            by_key[key].review = review
            ok.append(key)
        else:
            missing.append(key)
    if ok:
        store.save(entries)
    return ok, missing


def sync_priors(proposed: PriorsStore, live: PriorsStore) -> dict:
    """提案库 → 生效库合并（按 key）：approved 迁入；rejected 撤销；pending 不动。

    生效库中未被提案触及的条目原样保留。无变化不写盘（生效库不存在也不创建）。
    返回 {"promoted": [...], "revoked": [...], "live_total": n}。
    """
    entries: dict[str, PriorEntry] = {e.key: e for e in live.load()}
    promoted: list[str] = []
    revoked: list[str] = []
    for entry in proposed.load():
        if entry.review == REVIEW_APPROVED:
            entries[entry.key] = replace(entry, review=REVIEW_APPROVED)
            promoted.append(entry.key)
        elif entry.review == REVIEW_REJECTED and entry.key in entries:
            entries[entry.key] = replace(entries[entry.key], review=REVIEW_REJECTED)
            revoked.append(entry.key)
    if promoted or revoked:
        live.save(list(entries.values()))
    return {"promoted": promoted, "revoked": revoked, "live_total": len(entries)}


# ---------------------------------------------------------------- 遥测验证

def run_validate(live: PriorsStore, records: list[dict], *,
                 log_path: Optional[Path] = None,
                 today: Optional[str] = None) -> dict:
    """生效先验 vs 遥测：verdict 汇总；log_path 给定时追加一行 JSON 摘要。

    零遥测/零先验都不崩溃（validate_against_telemetry 契约）。
    """
    # 治理红线：只检验 approved 先验（与审计面 surface.py 同口径）——rejected/
    # pending 不消费；否则已撤销先验仍被「检验」并报 confirmed，误导且违背「只有
    # approved 生效」。
    results = validate_against_telemetry(
        [e for e in live.load() if e.review == REVIEW_APPROVED], records)
    hits = [r for r in results if r["verdict"] != "insufficient_data"]
    summary = {
        "date": today or date.today().isoformat(),
        "n_records": len(records),
        "n_priors": len(results),
        "hits": [{"key": r["key"], "verdict": r["verdict"], "note": r["note"]}
                 for r in hits],
    }
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return summary


# ---------------------------------------------------------------- 渲染

def _render_value(value) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def render_entry(entry: PriorEntry, *, show_review: bool = False) -> str:
    """单条先验的可审阅渲染（全文不截断——审阅要看得全）。"""
    lines = [
        f"{entry.key}  [{entry.layer}/{entry.kind}]"
        f"  as_of {entry.as_of} · 半衰期 {entry.half_life_days}d"
        + (f" · {entry.review}" if show_review else ""),
        f"  值：{_render_value(entry.value)}",
        f"  来历：{entry.source_ref}",
    ]
    return "\n".join(lines)


def render_entries(entries: list[PriorEntry], *, show_review: bool = False) -> str:
    if not entries:
        return "（无条目）"
    return "\n\n".join(render_entry(e, show_review=show_review) for e in entries)


# ---------------------------------------------------------------- 交互审阅

def interactive_review(
    store: PriorsStore,
    *,
    input_fn: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
) -> dict:
    """逐条审 pending：y 批准 / n 否决 / 其他（含空行）跳过 / q 或 EOF 退出。

    退出后剩余的保持 pending；本次定夺立即落盘提案库（sync 才进生效库）。
    """
    entries = store.load()
    pending = [e for e in entries if e.review == REVIEW_PENDING]
    approved: list[str] = []
    rejected: list[str] = []
    skipped = 0
    if not pending:
        out("无 pending 条目。")
        return {"approved": approved, "rejected": rejected, "skipped": skipped}
    out(f"pending {len(pending)} 条——逐条定夺（y 批准 / n 否决 / 其他跳过 / q 退出）：\n")
    for entry in pending:
        out(render_entry(entry))
        try:
            answer = input_fn("[y]批准 [n]否决 [s]跳过 [q]退出 > ").strip().lower()
        except (EOFError, StopIteration):
            answer = "q"
        if answer in ("y", "yes"):
            entry.review = REVIEW_APPROVED
            approved.append(entry.key)
        elif answer in ("n", "no"):
            entry.review = REVIEW_REJECTED
            rejected.append(entry.key)
        elif answer in ("q", "quit"):
            out("[i] 剩余条目保持 pending。")
            break
        else:
            skipped += 1
    if approved or rejected:
        store.save(entries)
    out(f"\n本次：批准 {len(approved)} · 否决 {len(rejected)} · 跳过 {skipped}。"
        "定夺已落提案库——运行 sync 迁入生效库。")
    return {"approved": approved, "rejected": rejected, "skipped": skipped}


# ---------------------------------------------------------------- CLI

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m kairos.priors",
        description="先验人审：列提案 → 定夺（approve/reject）→ sync 迁入生效库",
    )
    parser.add_argument("--data-dir", default="data",
                        help="数据目录（数据本地化；默认 data/）")
    sub = parser.add_subparsers(dest="command")
    p_list = sub.add_parser("list", help="列先验（默认只列 pending）")
    p_list.add_argument("--all", action="store_true", help="含 approved/rejected")
    p_approve = sub.add_parser("approve", help="批准提案（可多个 key）")
    p_approve.add_argument("keys", nargs="+")
    p_reject = sub.add_parser("reject", help="否决提案（可多个 key）")
    p_reject.add_argument("keys", nargs="+")
    sub.add_parser("sync", help="approved→生效库 user_priors.json（rejected 撤销同 key）")
    sub.add_parser("review", help="交互逐条审 pending")
    p_val = sub.add_parser("validate", help="生效先验 vs 遥测（verdict 汇总）")
    p_val.add_argument("--telemetry", default=None,
                       help="遥测 JSONL（默认 <data-dir>/telemetry.jsonl）")
    p_val.add_argument("--log", action="store_true",
                       help="追加 JSON 摘要到 <data-dir>/validation.log")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    data_dir = Path(args.data_dir)
    proposed = PriorsStore(data_dir / "priors.proposed.json")
    live = PriorsStore(data_dir / "user_priors.json")
    command = args.command or "list"

    if command == "list":
        entries = proposed.load()
        show_all = getattr(args, "all", False)  # 无子命令时命名空间无 all 属性
        shown = entries if show_all else [e for e in entries if e.review == REVIEW_PENDING]
        print(render_entries(shown, show_review=show_all))
        print(f"\n共 {len(entries)} 条：pending "
              f"{sum(1 for e in entries if e.review == REVIEW_PENDING)} · approved "
              f"{sum(1 for e in entries if e.review == REVIEW_APPROVED)} · rejected "
              f"{sum(1 for e in entries if e.review == REVIEW_REJECTED)}"
              "（--all 查看全部）")
        return 0

    if command in ("approve", "reject"):
        review = REVIEW_APPROVED if command == "approve" else REVIEW_REJECTED
        ok, missing = set_review(proposed, args.keys, review)
        if ok:
            print(f"[ok] {command}：{'、'.join(ok)}")
        if missing:
            print(f"[warn] 不存在的 key：{'、'.join(missing)}")
        return 1 if missing else 0

    if command == "sync":
        result = sync_priors(proposed, live)
        print(f"[ok] sync：迁入 {len(result['promoted'])} 条"
              + (f"（{'、'.join(result['promoted'])}）" if result["promoted"] else "")
              + f"；撤销 {len(result['revoked'])} 条"
              + (f"（{'、'.join(result['revoked'])}）" if result["revoked"] else ""))
        print(f"生效库 {live.path}：共 {result['live_total']} 条"
              "（审计面 python -m kairos.audit 默认消费此文件）")
        return 0

    if command == "review":
        interactive_review(proposed)
        print("提示：定夺后运行 `python -m kairos.priors sync` 迁入生效库。")
        return 0

    if command == "validate":
        telemetry = Path(args.telemetry) if args.telemetry else data_dir / "telemetry.jsonl"
        records: list[dict] = []
        if telemetry.exists():
            records = [json.loads(line) for line in
                       telemetry.read_text(encoding="utf-8").splitlines() if line.strip()]
        else:
            print(f"[warn] 遥测文件缺失，按零记录验证：{telemetry}")
        summary = run_validate(
            live, records,
            log_path=(data_dir / "validation.log") if args.log else None)
        print(f"遥测 {summary['n_records']} 条 × 生效先验 {summary['n_priors']} 条 → "
              f"非未决 verdict {len(summary['hits'])} 条")
        for hit in summary["hits"]:
            print(f"  [{hit['verdict']}] {hit['key']}：{hit['note']}")
        if not summary["hits"]:
            print("（无新 verdict——攒够样本后再验；insufficient_data 不算闭合）")
        if args.log:
            print(f"摘要已追加：{data_dir / 'validation.log'}")
        return 0

    return 0  # pragma: no cover（argparse 已穷举）


if __name__ == "__main__":
    raise SystemExit(main())
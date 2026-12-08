"""审计面 v0：每日归纳页＋分诊＋修正闭环＋闸门提案（阶段 1 Task 5）。

载体＝每日归纳页（Markdown digest，拉取型——不计入「开口」，已定决策 2）。
治理红线：审计标记**不喂 Calibrator**——本类结构上不持有校准器引用
（构造参数里没有它），标记即时写 corrections.jsonl（即时生效）；累积的
veto×important 修正 → ``gate_proposals()`` 闸门参数调整提案，只提案不
自动应用（人审红线，ROADMAP §六.1）。
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from .metrics import (
    composite_metric,
    completeness_rate,
    correction_rate,
    probe_response_rate,
    recurrence_rate,
    theater_index,
    veto_trajectory,
)
from ..priors import (
    REVIEW_APPROVED,
    PriorEntry,
    PriorsStore,
    domain_expectation,
    rhythm_ranges,
    validate_against_telemetry,
)

# 分诊阈值（plan Task 5 契约；常量集中便于收尾复议）
TIER_THRESHOLDS = (0.55, 0.35, 0.12)   # 分级阈值：score 距其 ±0.05 → 必看
IMPORTANCE_THRESHOLD = 0.60            # importance.score 距 0.60 ±0.05 → 必看
EDGE_TOLERANCE = 0.05
LOW_CONFIDENCE = 0.5                   # confidence < 0.5 → 必看
SPOT_CHECK_DIVISOR = 7                 # 抽查≈1/7（周抽样），至少 1 条

VERDICTS = ("important", "unimportant", "wrong_action")


@dataclass
class Correction:
    """一条审计修正（即时生效：写入即入观察名单）。"""

    candidate_id: str
    verdict: str                 # "important"|"unimportant"|"wrong_action"
    note: str = ""
    ts: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


def _fmt(x: Optional[float]) -> str:
    """指标格式化：None → 「—」（无数据不硬造数字）。"""
    return "—" if x is None else f"{x:.2f}"


def _rec_date(r: dict) -> str:
    """记录所属日期（YYYY-MM-DD）；时间戳非法 → ""（不参与任何日归纳）。"""
    ts = r.get("timestamp")
    if not isinstance(ts, str):
        return ""
    try:
        return datetime.fromisoformat(ts).date().isoformat()
    except ValueError:
        return ts[:10] if len(ts) >= 10 else ""


def _read_jsonl(path: Path) -> list[dict]:
    """读 JSONL → dict 列表；文件缺失 → []；坏行跳过（审计面不因脏数据崩溃）。"""
    if not path.exists():
        return []
    out: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


class AuditSurface:
    """审计面：分诊 / 每日归纳 / 修正闭环 / 闸门提案。

    结构隔离：构造参数里没有 Calibrator——标记不喂校准环（保 veto≠miss）。
    ``emitted`` 为触发层产出计数（可选）：None 时指标区完整率显示「—」。
    ``probe_records`` 为探针台账行（可选，data/probes.jsonl——audit 不
    import probe 包，纯 dict 数据注入）：None 时指标区不显示探针应答率。
    """

    def __init__(self, records: list[dict], corrections_path: Path,
                 priors: Optional[list[PriorEntry]] = None,
                 now: Optional[datetime] = None,
                 emitted: Optional[int] = None,
                 probe_records: Optional[list[dict]] = None) -> None:
        self.records = list(records)
        self.corrections_path = Path(corrections_path)
        self.priors = list(priors or [])
        self.now = now or datetime.now()
        self.emitted = emitted
        self.probe_records = (list(probe_records)
                              if probe_records is not None else None)
        self.corrections: list[Correction] = self._load_corrections()

    # ------------------------------------------------------------ 修正持久化

    def _load_corrections(self) -> list[Correction]:
        """载入已有修正（坏行跳过）；文件缺失 → []。"""
        if not self.corrections_path.exists():
            return []
        out: list[Correction] = []
        for line in self.corrections_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
                out.append(Correction(candidate_id=d["candidate_id"],
                                      verdict=d.get("verdict", ""),
                                      note=d.get("note", ""),
                                      ts=d.get("ts", "")))
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
        return out

    def mark(self, candidate_id: str, verdict: str, note: str = "") -> Correction:
        """审计修正：即时写 corrections.jsonl（写入即入观察名单）。

        不喂 Calibrator——结构上本类不持有校准器引用（红线：保 veto≠miss）。
        """
        if verdict not in VERDICTS:
            raise ValueError(f"verdict 非法：{verdict!r}（合法值：{VERDICTS}）")
        c = Correction(candidate_id=candidate_id, verdict=verdict, note=note)
        self.corrections.append(c)
        self.corrections_path.parent.mkdir(parents=True, exist_ok=True)
        with self.corrections_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(c), ensure_ascii=False) + "\n")
        return c

    def reviewed_ids(self) -> set[str]:
        """已消费（被 mark 过）的 candidate_id——供剧场指数。"""
        return {c.candidate_id for c in self.corrections}

    def gate_proposals(self) -> list[dict]:
        """闸门反复压掉重要东西 → 参数调整提案（只提案，不自动应用——人审红线）。

        触发条件：vetoed（vetoed_by 非空）且修正 verdict="important"。
        返回 ``[{"gate", "n_corrections", "proposal"}]``，按修正数降序。
        """
        gate_by_id = {r.get("candidate_id"): r.get("vetoed_by")
                      for r in self.records if r.get("vetoed_by")}
        counts: Counter = Counter()
        for c in self.corrections:
            if c.verdict != "important":
                continue
            gate = gate_by_id.get(c.candidate_id)
            if gate:
                counts[gate] += 1
        return [
            {"gate": gate, "n_corrections": n,
             "proposal": f"闸门 {gate} 压掉了 {n} 条被用户标记为重要的候选——"
                         f"建议人工复核其阈值/白名单（只提案，不自动应用）"}
            for gate, n in counts.most_common()
        ]

    # ------------------------------------------------------------ 分诊

    def triage(self) -> dict:
        """全量分诊（抽查种子＝今天日期，确定性）。

        返回 ``{"must_see", "spot_check", "browsable", "vetoed"}``：
        - vetoed：全部 veto 记录（vetoed_by 非空；带原因＋详情＋importance——
          「今日被压 N 条」的数据源）；
        - must_see：confidence<0.5｜score 距 0.55/0.35/0.12 ±0.05｜
          importance.score 距 0.60 ±0.05｜先验冲突（附 reasons）；
        - spot_check：按日期确定性抽样（周抽样≈1/7，至少 1 条；仅 judge 记录）；
        - browsable：其余（含触发层抑制记录——可见但不参与必看/抽查）。
        """
        return self._triage(self.records, self.now.date().isoformat())

    def _triage(self, records: list[dict], seed: str) -> dict:
        conflict_reasons = self._conflict_reasons(records)
        vetoed: list[dict] = []
        pool: list[dict] = []
        for r in records:
            (vetoed if r.get("vetoed_by") else pool).append(r)

        must_see: list[dict] = []
        rest: list[dict] = []
        for r in pool:
            reasons = self._must_see_reasons(r, conflict_reasons)
            if reasons:
                must_see.append({**r, "reasons": reasons})
            else:
                rest.append(r)

        # 抽查：按日期确定性抽样（周抽样≈1/7，至少 1 条）；仅 judge 记录参与
        judge_rest = [r for r in rest
                      if r.get("stage", "judge") != "trigger_suppressed"]
        k = min(len(judge_rest),
                max(1, math.ceil(len(judge_rest) / SPOT_CHECK_DIVISOR)))
        spot = random.Random(seed).sample(judge_rest, k) if k else []
        spot_ids = {id(r) for r in spot}
        browsable = [r for r in rest if id(r) not in spot_ids]
        return {"must_see": must_see, "spot_check": spot,
                "browsable": browsable, "vetoed": vetoed}

    def _must_see_reasons(self, r: dict, conflict_reasons: dict) -> list[str]:
        """必看判定（返回理由列表；空＝不必看）。触发层抑制记录不参与。"""
        if r.get("stage", "judge") == "trigger_suppressed":
            return []
        reasons: list[str] = []
        conf = r.get("confidence")
        if isinstance(conf, (int, float)) and conf < LOW_CONFIDENCE:
            reasons.append(f"把握不足（置信度 {conf:.2f}＜{LOW_CONFIDENCE}）——系统自己拿不准，值得你复核")
        score = r.get("score")
        if isinstance(score, (int, float)):
            for thr in TIER_THRESHOLDS:
                if abs(score - thr) <= EDGE_TOLERANCE:
                    reasons.append(
                        f"综合分 {score} 正好压在分档线 {thr} 上（±{EDGE_TOLERANCE}）"
                        f"——这种卡线判断最容易判错，值得你复核")
                    break
        imp = r.get("importance")
        iscore = imp.get("score") if isinstance(imp, dict) else None
        if (isinstance(iscore, (int, float))
                and abs(iscore - IMPORTANCE_THRESHOLD) <= EDGE_TOLERANCE):
            reasons.append(
                f"重要性 {iscore} 贴着「重要必达」线 {IMPORTANCE_THRESHOLD}"
                f"（±{EDGE_TOLERANCE}）——差一点就强制开口，值得看")
        cid = r.get("candidate_id")
        if cid in conflict_reasons:
            reasons.extend(conflict_reasons[cid])
        return reasons

    def _conflict_reasons(self, records: list[dict]) -> dict:
        """先验冲突 → 相关记录的必看理由（candidate_id → 理由列表）。

        冲突判定走 validate_against_telemetry（与先验模块同口径）；
        「相关记录」＝与先验矛盾的证据记录（v0 启发式，见 _contradicts）。
        """
        if not self.priors or not records:
            return {}
        results = validate_against_telemetry(self.priors, records)
        by_key = {e.key: e for e in self.priors}
        related: dict[str, list[str]] = {}
        for res in results:
            if res.get("verdict") != "conflict":
                continue
            entry = by_key.get(res["key"])
            if entry is None:
                continue
            for r in records:
                if self._contradicts(entry, r):
                    cid = r.get("candidate_id") or ""
                    related.setdefault(cid, []).append(
                        f"先验冲突：{entry.key}（{res.get('note', '')}）"
                        f"——数据和你的先验对不上，值得复核")
        return related

    @staticmethod
    def _contradicts(entry: PriorEntry, r: dict) -> bool:
        """记录是否与先验相矛盾（与 validate 的比对口径对齐）。"""
        if entry.kind == "rhythm":
            ranges = rhythm_ranges(entry.value)
            ctx = r.get("context") or {}
            hour = ctx.get("hour")
            if not ranges or not isinstance(hour, int):
                return False
            return not any(lo <= hour <= hi for lo, hi in ranges)
        if entry.kind in ("domain_map", "param_hint"):
            expected, sources = domain_expectation(entry.value)
            if expected is None:
                return False
            if sources:
                return r.get("source") in sources
            imp = r.get("importance")
            return (isinstance(imp, dict)
                    and isinstance(imp.get("score"), (int, float)))
        return False

    # ------------------------------------------------------------ 每日归纳

    def daily_digest(self, date: str) -> str:
        """带解释的每日归纳（Markdown）：概览→必看→抽查→可浏览→指标→修正入口。

        非流水账：必看逐条带「为什么值得看」；可浏览折叠为计数；
        指标区＝指标 3 的消费者（完整率/剧场指数/修正率×复发率）。
        """
        day = [r for r in self.records if _rec_date(r) == date]
        t = self._triage(day, date)

        lines = [f"# Kairos 审计日报 · {date}", ""]
        # 概览
        cids = {r.get("candidate_id") for r in day if r.get("candidate_id")}
        actions = Counter(r.get("action_label") or r.get("action") or "?"
                          for r in day)
        dist = " · ".join(f"{k}×{v}" for k, v in actions.most_common())
        suppressed = sum(1 for r in day if r.get("stage") == "trigger_suppressed")
        lines += [
            "## 概览",
            f"- 候选 {len(cids)} 个（记录 {len(day)} 条）",
            f"- 动作分布：{dist or '（无）'}",
            f"- 今日被压 {len(t['vetoed'])} 条",
        ]
        if suppressed:
            lines.append(f"- 触发层另有抑制 {suppressed} 条（冷却等，未进 judge）")
        lines.append("")

        # 必看（每条带「为什么值得看」）
        lines.append("## 必看")
        if t["must_see"]:
            for r in t["must_see"]:
                why = "；".join(r.get("reasons", []))
                lines.append(
                    f"- [{r.get('candidate_id', '?')}] {r.get('source_label', '?')}"
                    f" · {r.get('action_label', '?')} · score={r.get('score')}"
                    f" —— 为什么值得看：{why}")
        else:
            lines.append("- （无）")
        lines.append("")

        # 抽查
        lines.append("## 抽查")
        if t["spot_check"]:
            for r in t["spot_check"]:
                lines.append(
                    f"- [{r.get('candidate_id', '?')}] {r.get('source_label', '?')}"
                    f" · {r.get('action_label', '?')}")
        else:
            lines.append("- （无）")
        lines.append("")

        # 可浏览（折叠计数）
        lines += ["## 可浏览",
                  f"- 其余 {len(t['browsable'])} 条可浏览（不逐条列出）", ""]

        # 指标区（指标 3 的消费者在此）
        lines += self._metrics_section(t)
        lines.append("")

        # 修正入口说明
        lines += [
            "## 修正入口",
            "- 即时生效：`AuditSurface.mark(candidate_id, verdict, note)` 写入"
            " corrections.jsonl，verdict ∈ important/unimportant/wrong_action；",
            "- 标记**不喂校准环**（结构隔离：审计面不持有 Calibrator）；",
            "- 累积的 veto×important 修正 → `gate_proposals()` 闸门参数调整提案"
            "（人审，不自动应用）。",
        ]
        return "\n".join(lines)

    def _metrics_section(self, t: dict) -> list[str]:
        """指标区：完整率/veto 轨迹/剧场指数/修正率×复发率（全量口径，除剧场指数按日）。"""
        reviewed = self.reviewed_ids()
        must_ids = {r.get("candidate_id") for r in t["must_see"]}
        must_reviewed = len(must_ids & reviewed)

        cr = correction_rate(len(self.corrections), len(reviewed))
        rr = recurrence_rate([asdict(c) for c in self.corrections], self.records)
        comp = composite_metric(cr, rr)
        vt_rate, vt_broken = veto_trajectory(self.records)

        if self.emitted is not None:
            comp_line = (f"- 完整率：{_fmt(completeness_rate(self.emitted, self.records))}"
                         f" —— 该记的候选都记全了吗（红线指标）")
        else:
            comp_line = "- 完整率：—（需触发层产出计数——该记的候选都记全了吗）"
        ti = theater_index(len(t["must_see"]), must_reviewed)
        lines = [
            "## 指标",
            comp_line,
            f"- veto 轨迹：完整率 {_fmt(vt_rate)} · 断链 {len(vt_broken)} 条"
            f" —— 延迟候选有没有「后来怎么着」的下文",
            f"- 剧场指数：{_fmt(ti)}（必看 {len(t['must_see'])}，已消费 {must_reviewed}）"
            f" —— 必看里你实际翻了多少（防日报沦为摆设）",
        ]
        if self.probe_records is not None:
            # 探针应答率（G9 健康指标，与剧场指数并列）——台账行注入，audit 不依赖 probe 包
            lines.append(
                f"- 探针应答率：{_fmt(probe_response_rate(self.probe_records))}"
                f"（已答/已问） —— 问出去的问题你答了多少（合规风险监控）")
        lines.append(
            f"- 修正率 {_fmt(cr)} × 复发率 {_fmt(rr)} ＝ 复合 {_fmt(comp)}"
            f" —— 你纠正了多少·纠正后又犯多少")
        return lines


# ---------------------------------------------------------------- CLI

def main(argv: Optional[list[str]] = None) -> int:
    """审计面载体 CLI：渲染每日归纳页（拉取型，打印＋可选写文件）。

    文件缺失不崩溃（空数据归纳）；先验只取 review=approved（人审红线）。
    """
    parser = argparse.ArgumentParser(description="Kairos 审计面：每日归纳页")
    parser.add_argument("--telemetry", default="data/telemetry.jsonl",
                        help="遥测 JSONL 路径")
    parser.add_argument("--corrections", default="data/corrections.jsonl",
                        help="修正 JSONL 路径")
    parser.add_argument("--priors", default="data/user_priors.json",
                        help="先验 JSON 路径")
    parser.add_argument("--probes", default="data/probes.jsonl",
                        help="探针台账 JSONL 路径（探针应答率指标；不存在 → 指标区不显示该行）")
    parser.add_argument("--date", default=datetime.now().date().isoformat(),
                        help="归纳日期 YYYY-MM-DD（默认今天）")
    parser.add_argument("--out", default=None, help="可选：归纳写入文件路径")
    args = parser.parse_args(argv)

    records = _read_jsonl(Path(args.telemetry))
    priors: list[PriorEntry] = []
    try:
        priors = [e for e in PriorsStore(Path(args.priors)).load()
                  if e.review == REVIEW_APPROVED]
    except ValueError as exc:
        print(f"[warn] 先验文件不可用，按空先验归纳：{exc}")
    probes_path = Path(args.probes)
    probe_records = _read_jsonl(probes_path) if probes_path.exists() else None
    surface = AuditSurface(records, Path(args.corrections), priors=priors,
                           probe_records=probe_records)
    digest = surface.daily_digest(args.date)
    print(digest)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(digest, encoding="utf-8")
        print(f"[ok] 已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
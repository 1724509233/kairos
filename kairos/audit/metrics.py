"""指标最小集 3（阶段 1 Task 5）：完整率 / veto 轨迹 / 剧场指数 / 修正率×复发率。

探索消耗率已挂账移出；False-Alarm 形式版禁用（design-decisions）。
零数据不崩溃约定（Review Focus 4）：
- 完整率/剧场指数/修正率/复发率：无分母 → None（无数据不记 1.0/0.0）；
- veto 轨迹：空集视为平凡完整 → 1.0。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional


def completeness_rate(emitted: int, records: list[dict]) -> Optional[float]:
    """全漏斗完整率：分母＝触发层产出（fire＋抑制），分子＝遥测记录数。

    分子口径：唯一 candidate_id（stage=judge）＋ stage=trigger_suppressed 行数。
    重评行是同 candidate_id 的轨迹附加行——不计分母也不重复计分子。
    emitted=0 → None（无数据不记 1.0）。
    """
    if emitted <= 0:
        return None
    judge_ids = {
        r.get("candidate_id")
        for r in records
        if r.get("stage", "judge") == "judge" and r.get("candidate_id")
    }
    suppressed = sum(1 for r in records if r.get("stage") == "trigger_suppressed")
    recorded = len(judge_ids) + suppressed
    return recorded / emitted


def veto_trajectory(records: list[dict]) -> tuple[float, list[str]]:
    """veto 轨迹完整率：DELAY 且 reached_judge 的候选须有后续 reeval/expiry 记录。

    三态判定（按记录列表顺序——记录天然按时间追加）：
    - 完整：同 candidate_id 有后续 reeval=True 或 vetoed_by="expiry" 的记录；
    - open：延迟记录是该候选的最后一条（可能仍在队列——遥测无法区分，从宽不计）；
    - 断链：有后续记录但均非 reeval/expiry（轨迹断裂），计入断链列表。

    率＝完整/(完整＋断链)；分母 0 → 1.0（无延迟候选＝平凡完整）。
    返回 (完整率, 断链 candidate_id 列表)。
    """
    by_id: dict[str, list[dict]] = {}
    for r in records:
        cid = r.get("candidate_id")
        if cid:
            by_id.setdefault(cid, []).append(r)

    complete = 0
    broken: list[str] = []
    for r in records:
        if r.get("action") != "delay" or not r.get("reached_judge"):
            continue
        cid = r.get("candidate_id") or ""
        seq = by_id.get(cid, [])
        pos = next((i for i, item in enumerate(seq) if item is r), None)
        subsequent = seq[pos + 1:] if pos is not None else []
        if any(s.get("reeval") or s.get("vetoed_by") == "expiry" for s in subsequent):
            complete += 1
        elif not subsequent:
            pass  # open：可能仍在队列，不计断链
        else:
            broken.append(cid)

    denom = complete + len(broken)
    rate = 1.0 if denom == 0 else complete / denom
    return rate, broken


def theater_index(must_see_total: int, must_see_reviewed: int) -> Optional[float]:
    """审计剧场指数＝必看未被消费比例（高＝审计 performed 但无人看）。

    total=0 → None（无数据不记 0/1）；reviewed 夹到 [0, total]。
    """
    if must_see_total <= 0:
        return None
    reviewed = max(0, min(must_see_reviewed, must_see_total))
    return (must_see_total - reviewed) / must_see_total


def correction_rate(corrections: int, reviewed: int) -> Optional[float]:
    """修正率＝修正数/已消费数；reviewed=0 → None。"""
    if reviewed <= 0:
        return None
    return corrections / reviewed


def _rec_signature(record: dict) -> Optional[tuple]:
    """记录签名：(source, source_label)——复发判定的同一性依据。"""
    source = record.get("source")
    if source is None:
        return None
    return (str(source), str(record.get("source_label", source)))


def _parse_ts(text) -> Optional[datetime]:
    """ISO 时间戳解析；非法/缺失 → None（不抛）。"""
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def recurrence_rate(corrections: list[dict], records: list[dict],
                    window_days: int = 7) -> Optional[float]:
    """复发率：修正签名（source+label）在窗口内再现 → 复发。

    签名来源：修正条目自带 "source"/"label" 键优先；否则按 candidate_id
    查遥测记录取 (source, source_label)。复发＝同签名记录出现在修正时刻
    之后 (0, window_days] 天内（修正自身那条记录不算；窗口右端点计入）。
    率＝复发修正数/修正总数；无修正 → None。签名不明/时间非法的修正
    计入分母、不计分子（无法判定复发）。
    """
    if not corrections:
        return None
    sig_by_id: dict[str, tuple] = {}
    for r in records:
        cid = r.get("candidate_id")
        sig = _rec_signature(r)
        if cid and sig:
            sig_by_id[cid] = sig

    recurring = 0
    for c in corrections:
        if isinstance(c.get("source"), str) and isinstance(c.get("label"), str):
            sig: Optional[tuple] = (c["source"], c["label"])
        else:
            sig = sig_by_id.get(c.get("candidate_id"))
        if not sig:
            continue
        t0 = _parse_ts(c.get("ts"))
        if t0 is None:
            continue
        horizon = t0 + timedelta(days=window_days)
        if any(
            _rec_signature(r) == sig
            and (t := _parse_ts(r.get("timestamp"))) is not None
            and t0 < t <= horizon
            for r in records
        ):
            recurring += 1
    return recurring / len(corrections)


def composite_metric(cr: Optional[float], rr: Optional[float]) -> Optional[float]:
    """修正率×复发率（阶段 4 闸门判定用）；任一 None → None。"""
    if cr is None or rr is None:
        return None
    return cr * rr


def probe_response_rate(probe_records: list[dict]) -> Optional[float]:
    """探针应答率＝已答/已问（G9 健康指标，与剧场指数并列——规格 §九）。

    口径：probes.jsonl 台账一问一行（batch 写挂起行、answer 命令就地填入
    用户真实回答）；按 (candidate_id, probe_type) 去重取最新行；已答＝
    answer 非 None。文献合规悬崖：无激励重问卷仅 ~23% 应答（Sarker
    UbiComp 2014）——n=1 稀疏探针无激励，应答率是真实合规风险，须监控。
    探针行空 → None（无数据不记 0/1——与剧场指数同口径）。
    """
    latest: dict[tuple, dict] = {}
    for r in probe_records:
        cid = r.get("candidate_id")
        ptype = r.get("probe_type")
        if cid and ptype:
            latest[(cid, ptype)] = r          # 后行覆盖前行 → 最新状态
    if not latest:
        return None
    answered = sum(1 for r in latest.values() if r.get("answer") is not None)
    return answered / len(latest)
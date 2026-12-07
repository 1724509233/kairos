"""遥测验证：先验是假设，遥测是检验（v0 启发式）。

区间解析器（rhythm_ranges/domain_expectation）为公共 API——审计面
（kairos/audit）同样消费（跨包私有 import 是坏味道，spec §四）。
"""

from __future__ import annotations

from typing import Any, Optional

from .store import PriorEntry


# validate_against_telemetry v0 启发式阈值（常量集中，便于收尾复议）
_MIN_SAMPLES = 5                    # 给出 confirmed/conflict 判定的最小样本数
_RHYTHM_CONFIRM_COVERAGE = 0.6     # rhythm：观测小时落入先验区间的比例 ≥ 此值 → confirmed
_RHYTHM_CONFLICT_COVERAGE = 0.3    # 比例 ≤ 此值 → conflict；之间 → insufficient_data（数据未决）
_SCORE_TOLERANCE = 0.15            # domain/param：|观测均值 − 期望| 容差内 → confirmed




# ---------------------------------------------------------------- 遥测验证

def _dig(record: dict, dotted: str) -> Any:
    """容错取嵌套字段：先试扁平点号键（"context.hour"），再逐层下钻。

    遥测记录是 dict 列表，键可能缺失——一律返回 None，不抛异常。
    """
    if not isinstance(record, dict):
        return None
    if dotted in record:
        return record[dotted]
    current: Any = record
    for part in dotted.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def rhythm_ranges(value: Any) -> Optional[list[tuple[int, int]]]:
    """解析 rhythm 先验值为小时区间列表；形状不认识 → None。

    支持：``{"hours": [[9, 18]]}`` / ``[[9, 18]]`` / ``[9, 18]``（单区间）
    / ``[9, 10, 14]``（离散小时）。
    """
    hours = value.get("hours") if isinstance(value, dict) else value
    if not isinstance(hours, (list, tuple)) or not hours:
        return None
    ranges: list[tuple[int, int]] = []
    for item in hours:
        if _is_number(item):
            ranges.append((int(item), int(item)))
        elif (isinstance(item, (list, tuple)) and len(item) == 2
              and all(_is_number(x) for x in item)):
            lo, hi = int(item[0]), int(item[1])
            if lo <= hi:
                ranges.append((lo, hi))
        else:
            return None
    return ranges or None


def _validate_rhythm(entry: PriorEntry, records: list[dict]) -> tuple[str, dict, str]:
    """rhythm 先验 vs 遥测 context.hour 分布（工作时段假设是否被数据支持）。"""
    hours = [
        h for h in (_dig(r, "context.hour") for r in records)
        if isinstance(h, int) and not isinstance(h, bool) and 0 <= h <= 23
    ]
    observed: dict = {"n_hours": len(hours)}
    if not hours:
        return "insufficient_data", observed, "遥测无 context.hour 数据"
    if len(hours) < _MIN_SAMPLES:
        return "insufficient_data", observed, f"样本 {len(hours)} < {_MIN_SAMPLES}"
    ranges = rhythm_ranges(entry.value)
    if ranges is None:
        return "insufficient_data", observed, f"rhythm 先验值形状不认识：{entry.value!r}"
    hits = sum(1 for h in hours if any(lo <= h <= hi for lo, hi in ranges))
    coverage = hits / len(hours)
    observed["coverage"] = round(coverage, 3)
    observed["mean_hour"] = round(sum(hours) / len(hours), 2)
    if coverage >= _RHYTHM_CONFIRM_COVERAGE:
        return "confirmed", observed, f"{coverage:.0%} 观测小时落在先验区间"
    if coverage <= _RHYTHM_CONFLICT_COVERAGE:
        return "conflict", observed, f"仅 {coverage:.0%} 观测小时落在先验区间"
    return "insufficient_data", observed, "数据介于支持与反对之间，未决"


def domain_expectation(value: Any) -> tuple[Optional[float], Optional[list[str]]]:
    """解析 domain_map/param_hint 先验的期望分数；形状不认识 → (None, None)。

    支持：数值（直接作期望）/ ``{"expected_score": 0.6}`` /
    ``{"expected_score": 0.6, "sources": ["work"]}``（限定参与比对的 source）。
    """
    if _is_number(value):
        return float(value), None
    if isinstance(value, dict) and _is_number(value.get("expected_score")):
        sources = value.get("sources")
        if sources is not None and not (
            isinstance(sources, (list, tuple)) and all(isinstance(s, str) for s in sources)
        ):
            return None, None
        return float(value["expected_score"]), list(sources) if sources else None
    return None, None


def _validate_domain(entry: PriorEntry, records: list[dict]) -> tuple[str, dict, str]:
    """domain_map/param_hint 先验 vs 各 source 的 importance.score 均值。"""
    by_source: dict[str, list[float]] = {}
    for record in records:
        score = _dig(record, "importance.score")
        if _is_number(score):
            source = str(_dig(record, "source") or "?")
            by_source.setdefault(source, []).append(float(score))
    n_scored = sum(len(v) for v in by_source.values())
    observed: dict = {
        "n_scored": n_scored,
        "means": {s: round(sum(v) / len(v), 3) for s, v in by_source.items()},
    }
    if n_scored < _MIN_SAMPLES:
        return "insufficient_data", observed, (
            f"importance.score 样本 {n_scored} < {_MIN_SAMPLES}"
        )
    expected, sources = domain_expectation(entry.value)
    if expected is None:
        return "insufficient_data", observed, (
            f"先验值形状不认识（需数值或 expected_score）：{entry.value!r}"
        )
    pool = [
        score
        for source, scores in by_source.items()
        if sources is None or source in sources
        for score in scores
    ]
    if not pool:
        return "insufficient_data", observed, f"先验指定 sources={sources} 无遥测数据"
    observed_mean = sum(pool) / len(pool)
    observed["observed_mean"] = round(observed_mean, 3)
    diff = observed_mean - expected
    if abs(diff) <= _SCORE_TOLERANCE:
        return "confirmed", observed, f"观测均值 {observed_mean:.2f} ≈ 期望 {expected:.2f}"
    return "conflict", observed, f"观测均值 {observed_mean:.2f} 偏离期望 {expected:.2f}"


def validate_against_telemetry(
    entries: list[PriorEntry], records: list[dict]
) -> list[dict]:
    """先验是假设，遥测是检验（冷启动讨论 §五）。v0 启发式：

    - rhythm 先验 vs 遥测 ``context.hour`` 分布（工作时段假设是否被数据支持）；
    - domain_map/param_hint 先验 vs 各 source 的 ``importance.score`` 均值。

    返回 ``[{"key", "prior", "observed", "verdict", "note"}]``，verdict ∈
    confirmed|conflict|insufficient_data。零记录 → 全部 insufficient_data，不崩溃。
    记录键容错（嵌套 ``context.hour`` 或扁平 ``"context.hour"`` 均可，缺失不报错）。
    """
    records = records or []
    results: list[dict] = []
    for entry in entries:
        if not records:
            verdict, observed, note = "insufficient_data", {}, "零遥测记录"
        elif entry.kind == "rhythm":
            verdict, observed, note = _validate_rhythm(entry, records)
        elif entry.kind in ("domain_map", "param_hint"):
            verdict, observed, note = _validate_domain(entry, records)
        else:
            verdict, observed, note = "insufficient_data", {}, (
                f"v0 不校验 kind={entry.kind}"
            )
        results.append({
            "key": entry.key,
            "prior": entry.value,
            "observed": observed,
            "verdict": verdict,
            "note": note,
        })
    return results

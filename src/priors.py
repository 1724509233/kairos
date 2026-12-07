"""冷启动先验：PriorEntry / PriorsStore（提案人审）/ validate_against_telemetry。

设计见 docs/plans/2026-12-07-phase1-silent-foundation.md Task 4 与 vault 讨论
《冷启动：vault 作为用户模型》。架构＝vault 蒸馏→提案→人审→生效。

治理红线（ROADMAP §六.1）：vault→先验→参数不能自动化——蒸馏产物＝提案
（``review="pending"``），用户批准（``approve``）后才生效；``effective()``
只返回 approved 条目。审计标记不喂 Calibrator（本模块与校准环无耦合）。

四层：identity / world / pulse / journey（pulse 类短半衰期，如 30 天）。
kind：domain_map（生活域地图）| param_hint（偏好→参数提示）| rhythm（节律基线）
| fact | constraint。健康/关系域结构性空白（vault 红线排除），种子中显式标注。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# 四层与 kind 的合法取值（校验用常量，不在 load 时强制——种子文件由编排者保证）
VALID_LAYERS = ("identity", "world", "pulse", "journey")
VALID_KINDS = ("domain_map", "param_hint", "rhythm", "fact", "constraint")

REVIEW_PENDING = "pending"
REVIEW_APPROVED = "approved"
REVIEW_REJECTED = "rejected"

# validate_against_telemetry v0 启发式阈值（常量集中，便于收尾复议）
_MIN_SAMPLES = 5                    # 给出 confirmed/conflict 判定的最小样本数
_RHYTHM_CONFIRM_COVERAGE = 0.6     # rhythm：观测小时落入先验区间的比例 ≥ 此值 → confirmed
_RHYTHM_CONFLICT_COVERAGE = 0.3    # 比例 ≤ 此值 → conflict；之间 → insufficient_data（数据未决）
_SCORE_TOLERANCE = 0.15            # domain/param：|观测均值 − 期望| 容差内 → confirmed


@dataclass
class PriorEntry:
    """一条用户先验（vault 蒸馏产物，人审后生效）。

    ``as_of`` 是记忆日期（"2026-11" 或 "2026-11-17"），新鲜度/decay 依据；
    月粒度按当月 1 日算。``review`` 是人审红线字段：只有 approved 生效。
    """

    key: str                  # 唯一，如 "pref.concise"
    layer: str                # identity|world|pulse|journey
    kind: str                 # domain_map|param_hint|rhythm|fact|constraint
    value: Any                # str/float/dict
    as_of: str                # 记忆日期（如 "2026-11"）——decay 依据
    source_ref: str           # 来历：vault 路径 / repo 文档
    half_life_days: int = 180  # Pulse 类短半衰期（如 30）
    review: str = REVIEW_PENDING  # pending|approved|rejected


def _parse_as_of(as_of: str) -> datetime:
    """解析 as_of：支持 "YYYY-MM-DD" 与 "YYYY-MM"（月粒度按当月 1 日）。"""
    text = as_of.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(
        f"无法解析 as_of: {as_of!r}（支持 'YYYY-MM' 或 'YYYY-MM-DD' 两种粒度）"
    )


def _age_days(as_of: str, now: datetime) -> float:
    """条目年龄（天，浮点）；未来 as_of 记 0（不倒扣新鲜度）。"""
    delta = (now - _parse_as_of(as_of)).total_seconds() / 86400.0
    return max(0.0, delta)


class PriorsStore:
    """先验库：显式路径自管 I/O（不依赖 storage.py，波次 1 并行安全）。

    文件格式：``{"version": 1, "built_from": [...], "entries": [...]}``；
    ``built_from`` 由条目的 source_ref 去重排序派生（来历可追溯）。
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> list[PriorEntry]:
        """读取先验；文件缺失 → []；坏 JSON / 结构错误 → 清晰 ValueError。"""
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"先验文件损坏（{self.path}）：{exc}") from exc
        if not isinstance(raw, dict) or "entries" not in raw:
            raise ValueError(f"先验文件结构错误（缺 entries 键）：{self.path}")
        entries: list[PriorEntry] = []
        for item in raw["entries"]:
            if not isinstance(item, dict):
                raise ValueError(f"先验条目非 dict：{item!r}（{self.path}）")
            try:
                entries.append(PriorEntry(**item))
            except TypeError as exc:
                raise ValueError(f"先验条目字段不符：{item!r}（{self.path}）") from exc
        return entries

    def save(self, entries: list[PriorEntry]) -> None:
        """整体写入（父目录自动创建）。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "built_from": sorted({e.source_ref for e in entries}),
            "entries": [asdict(e) for e in entries],
        }
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def propose(self, entries: list[PriorEntry]) -> None:
        """蒸馏产物＝提案：review 一律强制 "pending"（治理红线），按 key 合并写入。

        重新提案会把同 key 条目重置为 pending（保守方向：宁可再审，不可自动生效）。
        """
        merged = {e.key: e for e in self.load()}
        for entry in entries:
            merged[entry.key] = replace(entry, review=REVIEW_PENDING)
        self.save(list(merged.values()))

    def _set_review(self, key: str, review: str) -> bool:
        """只改 review 字段（其余字段原样保留）；返回 key 是否存在。"""
        entries = self.load()
        hit = False
        for entry in entries:
            if entry.key == key:
                entry.review = review
                hit = True
        if hit:
            self.save(entries)
        return hit

    def approve(self, key: str) -> bool:
        """人审批准：pending→approved（批准后才进 effective）。返回是否存在。"""
        return self._set_review(key, REVIEW_APPROVED)

    def reject(self, key: str) -> bool:
        """人审否决：rejected 条目永不生效。返回是否存在。"""
        return self._set_review(key, REVIEW_REJECTED)

    def effective(self, now: datetime) -> list[tuple[PriorEntry, float]]:
        """当前生效先验：仅 approved，附新鲜度权重 ``0.5 ** (age_days / half_life)``。

        治理红线：pending/rejected 一律不出现。零条目 → 空列表。
        """
        result: list[tuple[PriorEntry, float]] = []
        for entry in self.load():
            if entry.review != REVIEW_APPROVED:
                continue
            age = _age_days(entry.as_of, now)
            weight = 0.5 ** (age / entry.half_life_days)
            result.append((entry, weight))
        return result

    def stale(self, now: datetime) -> list[PriorEntry]:
        """过期先验（age > 2×half_life，严格大于）——提示重蒸馏，不自动删除。"""
        return [
            entry
            for entry in self.load()
            if _age_days(entry.as_of, now) > 2 * entry.half_life_days
        ]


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


def _rhythm_ranges(value: Any) -> Optional[list[tuple[int, int]]]:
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
    ranges = _rhythm_ranges(entry.value)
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


def _domain_expectation(value: Any) -> tuple[Optional[float], Optional[list[str]]]:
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
    expected, sources = _domain_expectation(entry.value)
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
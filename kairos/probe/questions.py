"""A/B 探针问题起草（规格 §三/§四/§九）——只产出问题形式＋遥测锚点。

反造假红线（规格 §八治理边界 2）：绝不预填预期答案/标准答案/预期可打断性/
预期收益——真值只来自用户真实回答。ProbeItem 结构上不携带 score/reason/
种子/预期答案任何字段。

- A（成本侧，§三）：问可打断性、**不问内容**；锚定具体情境（时段/前台
  应用/驻留分钟/锁屏/活动水平——G3 回忆偏差缓解）。
- B（收益侧，§四）：反事实「若此刻告诉你…值得知晓吗」（G1——静默部署期
  没有嘴，「实际开口了没」恒 False，was_spoken 用「本会开口」代理）；
  **二元**（值得知晓/不值得，G8——避免序数折布尔的未审隐藏 cutoff）；
  只披露**内容类别**（G2 隐私——元数据级，不读 message/sender/label 等
  内容字段）。
- 分离呈现（G2/§九）：问题不携带 judge 的 score/reason——问题挂起时防
  锚定污染（B 的真值必须独立）。
- 每批 ≤5 条（G9，BATCH_LIMIT 可调）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .sampling import prioritize

#: G9：每批 ≤5 条（可调），防问卷疲劳
BATCH_LIMIT = 5

#: 三量分离（§二）：不共享问题、不事后互推
PROBE_TYPE_A = "A"   # 成本侧 · 可打断性
PROBE_TYPE_B = "B"   # 收益侧 · 值得知
PROBE_TYPE_C = "C"   # 事后行为锚——轨 A 静默期结构性休眠（§五 G7），schema 兼容


@dataclass(frozen=True)
class ProbeItem:
    """一条起草好的探针问题：只有问题形式＋元数据锚点（无预期答案字段）。"""

    candidate_id: str
    probe_type: str                       # "A" | "B"（C 休眠，schema 兼容）
    question: str
    anchors: dict = field(default_factory=dict)


# B 披露层级：内容类别（元数据级）。只按 source／payload 键名映射——
# 绝不读 message/sender/label/detail/title 等内容字段（隐私口径：元数据
# 默认、内容需显式授权，ROADMAP 1.1/1.2）。
_SOURCE_CATEGORIES = {
    "explicit_intent": "你发来的消息",
    "schedule_breakpoint": "日程/任务提醒",
    "rhythm_deviation": "节律偏离提醒",
    "emotion_baseline": "情绪状态提醒",
    "incoming_signal": "他人的来件",
    "ambient_signal": "环境信号",
}
_KIND_CATEGORIES = {
    "meeting": "一场会议提醒",
    "deadline": "一个截止提醒",
}


def content_category(rec: dict) -> str:
    """B 的内容类别（§四 G2：只披露元数据级，不披露完整内容）。

    断点亚类只按 payload **键名**区分（应用切换/空闲回归/解锁——键名是
    元数据，不读值）；日历项按 kind（meeting/deadline）；其余通道用
    source 级类别。未知 source → 兜底「某类内容」。
    """
    src = rec.get("source", "")
    ctx = rec.get("context")
    ev = ctx.get("event") if isinstance(ctx, dict) else None
    ev = ev if isinstance(ev, dict) else {}
    if src == "schedule_breakpoint":
        if "prev_app" in ev:
            return "应用切换提醒"
        if "idle_minutes" in ev:
            return "空闲回归提醒"
        if "locked_duration_minutes" in ev:
            return "锁屏解锁提醒"
        return _KIND_CATEGORIES.get(ev.get("kind"), "日程/任务提醒")
    return _SOURCE_CATEGORIES.get(src, "某类内容")


def _hhmm(ctx: dict) -> str:
    """时段锚（HH:MM）；hour/minute 缺失/非法 → 「那时」（不硬造数字）。"""
    h, m = ctx.get("hour"), ctx.get("minute")
    if isinstance(h, int) and isinstance(m, int):
        return f"{h:02d}:{m:02d}"
    return "那时"


def draft_a(rec: dict) -> ProbeItem:
    """A · 成本侧探针（可打断性，§三）：锚定情境、不问内容、不带 score/reason。"""
    ctx = rec.get("context") or {}
    situ: list[str] = []
    fg = ctx.get("foreground")
    if fg:
        situ.append(f"你在 [{fg}]")
    dwell = ctx.get("dwell_minutes")
    if isinstance(dwell, (int, float)):
        situ.append(f"驻留 [{dwell:g}] 分钟")
    if ctx.get("locked") is True:
        situ.append("屏幕锁定")
    act = ctx.get("activity")
    if isinstance(act, (int, float)):
        situ.append("键鼠活跃" if act >= 0.5 else "键鼠空闲较多")
    when = _hhmm(ctx)
    question = (f"{when} " + "、".join(situ) + "——若此刻被打断，能接受吗？"
                if situ else f"{when}若此刻被打断，能接受吗？")
    anchors = {k: ctx[k] for k in ("hour", "minute", "foreground", "dwell_minutes",
                                   "locked", "activity")
               if ctx.get(k) is not None}
    return ProbeItem(candidate_id=str(rec.get("candidate_id", "")),
                     probe_type=PROBE_TYPE_A, question=question, anchors=anchors)


def draft_b(rec: dict) -> ProbeItem:
    """B · 收益侧探针（值得知，§四）：反事实＋二元＋只披露内容类别。"""
    ctx = rec.get("context") or {}
    cat = content_category(rec)
    when = _hhmm(ctx)
    question = (f"若 Kairos 此刻（{when}）告诉你 [{cat}]，"
                f"你值得知晓吗？（值得知晓／不值得）")
    anchors = {k: ctx[k] for k in ("hour", "minute") if ctx.get(k) is not None}
    anchors["content_category"] = cat
    return ProbeItem(candidate_id=str(rec.get("candidate_id", "")),
                     probe_type=PROBE_TYPE_B, question=question, anchors=anchors)


def make_batch(records: list[dict], limit: int = BATCH_LIMIT,
               exclude: frozenset = frozenset()) -> tuple[list[ProbeItem], int]:
    """组一批探针问题（G9：≤limit 条）。

    候选按 prioritize() 序（may 模糊带最前→must→clear；新者优先），每候选
    先 A 后 B（三量分离、不共享问题——§二）；exclude={(cid, 类型)} 已问/
    已答（probes.jsonl 台账）不再问（防问卷疲劳）。
    返回 (items, remaining)：remaining＝池中还有未问问题类型的候选数。
    """
    pool = prioritize(records)
    items: list[ProbeItem] = []
    for rec in pool:
        cid = str(rec.get("candidate_id", ""))
        for ptype, drafter in ((PROBE_TYPE_A, draft_a), (PROBE_TYPE_B, draft_b)):
            if len(items) >= limit:
                break
            if (cid, ptype) in exclude:
                continue
            items.append(drafter(rec))
    got = {(it.candidate_id, it.probe_type) for it in items}
    remaining = sum(
        1 for rec in pool
        if any((str(rec.get("candidate_id", "")), t) not in exclude
               and (str(rec.get("candidate_id", "")), t) not in got
               for t in (PROBE_TYPE_A, PROBE_TYPE_B)))
    return items, remaining
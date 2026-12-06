"""校准环多天演示：决策参数随合成反馈有界在线自适应。

⚠️ 合成反馈是"假靶子"（SyntheticFeedbackSource 按事件真实重要性生成）——
演示的是**机制会学**（参数随反馈演化、钳在区间内），不是真校准。
真反馈信号（决策日志 §二.1：隐性行为/稀疏探针/混合）随后插，替换反馈源即可。

跑法（仓库根目录）：
    python -m src.calibration_demo [--epochs 6] [--seed 42]
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter

from .calibration import Calibrator, SyntheticFeedbackSource
from .decision import (
    IMPORTANCE_OVERRIDE_THRESHOLD,
    SOURCE_WEIGHTS,
    DecisionEngine,
    FrequencyBudgetGate,
    Judge,
    QuietHoursGate,
)
from .models import SOURCE_LABELS, Action, CandidateMoment, WorldState
from .synthetic import build_day, mod
from .triggers import (
    AmbientSignalTrigger,
    EmotionBaselineTrigger,
    ExplicitIntentTrigger,
    IncomingSignalTrigger,
    RhythmDeviationTrigger,
    ScheduleBreakpointTrigger,
    TriggerRegistry,
)


def focus_at(minute: int) -> float:
    """专注度曲线（与 src.demo 一致）：两段深度工作 + 晚间放松。"""
    if mod(9, 30) <= minute < mod(11, 30) or mod(14, 0) <= minute < mod(15, 30):
        return 0.9
    if minute >= mod(18):
        return 0.2
    return 0.3


def run_epoch(epoch: int, cal: Calibrator, source: SyntheticFeedbackSource, seed: int) -> dict:
    """跑一个 epoch（合成一天）：逐候选决策 + 收集反馈，epoch 末更新参数。"""
    script = build_day(seed + epoch)
    registry = TriggerRegistry([
        ExplicitIntentTrigger(),
        ScheduleBreakpointTrigger(script.schedule),
        IncomingSignalTrigger(script.incoming),
        AmbientSignalTrigger(script.ambient),
        RhythmDeviationTrigger(),
        EmotionBaselineTrigger(),
    ])
    budget = FrequencyBudgetGate(max_spokes_per_day=2)
    engine = DecisionEngine(gates=[QuietHoursGate(), budget], budget=budget,
                            judge=Judge(calibrator=cal))
    speaks: Counter = Counter()
    for m in range(script.start_minute, script.end_minute + 1):
        now = script.minute_to_datetime(m)
        world = WorldState(now=now, focus=focus_at(m), activity=script.activity[m],
                           emotion=script.emotion[m], user_messages=script.messages.get(m, []))
        for ev in registry.poll_all(world):
            decision = engine.process(CandidateMoment(event=ev, world=world), world)
            if decision.action == Action.SPEAK:
                speaks[ev.source] += 1
            # 反馈只给到达 judge 的候选（veto 是硬边界，feedback 返回 None）
            if decision.vetoed_by is None:
                fb = source.feedback(ev, was_spoken=(decision.action == Action.SPEAK))
                if fb is not None:
                    cal.observe(fb)
    cal.update()
    return {"epoch": epoch, "speaks": dict(speaks),
            "weights": dict(cal.source_weights), "theta": cal.override_threshold}


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairos 校准环多天演示")
    parser.add_argument("--epochs", type=int, default=6)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    cal = Calibrator(dict(SOURCE_WEIGHTS), IMPORTANCE_OVERRIDE_THRESHOLD)  # 冷启动=先验
    source = SyntheticFeedbackSource()

    print("=" * 78)
    print("Kairos 校准环演示 · 合成反馈=假靶子（演示机制会学，非真校准）")
    print(f"epochs={args.epochs} · seed={args.seed} · 冷启动=手调先验")
    print("=" * 78)
    print(f"\n[初始] theta={cal.override_threshold:.3f} · "
          + " ".join(f"{SOURCE_LABELS.get(c, c)}={w:.2f}" for c, w in sorted(cal.source_weights.items())))

    for epoch in range(args.epochs):
        s = run_epoch(epoch, cal, source, args.seed)
        print(f"\n[epoch {epoch}] theta={s['theta']:.3f} · speaks={s['speaks'] or '{}'}")
        print("         weights: " + " ".join(f"{SOURCE_LABELS.get(c, c)}={w:.2f}"
                                               for c, w in sorted(s['weights'].items())))

    print("\n--- 参数演化轨迹（Calibrator.updates）---")
    if not cal.updates:
        print("  （无更新——先验下无过说/漏说可学）")
    for u in cal.updates:
        print(f"  #{u['n']}: theta={u['theta']:.3f} · "
              + " ".join(f"{c}={w:.2f}" for c, w in sorted(u['source_weights'].items())))


if __name__ == "__main__":
    main()
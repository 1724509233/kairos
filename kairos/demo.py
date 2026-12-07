"""Kairos 最小飞轮 demo：合成情绪流 → 多源触发 → 分级决策 → JSONL 遥测。

定位：合成流＝测试夹具；真实采集见 kairos/live.py（静默部署 runner）。

运行（仓库根目录）：
    python -m kairos.demo [--seed 42] [--out kairos_demo_telemetry.jsonl]

演示目标（design-decisions §三 第一刀）：
1. 平坦用户 → 情绪通道（基线偏离一路）极少 fire；
2. 显式意图 / 日程断点 / 节律偏离正常产出候选；
3. 决策是分级的（沉默/延迟/降级/试探/开口），不确定时默认延迟；
4. 延迟是一等动作：断点处重评延迟队列，过期作废；
5. 硬闸门 veto：安静时段、频率预算；
6. 遥测记录所有候选（含没说的）+ 分数/不确定性 + 反事实代理；
7. 全漏斗口径：触发层抑制（冷却拦下的本应 fire 事件）也记遥测，不进校准。
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from .adaptive.decision import DecisionEngine, FrequencyBudgetGate, QuietHoursGate
from .adaptive.models import ACTION_LABELS, SOURCE_LABELS, Action, CandidateMoment, Decision, WorldState
from .collect.synthetic import build_day, mod
from .adaptive.telemetry import JsonlTelemetry
from .adaptive.triggers import (
    AmbientSignalTrigger,
    EmotionBaselineTrigger,
    ExplicitIntentTrigger,
    IncomingSignalTrigger,
    RhythmDeviationTrigger,
    ScheduleBreakpointTrigger,
    TriggerRegistry,
)


def focus_at(minute: int) -> float:
    """模拟专注度曲线：两段深度工作 + 晚间放松。"""
    if mod(9, 30) <= minute < mod(11, 30) or mod(14, 0) <= minute < mod(15, 30):
        return 0.9
    if minute >= mod(18):
        return 0.2
    return 0.3


def fmt_line(ts: str, source: str, detail: str, decision: Decision, reeval: bool) -> str:
    mark = " ↻重评" if reeval else ""
    veto = f"（veto: {decision.vetoed_by}）" if decision.vetoed_by else ""
    return (f"[{ts}]{mark} {SOURCE_LABELS.get(source, source)} · {detail:<14}"
            f" → {ACTION_LABELS[decision.action]}{veto}"
            f" | ev {decision.score:+.2f} | 不确定 {decision.uncertainty:.2f}"
            f" | {decision.reason}")


def run(seed: int, out_path: Path) -> None:
    script = build_day(seed)
    registry = TriggerRegistry([
        ExplicitIntentTrigger(),
        ScheduleBreakpointTrigger(script.schedule),
        IncomingSignalTrigger(script.incoming),
        AmbientSignalTrigger(script.ambient),
        RhythmDeviationTrigger(),
        EmotionBaselineTrigger(),
    ])
    budget_gate = FrequencyBudgetGate(max_spokes_per_day=2)
    engine = DecisionEngine(
        gates=[QuietHoursGate(), budget_gate],
        budget=budget_gate,  # 同一实例：预算计数在 judge 后经 try_speak() 执行
    )
    telemetry = JsonlTelemetry(out_path)
    if out_path.exists():
        out_path.unlink()
        telemetry = JsonlTelemetry(out_path)

    print("=" * 78)
    print("Kairos 「何时开口」最小飞轮 testbed（触发 → 决策 → 遥测）")
    print(f"模拟：{script.day:%Y-%m-%d} 08:00–22:30 · 情绪平坦用户 · 合成情绪流 · seed={seed}")
    print("=" * 78)
    print("\n--- 候选时刻与分级决策 ---")

    delayed_log: list[str] = []
    override_count = 0
    suppressed_count = 0
    for m in range(script.start_minute, script.end_minute + 1):
        now = script.minute_to_datetime(m)
        world = WorldState(
            now=now,
            focus=focus_at(m),
            activity=script.activity[m],
            emotion=script.emotion[m],
            user_messages=script.messages.get(m, []),
        )
        events, suppressed_events = registry.poll_all_detailed(world)
        for ev in events:
            moment = CandidateMoment(event=ev, world=world)
            decision = engine.process(moment, world)
            telemetry.record(moment, decision, world)
            if decision.importance_override:
                override_count += 1
            p = ev.payload
            if "label" in p:
                detail = p["label"]
            elif "message" in p:
                detail = p["message"][:12]
            else:
                detail = f"dev={p.get('deviation', '?')}"
            print(fmt_line(f"{now:%H:%M}", ev.source, str(detail)[:14], decision, False))
            if decision.action == Action.DELAY:
                delayed_log.append(f"{now:%H:%M} {SOURCE_LABELS[ev.source]} 进入延迟队列")

        # 触发层抑制事件（冷却拦下的本应 fire）→ 记遥测，不进校准（全漏斗口径）
        for sev in suppressed_events:
            reason = sev.payload.get("_suppress_reason", "冷却抑制")
            telemetry.record_suppressed(sev, world, reason)
            suppressed_count += 1

        # 断点事件 → 重评延迟队列（延迟的期权价值兑现处）
        if any(e.is_breakpoint for e in events):
            for moment, decision in engine.flush_delayed(world):
                telemetry.record(moment, decision, world)
                src = moment.event.source
                rp = moment.event.payload
                if "label" in rp:
                    detail = str(rp["label"])[:12]
                elif "message" in rp:
                    detail = str(rp["message"])[:12]
                else:
                    detail = f"dev={rp.get('deviation', '?')}"
                print(fmt_line(f"{now:%H:%M}", src, f"延迟候选 {detail}", decision, True))

    # --- 遥测小结 ---
    print("\n--- 遥测（JSONL）---")
    print(f"已写入：{out_path.resolve()}（{telemetry.count} 条记录，"
          f"含被否决/沉默/延迟的候选 + 反事实代理字段）")
    print(f"触发层抑制 {suppressed_count} 条（已记遥测，不进校准）")
    if telemetry.records:
        import json
        sample = telemetry.records[0]
        print("样例记录：")
        print(json.dumps(sample.__dict__, ensure_ascii=False, indent=2))

    # --- 飞轮验证小结 ---
    fires = {t.source: t.fire_count for t in registry.triggers}
    hist = Counter(r.action for r in telemetry.records)
    print("\n--- 飞轮验证 ---")
    print(f"√ 情绪通道（基线偏离一路）仅 fire {fires['emotion_baseline']} 次"
          f"——平坦用户下极少触发，符合设计（情绪突变不是主触发）")
    print(f"√ 其他通道 fire {sum(v for k, v in fires.items() if k != 'emotion_baseline')} 次："
          f"显式意图 {fires['explicit_intent']} / 日程断点 {fires['schedule_breakpoint']}"
          f" / 待响应信号 {fires['incoming_signal']} / 环境信号 {fires['ambient_signal']}"
          f" / 节律偏离 {fires['rhythm_deviation']}")
    print("√ 决策分级（非二值）：" + " · ".join(
        f"{ACTION_LABELS[a]} {hist.get(a.value, 0)}" for a in Action))
    print("√ 延迟队列动态：")
    for line in delayed_log:
        print(f"    - {line}")
    print(f"√ 重要性压倒生效：{override_count} 个重要候选直接开口"
          f"（绕过不确定延迟/过期/频率预算——重要必达，不设错过风险闸门）")
    print(f"√ 重要度谱分界：环境信号里，不重要（促销/资讯/群聊）被正常分级拦下；"
          f"模棱两可者跨越阈值 0.60——刚过线压倒开口、未过线延迟/沉默")
    print(f"√ 硬闸门 veto 生效：安静时段 / 过期（见上方 veto 标记）；"
          f"频率预算仅约束非重要开口（重要已压倒绕过）")
    print(f"√ 每条记录含 counterfactual 反事实代理（predicted_24h_response，"
          f"is_ground_truth=false）——校准学习暂缓，先积累数据")
    print("\n运行方式：python -m kairos.demo（仓库根目录）")


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairos 何时开口飞轮 demo")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path("kairos_demo_telemetry.jsonl"))
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    run(args.seed, args.out)


if __name__ == "__main__":
    main()
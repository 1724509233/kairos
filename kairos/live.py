"""静默部署 runner（阶段 1 · Task 6，出口闸门：真实触发源接电）。

**静默保证（呈现 0–1 档）**：本 runner 没有任何面向用户的输出通道——
只有控制台运维日志（启动行/事件行/收尾小结，运维可见，非「开口」）。
决策照记（全漏斗遥测），SPEAK 也**不执行**（没有嘴）：分级动作只进
telemetry.jsonl，不产生任何用户可见行为。quiet hours 闸门照常生效
（静默期无开口，决策仍分级记录）。

每 tick 流程（docs/plans/2026-12-07-phase1-silent-foundation.md Task 6）：
① OffSwitch 检查（下班开关置位 → 停止全部采集面并退出）；
② 轮询 collectors（焦点切换/空闲回归/锁屏解锁）＋日历断点
   （IcsCalendarSource.to_schedule_items → ScheduleBreakpointTrigger）
   ＋节律偏离（真实 activity）；
③ 构建 WorldState：activity=IdleTransitionCollector.sample_activity()；
   focus=0.3 常量（**专注度感知暂缓**——真实专注度属感知管线，见已定决策 5）；
   emotion=None → 情绪通道静默（EmotionBaselineTrigger 无输入即不 fire）；
④ engine.process ＋ 断点事件触发 flush_delayed（延迟队列重评）；
⑤ 遥测 → data-dir/telemetry.jsonl（单独一张表）；原始事件 → EventLog
   （append＋定期 prune）；最近 WorldState → RingBuffer（**不落盘**）；
⑥ 触发层抑制事件 → record_suppressed（全漏斗口径，不进校准）。

运行（仓库根目录）：
    python -m kairos.live [--minutes 60] [--calendar-dir DIR] [--data-dir data]
                       [--fixture] [--tick-seconds 60]

- 默认按平台分派真实后端：win32 → WinSystemBackend（ctypes）；
  darwin → MacSystemBackend（osascript/ioreg，纯 stdlib）；其他平台
  → 清晰报错退出码非 0。
- --fixture：FakeSystemBackend＋合成日程（测试/演示，不碰真实系统；
  此模式下 --calendar-dir 被忽略）。
- --calendar-dir 未指定或目录无 .ics → 日历通道静默缺席（不报错）。
- 下班开关标志文件：<data-dir>/off.flag（存在＝下班，每 tick 首查）。
- 隐私口径：元数据默认（PrivacyPolicy.allow_content=False）；
  内容字段（窗口标题/日历标题）需显式授权，本 runner 不提供授权入口。
- 数据本地化（PRD §7）：全部写本地 --data-dir（默认 data/），无网络。
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from .collect import (
    FakeSystemBackend,
    FocusShiftCollector,
    IcsCalendarSource,
    IdleTransitionCollector,
    LockSessionCollector,
    MacSystemBackend,
    OffSwitch,
    PrivacyPolicy,
    SystemBackend,
    WinSystemBackend,
)
from .adaptive.decision import DecisionEngine, FrequencyBudgetGate, QuietHoursGate
from .adaptive.models import ACTION_LABELS, SOURCE_LABELS, Action, CandidateMoment, Decision, WorldState
from .store import EventLog, RingBuffer, StorageConfig
from .adaptive.telemetry import JsonlTelemetry
from .adaptive.triggers import (
    EmotionBaselineTrigger,
    RhythmDeviationTrigger,
    ScheduleBreakpointTrigger,
    ScheduleItem,
    TriggerRegistry,
)

#: 专注度常量（已定决策 5：专注度感知暂缓——真实专注度属感知管线，v0 用常量）
FOCUS_V0 = 0.3

#: 下班开关标志文件名（位于 data-dir 下；存在＝下班，扩展到全部采集面）
OFF_SWITCH_FILENAME = "off.flag"

#: EventLog 定期修剪间隔（tick 数）；收尾时再做一次最终 prune
PRUNE_EVERY_TICKS = 60


@dataclass
class LiveSummary:
    """收尾运维小结（运维日志口径，不是给用户的话）。"""

    ticks: int                                # 实际 tick 数
    minutes_run: float                        # 运行时长（分钟）
    candidates: int                           # judge 候选数（触发层 fire 产出）
    suppressed: int = 0                       # 触发层抑制数（已记遥测，不进校准）
    reevaluations: int = 0                    # 断点处延迟队列重评数
    speak_not_executed: int = 0               # SPEAK 决策数——一律不执行（没有嘴）
    actions: dict = field(default_factory=dict)  # action.value → 次数（含重评）
    telemetry_path: str = ""                  # 遥测文件路径（运维可见）
    event_log_path: str = ""                  # 原始事件日志路径
    stop_reason: str = "time_up"              # time_up | off_switch | interrupted


class LiveRunner:
    """静默部署 runner：真实采集 → 触发 → 决策 → 遥测，无任何用户输出通道。

    可注入项（测试/演示）：backend（FakeSystemBackend）、clock/sleep
    （确定性运行）、storage（tmp data-dir）、off_switch、fixture_items
    （合成日程）。clock 默认 datetime.now、sleep 默认 time.sleep。
    """

    def __init__(
        self,
        backend: SystemBackend,
        policy: Optional[PrivacyPolicy] = None,
        calendar_source: Optional[IcsCalendarSource] = None,
        fixture_items: Optional[list[ScheduleItem]] = None,
        off_switch: Optional[OffSwitch] = None,
        storage: Optional[StorageConfig] = None,
        clock: Callable[[], datetime] = datetime.now,
        sleep: Callable[[float], None] = time.sleep,
        tick_seconds: float = 60.0,
        minutes: float = 60.0,
        focus: float = FOCUS_V0,
    ) -> None:
        self.backend = backend
        self.policy = policy if policy is not None else PrivacyPolicy()
        self.calendar_source = calendar_source
        self.fixture_items = fixture_items
        self.storage = storage if storage is not None else StorageConfig()
        self.off_switch = off_switch if off_switch is not None else OffSwitch(
            self.storage.root / OFF_SWITCH_FILENAME)
        self.clock = clock
        self.sleep = sleep
        self.tick_seconds = tick_seconds
        self.minutes = minutes
        self.focus = focus  # 0.3 常量——专注度感知暂缓（docstring 见模块头）

        # --- 采集面：焦点/空闲/锁屏 collector（真实系统，经注入后端） ---
        self.focus_shift = FocusShiftCollector(backend, self.policy)
        self.idle_transition = IdleTransitionCollector(backend)
        self.lock_session = LockSessionCollector(backend)

        # --- 日历断点：items 每 tick 刷新（fixture 合成日程 / .ics 扫描） ---
        self.schedule_trigger = ScheduleBreakpointTrigger([])

        # --- 节律（真实 activity）＋情绪（emotion=None → 静默） ---
        self.rhythm_trigger = RhythmDeviationTrigger()
        self.emotion_trigger = EmotionBaselineTrigger()

        self.registry = TriggerRegistry([
            self.focus_shift,
            self.idle_transition,
            self.lock_session,
            self.schedule_trigger,
            self.rhythm_trigger,
            self.emotion_trigger,
        ])

        # --- 决策引擎：quiet hours 闸门照常（静默期无开口，决策仍分级记录） ---
        budget_gate = FrequencyBudgetGate(max_spokes_per_day=2)
        self.engine = DecisionEngine(
            gates=[QuietHoursGate(), budget_gate],
            budget=budget_gate,  # 同一实例：预算计数在 judge 后经 try_speak() 执行
        )

        # --- 存储三层：遥测单独一张表／事件日志 TTL／瞬时环形缓冲不落盘 ---
        self.telemetry = JsonlTelemetry(self.storage.telemetry_path)
        self.event_log = EventLog(self.storage.event_log_path,
                                  ttl_days=self.storage.event_ttl_days)
        self.ring = RingBuffer(capacity=120)  # 分钟级快照 ≈ 2 小时，绝不落盘

        # --- 运维小结计数 ---
        self._ticks = 0
        self._candidates = 0
        self._actions: Counter = Counter()
        self._suppressed = 0
        self._reevaluations = 0

    # -- 每 tick 现场 -------------------------------------------------------
    def _refresh_schedule_items(self) -> None:
        """刷新日历断点 items：fixture 合成日程 > .ics 扫描 > 空（静默缺席）。"""
        if self.fixture_items is not None:
            self.schedule_trigger.items = self.fixture_items
        elif self.calendar_source is not None:
            self.schedule_trigger.items = self.calendar_source.to_schedule_items()
        # 两者皆无 → items 保持空：日历通道静默缺席（不报错）

    def _build_world(self, now: datetime) -> WorldState:
        """构建现场快照：activity=真实采样；focus=常量（专注度感知暂缓）；
        emotion=None → 情绪通道静默；foreground/dwell_minutes/locked=探针
        锚点（只存入遥测，judge 不消费——不改决策规则）。

        注意：本方法在 registry.poll_all 之前跑，focus_shift 的驻留起点
        `_since` 反映上一 tick 的状态——一 tick（默认 60s）粒度可接受。
        """
        return WorldState(
            now=now,
            focus=self.focus,
            activity=self.idle_transition.sample_activity(),
            emotion=None,
            foreground=self.backend.foreground_process(),
            dwell_minutes=self.focus_shift.current_dwell_minutes(now),
            locked=self.backend.is_locked(),
        )

    def _tick(self, now: datetime) -> None:
        """单 tick：轮询 → 决策 → 遥测/事件日志/环形缓冲 → 抑制记录。"""
        self._refresh_schedule_items()
        world = self._build_world(now)

        fired, suppressed = self.registry.poll_all_detailed(world)

        # ④ 候选处理：engine.process → 遥测（SPEAK 也不执行——没有嘴）
        for ev in fired:
            self.event_log.append({
                "timestamp": ev.timestamp.isoformat(),
                "source": ev.source,
                "strength": ev.strength,
                "confidence": ev.confidence,
                "is_breakpoint": ev.is_breakpoint,
                "payload": ev.payload,
            })
            moment = CandidateMoment(event=ev, world=world)
            decision = self.engine.process(moment, world)
            self.telemetry.record(moment, decision, world)
            self._candidates += 1
            self._actions[decision.action.value] += 1
            self._log_event(ev, decision)

        # 断点事件 → 重评延迟队列（延迟的期权价值兑现处）
        if any(e.is_breakpoint for e in fired):
            for moment, decision in self.engine.flush_delayed(world):
                self.telemetry.record(moment, decision, world)
                self._reevaluations += 1
                self._actions[decision.action.value] += 1
                self._log_reeval(moment, decision)

        # ⑥ 触发层抑制（冷却拦下的本应 fire）→ 记遥测，不进校准（全漏斗口径）
        for sev in suppressed:
            reason = sev.payload.get("_suppress_reason", "冷却抑制")
            self.telemetry.record_suppressed(sev, world, reason)
            self._suppressed += 1

        # ⑤ 最近 WorldState → RingBuffer（内存，不落盘）
        self.ring.append(world)
        self._ticks += 1

        # EventLog 定期 prune（收尾时另有最终 prune）
        if self._ticks % PRUNE_EVERY_TICKS == 0:
            self.event_log.prune(now)

    # -- 运维日志（控制台，非用户输出通道） ---------------------------------
    @staticmethod
    def _event_detail(payload: dict) -> str:
        """事件摘要（运维日志用）：detail/label/message 依次回退，再退到节律偏离值。"""
        return str(payload.get("detail") or payload.get("label") or payload.get("message")
                   or (f"dev={payload['deviation']}" if "deviation" in payload else ""))[:24]

    def _log_event(self, ev, decision: Decision) -> None:
        detail = self._event_detail(ev.payload)
        veto = f"（veto: {decision.vetoed_by}）" if decision.vetoed_by else ""
        print(f"[live {ev.timestamp:%H:%M:%S}] "
              f"{SOURCE_LABELS.get(ev.source, ev.source)} · {detail}"
              f" → {ACTION_LABELS[decision.action]}{veto}", flush=True)

    def _log_reeval(self, moment: CandidateMoment, decision: Decision) -> None:
        detail = self._event_detail(moment.event.payload)
        print(f"[live {moment.event.timestamp:%H:%M:%S}] "
              f"延迟重评 · {detail} → {ACTION_LABELS[decision.action]}", flush=True)

    # -- 主循环 ---------------------------------------------------------------
    def run(self) -> LiveSummary:
        """限时运行主循环；到点/下班开关/中断收尾，返回运维小结。"""
        mode = "fixture" if self.fixture_items is not None else "真实采集"
        cal_desc = ("合成日程" if self.fixture_items is not None
                    else (f"目录 {self.calendar_source.directory}"
                          if self.calendar_source is not None else "缺席（静默）"))
        print(f"[live] 静默部署 runner 启动 · 模式={mode} · tick={self.tick_seconds:g}s"
              f" · 限时={self.minutes:g}min", flush=True)
        print(f"[live] 数据目录={self.storage.root} · 下班开关标志={self.off_switch.path}"
              f"（存在＝下班） · 日历通道={cal_desc}", flush=True)

        start = self.clock()
        deadline = start + timedelta(minutes=self.minutes)
        stop_reason = "time_up"
        last_now = start
        try:
            while True:
                now = self.clock()
                if now >= deadline:
                    break
                # ① OffSwitch 检查：关 → 停止全部采集面并退出（先于任何轮询）
                if self.off_switch.is_off():
                    stop_reason = "off_switch"
                    print("[live] 检测到下班开关——停止采集并退出（全部采集面已关）",
                          flush=True)
                    break
                self._tick(now)
                last_now = now
                self.sleep(self.tick_seconds)
        except KeyboardInterrupt:
            stop_reason = "interrupted"
            print("[live] 手动中断——收尾", flush=True)

        # 收尾：最终 prune＋小结
        self.event_log.prune(self.clock())
        return LiveSummary(
            ticks=self._ticks,
            minutes_run=max(0.0, (last_now - start).total_seconds() / 60.0),
            candidates=self._candidates,
            actions=dict(self._actions),
            suppressed=self._suppressed,
            reevaluations=self._reevaluations,
            speak_not_executed=self._actions.get(Action.SPEAK.value, 0),
            telemetry_path=str(self.storage.telemetry_path),
            event_log_path=str(self.storage.event_log_path),
            stop_reason=stop_reason,
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

_STOP_LABELS = {"time_up": "到点", "off_switch": "下班开关", "interrupted": "手动中断"}


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """命令行解析（契约：--minutes/--calendar-dir/--data-dir/--fixture/--tick-seconds）。"""
    parser = argparse.ArgumentParser(
        prog="python -m kairos.live",
        description="Kairos 静默部署 runner（0–1 档：只观察＋记录，无面向用户输出通道）",
    )
    parser.add_argument("--minutes", type=float, default=60.0,
                        help="限时运行（分钟），默认 60")
    parser.add_argument("--calendar-dir", type=Path, default=None,
                        help="日历 .ics 目录；未指定或无 .ics → 日历通道静默缺席")
    parser.add_argument("--data-dir", type=Path, default=Path("data"),
                        help="本地数据目录（遥测/事件日志/下班开关），默认 data/")
    parser.add_argument("--fixture", action="store_true",
                        help="测试/演示夹具：FakeSystemBackend＋合成日程，不碰真实系统"
                             "（此模式下 --calendar-dir 被忽略）")
    parser.add_argument("--tick-seconds", type=float, default=60.0,
                        help="tick 间隔（秒），默认 60")
    return parser.parse_args(argv)


def make_system_backend() -> SystemBackend:
    """平台分派真实采集后端：win32→Win／darwin→Mac；其他平台清晰报错。"""
    if sys.platform == "win32":
        return WinSystemBackend()
    if sys.platform == "darwin":
        return MacSystemBackend()
    raise RuntimeError(f"不支持的平台：{sys.platform}（仅 Windows/macOS）")


def build_runner(args: argparse.Namespace,
                 clock: Callable[[], datetime] = datetime.now,
                 sleep: Callable[[float], None] = time.sleep) -> LiveRunner:
    """按 CLI 参数装配 runner。--fixture → 合成后端＋合成日程；
    默认按平台分派（make_system_backend；不支持的平台 RuntimeError 由 main 捕获报错）。"""
    storage = StorageConfig(root=args.data_dir)
    off_switch = OffSwitch(storage.root / OFF_SWITCH_FILENAME)

    if args.fixture:
        if args.calendar_dir:
            print("[live] --fixture 模式使用合成日程，--calendar-dir 被忽略", flush=True)
        backend: SystemBackend = FakeSystemBackend(foreground="kairos-live-fixture.exe")
        anchor = clock()  # 合成日程锚定在启动时刻（短运行内可观察到断点 fire）
        fixture_items = [
            ScheduleItem(label="fixture-meeting-a",
                         start=anchor - timedelta(minutes=30),
                         end=anchor + timedelta(seconds=30), kind="meeting"),
            ScheduleItem(label="fixture-meeting-b",
                         start=anchor - timedelta(minutes=30),
                         end=anchor + timedelta(seconds=90), kind="meeting"),
        ]
        return LiveRunner(
            backend=backend, policy=PrivacyPolicy(),
            fixture_items=fixture_items,
            off_switch=off_switch, storage=storage,
            clock=clock, sleep=sleep,
            tick_seconds=args.tick_seconds, minutes=args.minutes,
        )

    backend = make_system_backend()  # 不支持的平台 → RuntimeError("不支持的平台：…")
    calendar = (IcsCalendarSource(args.calendar_dir, PrivacyPolicy())
                if args.calendar_dir else None)
    return LiveRunner(
        backend=backend, policy=PrivacyPolicy(),
        calendar_source=calendar,
        off_switch=off_switch, storage=storage,
        clock=clock, sleep=sleep,
        tick_seconds=args.tick_seconds, minutes=args.minutes,
    )


def print_summary(s: LiveSummary) -> None:
    """打印运维小结（运维日志，不是给用户的话）。"""
    dist = " · ".join(f"{ACTION_LABELS[a]} {s.actions.get(a.value, 0)}"
                      for a in Action) or "无"
    print("=" * 62, flush=True)
    print("[live] 运维小结（运维日志，非用户输出）", flush=True)
    print(f"[live] 运行 {s.ticks} tick · {s.minutes_run:.1f} 分钟 · "
          f"停止原因：{_STOP_LABELS.get(s.stop_reason, s.stop_reason)}", flush=True)
    print(f"[live] 候选 {s.candidates} · 动作分布：{dist} · "
          f"延迟重评 {s.reevaluations}", flush=True)
    print(f"[live] 触发层抑制 {s.suppressed} 条（已记遥测，不进校准）", flush=True)
    print(f"[live] SPEAK 决策 {s.speak_not_executed} 次——均未执行"
          f"（静默部署，没有嘴）", flush=True)
    print(f"[live] 遥测：{s.telemetry_path}", flush=True)
    print(f"[live] 事件日志：{s.event_log_path}", flush=True)
    print("[live] 静默保证（0–1 档）：全程无面向用户输出通道；决策照记", flush=True)
    print("=" * 62, flush=True)


def main(argv: Optional[list[str]] = None, *,
         clock: Optional[Callable[[], datetime]] = None,
         sleep: Optional[Callable[[float], None]] = None) -> int:
    """入口：装配 runner → 限时运行 → 运维小结。返回进程退出码。

    clock/sleep 仅供测试注入（默认 datetime.now/time.sleep）。
    非 win32 默认后端 → stderr 清晰报错，退出码 2（非 0）。
    """
    args = parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        runner = build_runner(args,
                              clock=clock or datetime.now,
                              sleep=sleep or time.sleep)
    except RuntimeError as exc:
        print(f"[live] 启动失败：{exc}（真实采集仅支持 Windows；"
              f"测试/演示请用 --fixture）", file=sys.stderr, flush=True)
        return 2
    summary = runner.run()
    print_summary(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
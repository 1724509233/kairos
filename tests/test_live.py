"""静默部署 runner 单测（Task 6）：注入 FakeClock/FakeSleep＋tmp data-dir，
不依赖真实系统与真实时间；钉住静默保证、下班开关立即退出、数据落盘位置、
平台分派（win32/darwin/其他）、日历通道静默缺席、focus 常量与情绪通道静默。"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from kairos.adaptive.models import WorldState
from kairos.collect import FakeSystemBackend, IcsCalendarSource, OffSwitch, PrivacyPolicy
from kairos.live import (
    FOCUS_V0,
    OFF_SWITCH_FILENAME,
    LiveRunner,
    build_runner,
    main,
    parse_args,
)
from kairos.store import StorageConfig

T0 = datetime(2026, 12, 7, 10, 0)  # 周一上午——避开 quiet hours（22:00–07:30）


class FakeClock:
    """注入时钟：每次调用前进 step（确定性运行，不依赖真实时间）。"""

    def __init__(self, start: datetime = T0, step: timedelta = timedelta(seconds=30)) -> None:
        self.now = start
        self.step = step

    def __call__(self) -> datetime:
        t = self.now
        self.now += self.step
        return t


def fake_sleep(seconds: float) -> None:
    """注入睡眠：no-op（tick-seconds 0 或注入时钟时不真等）。"""
    return None


def _fixture_args(data_dir: Path, minutes: float = 2.0) -> list[str]:
    return ["--fixture", "--minutes", str(minutes), "--tick-seconds", "0",
            "--data-dir", str(data_dir)]


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


# ---------------------------------------------------------------------------
# 1. --fixture 限时运行：跑通不崩＋数据落盘位置正确（tmp data-dir）
# ---------------------------------------------------------------------------

def test_fixture_run_completes_and_writes_data(tmp_path):
    rc = main(_fixture_args(tmp_path), clock=FakeClock(), sleep=fake_sleep)
    assert rc == 0

    telemetry_path = tmp_path / "telemetry.jsonl"
    event_path = tmp_path / "events.jsonl"
    assert telemetry_path.exists(), "决策遥测必须落在 data-dir/telemetry.jsonl"
    assert event_path.exists(), "原始事件必须落在 data-dir/events.jsonl"

    records = _read_jsonl(telemetry_path)
    events = _read_jsonl(event_path)
    assert len(records) >= 2, "合成日程断点应至少产出候选并记遥测"
    assert len(events) >= 2
    # 全漏斗字段钉住：candidate_id 非空；事件行含 timestamp/source
    for rec in records:
        assert rec["candidate_id"]
        assert rec["stage"] in ("judge", "trigger_suppressed")
    for ev in events:
        assert "timestamp" in ev and "source" in ev


def test_summary_counts_are_consistent(tmp_path):
    """运维小结口径自洽：候选数/动作分布/被压数/SPEAK 不执行计数与遥测文件一致。"""
    args = parse_args(_fixture_args(tmp_path))
    runner = build_runner(args, clock=FakeClock(), sleep=fake_sleep)
    s = runner.run()

    assert s.stop_reason == "time_up"
    assert s.ticks > 0
    assert s.candidates >= 2
    # 动作分布（含重评）＝ judge 记录数；SPEAK 不执行计数＝动作分布中的 speak
    assert sum(s.actions.values()) == s.candidates + s.reevaluations
    assert s.speak_not_executed == s.actions.get("speak", 0)
    # 遥测文件行数＝候选＋重评＋被压（全漏斗）
    records = _read_jsonl(tmp_path / "telemetry.jsonl")
    assert len(records) == s.candidates + s.reevaluations + s.suppressed
    assert s.telemetry_path == str(tmp_path / "telemetry.jsonl")
    assert s.event_log_path == str(tmp_path / "events.jsonl")


def test_ring_buffer_holds_recent_worlds_in_memory(tmp_path):
    """最近 WorldState → RingBuffer（内存，不落盘）；每 tick 一条。"""
    args = parse_args(_fixture_args(tmp_path))
    runner = build_runner(args, clock=FakeClock(), sleep=fake_sleep)
    s = runner.run()
    assert len(runner.ring) == s.ticks
    # 世界快照：focus=0.3 常量（专注度感知暂缓）；emotion=None → 情绪通道静默
    for world in runner.ring.latest():
        assert world.focus == FOCUS_V0 == 0.3
        assert world.emotion is None
    # 情绪触发器零 fire（emotion=None → 静默）
    assert runner.emotion_trigger.fire_count == 0
    # RingBuffer 结构上不落盘：data-dir 下没有 ring 相关文件
    assert not list(tmp_path.glob("*ring*"))


def test_build_world_fills_foreground_and_dwell(tmp_path):
    """_build_world 填充 foreground+dwell_minutes（探针锚点，只存不决策）；
    隐私红线：只读进程名（元数据），窗口标题（内容字段）绝不被读取。"""
    backend = FakeSystemBackend(foreground="TestApp", title="机密文档.docx - Word")
    runner = LiveRunner(
        backend=backend, policy=PrivacyPolicy(),
        off_switch=OffSwitch(tmp_path / OFF_SWITCH_FILENAME),
        storage=StorageConfig(root=tmp_path),
        clock=FakeClock(), sleep=fake_sleep,
        tick_seconds=0.0, minutes=1.0,
    )
    # 首次 poll 前：驻留起点未建档 → dwell=None；foreground 照常填
    w0 = runner._build_world(T0)
    assert w0.foreground == "TestApp"
    assert w0.dwell_minutes is None
    # poll 建档后：dwell 按 now 计算（_build_world 先于 registry.poll_all 跑，
    # _since 反映上一 tick——一 tick 粒度可接受，不改 poll 顺序）
    runner.focus_shift.poll(WorldState(now=T0))
    w1 = runner._build_world(T0 + timedelta(minutes=7))
    assert w1.foreground == "TestApp"
    assert w1.dwell_minutes == pytest.approx(7.0)
    # focus 维持常量（前台应用 ≠ focus，勿混）；emotion 仍静默
    assert w1.focus == FOCUS_V0 == 0.3 and w1.emotion is None
    # 隐私红线：窗口标题（内容字段）从未被读取
    assert backend.calls.get("window_title", 0) == 0


def test_build_world_fills_locked(tmp_path):
    """_build_world 填充 locked（锁屏状态=元数据探针锚点，只存不决策）；
    WorldState.locked 默认 None（向后兼容：旧构造不受影响）。"""
    # 默认构造（不带 locked）→ None
    assert WorldState(now=T0).locked is None
    # FakeSystemBackend(locked=True/False) → world.locked 如实填充
    for locked_state in (True, False):
        backend = FakeSystemBackend(foreground="TestApp", locked=locked_state)
        runner = LiveRunner(
            backend=backend, policy=PrivacyPolicy(),
            off_switch=OffSwitch(tmp_path / OFF_SWITCH_FILENAME),
            storage=StorageConfig(root=tmp_path),
            clock=FakeClock(), sleep=fake_sleep,
            tick_seconds=0.0, minutes=1.0,
        )
        w = runner._build_world(T0)
        assert w.locked is locked_state
        # 隐私红线：is_locked 只出布尔元数据；窗口标题从未被读取
        assert backend.calls.get("window_title", 0) == 0


# ---------------------------------------------------------------------------
# 2. OffSwitch 置位 → 立即退出（不采集）
# ---------------------------------------------------------------------------

def test_off_switch_exits_immediately_without_collecting(tmp_path):
    (tmp_path / OFF_SWITCH_FILENAME).touch()  # 下班开关置位
    args = parse_args(_fixture_args(tmp_path, minutes=60.0))
    runner = build_runner(args, clock=FakeClock(step=timedelta(minutes=1)), sleep=fake_sleep)
    s = runner.run()

    assert s.stop_reason == "off_switch"
    assert s.ticks == 0
    assert s.candidates == 0 and s.suppressed == 0
    # 立即退出＝任何采集面都未触碰（后端零调用、遥测零记录）
    assert runner.backend.calls == {}
    assert runner.telemetry.count == 0


# ---------------------------------------------------------------------------
# 3. 不支持的平台（非 win32/darwin）默认后端 → 清晰报错退出码非 0；--fixture 不受平台限制
# ---------------------------------------------------------------------------

def test_non_win32_default_backend_errors_with_clear_message(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "linux")
    rc = main(["--data-dir", str(tmp_path), "--minutes", "1"],
              clock=FakeClock(), sleep=fake_sleep)
    assert rc != 0, "非 win32 默认后端必须报错退出"
    err = capsys.readouterr().err
    assert "Windows" in err, "报错信息须清晰指明平台要求"


def test_fixture_mode_works_on_non_win32(tmp_path, monkeypatch):
    """--fixture 注入 FakeSystemBackend——非 win32 也能跑（测试/演示可移植）。"""
    monkeypatch.setattr(sys, "platform", "linux")
    rc = main(_fixture_args(tmp_path), clock=FakeClock(), sleep=fake_sleep)
    assert rc == 0


def test_make_system_backend_dispatches_by_platform(monkeypatch):
    """平台分派：darwin→Mac／win32→Win（哨兵替身，免真 windll）／其他→清晰报错。"""
    import kairos.live as live_mod
    from kairos.collect import MacSystemBackend

    monkeypatch.setattr(sys, "platform", "darwin")
    assert isinstance(live_mod.make_system_backend(), MacSystemBackend)

    sentinel = object()
    monkeypatch.setattr(live_mod, "WinSystemBackend", lambda: sentinel)
    monkeypatch.setattr(sys, "platform", "win32")
    assert live_mod.make_system_backend() is sentinel

    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(RuntimeError, match="不支持的平台"):
        live_mod.make_system_backend()


# ---------------------------------------------------------------------------
# 4. 日历通道：目录未指定或无 .ics → 静默缺席（不报错）
# ---------------------------------------------------------------------------

def test_missing_calendar_dir_is_silent_absence(tmp_path):
    data = tmp_path / "data"
    backend = FakeSystemBackend(foreground="code.exe")
    runner = LiveRunner(
        backend=backend,
        policy=PrivacyPolicy(),
        calendar_source=IcsCalendarSource(tmp_path / "no_such_cal", PrivacyPolicy()),
        off_switch=OffSwitch(data / OFF_SWITCH_FILENAME),
        storage=StorageConfig(root=data),
        clock=FakeClock(), sleep=fake_sleep,
        tick_seconds=0.0, minutes=1.0,
    )
    s = runner.run()
    assert s.stop_reason == "time_up"
    assert runner.schedule_trigger.items == [], "无 .ics → 日历通道空列表，不报错"
    # 无日历承诺事件产出（kind="meeting" 仅来自日历通道）
    events = _read_jsonl(data / "events.jsonl") if (data / "events.jsonl").exists() else []
    assert all(ev["payload"].get("kind") != "meeting" for ev in events)


def test_calendar_items_flow_into_schedule_trigger(tmp_path):
    """指定含 .ics 的目录 → to_schedule_items 流入 ScheduleBreakpointTrigger。"""
    cal_dir = tmp_path / "cal"
    cal_dir.mkdir()
    now = T0
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\n"
        f"DTSTART:{now:%Y%m%dT%H%M%S}\r\n"
        f"DTEND:{now + timedelta(minutes=30):%Y%m%dT%H%M%S}\r\n"
        "SUMMARY:周会\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    (cal_dir / "week.ics").write_text(ics, encoding="utf-8")

    data = tmp_path / "data"
    runner = LiveRunner(
        backend=FakeSystemBackend(foreground="code.exe"),
        policy=PrivacyPolicy(),
        calendar_source=IcsCalendarSource(cal_dir, PrivacyPolicy()),
        off_switch=OffSwitch(data / OFF_SWITCH_FILENAME),
        storage=StorageConfig(root=data),
        clock=FakeClock(), sleep=fake_sleep,
        tick_seconds=0.0, minutes=1.0,
    )
    runner.run()
    items = runner.schedule_trigger.items
    assert len(items) == 1
    # 未授权 → label 仅存在＋时间（元数据默认），不含「周会」
    assert items[0].label.startswith("calendar@")
    assert "周会" not in items[0].label
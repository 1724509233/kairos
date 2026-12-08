"""采集层单测（Task 2 · 采集接电）：全部注入 FakeSystemBackend / tmp_path，
不依赖真实系统状态；隐私默认行为（元数据默认、内容需授权）必须被钉住。"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from kairos.collect import (
    CalendarEntry,
    FakeSystemBackend,
    FocusShiftCollector,
    IdleTransitionCollector,
    IcsCalendarSource,
    LockSessionCollector,
    OffSwitch,
    PrivacyPolicy,
    SystemBackend,
    WinSystemBackend,
)
from kairos.adaptive.models import WorldState
from kairos.adaptive.triggers import ScheduleBreakpointTrigger

T0 = datetime(2026, 12, 7, 10, 0)


# ---------------------------------------------------------------------------
# 1. 焦点切换：驻留门槛 + payload 元数据 + 断点标记
# ---------------------------------------------------------------------------

def test_focus_shift_respects_dwell_and_fires_once():
    backend = FakeSystemBackend(foreground="code.exe")
    c = FocusShiftCollector(backend, PrivacyPolicy(), dwell_minutes=10)

    assert c.poll(WorldState(now=T0)) is None  # 首次观察只建档，不 fire
    backend.set_foreground("chrome.exe")
    assert c.poll(WorldState(now=T0 + timedelta(minutes=5))) is None  # 驻留不足 dwell
    backend.set_foreground("code.exe")
    assert c.poll(WorldState(now=T0 + timedelta(minutes=6))) is None  # 切回，驻留仍不足
    backend.set_foreground("chrome.exe")
    ev = c.poll(WorldState(now=T0 + timedelta(minutes=20)))  # 驻留 14 分钟 ≥ 10 → fire
    assert ev is not None
    assert ev.source == "schedule_breakpoint"
    assert ev.is_breakpoint is True
    assert ev.payload["kind"] == "task_breakpoint"
    assert ev.payload["prev_app"] == "code.exe"
    assert ev.payload["new_app"] == "chrome.exe"
    assert "detail" in ev.payload
    assert c.fire_count == 1
    # fire 之后再次切换但驻留不足 → 不重复 fire
    backend.set_foreground("code.exe")
    assert c.poll(WorldState(now=T0 + timedelta(minutes=22))) is None


def test_current_dwell_minutes_tracks_foreground_residence():
    """current_dwell_minutes：探针锚点（只存不决策）——未建档 → None；
    建档后 = (now - _since)/60；应用切换重置起点。"""
    backend = FakeSystemBackend(foreground="code.exe")
    c = FocusShiftCollector(backend, PrivacyPolicy(), dwell_minutes=10)
    # 首次 poll 之前未建档 → None
    assert c.current_dwell_minutes(T0) is None
    c.poll(WorldState(now=T0))  # 首次观察只建档（_since=T0）
    assert c.current_dwell_minutes(T0) == pytest.approx(0.0)
    assert c.current_dwell_minutes(T0 + timedelta(minutes=7)) == pytest.approx(7.0)
    backend.set_foreground("chrome.exe")
    c.poll(WorldState(now=T0 + timedelta(minutes=7)))  # 切换 → 驻留起点重置
    assert c.current_dwell_minutes(T0 + timedelta(minutes=10)) == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# 2. 隐私默认：allow_content=False 时 window_title 从未被调用
# ---------------------------------------------------------------------------

def test_window_title_only_read_when_content_authorized():
    # 默认（未授权）：window_title 零调用，payload 无标题
    backend = FakeSystemBackend(foreground="code.exe", title="机密文档.docx - Word")
    denied = FocusShiftCollector(backend, PrivacyPolicy(), dwell_minutes=5)
    denied.poll(WorldState(now=T0))
    backend.set_foreground("chrome.exe")
    ev = denied.poll(WorldState(now=T0 + timedelta(minutes=10)))
    assert ev is not None
    assert "title" not in ev.payload
    assert backend.calls.get("window_title", 0) == 0  # 内容字段根本未被读取

    # 显式授权：标题入 payload
    backend2 = FakeSystemBackend(foreground="code.exe", title="机密文档.docx - Word")
    allowed = FocusShiftCollector(backend2, PrivacyPolicy(allow_content=True), dwell_minutes=5)
    allowed.poll(WorldState(now=T0))
    backend2.set_foreground("chrome.exe")
    ev2 = allowed.poll(WorldState(now=T0 + timedelta(minutes=10)))
    assert ev2 is not None
    assert ev2.payload.get("title") == "机密文档.docx - Word"
    assert backend2.calls.get("window_title", 0) >= 1


# ---------------------------------------------------------------------------
# 3. 空闲→活跃转换 fire；sample_activity 随 idle 反向变化
# ---------------------------------------------------------------------------

def test_idle_to_active_transition_fires():
    backend = FakeSystemBackend(idle=0)
    c = IdleTransitionCollector(backend, idle_break_minutes=30)
    assert c.poll(WorldState(now=T0)) is None  # 初始活跃，建档
    backend.set_idle(45 * 60)
    assert c.poll(WorldState(now=T0 + timedelta(minutes=45))) is None  # 进入长空闲不 fire
    backend.set_idle(5)
    ev = c.poll(WorldState(now=T0 + timedelta(minutes=46)))  # 回到活跃 = 断点
    assert ev is not None
    assert ev.source == "schedule_breakpoint"
    assert ev.is_breakpoint is True
    assert ev.payload["kind"] == "task_breakpoint"


def test_sample_activity_inverse_to_idle():
    backend = FakeSystemBackend(idle=0)
    c = IdleTransitionCollector(backend, idle_break_minutes=30)
    a0 = c.sample_activity()
    backend.set_idle(15 * 60)
    a1 = c.sample_activity()
    backend.set_idle(30 * 60)
    a2 = c.sample_activity()
    assert 1.0 >= a0 > a1 > a2 >= 0.0


# ---------------------------------------------------------------------------
# 4. 锁屏→解锁转换 fire，时长正确
# ---------------------------------------------------------------------------

def test_lock_unlock_transition_reports_duration():
    backend = FakeSystemBackend(locked=False)
    c = LockSessionCollector(backend)
    assert c.poll(WorldState(now=T0)) is None  # 未锁，建档
    backend.set_locked(True)
    assert c.poll(WorldState(now=T0 + timedelta(minutes=1))) is None  # 上锁不 fire
    backend.set_locked(False)
    ev = c.poll(WorldState(now=T0 + timedelta(minutes=13)))  # 解锁 → 锁了 12 分钟
    assert ev is not None
    assert ev.source == "schedule_breakpoint"
    assert ev.is_breakpoint is True
    assert ev.payload["kind"] == "task_breakpoint"
    assert ev.payload["locked_duration_minutes"] == pytest.approx(12.0)


# ---------------------------------------------------------------------------
# 5. ICS 解析：起止时间 / 隐私 label / 折行·转义·全天·UTC / 空目录
# ---------------------------------------------------------------------------

ICS_SIMPLE = (
    "BEGIN:VCALENDAR\r\n"
    "VERSION:2.0\r\n"
    "BEGIN:VEVENT\r\n"
    "DTSTART:20261207T140000\r\n"
    "DTEND:20261207T150000\r\n"
    "SUMMARY:周会\r\n"
    "END:VEVENT\r\n"
    "END:VCALENDAR\r\n"
)


def test_ics_parses_start_end_and_hides_summary_by_default(tmp_path):
    (tmp_path / "a.ics").write_text(ICS_SIMPLE, encoding="utf-8")
    src = IcsCalendarSource(tmp_path, PrivacyPolicy())
    entries = src.scan()
    assert len(entries) == 1
    assert entries[0].start == datetime(2026, 12, 7, 14, 0)
    assert entries[0].end == datetime(2026, 12, 7, 15, 0)
    assert entries[0].summary is None  # 未授权：内容不读


def test_ics_labels_follow_policy_and_feed_schedule_trigger(tmp_path):
    (tmp_path / "a.ics").write_text(ICS_SIMPLE, encoding="utf-8")
    denied = IcsCalendarSource(tmp_path, PrivacyPolicy())
    items = denied.to_schedule_items()
    assert len(items) == 1
    assert items[0].label == "calendar@12-07 14:00"  # 仅存在＋时间
    assert items[0].kind == "meeting"

    allowed = IcsCalendarSource(tmp_path, PrivacyPolicy(allow_content=True))
    items2 = allowed.to_schedule_items()
    assert items2[0].label == "周会"  # 授权：summary 入 label

    # 与现有 ScheduleBreakpointTrigger 对接：会议结束时刻 fire 断点
    trig = ScheduleBreakpointTrigger(items2)
    ev = trig.poll(WorldState(now=datetime(2026, 12, 7, 15, 0, 30)))
    assert ev is not None and ev.is_breakpoint is True


def test_ics_folding_escaping_allday_utc_and_missing_dtend(tmp_path):
    ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\n"  # 全天事件（VALUE=DATE，DTEND 按 RFC 为次日零点）
        "DTSTART;VALUE=DATE:20261207\r\n"
        "DTEND;VALUE=DATE:20261208\r\n"
        "SUMMARY:全\\,天事件\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"  # 折行 SUMMARY + 转义 + UTC Z + 缺 DTEND（默认 +1h）
        "DTSTART:20261207T140000Z\r\n"
        "SUMMARY:A\\B\\;C 折行\r\n"
        " 会议\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    (tmp_path / "b.ics").write_text(ics, encoding="utf-8")
    src = IcsCalendarSource(tmp_path, PrivacyPolicy(allow_content=True))
    entries = src.scan()
    assert len(entries) == 2
    by_start = {e.start: e for e in entries}

    allday = by_start[datetime(2026, 12, 7, 0, 0)]
    assert allday.end == datetime(2026, 12, 8, 0, 0)
    assert allday.summary == "全,天事件"  # \, 转义还原

    utc_expected = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    timed = by_start[utc_expected]
    assert timed.end == utc_expected + timedelta(hours=1)  # 缺 DTEND 默认 +1h
    assert timed.summary == "A\\B;C 折行会议"  # \\ → \ 、\; → ; 、折行拼接


def test_ics_empty_or_missing_directory_is_not_an_error(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert IcsCalendarSource(empty, PrivacyPolicy()).scan() == []
    assert IcsCalendarSource(empty, PrivacyPolicy()).to_schedule_items() == []
    assert IcsCalendarSource(tmp_path / "nope", PrivacyPolicy()).scan() == []


# ---------------------------------------------------------------------------
# 6. OffSwitch：标志文件存在 = 下班
# ---------------------------------------------------------------------------

def test_off_switch_flag_file(tmp_path):
    flag = tmp_path / "off.flag"
    sw = OffSwitch(flag)
    assert sw.is_off() is False
    sw.engage()
    assert flag.exists() and sw.is_off() is True
    sw.disengage()
    assert not flag.exists() and sw.is_off() is False
    sw.disengage()  # 幂等：文件不存在也不报错
    assert sw.is_off() is False


# ---------------------------------------------------------------------------
# 7. 平台守卫：非 win32 构造 WinSystemBackend 报错
# ---------------------------------------------------------------------------

def test_win_backend_requires_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(RuntimeError):
        WinSystemBackend()


def test_fake_backend_implements_system_backend():
    assert isinstance(FakeSystemBackend(), SystemBackend)
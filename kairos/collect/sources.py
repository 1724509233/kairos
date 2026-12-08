"""采集源：日历 .ics（v0 不展开 RRULE）＋断点 collector（焦点切换/空闲回归/锁屏解锁）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from ..adaptive.models import TriggerEvent, WorldState
from ..adaptive.triggers.base import Trigger
from ..adaptive.triggers.channels import ScheduleItem
from .privacy import PrivacyPolicy


# ---------------------------------------------------------------------------
# 日历 .ics 源（v0：不展开 RRULE）
# ---------------------------------------------------------------------------

@dataclass
class CalendarEntry:
    """.ics VEVENT 解析产物。summary 仅授权（allow_content=True）时非 None。"""

    start: datetime
    end: datetime
    summary: Optional[str] = None


#: SUMMARY 转义还原表（RFC 5545 §3.3.11；\uXXXX 不在 v0 范围）
_ICSCAPES = {"n": "\n", "N": "\n", "\\": "\\", ";": ";", ",": ","}


def _ics_unescape(text: str) -> str:
    """还原 \\, \\; \\\\ \\n 转义序列。"""
    out: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            # 已知转义还原；未知序列原样保留（RFC 5545 只定义 \\ \; \, \n \N）
            out.append(_ICSCAPES[nxt] if nxt in _ICSCAPES else "\\" + nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _ics_parse_datetime(value: str, is_date: bool) -> datetime:
    """解析 DTSTART/DTEND 值：VALUE=DATE 全天 / UTC Z / 本地 naive。

    v0 时区口径：Z 后缀按 UTC 解析并换算为本地 naive 时间；
    带 TZID 参数的 naive 值按本地时间处理（不做时区数据库换算）。
    """
    value = value.strip()
    if is_date or "T" not in value:
        return datetime.strptime(value[:8], "%Y%m%d")
    if value.endswith("Z"):
        dt = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return dt.astimezone().replace(tzinfo=None)
    return datetime.strptime(value, "%Y%m%dT%H%M%S")


class IcsCalendarSource:
    """解析目录下 *.ics 的 VEVENT，产出 ScheduleItem 供 ScheduleBreakpointTrigger 消费。

    v0 限制（docstring 钉住）：**不展开 RRULE**——只取一次性 VEVENT；
    目录无 .ics（或目录不存在）→ 空列表，不报错。
    隐私：未授权时根本不读 SUMMARY 行（CalendarEntry.summary=None）。
    """

    def __init__(self, directory: Path, policy: PrivacyPolicy) -> None:
        self.directory = Path(directory)
        self.policy = policy

    def scan(self) -> list[CalendarEntry]:
        """扫描目录下全部 .ics，返回按 start 排序的条目。"""
        if not self.directory.is_dir():
            return []
        entries: list[CalendarEntry] = []
        for path in sorted(self.directory.glob("*.ics")):
            entries.extend(self._parse_file(path))
        entries.sort(key=lambda e: e.start)
        return entries

    def to_schedule_items(self, policy: Optional[PrivacyPolicy] = None) -> list[ScheduleItem]:
        """转为 ScheduleItem（kind="meeting"，日历承诺通道）。

        label：未授权 = f"calendar@{start:%m-%d %H:%M}"（仅存在＋时间）；
        授权 = summary（无 summary 时回退时间形态）。
        """
        policy = policy or self.policy
        items: list[ScheduleItem] = []
        for entry in self.scan():
            if policy.allow_content and entry.summary:
                label = entry.summary
            else:
                label = f"calendar@{entry.start:%m-%d %H:%M}"
            items.append(ScheduleItem(label=label, start=entry.start,
                                      end=entry.end, kind="meeting"))
        return items

    # -- 内部解析 ----------------------------------------------------------
    def _parse_file(self, path: Path) -> list[CalendarEntry]:
        raw = path.read_text(encoding="utf-8", errors="replace")
        # 折行还原：以空格/Tab 开头的行是上一行的延续（RFC 5545 §3.1）；
        # 空行不参与还原（跳过，避免把延续行接到空行上）
        lines: list[str] = []
        for line in raw.splitlines():
            if not line:
                continue
            if line[:1] in (" ", "\t") and lines:
                lines[-1] += line[1:]
            else:
                lines.append(line)

        entries: list[CalendarEntry] = []
        in_event = False
        cur: dict = {}
        for line in lines:
            if not line:
                continue
            head, sep, value = line.partition(":")
            prop = head.split(";", 1)[0].strip().upper()
            if prop == "BEGIN" and value.strip().upper() == "VEVENT":
                in_event, cur = True, {}
                continue
            if prop == "END" and value.strip().upper() == "VEVENT":
                in_event = False
                entry = self._build_entry(cur)
                if entry is not None:
                    entries.append(entry)
                continue
            if not in_event or not sep:
                continue
            params = head.split(";")[1:]
            is_date = any(p.strip().upper() == "VALUE=DATE" for p in params)
            if prop == "DTSTART":
                cur["start"] = (value, is_date)
            elif prop == "DTEND":
                cur["end"] = (value, is_date)
            elif prop == "SUMMARY" and self.policy.allow_content:
                cur["summary"] = value  # 未授权：内容不读
        return entries

    @staticmethod
    def _build_entry(cur: dict) -> Optional[CalendarEntry]:
        """由 VEVENT 字段组装条目；缺 DTSTART 的事件无法定位时间 → 跳过。"""
        if "start" not in cur:
            return None
        start_value, is_date = cur["start"]
        start = _ics_parse_datetime(start_value, is_date)
        if "end" in cur:
            end = _ics_parse_datetime(*cur["end"])
        else:
            # 缺 DTEND 的默认时长：全天 +1 天，定时 +1 小时
            end = start + (timedelta(days=1) if is_date else timedelta(hours=1))
        summary = _ics_unescape(cur["summary"]) if "summary" in cur else None
        return CalendarEntry(start=start, end=end, summary=summary)


# ---------------------------------------------------------------------------
# 断点 collector（焦点切换 / 空闲回归 / 锁屏解锁）
# ---------------------------------------------------------------------------

class FocusShiftCollector(Trigger):
    """前台应用切换断点：进程变化且前一应用驻留 ≥ dwell_minutes → 任务断点。

    隐私：窗口标题仅在 allow_content=True 时读取并入 payload。
    """

    source = "schedule_breakpoint"

    def __init__(self, backend: SystemBackend, policy: PrivacyPolicy,
                 dwell_minutes: float = 10.0) -> None:
        super().__init__()
        self.backend = backend
        self.policy = policy
        self.dwell_minutes = dwell_minutes
        self._current: Optional[str] = None   # 当前前台进程
        self._since: Optional[datetime] = None  # 该进程的驻留起点

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        app = self.backend.foreground_process()
        if app is None:
            return None
        if self._current is None:
            self._current, self._since = app, world.now  # 首次观察只建档
            return None
        if app == self._current:
            return None
        prev = self._current
        dwell = (world.now - self._since).total_seconds() / 60.0
        self._current, self._since = app, world.now  # 无论是否 fire 都重置驻留
        if dwell < self.dwell_minutes:
            return None  # 驻留不足 → 不算断点
        payload: dict = {
            "kind": "task_breakpoint",
            "prev_app": prev,
            "new_app": app,
            "detail": f"{prev} → {app}（驻留 {dwell:.0f} 分钟）",
        }
        if self.policy.allow_content:
            title = self.backend.window_title()
            if title:
                payload["title"] = title
        return self._fire(TriggerEvent(
            source=self.source, timestamp=world.now,
            strength=0.6, confidence=0.9, payload=payload, is_breakpoint=True,
        ))

    def current_dwell_minutes(self, now: datetime) -> Optional[float]:
        """当前前台进程的已驻留分钟数（供 WorldState 探针锚点）。

        尚未建档（首次 poll 之前）→ None；建档后 = (now - _since)/60。
        """
        if self._since is None:
            return None
        return (now - self._since).total_seconds() / 60.0


class IdleTransitionCollector(Trigger):
    """长空闲 → 活跃转换断点：空闲 ≥ idle_break_minutes 后回到键鼠活跃 = 回到任务。

    另提供 sample_activity()：随键鼠空闲反向衰减的活动水平（供 WorldState.activity）。
    """

    source = "schedule_breakpoint"

    def __init__(self, backend: SystemBackend, idle_break_minutes: float = 30.0) -> None:
        super().__init__()
        self.backend = backend
        self.idle_break_minutes = idle_break_minutes
        self._was_idle: Optional[bool] = None  # None = 尚未观察

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        idle_minutes = self.backend.idle_seconds() / 60.0
        is_idle = idle_minutes >= self.idle_break_minutes
        if self._was_idle is None:
            self._was_idle = is_idle  # 首次观察只建档
            return None
        if is_idle and not self._was_idle:
            self._was_idle = True
            return None  # 进入长空闲本身不是断点
        if not is_idle and self._was_idle:
            self._was_idle = False
            return self._fire(TriggerEvent(
                source=self.source, timestamp=world.now,
                strength=0.6, confidence=0.9,
                payload={
                    "kind": "task_breakpoint",
                    "idle_minutes": round(idle_minutes, 1),
                    "detail": f"空闲 {idle_minutes:.0f} 分钟后回到任务",
                },
                is_breakpoint=True,
            ))
        return None

    def sample_activity(self) -> float:
        """当前活动水平（0..1）：随键鼠空闲线性反向衰减，供 WorldState.activity。"""
        idle_minutes = self.backend.idle_seconds() / 60.0
        return max(0.0, min(1.0, 1.0 - idle_minutes / self.idle_break_minutes))


class LockSessionCollector(Trigger):
    """锁屏 → 解锁转换断点：会话恢复时刻，payload 含锁屏时长（分钟）。"""

    source = "schedule_breakpoint"

    def __init__(self, backend: SystemBackend) -> None:
        super().__init__()
        self.backend = backend
        self._locked = False
        self._locked_since: Optional[datetime] = None

    def poll(self, world: WorldState) -> Optional[TriggerEvent]:
        locked = self.backend.is_locked()
        if locked and not self._locked:
            self._locked, self._locked_since = True, world.now  # 上锁：只记起点
            return None
        if not locked and self._locked:
            self._locked = False
            since = self._locked_since or world.now
            self._locked_since = None
            minutes = (world.now - since).total_seconds() / 60.0
            return self._fire(TriggerEvent(
                source=self.source, timestamp=world.now,
                strength=0.7, confidence=0.95,
                payload={
                    "kind": "task_breakpoint",
                    "locked_duration_minutes": round(minutes, 1),
                    "detail": f"锁屏 {minutes:.0f} 分钟后解锁",
                },
                is_breakpoint=True,
            ))
        return None

"""采集层（管线外一端）：系统后端 / 日历源 / 断点 collector / 隐私门 / 合成夹具。

依赖内核（adaptive.triggers/models），内核不依赖本包。
"""

from .system import SystemBackend, WinSystemBackend, MacSystemBackend, FakeSystemBackend
from .sources import (
    CalendarEntry,
    FocusShiftCollector,
    IcsCalendarSource,
    IdleTransitionCollector,
    LockSessionCollector,
)
from .privacy import PrivacyPolicy, OffSwitch
from .synthetic import DayScript, build_day, mod
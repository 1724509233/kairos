"""真实采集接电（阶段 1 · Task 2）：焦点应用 / 键鼠活跃 / 锁屏 / 日历 .ics。

设计要点（docs/plans/2026-12-07-phase1-silent-foundation.md Task 2）：
- 后端注入：SystemBackend ABC → 测试可移植（FakeSystemBackend），
  真实采集按平台分派：WinSystemBackend（ctypes：user32/kernel32，仅 win32）
  ／MacSystemBackend（纯 stdlib＋osascript/ioreg 子进程，仅 darwin）；
- 隐私口径（前置决策已定）：元数据默认——进程名/事件存在＋时间；
  **内容**（窗口标题、日历事件标题）仅在 PrivacyPolicy.allow_content=True 时读取；
- 下班开关（OffSwitch 标志文件）扩展到全部采集面（由 runner 在每 tick 检查）；
- 断点类 collector 一律产出 TriggerEvent(source="schedule_breakpoint",
  is_breakpoint=True, payload.kind="task_breakpoint")——走现有 compute_importance
  （goal 0.60/stakes 0.50 档），不新造通道。
"""

from __future__ import annotations

import ctypes
import re
import subprocess
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable, Optional


# ---------------------------------------------------------------------------
# 系统后端：ABC ＋ Windows 实现 ＋ 测试夹具
# ---------------------------------------------------------------------------

class SystemBackend(ABC):
    """系统状态后端（注入式，平台无关逻辑可测试）。"""

    @abstractmethod
    def foreground_process(self) -> Optional[str]:
        """前台进程名（exe basename）——元数据。"""

    @abstractmethod
    def window_title(self) -> Optional[str]:
        """前台窗口标题——内容字段，仅 allow_content 时被调用。"""

    @abstractmethod
    def idle_seconds(self) -> float:
        """键鼠空闲秒数（只计数，不读内容）。"""

    @abstractmethod
    def is_locked(self) -> bool:
        """是否锁屏/安全桌面。"""


class _LASTINPUTINFO(ctypes.Structure):
    """GetLastInputInfo 所需结构体（跨平台可安全定义）。"""

    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


class WinSystemBackend(SystemBackend):
    """Windows 真实采集后端（ctypes：user32/kernel32）。

    隐私口径：foreground_process/idle_seconds/is_locked 只取元数据；
    window_title 属内容字段，仅在 PrivacyPolicy.allow_content=True 时由调用方取用。
    非 win32 平台构造即报清晰错误。
    """

    #: OpenProcess 查询权限（受限信息即可拿镜像名）
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    #: OpenInputDesktop 读权限
    _DESKTOP_READOBJECTS = 0x0001

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("仅支持 Windows")
        self._user32 = ctypes.windll.user32
        self._kernel32 = ctypes.windll.kernel32

    def foreground_process(self) -> Optional[str]:
        """前台窗口 → 线程进程 → 进程镜像名（exe basename）。"""
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = ctypes.c_ulong()
        self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = self._kernel32.OpenProcess(
            self._PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return None
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = ctypes.c_ulong(len(buf))
            ok = self._kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(size))
            if not ok or not buf.value:
                return None
            return Path(buf.value).name
        finally:
            self._kernel32.CloseHandle(handle)

    def window_title(self) -> Optional[str]:
        """前台窗口标题（内容字段——调用方须先过 PrivacyPolicy 门）。"""
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            return None
        buf = ctypes.create_unicode_buffer(512)
        self._user32.GetWindowTextW(hwnd, buf, len(buf))
        return buf.value or None

    def idle_seconds(self) -> float:
        """最后一次键鼠输入距今的秒数（GetLastInputInfo）。"""
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not self._user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        elapsed_ms = self._kernel32.GetTickCount64() - info.dwTime
        return max(0.0, elapsed_ms / 1000.0)

    def is_locked(self) -> bool:
        """锁屏/安全桌面检测：打开输入桌面失败 → 已锁定。"""
        desktop = self._user32.OpenInputDesktop(0, False, self._DESKTOP_READOBJECTS)
        if not desktop:
            return True
        self._user32.CloseDesktop(desktop)
        return False


class MacSystemBackend(SystemBackend):
    """macOS 真实采集后端（纯 stdlib：osascript/ioreg 子进程，无新依赖）。

    隐私口径与 Win 后端一致：foreground_process/idle_seconds/is_locked 只取
    元数据；window_title 属内容字段，仅在 PrivacyPolicy.allow_content=True 时
    由调用方取用。非 darwin 平台构造即报清晰错误。

    实现口径（v0，诚实降级——判不了不抛，按保守方向落）：
    - 前台应用：System Events 的 frontmost 进程名（首次运行会触发系统
      TCC「自动化」授权弹窗；被拒/超时 → None，焦点通道自然静默）；
    - 空闲：ioreg IOHIDSystem 的 HIDIdleTime（纳秒；无需 TCC）；
    - 锁屏：frontmost ∈ {loginwindow, ScreenSaverEngine} → 锁定（近似：
      锁屏界面/屏保归这些进程；屏保无密码也按锁定处理——保守方向，
      暂停采集优先）。判不了 → False（采集照常，焦点通道自会静默）。

    runner 可注入（测试用假 runner 喂输出形状，不打真系统）。
    """

    #: 子进程超时（秒）——TCC 弹窗无人应答时不致挂死 tick
    _CMD_TIMEOUT = 5.0
    #: 锁屏/屏保进程名（frontmost 命中即视为锁定）
    _LOCKED_PROCESSES = frozenset({"loginwindow", "ScreenSaverEngine"})
    #: System Events 查询脚本（frontmost 进程名 / 其第一窗口标题）
    _OSA_FRONTMOST = ("tell application \"System Events\" to "
                      "name of first application process whose frontmost is true")
    _OSA_FRONT_WINDOW = ("tell application \"System Events\" to "
                         "name of window 1 of "
                         "(first application process whose frontmost is true)")

    def __init__(self, runner: Optional[Callable[..., "subprocess.CompletedProcess"]] = None) -> None:
        if sys.platform != "darwin":
            raise RuntimeError("仅支持 macOS")
        self._run = runner or subprocess.run

    def _osa(self, script: str) -> Optional[str]:
        """跑一条 osascript；成功返回 stdout.strip()（可空串），失败返回 None。"""
        try:
            proc = self._run(["osascript", "-e", script],
                             capture_output=True, text=True, timeout=self._CMD_TIMEOUT)
        except (subprocess.SubprocessError, OSError):
            return None
        if proc.returncode != 0:
            return None
        return (proc.stdout or "").strip()

    def foreground_process(self) -> Optional[str]:
        """frontmost 应用进程名（元数据，如 "Safari"）。"""
        name = self._osa(self._OSA_FRONTMOST)
        return name or None

    def window_title(self) -> Optional[str]:
        """frontmost 应用第一窗口标题（内容字段——调用方须先过 PrivacyPolicy 门）。

        无窗口的应用 → osascript 报错 → None（不抛）。
        """
        title = self._osa(self._OSA_FRONT_WINDOW)
        return title or None

    def idle_seconds(self) -> float:
        """最后一次键鼠输入距今的秒数（ioreg HIDIdleTime，纳秒→秒）。"""
        try:
            proc = self._run(["ioreg", "-c", "IOHIDSystem"],
                             capture_output=True, text=True, timeout=self._CMD_TIMEOUT)
        except (subprocess.SubprocessError, OSError):
            return 0.0
        if proc.returncode != 0:
            return 0.0
        match = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', proc.stdout or "")
        if not match:
            return 0.0  # 无 IOHIDSystem（headless 等）→ 0.0（与 Win 失败口径一致）
        return max(0.0, int(match.group(1)) / 1e9)

    def is_locked(self) -> bool:
        """锁屏/屏保检测：frontmost 进程 ∈ 锁定集合 → True；判不了 → False。"""
        name = self._osa(self._OSA_FRONTMOST)
        if name is None:
            return False
        return name in self._LOCKED_PROCESSES


class FakeSystemBackend(SystemBackend):
    """脚本化测试夹具：set_* 设置状态，calls 记录各方法被调用次数。

    隐私测试依赖 calls["window_title"]——未授权时该计数必须为 0。
    """

    def __init__(self, foreground: Optional[str] = None, title: Optional[str] = None,
                 idle: float = 0.0, locked: bool = False) -> None:
        self._foreground = foreground
        self._title = title
        self._idle = float(idle)
        self._locked = locked
        self.calls: dict[str, int] = {}  # 方法名 → 调用次数

    def _record(self, name: str) -> None:
        self.calls[name] = self.calls.get(name, 0) + 1

    # -- 脚本化设置 ---------------------------------------------------------
    def set_foreground(self, proc: Optional[str]) -> None:
        self._foreground = proc

    def set_title(self, title: Optional[str]) -> None:
        self._title = title

    def set_idle(self, seconds: float) -> None:
        self._idle = float(seconds)

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)

    # -- SystemBackend 实现 ------------------------------------------------
    def foreground_process(self) -> Optional[str]:
        self._record("foreground_process")
        return self._foreground

    def window_title(self) -> Optional[str]:
        self._record("window_title")
        return self._title

    def idle_seconds(self) -> float:
        self._record("idle_seconds")
        return self._idle

    def is_locked(self) -> bool:
        self._record("is_locked")
        return self._locked

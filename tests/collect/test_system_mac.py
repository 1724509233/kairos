"""MacSystemBackend 单测（macOS 真实采集后端，纯 stdlib＋子进程）。

可测性靠注入 runner（默认 subprocess.run）——测试用假 runner 喂
osascript/ioreg 的输出形状，不打真系统。平台守卫与失败降级
（osascript 被 TCC 拒绝/超时 → None/False，不抛）是钉住点。
"""
import subprocess
import sys

import pytest

from kairos.collect.system import MacSystemBackend, SystemBackend


def _cp(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=returncode,
                                       stdout=stdout, stderr="")


def _backend(runner):
    return MacSystemBackend(runner=runner)


def _darwin(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")


# ---------------------------------------------------------------- 平台守卫

def test_constructor_rejects_non_darwin(monkeypatch):
    for plat in ("linux", "win32"):
        monkeypatch.setattr(sys, "platform", plat)
        with pytest.raises(RuntimeError, match="macOS"):
            MacSystemBackend()


def test_constructor_ok_on_darwin(monkeypatch):
    _darwin(monkeypatch)
    backend = _backend(lambda cmd, **kw: _cp())
    assert isinstance(backend, SystemBackend)


# ---------------------------------------------------------------- 前台进程

def test_foreground_parses_osascript_output(monkeypatch):
    _darwin(monkeypatch)
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        assert cmd[0] == "osascript" and "System Events" in " ".join(cmd)
        return _cp(stdout="Safari\n")

    assert _backend(runner).foreground_process() == "Safari"


def test_foreground_failure_paths_return_none(monkeypatch):
    _darwin(monkeypatch)
    # osascript 报错（TCC 拒绝等）→ None
    assert _backend(lambda cmd, **kw: _cp(returncode=1)).foreground_process() is None
    # 超时 → None
    def boom(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=5)
    assert _backend(boom).foreground_process() is None
    # OSError（命令不存在等）→ None
    def missing(cmd, **kw):
        raise OSError("no such file")
    assert _backend(missing).foreground_process() is None


# ---------------------------------------------------------------- 窗口标题（内容字段）

def test_window_title_parses_and_fails_soft(monkeypatch):
    _darwin(monkeypatch)
    assert _backend(lambda cmd, **kw: _cp(stdout="Kairos — README\n")).window_title() == "Kairos — README"
    # 无窗口的应用 → osascript 报错 → None（不抛）
    assert _backend(lambda cmd, **kw: _cp(returncode=1)).window_title() is None


# ---------------------------------------------------------------- 空闲秒数

def test_idle_parses_ioreg_hidletime(monkeypatch):
    _darwin(monkeypatch)

    def runner(cmd, **kw):
        assert cmd[:2] == ["ioreg", "-c"] and cmd[2] == "IOHIDSystem"
        return _cp(stdout='+-o IOHIDSystem\n{\n  "HIDIdleTime" = 12345678901\n}\n')

    assert _backend(runner).idle_seconds() == pytest.approx(12.345678901)


def test_idle_failure_paths_return_zero(monkeypatch):
    _darwin(monkeypatch)
    # 无匹配字段（无 IOHIDSystem）→ 0.0
    assert _backend(lambda cmd, **kw: _cp(stdout="nothing here")).idle_seconds() == 0.0
    # 命令失败 → 0.0（与 Win 后端失败口径一致）
    assert _backend(lambda cmd, **kw: _cp(returncode=1)).idle_seconds() == 0.0


# ---------------------------------------------------------------- 锁屏检测

@pytest.mark.parametrize("frontmost,expected", [
    ("loginwindow", True),          # 锁屏界面归 loginwindow
    ("ScreenSaverEngine", True),    # 屏保（保守：视为锁定，暂停采集）
    ("Safari", False),
    ("", False),
])
def test_is_locked_by_frontmost_process(monkeypatch, frontmost, expected):
    _darwin(monkeypatch)
    backend = _backend(lambda cmd, **kw: _cp(stdout=frontmost + "\n"))
    assert backend.is_locked() is expected


def test_is_locked_unknown_treated_as_unlocked(monkeypatch):
    _darwin(monkeypatch)
    # 判不了（TCC 拒绝/超时）→ False：采集照常，焦点通道自然静默（前台=None）
    backend = _backend(lambda cmd, **kw: _cp(returncode=1))
    assert backend.is_locked() is False
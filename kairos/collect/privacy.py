"""隐私门与下班开关：元数据默认、内容需显式授权；下班开关＝标志文件。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


# ---------------------------------------------------------------------------
# 隐私门
# ---------------------------------------------------------------------------

@dataclass
class PrivacyPolicy:
    """隐私策略：元数据默认；内容（窗口标题/日历标题）需显式授权。"""

    allow_content: bool = False


# ---------------------------------------------------------------------------
# 下班开关
# ---------------------------------------------------------------------------

class OffSwitch:
    """下班开关：标志文件存在 = 采集关闭（扩展到全部采集面，由 runner 每 tick 检查）。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def is_off(self) -> bool:
        """标志文件存在 → 下班（关）。"""
        return self.path.exists()

    def engage(self) -> None:
        """下班：创建标志文件。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch()

    def disengage(self) -> None:
        """上班：删除标志文件（不存在时幂等）。"""
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

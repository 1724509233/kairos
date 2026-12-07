"""存储三层模型（阶段 1 Task 3，工作项 1.3）：瞬时环形缓冲／事件日志 TTL／画像蒸馏。

三层口径（ROADMAP §二 1.3）：
- RingBuffer：瞬时流——内存环形缓冲，**绝不落盘**（「短的不留」）；
- EventLog：事件日志——JSONL 追加＋天级 TTL 修剪（原始事件可回溯但不永久）；
- ProfileStore：画像层——蒸馏派生、可重建（重建逻辑在 priors/audit 侧），
  v0 仅提供 load_json/save_json 约定＋"derived" 标记。

数据本地化（PRD §7／Global Constraints）：所有数据写本地路径（默认 data/），无网络。
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional


@dataclass
class StorageConfig:
    """存储路径配置：数据本地化——全部写本地路径，root 可注入（测试用 tmp_path）。"""

    root: Path = Path("data")            # 数据本地化：全部本地路径
    event_ttl_days: int = 7              # 事件日志天级 TTL

    @property
    def telemetry_path(self) -> Path:
        """决策遥测单独一张表。"""
        return self.root / "telemetry.jsonl"

    @property
    def event_log_path(self) -> Path:
        """原始事件日志（JSONL＋TTL）。"""
        return self.root / "events.jsonl"

    @property
    def priors_path(self) -> Path:
        """先验库（approved 生效；PriorsStore 自管 I/O）。"""
        return self.root / "user_priors.json"

    @property
    def corrections_path(self) -> Path:
        """审计修正记录（JSONL，即时生效）。"""
        return self.root / "corrections.jsonl"

    @property
    def proposals_path(self) -> Path:
        """先验提案（蒸馏产物＝提案，review=pending，人审后才生效）。"""
        return self.root / "priors.proposed.json"


class RingBuffer:
    """瞬时流：内存环形缓冲，**绝不落盘**（「短的不留」）。

    容量默认 120（分钟级快照 ≈ 2 小时）；append 满则挤掉最旧；
    latest() 新→旧返回。本类不持有任何文件句柄/路径——结构上保证不落盘。
    """

    def __init__(self, capacity: int = 120) -> None:
        if capacity <= 0:
            raise ValueError(f"RingBuffer 容量必须为正整数，收到 {capacity}")
        self.capacity = capacity
        self._buf: deque = deque(maxlen=capacity)

    def append(self, item: Any) -> None:
        """追加一项；满则挤掉最旧（deque maxlen 自动淘汰）。"""
        self._buf.append(item)

    def latest(self, n: Optional[int] = None) -> list:
        """返回最近 n 项，新→旧；n=None 返回全部；n≤0 返回空；n 超长度返回全部。"""
        items = list(self._buf)
        items.reverse()
        if n is None:
            return items
        return items[: max(0, n)]

    def __len__(self) -> int:
        return len(self._buf)


class EventLog:
    """事件日志：JSONL 追加＋天级 TTL 修剪。

    - append 的 entry 须含 "timestamp"（ISO 格式），否则 ValueError；
    - prune(now) 删除超龄行（age > ttl_days，**恰龄保留**），返回删除数；
      无法解析的行保守保留（不销毁不明数据）；
    - timestamp 与 now 须同时区基准（全 naive 本地或全 aware），混用会 TypeError；
    - 空文件/缺失文件：read_all()=[]、count=0、prune()=0，均不报错。
    """

    def __init__(self, path: Path, ttl_days: int = 7) -> None:
        self.path = Path(path)
        self.ttl_days = ttl_days
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, entry: dict) -> None:
        """追加一条 JSONL 事件；缺 "timestamp" 直接报错（TTL 依赖它）。"""
        if "timestamp" not in entry:
            raise ValueError("事件日志 entry 必须含 'timestamp'（ISO 格式）")
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def read_all(self) -> list[dict]:
        """读全部条目（文件序）；缺失/空文件 → []。坏行抛 JSONDecodeError（损坏应可见）。"""
        if not self.path.exists():
            return []
        rows: list[dict] = []
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows

    @property
    def count(self) -> int:
        """当前条目数（以文件为准，prune 后自然正确）。"""
        return len(self.read_all())

    def prune(self, now: datetime) -> int:
        """删除超龄行（age > ttl_days；恰龄保留），重写文件，返回删除数。

        无删除发生时不重写文件；缺失文件返回 0。
        """
        if not self.path.exists():
            return 0
        cutoff = now - timedelta(days=self.ttl_days)
        kept: list[str] = []
        removed = 0
        with self.path.open(encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
        for line in lines:
            try:
                ts = datetime.fromisoformat(json.loads(line)["timestamp"])
            except (ValueError, KeyError, TypeError):
                kept.append(line)          # 解析不了的行保守保留
                continue
            if ts < cutoff:
                removed += 1
            else:
                kept.append(line)
        if removed:
            with self.path.open("w", encoding="utf-8") as f:
                for line in kept:
                    f.write(line + "\n")
        return removed


class ProfileStore:
    """画像层占位：蒸馏派生、可重建（重建逻辑在 priors/audit 侧）。

    v0 仅提供 load_json/save_json 约定＋"derived" 标记读写——画像不是原始数据，
    任何时候可从遥测/事件重建，故只需标记来源、不需事务保证。

    注意：**PriorsStore（Task 4，kairos/priors/store.py）自管 I/O，不依赖本类**
    （波次 1 并行安全）；本类不是先验库的读写入口。
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load_json(self) -> dict:
        """读 JSON 文档；文件缺失 → {}（画像可重建，缺失不是错误）。"""
        if not self.path.exists():
            return {}
        with self.path.open(encoding="utf-8") as f:
            return json.load(f)

    def save_json(self, doc: dict) -> None:
        """写 JSON 文档（ensure_ascii=False，缩进 2——人可读）。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=2)

    def mark_derived(self, doc: dict, derived_from: Optional[list[str]] = None) -> dict:
        """给文档打 derived 标记（可选记录来源文件列表），原地修改并返回。"""
        doc["derived"] = True
        if derived_from is not None:
            doc["derived_from"] = list(derived_from)
        return doc

    def is_derived(self, doc: dict) -> bool:
        """读 derived 标记；缺失/False → False。"""
        return bool(doc.get("derived", False))
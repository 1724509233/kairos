"""Task 3 存储三层模型测试：RingBuffer / EventLog / StorageConfig / ProfileStore。

钉住契约（docs/plans/2026-12-07-phase1-silent-foundation.md Task 3）：
- RingBuffer：内存环形缓冲，满则挤最旧，latest 新→旧，绝不落盘；
- EventLog：JSONL 追加＋天级 TTL prune（恰龄保留、超龄删除）、空/缺失文件安全；
- StorageConfig：数据本地化默认 data/，root 可注入，派生路径文件名固定；
- ProfileStore：v0 轻量 load_json/save_json＋derived 标记（PriorsStore 自管 I/O）。
"""
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from kairos.store import EventLog, ProfileStore, RingBuffer, StorageConfig


def _entry(dt: datetime, **extra) -> dict:
    """构造带 ISO timestamp 的事件条目。"""
    return {"timestamp": dt.isoformat(), **extra}


# ---------- StorageConfig ----------

def test_storage_config_defaults():
    cfg = StorageConfig()
    assert cfg.root == Path("data")          # 数据本地化：默认全部写本地 data/
    assert cfg.event_ttl_days == 7


def test_storage_config_derived_paths(tmp_path):
    cfg = StorageConfig(root=tmp_path)
    assert cfg.telemetry_path == tmp_path / "telemetry.jsonl"      # 决策遥测单独一张表
    assert cfg.event_log_path == tmp_path / "events.jsonl"
    assert cfg.priors_path == tmp_path / "user_priors.json"
    assert cfg.corrections_path == tmp_path / "corrections.jsonl"
    assert cfg.proposals_path == tmp_path / "priors.proposed.json"


def test_storage_config_root_injectable(tmp_path):
    root = tmp_path / "nested"
    cfg = StorageConfig(root=root, event_ttl_days=3)
    assert cfg.event_ttl_days == 3
    assert cfg.telemetry_path.parent == root
    assert cfg.event_log_path.parent == root


# ---------- RingBuffer ----------

def test_ring_buffer_default_capacity():
    buf = RingBuffer()                       # 默认 120 ≈ 分钟级快照 2 小时
    for i in range(120):
        buf.append(i)
    assert len(buf) == 120
    buf.append(120)                         # 满则挤最旧
    assert len(buf) == 120
    latest = buf.latest()
    assert 0 not in latest                  # 最旧已被挤出
    assert latest[0] == 120                 # 新→旧


def test_ring_buffer_eviction_order():
    buf = RingBuffer(capacity=3)
    for i in range(1, 6):
        buf.append(i)
    assert len(buf) == 3
    assert buf.latest() == [5, 4, 3]        # 新→旧


def test_ring_buffer_latest_n():
    buf = RingBuffer(capacity=5)
    for i in range(1, 4):
        buf.append(i)
    assert buf.latest(2) == [3, 2]          # 指定 n：新→旧
    assert buf.latest(10) == [3, 2, 1]      # n 超过长度 → 全部
    assert buf.latest(0) == []
    assert buf.latest(None) == [3, 2, 1]    # 默认全部


def test_ring_buffer_empty():
    buf = RingBuffer()
    assert len(buf) == 0
    assert buf.latest() == []
    assert buf.latest(3) == []


# ---------- EventLog ----------

def test_event_log_roundtrip(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    t1 = datetime(2026, 12, 7, 10, 0, 0)
    t2 = datetime(2026, 12, 7, 11, 30, 0)
    log.append(_entry(t1, kind="a"))
    log.append(_entry(t2, kind="b"))
    assert log.read_all() == [_entry(t1, kind="a"), _entry(t2, kind="b")]
    assert log.count == 2


def test_event_log_append_requires_timestamp(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    with pytest.raises(ValueError):
        log.append({"kind": "no_ts"})       # entry 须含 ISO "timestamp"


def test_event_log_missing_or_empty_file(tmp_path):
    missing = EventLog(tmp_path / "missing.jsonl")
    assert missing.read_all() == []         # 空/缺失文件安全
    assert missing.count == 0
    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_text("", encoding="utf-8")
    assert EventLog(empty_file).read_all() == []


def test_event_log_prune_keeps_recent(tmp_path):
    """3 天前＋2 天前条目，ttl=7 → 删 0。"""
    now = datetime(2026, 12, 7, 12, 0, 0)
    log = EventLog(tmp_path / "events.jsonl", ttl_days=7)
    log.append(_entry(now - timedelta(days=3), kind="three_days"))
    log.append(_entry(now - timedelta(days=2), kind="two_days"))
    assert log.prune(now) == 0
    assert log.count == 2


def test_event_log_prune_boundary(tmp_path):
    """恰龄保留、超龄删除：ttl=2 时 3 天前条目删、2 天前（恰龄）留 → 删 1。"""
    now = datetime(2026, 12, 7, 12, 0, 0)
    log = EventLog(tmp_path / "events.jsonl", ttl_days=2)
    log.append(_entry(now - timedelta(days=3), kind="expired"))
    log.append(_entry(now - timedelta(days=2), kind="at_boundary"))
    assert log.prune(now) == 1
    assert log.count == 1
    assert log.read_all()[0]["kind"] == "at_boundary"


def test_event_log_prune_ttl_one_day(tmp_path):
    """ttl=1：3 天前超龄删、1 小时前新条目留 → 删 1。"""
    now = datetime(2026, 12, 7, 12, 0, 0)
    log = EventLog(tmp_path / "events.jsonl", ttl_days=1)
    log.append(_entry(now - timedelta(days=3), kind="expired"))
    log.append(_entry(now - timedelta(hours=1), kind="fresh"))
    assert log.prune(now) == 1
    assert log.count == 1
    assert log.read_all()[0]["kind"] == "fresh"


def test_event_log_prune_missing_file(tmp_path):
    log = EventLog(tmp_path / "missing.jsonl")
    assert log.prune(datetime(2026, 12, 7, 12, 0, 0)) == 0


# ---------- ProfileStore ----------

def test_profile_store_roundtrip_and_derived(tmp_path):
    store = ProfileStore(tmp_path / "profile.json")
    assert store.load_json() == {}          # 文件缺失 → 空 dict
    doc = store.mark_derived({"summary": "x"}, derived_from=["telemetry.jsonl"])
    store.save_json(doc)
    loaded = store.load_json()
    assert loaded["summary"] == "x"
    assert loaded["derived"] is True        # derived 标记读写
    assert store.is_derived(loaded)
    assert loaded["derived_from"] == ["telemetry.jsonl"]


def test_profile_store_is_derived_default_false(tmp_path):
    store = ProfileStore(tmp_path / "p.json")
    assert not store.is_derived({})
    assert not store.is_derived({"derived": False})
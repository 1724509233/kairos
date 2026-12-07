# Kairos 校准环 Implementation Plan

> **状态：✅ 已完成**（2026-12-07）——4/4 任务 + 终审通过（无 Critical，2 Important 已修）。实现范围 `d7f5e54..f5623a2`，13/13 测试绿 + 双 demo 回归。下一环：真反馈信号（决策日志 §二.1）替换合成假靶子。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 闭合飞轮 `触发→决策→遥测→校准→决策`——让决策参数（通道权重、压倒阈值）从反馈中有界在线地个体化，而非永远手调。

**Architecture:** 新增 `Calibrator` 持有当前决策参数，用有界在线规则（对升错降、钳区间）从 `FeedbackSignal` 更新；`Judge` 改为从 Calibrator 读参（弃用模块级死常量，保留先验作冷启动回退）；反馈先用**合成弱反馈**（按事件固定"真实重要性"生成），接口可插拔，真信号（§二.1）随后插。

**Tech Stack:** Python（纯 stdlib，无新依赖）· pytest 8.4.2（测试）· 现有 `src/` testbed。

**Spec:** `docs/specs/2026-12-06-calibration-loop-design.md`

## Global Constraints

- **纯 stdlib**：不引入新依赖（与 testbed 一致）；`collections.Counter` 可用。
- **参数钳制**：所有更新 `clip` 到合理区间，防漂移/爆炸。
- **冷启动 = 现有手调先验**：`SOURCE_WEIGHTS`、`IMPORTANCE_OVERRIDE_THRESHOLD=0.60` 作初值。
- **合成反馈是"假靶子"**：演示机制会学，不冒充真校准；代码注释须明示。
- **中文 docstring/注释**（沿用项目风格）。
- **测试**：从仓库根 `D:\myProject\kairos` 运行 `pytest`；导入用 `from src.X import Y`。
- **运行 demo**：`D:\anaconda3\python.exe -m src.calibration_demo`（裸 `python` 是 WindowsApps stub）。

## Review Focus

规格暗示、但单个任务测试未必覆盖、最易咬人的输入/失效模式：

1. **除零**：某通道 `spoke_c=0` 时 `helpful_rate` 未定义；`total=0` 时 over/miss 率未定义。→ 无数据则保持先验、不更新（Task 1 测试钉住）。
2. **钳制越界**：η 过大或多轮更新后参数飘出 `[w_min,w_max]`/`[θ_min,θ_max]`。→ 每次更新后断言仍在区间内（Task 1 测试）。
3. **冷启动零反馈**：一条反馈都没有时 `update()` 不得崩溃、参数须等于先验。→ Task 1 测试。
4. **被 veto 的候选不算"漏说"**：安静时段 veto 是硬边界（压倒也不绕），真重要却被 veto **不是** miss。→ `feedback(reached_judge=False)` 返回 `None`，demo 不 observe（Task 2 测试钉住）。
5. **真实重要性阈值边界**：`truly_important` 判定恰在 0.5 时的归属须明确（取 `>=`）。→ Task 2 测试。

---

## File Structure

| 文件 | 职责 | 动作 |
|---|---|---|
| `src/calibration.py` | `FeedbackSignal` + `Calibrator` + `SyntheticFeedbackSource` | 新建 |
| `src/decision.py` | `Judge` 从 Calibrator 读参 | 修改 |
| `src/calibration_demo.py` | 多天合成跑，演示参数自适应 | 新建 |
| `tests/test_calibration.py` | 校准核心单测 | 新建 |
| `tests/test_decision.py` | judge 读参单测 | 新建 |

---

### Task 1: 校准核心 `src/calibration.py`

**Files:**
- Create: `src/calibration.py`
- Test: `tests/test_calibration.py`

**Interfaces:**
- Produces:
  - `FeedbackSignal`（dataclass）：`source: str`、`was_spoken: bool`、`truly_important: bool`。
  - `Calibrator`：`__init__(source_weights: dict[str,float], override_threshold: float, eta_w=0.05, eta_theta=0.02, w_bounds=(0.1,1.0), theta_bounds=(0.3,0.85))`；方法 `observe(fb: FeedbackSignal) -> None`、`update() -> None`；属性 `source_weights: dict[str,float]`、`override_threshold: float`、`updates: list[dict]`（参数变化记录，供遥测）。

- [x] **Step 1: 写失败测试** `tests/test_calibration.py`

```python
from src.calibration import Calibrator, FeedbackSignal

PRIORS = {"explicit_intent": 1.0, "incoming_signal": 0.8, "ambient_signal": 0.45}

def test_cold_start_update_is_noop():
    c = Calibrator(dict(PRIORS), 0.60)
    c.update()  # 零反馈
    assert c.source_weights == PRIORS and c.override_threshold == 0.60

def test_helpful_channel_weight_rises():
    c = Calibrator(dict(PRIORS), 0.60)
    for _ in range(10):
        c.observe(FeedbackSignal("incoming_signal", was_spoken=True, truly_important=True))
    c.update()
    assert c.source_weights["incoming_signal"] > PRIORS["incoming_signal"]

def test_over_spoken_channel_weight_falls():
    c = Calibrator(dict(PRIORS), 0.60)
    for _ in range(10):
        c.observe(FeedbackSignal("ambient_signal", was_spoken=True, truly_important=False))
    c.update()
    assert c.source_weights["ambient_signal"] < PRIORS["ambient_signal"]

def test_params_stay_clamped():
    c = Calibrator(dict(PRIORS), 0.60, eta_w=0.5, eta_theta=0.5)
    for _ in range(50):
        c.observe(FeedbackSignal("incoming_signal", True, True))
        c.observe(FeedbackSignal("ambient_signal", True, False))
        c.update()
    assert all(0.1 <= w <= 1.0 for w in c.source_weights.values())
    assert 0.3 <= c.override_threshold <= 0.85

def test_zero_speak_channel_keeps_prior():
    c = Calibrator(dict(PRIORS), 0.60)
    c.observe(FeedbackSignal("explicit_intent", was_spoken=False, truly_important=True))
    c.update()
    assert c.source_weights["explicit_intent"] == PRIORS["explicit_intent"]  # 无开口→不更新
```

- [x] **Step 2: 运行确认失败**

Run: `pytest tests/test_calibration.py -v`
Expected: FAIL（`ModuleNotFoundError: src.calibration`）

- [x] **Step 3: 实现 `FeedbackSignal` + `Calibrator`**

`FeedbackSignal` 为三字段 dataclass。`Calibrator.observe` 累计：`_spoke[source]`、`_helpful[source]`（开口且真重要）、`_over`（开口且不真重要）、`_miss`（沉默且真重要）、`_total`。`update()` 按规格 §4.2：
- 每通道 `spoke>0` 时 `w ← clip(w + eta_w*(helpful/spoke − 0.5), *w_bounds)`；`spoke==0` 跳过。
- `_total>0` 时 `θ ← clip(θ + eta_theta*(over/_total − miss/_total), *theta_bounds)`。
- 每次变更 append 到 `self.updates`（`{"day": len(self.updates), "source_weights": {...}, "theta": θ}`）。
- 用 `max(lo,min(hi,x))` 钳制（或复用 `decision._clip` 思路，勿循环依赖）。

- [x] **Step 4: 运行确认通过**

Run: `pytest tests/test_calibration.py -v`
Expected: PASS（5 项）

- [x] **Step 5: 提交**

```bash
git add src/calibration.py tests/test_calibration.py
git commit -m "feat: 校准核心——FeedbackSignal + Calibrator 有界在线更新"
```

---

### Task 2: 合成反馈源 `SyntheticFeedbackSource`

**Files:**
- Modify: `src/calibration.py`（追加）
- Test: `tests/test_calibration.py`（追加）

**Interfaces:**
- Consumes: `FeedbackSignal`、`src.models.TriggerEvent`。
- Produces: `SyntheticFeedbackSource`：`true_importance(ev: TriggerEvent) -> float`（0..1，事件固定"真相"）、`feedback(ev: TriggerEvent, was_spoken: bool, reached_judge: bool = True) -> Optional[FeedbackSignal]`（`reached_judge=False` → 返回 `None`：veto 是硬边界非漏说，demo 不 observe）。

- [x] **Step 1: 追加失败测试**

```python
from datetime import datetime
from src.calibration import SyntheticFeedbackSource
from src.models import TriggerEvent

def _ev(source, **payload):
    return TriggerEvent(source=source, timestamp=datetime(2026,12,6,12,0),
                        strength=0.8, confidence=0.8, payload=payload)

def test_deadline_is_truly_important():
    s = SyntheticFeedbackSource()
    assert s.true_importance(_ev("schedule_breakpoint", kind="deadline")) >= 0.5

def test_promo_is_not_truly_important():
    s = SyntheticFeedbackSource()
    assert s.true_importance(_ev("ambient_signal", relevance=0.12)) < 0.5

def test_true_importance_boundary_inclusive():
    s = SyntheticFeedbackSource()
    ev = _ev("ambient_signal", relevance=0.5)
    assert s.true_importance(ev) == 0.5
    assert s.feedback(ev, was_spoken=True).truly_important is True  # >=0.5 取真

def test_feedback_labels_over_and_miss():
    s = SyntheticFeedbackSource()
    imp = _ev("schedule_breakpoint", kind="deadline")     # 真重要
    promo = _ev("ambient_signal", relevance=0.12)        # 真不重要
    assert s.feedback(imp, was_spoken=False).truly_important is True   # 漏说
    assert s.feedback(promo, was_spoken=True).truly_important is False # 过说

def test_vetoed_candidate_returns_no_feedback():
    s = SyntheticFeedbackSource()
    imp = _ev("schedule_breakpoint", kind="deadline")
    # 被 veto（未到 judge）→ 无反馈（None），demo 据此不 observe → 不算漏说
    assert s.feedback(imp, was_spoken=False, reached_judge=False) is None
```

- [x] **Step 2: 运行确认失败**

Run: `pytest tests/test_calibration.py -v`
Expected: FAIL（`ImportError: SyntheticFeedbackSource`）

- [x] **Step 3: 实现 `SyntheticFeedbackSource`**

`true_importance(ev)`：按事件语义给固定"真相"（手调，代表用户实际在意的程度）——`schedule_breakpoint` 且 `kind=="deadline"` → 高（≥0.8）；`incoming_signal` → 高；`explicit_intent` 且 `urgent` → 高；`ambient_signal` → 用 `payload["relevance"]`；其余（会议/节律/情绪）→ 低。`feedback(ev, was_spoken, reached_judge)`：`reached_judge=False` → 返回 `None`（veto 是硬边界非漏说，demo 不 observe）；否则 `truly_important = true_importance(ev) >= 0.5`（边界取 `>=`），返回 `FeedbackSignal(ev.source, was_spoken, truly_important)`。注释明示"合成假靶子"。

- [x] **Step 4: 运行确认通过**

Run: `pytest tests/test_calibration.py -v`
Expected: PASS（累计 10 项）

- [x] **Step 5: 提交**

```bash
git add src/calibration.py tests/test_calibration.py
git commit -m "feat: 合成反馈源 SyntheticFeedbackSource（按真实重要性，可插拔）"
```

---

### Task 3: 接线 `Judge` 读 Calibrator 参数

**Files:**
- Modify: `src/decision.py`（`Judge.__init__` + `judge()`）
- Test: `tests/test_decision.py`

**Interfaces:**
- Consumes: `src.calibration.Calibrator`（Task 1）。
- Produces: `Judge.__init__(self, calibrator: Optional[Calibrator] = None)`；`judge()` 内 `SOURCE_WEIGHTS`/`IMPORTANCE_OVERRIDE_THRESHOLD` 改为优先读 `self._calibrator`，无则回退模块先验。

- [x] **Step 1: 写失败测试** `tests/test_decision.py`

```python
from datetime import datetime
from src.calibration import Calibrator
from src.decision import Judge
from src.models import Action, CandidateMoment, TriggerEvent, WorldState

def _moment(source="incoming_signal", conf=0.35, strength=0.8):
    ev = TriggerEvent(source=source, timestamp=datetime(2026,12,6,12,0),
                      strength=strength, confidence=conf,
                      payload={"category": "incoming"})
    w = WorldState(now=datetime(2026,12,6,12,0), focus=0.3)
    return CandidateMoment(event=ev, world=w)

def test_judge_uses_calibrator_threshold():
    # 把压倒阈值抬到 0.99 → 重要候选不再压倒 → 不再直接开口
    cal = Calibrator({"incoming_signal": 0.8}, 0.60)
    cal.override_threshold = 0.99
    j = Judge(calibrator=cal)
    d = j.judge(_moment())
    assert d.action != Action.SPEAK or not d.importance_override

def test_judge_without_calibrator_uses_priors():
    j = Judge()  # 无 calibrator → 回退先验，行为同现状
    d = j.judge(_moment())
    assert d.importance_override  # incoming 仍压倒
```

- [x] **Step 2: 运行确认失败**

Run: `pytest tests/test_decision.py -v`
Expected: FAIL（`Judge.__init__` 不接受 `calibrator`）

- [x] **Step 3: 修改 `Judge`**

`Judge.__init__(self, calibrator=None)` 存 `self._calibrator`。`judge()` 里：
- `weights = self._calibrator.source_weights if self._calibrator else SOURCE_WEIGHTS`，`w = weights.get(ev.source, 0.5)`。
- `threshold = self._calibrator.override_threshold if self._calibrator else IMPORTANCE_OVERRIDE_THRESHOLD`，压倒判断用 `threshold`。
其余逻辑不变。模块级常量保留作冷启动回退。

- [x] **Step 4: 运行确认通过 + 回归**

Run: `pytest tests/ -v`
Expected: PASS（全部）；再跑 `D:\anaconda3\python.exe -m src.demo --seed 42` 确认既有 demo 不受影响（仍 6 个压倒开口）。

- [x] **Step 5: 提交**

```bash
git add src/decision.py tests/test_decision.py
git commit -m "feat: Judge 从 Calibrator 读参（冷启动回退先验）"
```

---

### Task 4: 多天演示 `src/calibration_demo.py`

**Files:**
- Create: `src/calibration_demo.py`

**Interfaces:**
- Consumes: `Calibrator`、`SyntheticFeedbackSource`、`Judge`、`DecisionEngine`、`src.synthetic.build_day`、`src.triggers.*`。
- Produces: `python -m src.calibration_demo`——跑 N 个 epoch，打印参数演化 + 开口分布。

- [x] **Step 1: 实现 demo**

结构：初始化 `Calibrator`（先验作初值）+ `SyntheticFeedbackSource` + `Judge(calibrator)` + `DecisionEngine`。循环 N 个 epoch（建议 6）：每 epoch 用 `build_day(seed+epoch)` 造一天 → 逐候选 `engine.process` → 对**到达 judge**（`decision.vetoed_by is None`）的候选生成 `SyntheticFeedbackSource.feedback(ev, was_spoken=decision.action==Action.SPEAK)`，`if fb is not None: calibrator.observe(fb)` → epoch 末 `calibrator.update()`。打印每 epoch 的 `source_weights`/`override_threshold` + 开口计数。注释明示合成反馈是假靶子。

- [x] **Step 2: 运行验证**

Run: `D:\anaconda3\python.exe -m src.calibration_demo`
Expected（对照规格 §六验证点）：
1. `source_weights`/`override_threshold` 随 epoch **变化**（非静止）。
2. 真重要通道开口趋多、噪声通道（ambient）趋少。
3. 参数始终在钳制区间内。
若参数漂移触界或收敛过慢，调小 `eta_w`/`eta_theta` 或在 demo 里缩短 epoch 数——**不得**靠放宽 bounds 掩盖。

- [x] **Step 3: 提交**

```bash
git add src/calibration_demo.py
git commit -m "feat: 校准环多天演示——参数自适应可视化"
```

---

## 完成后

全部任务通过后：跑 `pytest tests/ -v` + `python -m src.demo` 双回归；向用户汇报参数演化结果，并提示"真反馈信号（§二.1）是下一环"。
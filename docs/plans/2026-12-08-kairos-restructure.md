# Kairos 包结构迁移 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans（本计划为原子迁移，由单一执行者完成 Task 1–4 后统一验证）。Steps use checkbox (`- [ ]`) syntax.
> **状态**：待执行（2026-12-08 深夜会话，用户预批「开工」；次日拉取审阅）

**Goal:** 把平铺的 `src/` 迁为 `kairos/` 同心包结构（adaptive 内核＋collect/store/priors/audit 支撑＋根入口），测试目录配套镜像，**零行为变更**。

**Architecture:** 内核-外环同心分层（spec §二）；依赖单向向内；adaptive 是纯内核（不 import 外层）。

**Tech Stack:** Python 纯 stdlib · pytest · `git mv` 保历史。

**Spec:** `docs/specs/2026-12-08-kairos-architecture-design.md`

## Global Constraints

- **纯结构迁移，零行为变更**：120 测试原样通过（除 import 重写）即验收；不得顺手改逻辑/修 bug/加功能。
- **`git mv` 保历史**：移动用 `git mv`，拆分用「git mv 原文件→首个分片，再写其余分片」；禁止 copy+delete。
- **中文 docstring/注释保留**；拆分时 docstring 随内容走。
- **测试目录镜像**（用户指令）：`tests/{adaptive,collect,store,priors,audit}/`；`tests/test_live.py` 留根。
- **历史文档不动**：`docs/decisions/2026-12-06-*`、`docs/specs/2026-12-06-*`、`docs/plans/2026-12-06-*`、`docs/plans/2026-12-07-*` 原样保留（仅决策日志 §六 的测试路径指针更新，见 Task 4）。
- **验证命令**：仓库根 `D:\myProject\kairos` 跑 `D:\anaconda3\python.exe -m pytest tests/ -q`（`-m` 把 CWD 入 sys.path，`from kairos.X import` 才能解析；裸 `python` 是 stub）。

## Review Focus（最易咬人）

1. **import 环**：拆分后 `telemetry/recorder → decision/importance`、`decision/judge → calibration/core`、`decision/engine → decision/{importance,judge,gates}`——确认无环（adaptive 内部拓扑：models ← triggers/decision/calibration；decision → calibration.core；telemetry → decision.importance）。
2. **再导出完整性**：各包 `__init__.py` 必须再导出消费方（测试/入口）用到的**全部**名字，否则 ImportError。对照 Task 3 的测试 import 清单逐一核。
3. **测试发现**：镜像目录无 `__init__.py`、basename 全局唯一（无冲突）；`python -m pytest tests/` 递归发现 9 文件。
4. **入口 CLI**：`python -m kairos.demo / kairos.live / kairos.calibration_demo / kairos.audit`（audit 经 `__main__.py`）全可跑；docstring/usage 串/`prog=` 同步为 `kairos.*`。
5. **git 历史**：`git log --follow kairos/adaptive/models.py` 能追到 `src/models.py`。

## File Mapping（旧 → 新 → 符号）

| 旧 | 新 | 内容 |
|---|---|---|
| `src/models.py` | `kairos/adaptive/models.py` | 整文件原样 |
| `src/triggers.py` | `kairos/adaptive/triggers/base.py` | `Trigger` 基类＋`TriggerRegistry` |
| 〃（拆） | `kairos/adaptive/triggers/channels.py` | `ExplicitIntentTrigger`/`ScheduleItem`/`ScheduleBreakpointTrigger`/`RhythmDeviationTrigger`/`EmotionBaselineTrigger`/`IncomingSignal`/`IncomingSignalTrigger`/`AmbientSignal`/`AmbientSignalTrigger` |
| `src/decision.py` | `kairos/adaptive/decision/importance.py` | `compute_importance` |
| 〃（拆） | `kairos/adaptive/decision/gates.py` | `Gate`/`QuietHoursGate`/`FrequencyBudgetGate` |
| 〃（拆） | `kairos/adaptive/decision/judge.py` | `SOURCE_WEIGHTS`/`SOURCE_UNCERTAINTY_BONUS`/`SPEAK_THRESHOLD`/`PROBE_THRESHOLD`/`DOWNGRADE_THRESHOLD`/`UNCERTAINTY_DELAY_THRESHOLD`/`IMPORTANCE_OVERRIDE_THRESHOLD`/`_clip`/`Judge` |
| 〃（拆） | `kairos/adaptive/decision/engine.py` | `EXPIRY_BY_FORM`/`DecisionEngine` |
| `src/telemetry.py` | `kairos/adaptive/telemetry/recorder.py` | `JsonlTelemetry` |
| 〃（拆） | `kairos/adaptive/telemetry/counterfactual.py` | `counterfactual_proxy` |
| `src/calibration.py` | `kairos/adaptive/calibration/core.py` | `_clip`/`Calibrator` |
| 〃（拆） | `kairos/adaptive/calibration/feedback.py` | `FeedbackSignal`/`SyntheticFeedbackSource` |
| `src/collectors.py` | `kairos/collect/system.py` | `SystemBackend`/`_LASTINPUTINFO`/`WinSystemBackend`/`FakeSystemBackend` |
| 〃（拆） | `kairos/collect/sources.py` | `CalendarEntry`/`_ics_unescape`/`_ics_parse_datetime`/`IcsCalendarSource`/`FocusShiftCollector`/`IdleTransitionCollector`/`LockSessionCollector` |
| 〃（拆） | `kairos/collect/privacy.py` | `PrivacyPolicy`/`OffSwitch` |
| `src/synthetic.py` | `kairos/collect/synthetic.py` | 整文件原样 |
| `src/storage.py` | `kairos/store/tiers.py` | 整文件原样（仅 line 158 docstring `src/priors.py`→`kairos/priors/store.py`） |
| `src/priors.py` | `kairos/priors/store.py` | `VALID_LAYERS`/`VALID_KINDS`/`REVIEW_*`/`PriorEntry`/`_parse_as_of`/`_age_days`/`PriorsStore` |
| 〃（拆） | `kairos/priors/validate.py` | `_MIN_SAMPLES`/`_RHYTHM_CONFIRM_COVERAGE`/`_RHYTHM_CONFLICT_COVERAGE`/`_SCORE_TOLERANCE`/`_dig`/`_is_number`/`rhythm_ranges`（原 `_rhythm_ranges`，**公共化**）/`domain_expectation`（原 `_domain_expectation`，**公共化**）/`_validate_rhythm`/`_validate_domain`/`validate_against_telemetry` |
| `src/audit.py` | `kairos/audit/surface.py` | `TIER_THRESHOLDS`/`IMPORTANCE_THRESHOLD`/`EDGE_TOLERANCE`/`LOW_CONFIDENCE`/`SPOT_CHECK_DIVISOR`/`VERDICTS`/`Correction`/`_fmt`/`_rec_date`/`_read_jsonl`/`AuditSurface`/`main` |
| `src/metrics.py` | `kairos/audit/metrics.py` | 整文件原样 |
| （新） | `kairos/audit/__main__.py` | `from kairos.audit.surface import main` ＋ `raise SystemExit(main())` |
| `src/demo.py` | `kairos/demo.py` | 整文件（import＋docstring/usage 串 `src`→`kairos`） |
| `src/calibration_demo.py` | `kairos/calibration_demo.py` | 整文件（import＋usage 串） |
| `src/live.py` | `kairos/live.py` | 整文件（import＋docstring/`prog=`） |

**测试镜像**：`test_calibration/test_decision/test_telemetry → tests/adaptive/`；`test_collectors → tests/collect/`；`test_storage → tests/store/`；`test_priors → tests/priors/`；`test_audit/test_metrics → tests/audit/`；`test_live → tests/`（根，不动）。

**Import 重写规则**（测试＋入口＋包内相对 import）：
- `from src.models import` → `from kairos.adaptive.models import`
- `from src.triggers import` → `from kairos.adaptive.triggers import`
- `from src.decision import` → `from kairos.adaptive.decision import`
- `from src.telemetry import` → `from kairos.adaptive.telemetry import`
- `from src.calibration import` → `from kairos.adaptive.calibration import`
- `from src.collectors import` → `from kairos.collect import`
- `from src.synthetic import` → `from kairos.collect.synthetic import`
- `from src.storage import` → `from kairos.store import`
- `from src.priors import` → `from kairos.priors import`
- `from src.audit import` → `from kairos.audit import`
- `from src.metrics import` → `from kairos.audit.metrics import`
- `from src.live import` → `from kairos.live import`
- 包内相对 import 按新位置调整：`recorder.py`→`from ..models import`/`from ..decision.importance import compute_importance`/`from .counterfactual import counterfactual_proxy`；`judge.py`→`from ..models import`/`from ..calibration.core import Calibrator`；`engine.py`→`from .importance import`/`from .judge import Judge`/`from .gates import FrequencyBudgetGate`；`sources.py`→`from ...adaptive.triggers.base import Trigger`/`from ...adaptive.triggers.channels import ScheduleItem`/`from ...adaptive.models import TriggerEvent`/`from .privacy import PrivacyPolicy`。

**`__init__.py` 再导出契约**（消费方 `from kairos.X import NAME` 稳定）：
- `kairos/__init__.py`：docstring＋`__version__ = "0.1.0"`
- `kairos/adaptive/__init__.py`：models 全公共契约＋`Trigger`/`TriggerRegistry`/`Judge`/`DecisionEngine`/`compute_importance`/`Gate`/`QuietHoursGate`/`FrequencyBudgetGate`/`JsonlTelemetry`/`Calibrator`/`FeedbackSignal`/`SyntheticFeedbackSource`
- `kairos/adaptive/triggers/__init__.py`：`Trigger`/`TriggerRegistry`＋9 通道/数据类
- `kairos/adaptive/decision/__init__.py`：`compute_importance`/`Gate`/`QuietHoursGate`/`FrequencyBudgetGate`/`Judge`/`DecisionEngine`＋全部阈值/权重常量＋`EXPIRY_BY_FORM`
- `kairos/adaptive/telemetry/__init__.py`：`JsonlTelemetry`/`counterfactual_proxy`
- `kairos/adaptive/calibration/__init__.py`：`Calibrator`/`FeedbackSignal`/`SyntheticFeedbackSource`
- `kairos/collect/__init__.py`：`PrivacyPolicy`/`OffSwitch`/`SystemBackend`/`WinSystemBackend`/`FakeSystemBackend`/`CalendarEntry`/`IcsCalendarSource`/`FocusShiftCollector`/`IdleTransitionCollector`/`LockSessionCollector`/`build_day`/`DayScript`/`mod`
- `kairos/store/__init__.py`：`StorageConfig`/`RingBuffer`/`EventLog`/`ProfileStore`
- `kairos/priors/__init__.py`：`PriorEntry`/`PriorsStore`/`validate_against_telemetry`/`rhythm_ranges`/`domain_expectation`/`REVIEW_*`/`VALID_*`
- `kairos/audit/__init__.py`：`AuditSurface`/`Correction`＋metrics 全公共函数

---

### Task 1: 结构迁移（原子——中间态 import 必断，验证在 Task 4）

**Files:** 见 File Mapping 全表。

- [ ] **Step 1: 建包骨架＋git mv 整文件**：`mkdir kairos/{adaptive/{triggers,decision,telemetry,calibration},collect,store,priors,audit}`；`git mv src/models.py kairos/adaptive/models.py`、`git mv src/synthetic.py kairos/collect/synthetic.py`、`git mv src/storage.py kairos/store/tiers.py`、`git mv src/metrics.py kairos/audit/metrics.py`、`git mv src/demo.py kairos/demo.py`、`git mv src/calibration_demo.py kairos/calibration_demo.py`、`git mv src/live.py kairos/live.py`。
- [ ] **Step 2: 拆分文件**（按 Mapping 表）：`git mv` 原文件→首个分片（如 `src/triggers.py`→`kairos/adaptive/triggers/base.py`），编辑首片只留其符号，写其余分片（内容从原文件剪切）。每片补包内相对 import。
- [ ] **Step 3: 写 10 个 `__init__.py`**（按再导出契约）。
- [ ] **Step 4: 删空壳**：`src/__init__.py` 及空 `src/` 目录移除（`git rm`）。
- [ ] **Step 5: 入口/内部串同步**：demo/calibration_demo/live 的 docstring＋usage＋`prog=` 改 `kairos.*`；`store/tiers.py` line 158 docstring 改 `kairos/priors/store.py`；`demo.py`「真实采集见 src/live.py」→`kairos/live.py`。

### Task 2: 测试镜像＋import 重写

**Files:** `tests/` 9 文件。

- [ ] **Step 1:** `mkdir tests/{adaptive,collect,store,priors,audit}`；`git mv` 按镜像表移动（`test_live.py` 留根）。
- [ ] **Step 2:** 按 Import 重写规则改 9 文件的 `from src.X import` → `from kairos.X import`（对照各测试实际 import 名单核再导出完整性）。

### Task 3: 活文档同步

- [ ] **Step 1:** `AGENTS.md` line 20/23：`src/`→`kairos/`（技术栈行＋当前状态行；当前状态顺带反映阶段 1 完成＋新结构，保持事实准确）。
- [ ] **Step 2:** `docs/ROADMAP.md` line 50–54/58/166 现状注记的 `src/collectors.py`→`kairos/collect/sources.py`、`src/live.py`→`kairos/live.py`、`src/metrics.py`→`kairos/audit/metrics.py`、`src/audit.py`→`kairos/audit/surface.py`、`src/priors.py`→`kairos/priors/store.py`、`python -m src.audit`→`python -m kairos.audit`（line 20 阶段 0 历史行不动）。
- [ ] **Step 3:** `docs/decisions/2026-12-06-design-decisions.md` §六「`tests/test_telemetry.py` 钉住」→`tests/adaptive/test_telemetry.py`（仅此一指针；其余历史内容不动）。

### Task 4: 验证＋提交＋推送

- [ ] **Step 1: 全量测试** `D:\anaconda3\python.exe -m pytest tests/ -q` → **120 passed**（零失败；如有失败＝迁移引入的行为变更，必须修回，不得改测试迁就）。
- [ ] **Step 2: 入口冒烟**（仓库根）：
  - `D:\anaconda3\python.exe -m kairos.demo --seed 42` → rc 0，小结含抑制计数
  - `D:\anaconda3\python.exe -m kairos.live --fixture --minutes 1 --tick-seconds 1 --data-dir .temp/live_check` → rc 0
  - `D:\anaconda3\python.exe -m kairos.audit --telemetry kairos_demo_telemetry.jsonl --date 2026-12-06` → rc 0，输出归纳
  - `D:\anaconda3\python.exe -m kairos.calibration_demo` → rc 0（可选，较慢）
- [ ] **Step 3: 内核纯净性**：`D:\anaconda3\python.exe -c "import ast,sys; ..."` 或人工核——`kairos/adaptive/**` 无 `from kairos.(collect|store|priors|audit)`/`import kairos.(collect|...)`（纯内核硬边界）。
- [ ] **Step 4: git 历史** `git log --follow --oneline kairos/adaptive/models.py | Select-Object -First 3` → 可追到 `src/models.py` 时期提交。
- [ ] **Step 5: 提交**（两个 commit）：
  - `git add docs/specs/2026-12-08-kairos-architecture-design.md docs/plans/2026-12-08-kairos-restructure.md && git commit -m "docs: 架构设计 spec＋包结构迁移 plan（同心分层，adaptive 内核）"`
  - `git add -A && git commit -m "refactor: src/→kairos/ 同心包结构——adaptive 内核＋collect/store/priors/audit＋测试镜像（零行为变更，120 测试绿）"`
- [ ] **Step 6: 推送** `git push origin main`（用户次日公司拉取）。若认证失败→记录错误，留待用户处理（不强推）。

## 完成后

向用户汇报：迁移完成＋测试/冒烟结果＋推送状态；提醒次日可 `git pull` 审阅 spec/plan；阶段 1 遗留的两项用户动作（先验人审＋`python -m kairos.live` 实跑）路径已更新。
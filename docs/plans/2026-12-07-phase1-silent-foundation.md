# Kairos 阶段 1 · 静默部署地基 Implementation Plan

> **状态：✅ 机制完成**（2026-12-07）——Task 1–7 全部落地（120/120 测试绿＋demo/live-fixture/audit-CLI 回归）；波次 1 提交 `ec6a073`，波次 2＋收尾见后续提交。**收尾状态（2026-12-08 更新）**：① 先验人审 ✅ 已完成——11 条审定 10 批准／1 否决（pref.discipline），sync 至 `data/user_priors.json` 生效（`python -m kairos.priors review|sync`；种子提案文件曾因 gitignore 缺失，已重建）；② 真实遥测积累 🔧 进行中——`MacSystemBackend` 已补（osascript/ioreg 纯 stdlib，commit `0d06d40`）＋launchd `com.kairos.live` 每小时 55 分钟自动采集（`python -m kairos.live`，旧路径 `src.live` 已过时）；`validate` CLI＋21:30 日报定时任务自动验证记 `data/validation.log`（闸门 4 由此闭合，rhythm 需 ≥5 个 `context.hour` 样本）。测试 120→148（审阅 CLI 13＋Mac 后端 13＋validate 2）。前置条件已满足：PRD §4 语音延后／§8 迭代计划裁决／§9 地基期策略均已落笔（2026-12-07 修订）；隐私口径已定（元数据默认，内容需显式授权）。
> **For agentic workers:** 按任务逐条实现，步骤用 checkbox（`- [x]`）跟踪。波次内并行、波次间串行（见「波次结构」）。

**Goal:** 不说一句话，把飞轮的「记」半边做完——触发层真实化、遥测完整、审计面可用、先验入库（ROADMAP §二）。

**Architecture:** 在现有 testbed（触发→决策→遥测→校准）上做四件事：① 遥测 schema 补全（全漏斗口径：触发抑制也记，veto 哨兵值，candidate_id 轨迹串联）；② 真实采集接电（焦点应用/键鼠活跃/锁屏/日历 .ics——纯 stdlib，元数据默认）；③ 存储三层（瞬时环形缓冲不落盘／事件日志天级 TTL／画像蒸馏可重建；决策遥测单独一张表）；④ 审计面 v0（每日归纳＋分诊＋修正闭环）＋指标最小集 3＋冷启动先验（vault 蒸馏→提案人审）。静默部署＝呈现 0–1 档：live runner 只观察＋记录，无任何对用户输出通道。

**Tech Stack:** Python（纯 stdlib，无新依赖；ctypes 可用于 Windows 系统读取）· pytest（仓库根运行）· 现有 `src/` testbed。

**Spec:** `docs/ROADMAP.md` §二（阶段 1 工作项 1.1–1.7＋出口闸门）· vault `1-项目/kairos/discussions/2026-12-07-冷启动：vault作为用户模型.md`（先验四层＋治理红线）· `docs/decisions/2026-12-06-design-decisions.md` §五（重要性定义）。

## Global Constraints

- **纯 stdlib**：不引入新依赖；Windows 系统读取用 `ctypes`（user32/kernel32）；平台无关逻辑必须可在非 Windows 测试（后端注入）。
- **隐私口径（前置决策，已定）**：元数据默认——应用身份（进程名）、事件存在＋时间；**内容**（窗口标题、日历事件标题）需显式授权（`PrivacyPolicy.allow_content=True`），默认 False。下班开关扩展到全部采集面（`OffSwitch` 标志文件）。
- **数据本地化**（PRD §7）：所有数据写本地路径（默认 `data/`，加入 `.gitignore`）；无网络。
- **治理红线**（ROADMAP §六.1）：vault→先验→参数不能自动化——蒸馏产物＝提案（`review="pending"`），用户批准（`approve`）后才生效；审计标记**不喂 Calibrator**（保 veto≠miss），喂**闸门校准提案**（人审）。
- **合成流降级为测试夹具**：`src/synthetic.py`/`demo.py` 保留但定位为夹具；真实采集走 `src/live.py`（Task 6）。
- **中文 docstring/注释**（沿用项目风格）。
- **测试**：从仓库根 `D:\myProject\kairos` 运行 `D:\anaconda3\python.exe -m pytest tests/ -v`（裸 `python` 是 WindowsApps stub）；导入用 `from src.X import Y`。
- **波次内不提交 git**：由编排者在核对后统一提交。

## Review Focus（最易咬人的点）

1. **veto 哨兵值**：硬闸门/过期 veto 的 `score=0.0, uncertainty=0.0` 会污染分布 → `reached_judge=False` 时遥测记录写 `null`；**预算 veto 在 judge 之后，保留数值分**（`reached_judge=True`）。
2. **candidate_id 串联**：延迟→重评→过期必须是同一条轨迹——id 在首次 record 时惰性赋在 `CandidateMoment` 上，延迟队列持有同一对象，重评自然共享。不要在 TriggerEvent 上赋（抑制事件也要有独立 id）。
3. **全漏斗完整率**：分母＝触发层全部产出（fire＋cooldown 抑制），分子＝遥测唯一 candidate_id＋抑制记录；重评行是**轨迹附加行**，不计入分母也不重复计分子。
4. **除零/空数据**：指标在零记录时不得崩溃（返回 None 或 1.0 约定见各任务）；先验零条目时 `effective()` 返回空。
5. **平台守卫**：ctypes 后端仅在 win32 可用；非 win32 构造即报清晰错误；测试一律注入 `FakeSystemBackend`。
6. **隐私默认**：任何采集面默认不读内容字段；`allow_content=True` 才取窗口标题/日历标题。测试钉住默认行为。

## 波次结构

| 波次 | 任务 | 依赖 |
|---|---|---|
| 波次 1（并行，文件域不相交） | Task 1 schema（models/telemetry/decision/triggers/demo）· Task 2 采集（collectors）· Task 3 存储（storage）· Task 4 先验（priors） | 无 |
| 波次 2（并行） | Task 5 审计面＋指标（audit/metrics）· Task 6 live runner（live.py） | Task 1/2/3 |
| 收尾 | Task 7 条文落笔（决策日志/校准 spec 增补）＋出口闸门核对＋全量回归 | 全部 |

## File Structure

| 文件 | 职责 | 动作 | 任务 |
|---|---|---|---|
| `src/models.py` | Decision.reached_judge / CandidateMoment.candidate_id / TelemetryRecord 扩展 | 修改 | 1 |
| `src/telemetry.py` | record 哨兵值＋importance＋candidate_id；record_suppressed | 修改 | 1 |
| `src/decision.py` | 闸门/过期 veto 标 reached_judge=False | 修改 | 1 |
| `src/triggers.py` | 抑制收集（suppressed 列表）＋poll_all_detailed | 修改 | 1 |
| `src/demo.py` | 记抑制＋小结；docstring 标明合成流＝夹具 | 修改 | 1 |
| `src/collectors.py` | 真实采集：焦点/活跃/锁屏/日历＋隐私门＋下班开关 | 新建 | 2 |
| `src/storage.py` | RingBuffer / EventLog(TTL) / StorageConfig | 新建 | 3 |
| `src/priors.py` | PriorEntry / PriorsStore（提案人审）/ validate_against_telemetry | 新建 | 4 |
| `data/priors.proposed.json` | 先验种子提案（编排者蒸馏，待用户人审；命名与 StorageConfig.proposals_path 一致） | 新建 | 4 |
| `src/audit.py` | 每日归纳＋分诊＋修正闭环＋闸门提案 | 新建 | 5 |
| `src/metrics.py` | 完整率/veto 轨迹/剧场指数/修正率×复发率 | 新建 | 5 |
| `src/live.py` | 静默部署 runner（真实采集→决策→遥测，无输出通道） | 新建 | 6 |
| `tests/test_telemetry.py` 等 | 各任务测试 | 新建 | 1–6 |
| `.gitignore` | ＋`data/` | 修改 | 6 |
| `docs/decisions/...design-decisions.md` | §六 veto 遥测条文增补 | 修改 | 7 |
| `docs/specs/...calibration-loop-design.md` | veto/标记不进 Calibrator 条文 | 修改 | 7 |

---

### Task 1: 遥测 schema 补全（工作项 1.2）

**Files:** Modify `src/models.py` `src/telemetry.py` `src/decision.py` `src/triggers.py` `src/demo.py`；Create `tests/test_telemetry.py`

**Interfaces（契约，波次 2 依赖，不得偏离）:**

```python
# models.py —— 新字段一律追加在末尾、带默认值（保持位置兼容）
@dataclass
class CandidateMoment:
    event: TriggerEvent
    world: WorldState
    candidate_id: str = ""          # 首次遥测记录时惰性赋值；延迟→重评→过期共享

@dataclass
class Decision:
    ...                             # 现有字段不动
    reached_judge: bool = True      # False=judge 前被 veto（硬闸门/过期）；True=judge 已打分（含预算 veto）

@dataclass
class TelemetryRecord:
    ...                             # 现有字段不动；score/uncertainty 类型改 Optional[float]
    candidate_id: str = ""
    reached_judge: bool = True
    stage: str = "judge"            # "judge" | "trigger_suppressed"
    importance: Optional[dict] = None   # {goal_relevance, stakes, time_sensitivity, score, time_form}；抑制记录为 None
```

```python
# telemetry.py
class JsonlTelemetry:
    def record(self, moment, decision, world) -> TelemetryRecord:
        # 1) moment.candidate_id 为空 → uuid4().hex[:12] 赋上（延迟队列同一对象 → 重评共享）
        # 2) importance = compute_importance(ev)（from .decision 导入，无循环依赖）→ 五键 dict
        # 3) score/uncertainty：decision.reached_judge=False → None（veto 哨兵）；否则 round(x, 3)
        # 4) 其余字段同现状
    def record_suppressed(self, event, world, reason) -> TelemetryRecord:
        # stage="trigger_suppressed", action="trigger_suppressed", action_label="触发抑制"
        # reached_judge=False, score=None, uncertainty=None, importance=None, vetoed_by=None
        # candidate_id 照常赋值；reason=reason（如「冷却抑制」）；context 含 hour/minute/focus/activity/source
```

```python
# decision.py
# process()：硬闸门 veto → Decision(..., vetoed_by=gate.name, reached_judge=False)
# flush_delayed()：过期 veto → Decision(..., vetoed_by="expiry", reeval=True, reached_judge=False)
# 预算 veto（judge 之后）→ reached_judge 保持 True；judge 正常路径不变
```

```python
# triggers.py
class Trigger:
    # __init__ 增：self.suppressed: list[TriggerEvent] = []
    def _suppress(self, event: TriggerEvent, reason: str) -> None:
        event.payload["_suppress_reason"] = reason
        self.suppressed.append(event)

# RhythmDeviationTrigger / EmotionBaselineTrigger：偏离超阈但冷却中 → 构造本应 fire 的事件并 _suppress(...)
# TriggerRegistry:
#   poll_all(world) 保持不变（兼容）
#   poll_all_detailed(world) -> tuple[list[TriggerEvent], list[TriggerEvent]]  # (fired, suppressed)，排空各 trigger.suppressed
```

```python
# demo.py：改用 poll_all_detailed；对每个 suppressed 事件 telemetry.record_suppressed(ev, world, reason)；
# 小结打印「触发层抑制 N 条（已记遥测，不进校准）」；docstring 注明「合成流＝测试夹具；真实采集见 src/live.py」
```

- [x] **Step 1: 写失败测试** `tests/test_telemetry.py`，钉住：
  1. 硬闸门 veto 记录：`reached_judge is False`、`score is None`、`uncertainty is None`；
  2. 预算 veto（judge 后）：`reached_judge is True`、score 为数值；
  3. 过期 veto：`reached_judge is False`、`reeval is True`、score None；
  4. **轨迹串联**：DELAY 入队 → flush 重评（同 moment）→ 两条记录 `candidate_id` 相同且非空；
  5. importance dict 五键齐全，`score` 与 `Importance.score` 一致；
  6. `record_suppressed`：stage/action/score/importance 如上契约；连续两条 id 不同；
  7. 抑制事件经 `poll_all_detailed` 能被取出（用 RhythmDeviationTrigger 冷却场景构造）。
- [x] **Step 2: 运行确认失败** `D:\anaconda3\python.exe -m pytest tests/test_telemetry.py -v`
- [x] **Step 3: 实现**（按上述契约）
- [x] **Step 4: 运行确认通过** ＋ 回归 `D:\anaconda3\python.exe -m pytest tests/ -v`（既有 13 测试须绿）＋ `D:\anaconda3\python.exe -m src.demo --seed 42`（小结出现抑制计数，无异常）

---

### Task 2: 采集接电（工作项 1.1）

**Files:** Create `src/collectors.py` `tests/test_collectors.py`（只碰这两个文件）

**Interfaces:**

```python
@dataclass
class PrivacyPolicy:
    allow_content: bool = False    # 元数据默认；内容（窗口标题/日历标题）需显式授权

class SystemBackend(ABC):          # 后端注入 → 测试可移植
    def foreground_process(self) -> Optional[str]: ...   # 进程名（exe basename），元数据
    def window_title(self) -> Optional[str]: ...         # 内容——仅 allow_content 时被调用
    def idle_seconds(self) -> float: ...                 # 键鼠空闲秒数（只计数不读内容）
    def is_locked(self) -> bool: ...

class WinSystemBackend(SystemBackend):
    # ctypes：GetForegroundWindow + GetWindowThreadProcessId + QueryFullProcessImageNameW（进程名）
    #         GetWindowTextW（标题，仅授权时）；GetLastInputInfo（空闲）；OpenInputDesktop（锁屏检测：
    #         锁定/安全桌面时打开失败 → is_locked=True）。非 win32 构造即 raise RuntimeError("仅支持 Windows")
class FakeSystemBackend(SystemBackend):
    # 测试夹具：脚本化（set_foreground/set_idle/set_locked），记录调用（如 title 仅在授权时被取）

@dataclass
class CalendarEntry:               # .ics 解析产物
    start: datetime; end: datetime; summary: Optional[str]   # summary 仅授权时非 None

class IcsCalendarSource:
    def __init__(self, directory: Path, policy: PrivacyPolicy)
    def scan(self) -> list[CalendarEntry]
    # 解析 VEVENT：DTSTART/DTEND（20261207T140000Z / 本地 naive / VALUE=DATE 全天）；SUMMARY（折行拼接、转义还原）
    # v0 限制：不展开 RRULE（docstring 注明）；目录无 .ics → 空列表不报错
    def to_schedule_items(self, policy) -> list[ScheduleItem]:
        # label：未授权 = f"calendar@{start:%m-%d %H:%M}"（仅存在＋时间）；授权 = summary
        # kind="meeting"；供现有 ScheduleBreakpointTrigger 消费（日历承诺通道）

class FocusShiftCollector(Trigger):
    # source="schedule_breakpoint"；前台进程变化且前一应用驻留 ≥ dwell_minutes → 任务断点
    # payload: {"kind": "task_breakpoint", "prev_app": ..., "new_app": ..., "detail": ...}
    # is_breakpoint=True；窗口标题仅 allow_content 时入 payload
class IdleTransitionCollector(Trigger):
    # 长空闲（≥ idle_break_minutes）→ 活跃 = 回到任务（断点）；并提供 sample_activity() -> float（供 WorldState.activity）
class LockSessionCollector(Trigger):
    # 锁屏→解锁转换 = 会话恢复断点；payload 含 locked_duration_minutes
class OffSwitch:
    # 下班开关（扩展到全部采集面）：标志文件存在 = 关；is_off()/engage()/disengage()
```

所有断点类 collector 的 `poll(world)` 产出 `TriggerEvent(source="schedule_breakpoint", is_breakpoint=True, payload={"kind": "task_breakpoint", ...})`——走现有 `compute_importance`（goal 0.60/stakes 0.50 档），不新造通道。

- [x] **Step 1: 写失败测试** `tests/test_collectors.py`（FakeSystemBackend，不依赖真实系统）：
  1. 焦点切换：驻留不足 dwell 不 fire；足够后切换 fire 一次、payload 元数据正确、is_breakpoint；
  2. **隐私默认**：`allow_content=False` 时 `window_title` 从未被调用（FakeBackend 记录调用）、payload 无标题；`=True` 时标题入 payload；
  3. 空闲→活跃转换 fire；`sample_activity()` 随 idle 反向变化；
  4. 锁屏→解锁 fire，时长正确；
  5. ICS：fixture 目录（tmp_path 写 .ics）解析出 start/end；未授权 summary=None、label 仅时间；授权 summary 入 label；折行/转义/全天事件；无 .ics 不报错；
  6. OffSwitch：标志文件存在 → is_off True；engage/disengage 增删文件；
  7. 非 win32 平台 WinSystemBackend 构造报错（monkeypatch sys.platform 或 try-import 路径）。
- [x] **Step 2: 运行确认失败**
- [x] **Step 3: 实现**
- [x] **Step 4: 运行确认通过** `D:\anaconda3\python.exe -m pytest tests/test_collectors.py -v`

---

### Task 3: 存储三层模型（工作项 1.3）

**Files:** Create `src/storage.py` `tests/test_storage.py`（只碰这两个文件）

**Interfaces:**

```python
@dataclass
class StorageConfig:
    root: Path = Path("data")            # 数据本地化：全部本地路径
    event_ttl_days: int = 7              # 事件日志天级 TTL
    # 派生路径属性：telemetry_path=root/"telemetry.jsonl"（决策遥测单独一张表）
    #              event_log_path=root/"events.jsonl" · priors_path=root/"user_priors.json"
    #              corrections_path=root/"corrections.jsonl" · proposals_path=root/"priors.proposed.json"

class RingBuffer:                        # 瞬时流：内存环形缓冲，绝不落盘（「短的不留」）
    def __init__(self, capacity: int = 120)   # 分钟级快照 ≈ 2 小时
    def append(self, item) -> None       # 满则挤掉最旧
    def latest(self, n: Optional[int] = None) -> list   # 默认全部，新→旧
    def __len__(self)

class EventLog:                          # 事件日志：JSONL 追加＋天级 TTL 修剪
    def __init__(self, path: Path, ttl_days: int = 7)
    def append(self, entry: dict) -> None          # entry 须含 "timestamp"（ISO）
    def prune(self, now: datetime) -> int          # 删除超龄行，返回删除数
    def read_all(self) -> list[dict]
    @property count

class ProfileStore:                      # 画像层占位：蒸馏派生、可重建（重建逻辑在 priors/audit 侧）
    # v0 仅提供 load_json/save_json 约定＋"derived" 标记读写；PriorsStore（Task 4）自管 I/O，不依赖本类
```

- [x] **Step 1: 写失败测试**：RingBuffer 容量淘汰/latest 顺序/len；EventLog append→read_all 往返、prune 只删超龄（构造 3 天前/2 天前条目，ttl=7 → 删 0；ttl=1 → 删 1）、prune 后 count 正确、空文件 read_all=[]；StorageConfig 路径派生正确、root 可注入（tmp_path）。
- [x] **Step 2: 运行确认失败**
- [x] **Step 3: 实现**
- [x] **Step 4: 运行确认通过** `D:\anaconda3\python.exe -m pytest tests/test_storage.py -v`

---

### Task 4: 冷启动蒸馏——user_priors（工作项 1.5）

**Files:** Create `src/priors.py` `tests/test_priors.py`；种子提案 `data/priors.proposed.json` 由编排者提供（契约见下，测试用自建 fixture，不依赖种子文件）

**Interfaces:**

```python
# 四层（md-repo「PA 未来方向」）：identity / world / pulse / journey
# kind：domain_map（生活域地图）| param_hint（偏好→参数提示）| rhythm（节律基线）| fact | constraint

@dataclass
class PriorEntry:
    key: str                  # 唯一，如 "pref.concise"
    layer: str                # identity|world|pulse|journey
    kind: str                 # domain_map|param_hint|rhythm|fact|constraint
    value: Any                # str/float/dict
    as_of: str                # 记忆日期（如 "2026-11"）——新鲜度元数据，decay 依据
    source_ref: str           # 来历：vault 路径 / repo 文档
    half_life_days: int = 180 # Pulse 类短半衰期（如 30）
    review: str = "pending"   # pending|approved|rejected —— 人审红线：只有 approved 生效

class PriorsStore:
    def __init__(self, path: Path)          # 显式路径（不依赖 storage.py，波次 1 并行安全）
    def load(self) -> list[PriorEntry]     # 文件缺失 → []；格式：{"version":1,"built_from":[...],"entries":[...]}
    def save(self, entries: list[PriorEntry]) -> None
    def propose(self, entries: list[PriorEntry]) -> None   # 写入（review 强制 "pending"）——蒸馏产物＝提案
    def approve(self, key: str) -> bool    # pending→approved；返回是否存在
    def reject(self, key: str) -> bool
    def effective(self, now: datetime) -> list[tuple[PriorEntry, float]]
        # 仅 approved；新鲜度权重 = 0.5 ** (age_days / half_life_days)，附在条目后
    def stale(self, now: datetime) -> list[PriorEntry]     # age > 2×half_life → 过期（提示重蒸馏）

def validate_against_telemetry(entries: list[PriorEntry], records: list[dict]) -> list[dict]:
    # 先验是假设，遥测是检验（冷启动讨论 §五）。v0 启发式：
    # - rhythm 先验 vs 遥测 context.hour 分布（工作时段假设是否被数据支持）
    # - domain_map/param_hint 先验 vs 各 source 的 importance.score 分布
    # 返回 [{"key", "prior", "observed", "verdict": "confirmed"|"conflict"|"insufficient_data", "note"}]
    # 零记录 → 全部 insufficient_data，不崩溃
```

**种子提案内容（编排者蒸馏自 vault，全部 review="pending"，用户人审后生效）：**

| key | layer/kind | 值要点 | 来历 |
|---|---|---|---|
| pref.concise | identity/param_hint | 简洁直接、先结论后展开 → 开口倾向保守（低冗余容忍） | vault 个人记忆·偏好 |
| pref.abstract | identity/param_hint | 抽象建模＋证据链、勿堆细节 → 开口内容给结构 | 同上 |
| pref.discipline | identity/param_hint | 执行纪律：只做被明确指定的事；措辞变更先呈原文 → 精度优先，压倒阈值偏高 | 同上 |
| pref.no_nagging | identity/param_hint | checkpoint 是有意的，勿用交付清单催 → 禁「催促」类主动 | 同上 |
| pulse.md_repo_focus | pulse/param_hint | 工作时间专心开发 md-repo（半衰期 30 天） | vault 个人记忆·事实 |
| domain.work | world/domain_map | 工作域＝md-repo/kairos/决策类模型/模型评测（PARA 1-项目）→ goal_relevance 高 | vault PARA＋冷启动讨论 §二 |
| domain.job_search | world/domain_map | 跳槽搁置 → 低相关（短半衰期） | vault 个人记忆·事实 |
| domain.health | world/domain_map | **结构性空白**（vault 红线排除）→ 未知，需显式声明喂养 | 冷启动讨论 §三.2 |
| domain.relationship | world/domain_map | **结构性空白** → 同上 | 同上 |
| env.devices | world/fact | 主力 MacBook Pro M5 Pro＋Windows 笔记本（多设备假设，待遥测验证） | vault 个人记忆·环境 |
| rhythm.workhours | world/rhythm | 工作日白天工作 → 操作化 `{"hours": [[9, 18]]}`（具体钟点未记载 → 低置信，待遥测学习；文献节律先验兜底） | vault 个人记忆·环境（推断） |

- [x] **Step 1: 写失败测试**：propose 强制 pending；approve 后 effective 才含该条；reject 永不生效；decay 权重随 age 单调降；stale 边界（age=2×half_life）；validate 三种 verdict＋零记录不崩溃；load 缺失文件/坏 JSON 的处理（坏 JSON → 报错清晰）。
- [x] **Step 2: 运行确认失败**
- [x] **Step 3: 实现**
- [x] **Step 4: 运行确认通过** `D:\anaconda3\python.exe -m pytest tests/test_priors.py -v`

---

### Task 5: 审计面 v0 ＋ 指标最小集 3（工作项 1.4＋1.6）

**Files:** Create `src/audit.py` `src/metrics.py` `tests/test_audit.py` `tests/test_metrics.py`（只碰这四个文件）
**依赖:** Task 1 的 schema（candidate_id/reached_judge/stage/importance）——波次 2 开工时已落地。

**Interfaces:**

```python
# metrics.py —— 指标最小集 3（探索消耗率已挂账移出；False-Alarm 形式版禁用）
def completeness_rate(emitted: int, records: list[dict]) -> Optional[float]:
    # 全漏斗口径：emitted = 触发层产出（fire＋抑制）；records 中唯一 candidate_id（stage=judge）
    # ＋ stage=trigger_suppressed 行数 = recorded；emitted=0 → None（无数据不记 1.0）
def veto_trajectory(records: list[dict]) -> tuple[float, list[str]]:
    # 每个 DELAY 且 reached_judge 的候选：同 candidate_id 须有后续 reeval/expiry 记录（或仍在队列→open）
    # 返回 (完整率, 断链 candidate_id 列表)
def theater_index(must_see_total: int, must_see_reviewed: int) -> Optional[float]:
    # 审计剧场指数＝必看未被消费比例（高＝审计 performed 但无人看）；total=0 → None
def correction_rate(corrections: int, reviewed: int) -> Optional[float]
def recurrence_rate(corrections: list[dict], records: list[dict], window_days: int = 7) -> Optional[float]:
    # 修正签名（source+label）在窗口内再现 → 复发；率＝复发修正数/修正总数；无修正 → None
def composite_metric(cr: Optional[float], rr: Optional[float]) -> Optional[float]:
    # 修正率×复发率（阶段 4 闸门判定用；任一 None → None）

# audit.py
@dataclass
class Correction:
    candidate_id: str; verdict: str   # "important"|"unimportant"|"wrong_action"
    note: str = ""; ts: str = ...     # 即时生效：写入即入观察名单

class AuditSurface:
    def __init__(self, records: list[dict], corrections_path: Path,
                 priors: Optional[list[PriorEntry]] = None, now: Optional[datetime] = None)
    def triage(self) -> dict:   # {"must_see": [...], "spot_check": [...], "browsable": [...], "vetoed": [...]}
        # 必看：confidence<0.5 ｜ score 距任一分级阈值（0.55/0.35/0.12）±0.05 ｜ importance.score 距 0.60 ±0.05
        #       ｜ 先验冲突（validate_against_telemetry verdict=conflict 的 key 相关记录）
        # 抽查：按日期确定性抽样（random.Random(date) 种子，周抽样）
        # vetoed：全部 veto 记录（带 veto 原因＋候选详情＋importance——「今日被压 N 条」的数据源）
        # 其余 → browsable
    def daily_digest(self, date: str) -> str:
        # 带解释的归纳（非流水账）：概览（候选数/动作分布/被压 N 条）→ 必看（每条带「为什么值得看」）
        # → 抽查 → 可浏览（折叠计数）→ 指标区（完整率/剧场指数/修正率×复发率——指标 3 的消费者在此）
        # → 修正入口说明（mark 用法）。Markdown 文本。
    def mark(self, candidate_id: str, verdict: str, note: str = "") -> Correction:
        # 写 corrections.jsonl（即时生效）；**不喂 Calibrator**（结构隔离：本类不持有 Calibrator 引用）
        # 累积的 veto 修正 → gate_proposals()
    def gate_proposals(self) -> list[dict]:
        # 闸门反复压掉重要东西（vetoed 且 verdict=important 的修正）→ 闸门参数调整提案（人审，红线 1）
        # 返回 [{"gate": vetoed_by, "n_corrections": ..., "proposal": ...}]——只提案，不自动应用
    def reviewed_ids(self) -> set[str]   # 已消费（被 mark 过）的 candidate_id——供剧场指数
```

- [x] **Step 1: 写失败测试** `tests/test_metrics.py`：完整率（含 emitted=0→None、重评行不重复计）；veto 轨迹（断链检出）；剧场指数（0 消费→1.0，全消费→0.0，total=0→None）；复发率（窗口内/外、无修正→None）；composite 任一 None→None。
- [x] **Step 2: 写失败测试** `tests/test_audit.py`：分诊三类归属（阈值边缘/低置信/先验冲突入必看；veto 全入 vetoed）；digest 含「被压 N 条」＋指标区＋解释；mark 即时落盘＋不触碰 Calibrator（构造时不接收 calibrator 参数即结构保证＋断言 corrections 文件）；gate_proposals 只对 veto×important 修正出提案；剧场指数消费者闭环（mark 后 reviewed_ids 增长）。
- [x] **Step 3: 实现**
- [x] **Step 4: 运行确认通过** `D:\anaconda3\python.exe -m pytest tests/test_audit.py tests/test_metrics.py -v` ＋ 全量回归

---

### Task 6: 静默部署 runner（出口闸门：真实触发源接电）

**Files:** Create `src/live.py` `tests/test_live.py`；Modify `.gitignore`（＋`data/`）
**依赖:** Task 1（poll_all_detailed/record_suppressed）、Task 2（collectors）、Task 3（storage）——波次 2。

**Interfaces:**

```
python -m src.live [--minutes 60] [--calendar-dir DIR] [--data-dir data] [--fixture] [--tick-seconds 60]
```

- **静默保证（0–1 档）**：runner 无任何面向用户的输出通道——只有控制台运行日志（运维可见，非「开口」）；决策照记，SPEAK 也不执行（没有嘴）。docstring 明示。
- 每 tick：① OffSwitch 检查（关→停止采集并退出）；② 轮询 collectors（焦点/空闲/锁屏）＋日历断点＋节律（真实 activity）；③ 构建 WorldState（activity=IdleTransitionCollector.sample_activity()；focus=v0.3 常量＋docstring 注明「专注度感知暂缓」；emotion=None→情绪通道静默）；④ engine.process＋flush_delayed（断点事件触发）；⑤ 遥测→`data/telemetry.jsonl`（单独一张表）；原始事件→EventLog（append＋定期 prune）；最近 WorldState→RingBuffer（不落盘）；⑥ 抑制事件→record_suppressed。
- `--fixture`：FakeSystemBackend＋合成日程（测试/演示用，不碰真实系统）；默认 WinSystemBackend（非 win32 → 清晰报错退出）。
- `--minutes N`：限时运行（默认 60），到点收尾打印小结（候选数/动作分布/被压数/遥测路径）——小结是运维日志，不是给用户的话。
- quiet hours 闸门照常（虽然静默期无开口，决策仍分级记录）。

- [x] **Step 1: 写失败测试** `tests/test_live.py`：`--fixture --minutes 1 --tick-seconds 0`（或注入 clock）跑通不崩；OffSwitch 置位→立即退出；数据文件落盘位置正确（tmp data-dir）；非 win32 默认后端报错路径（monkeypatch）。
- [x] **Step 2: 实现**
- [x] **Step 3: 运行验证** `D:\anaconda3\python.exe -m pytest tests/test_live.py -v` ＋ `D:\anaconda3\python.exe -m src.live --fixture --minutes 2 --tick-seconds 1 --data-dir .temp/live_fixture`（真实模式在用户 Windows 机上由用户实跑，本计划不代跑）

---

### Task 7: 条文落笔（工作项 1.7）——编排者收尾时做

- [x] 决策日志 `docs/decisions/2026-12-06-design-decisions.md` 增补 §六「veto 遥测条文（2026-12-07 增补）」：reached_judge 语义；veto 哨兵（score/uncertainty=null）；触发层抑制全漏斗记录（trigger_suppressed，非 judge 候选、不进 Calibrator）；veto≠miss；审计标记不喂 Calibrator、喂闸门校准提案（人审）；**过期豁免条文挂起**（依赖 #0 veto 重评机制，ROADMAP §七）。
- [x] 校准 spec `docs/specs/2026-12-06-calibration-loop-design.md` 增补对应节：veto 候选不进 Calibrator（reached_judge=False → feedback None 的正式化）；审计修正的去向（闸门校准提案，人审）。
- [x] ROADMAP §二 出口闸门勾选＋§七 相关挂账状态更新（审计面载体＝每日归纳页已定；修正生效速度＝即时＋复发率对冲已定）。

---

## 出口闸门映射（ROADMAP §二）

| 闸门 | 由谁兑现 |
|---|---|
| 至少一条主通道接上真实触发源；合成流降级为夹具 | Task 2（焦点/锁屏/空闲/日历 .ics）＋ Task 6（live runner）；demo docstring 夹具定位 |
| 遥测完整率达标（全漏斗）＋veto 轨迹完整 | Task 1（schema）＋ Task 5（metrics 计算与消费） |
| 审计面修正闭环可用（即时生效、复发率可观测） | Task 5（mark 即时落盘＋recurrence_rate） |
| user_priors 人审接入＋至少一条先验被遥测验证或修正 | Task 4（propose/approve）＋种子提案（用户人审）＋validate_against_telemetry（收尾演示：env.devices「Mac 主力」vs Windows 机遥测 → conflict/修正） |
| 指标 3 全部有消费者 | Task 5（daily_digest 指标区＝消费者） |

## 已定决策（收尾时可复议）

1. **修正生效速度**：即时生效（ROADMAP 1.4 工作项原文）；「单次情绪带偏」风险用复发率指标对冲（复发率高→修正可疑，进抽查）。
2. **审计面载体**：轻起步——每日归纳页（Markdown digest，控制台/文件可见），拉取型不计入「开口」。
3. **veto 哨兵值**：`null`（JSON null），不用 -1 等魔法数。
4. **隐私**：元数据默认（前置决策已定）；内容字段一律走 `PrivacyPolicy.allow_content` 显式授权。
5. **专注度感知**：v0 用常量 0.3＋docstring 注明（真实专注度属感知管线，暂缓）。

## 完成后

全部任务通过后：全量 `pytest tests/ -v` ＋ `python -m src.demo` ＋ `python -m src.live --fixture` 三回归；跑一次 `validate_against_telemetry` 演示先验验证；向用户汇报出口闸门达成情况，并提请人审 `data/user_priors.proposed.json`（红线：批准后才生效）。
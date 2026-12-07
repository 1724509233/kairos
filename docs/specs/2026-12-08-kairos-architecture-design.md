# Kairos 架构设计 · 包结构迁移

> **日期**：2026-12-08 · **状态**：设计已收敛（2026-12-08 深夜会话；用户批准「开工」，次日去公司拉取审阅）
> **关联**：`docs/ROADMAP.md` · `docs/plans/2026-12-07-phase1-silent-foundation.md` · vault `1-项目/kairos/discussions/2026-12-07-冷启动：vault作为用户模型.md`
> **性质**：项目级架构设计——定义未来整个项目（阶段 2–5）的包结构；本次迁移是其第一步（纯结构、零行为变更）。

## 一、动机

阶段 1 落地后 `src/` 平铺 14 个模块（触发/决策/遥测/校准＋采集/存储/先验/审计/指标＋三入口）。两个问题：

1. **平铺不可持续**：已 14 模块；阶段 2–5 将加呈现档、语音、统一前台、md-repo 对接、感知管线——平铺必然崩坏。
2. **未来阶段无落点**：(k) 分层裁决、真信号源、呈现档各需明确的家，否则又会堆进现有文件。

用户指令（2026-12-08）：「为未来整个项目做架构设计，当前管线为独立包，划分子模块」＋包根 `kairos/`＋核心包 `adaptive/`（要体现「会学习、会决策」）＋「测试记得配套改目录」。

## 二、架构模式

**内核-外环同心分层（Clean Architecture 式依赖规则）＋ 内核内嵌管线 ＋ 可插拔接缝（微内核味）。** 它是项目「管线外的两端」心智模型的具体化。

| 环 | 包 | 角色 |
|---|---|---|
| 内核环 | `adaptive/` | 纯领域：models（实体）＋ 触发→决策→遥测→校准管线（用例）。**只依赖 stdlib，对外部一无所知** |
| 支撑环 | `collect/ store/ priors/ audit/` | 基础设施与适配器：系统采集、持久化、先验、反思。依赖内核，内核不依赖它们 |
| 驱动环 | `demo.py / live.py / CLI` | 最外层入口 |

**唯一硬规则**：依赖单向向内——`入口 → audit → {adaptive, priors, store} → adaptive.models`。「独立包」的实质：飞轮内核可整体搬走/单测，不带任何外层。

**内核内是管线＋反馈环**：触发→决策→遥测→校准→参数回流决策——`adaptive` 之名命名此环（会决策＝judge/gates，会学习＝calibration）。

**四个可插拔接缝**（微内核味，既有设计的延续）：
- `SystemBackend`——采集端口（Win/Fake 可换）
- `FeedbackSource`——校准端口（合成→真信号源，校准环 spec 早已预留接口）
- `Trigger` 通道——新通道＝新文件（session/感知）
- `Judge`——未来 (k) 分层裁决在 judge.py 内拆 rule/llm/probe band

**与路线图映射**：轨 A（决策收敛）作用于内核环；轨 B（呈现扩展）作用于输出端（未来 `present/`）；双轨汇合闸＝校准环消费真反馈＝内核环 FeedbackSource 接缝。

**不是什么**（诚实边界）：不是微服务；不是事件驱动（轮询＋延迟队列驱动）；不是完整六边形（无独立 ports/adapters 目录，接缝体现在注入点）；不是 DDD 战术模式（无聚合/仓储，models 是简单 dataclass）。

## 三、目标结构

```
kairos/
  __init__.py                # docstring + __version__
  adaptive/                  # 内核环：会学习、会决策的飞轮（独立包）
    __init__.py              # 公共契约再导出
    models.py                # 共享契约（实体）：Action/Importance/TriggerEvent/WorldState/CandidateMoment/Decision/TelemetryRecord/TimeForm
    triggers/
      __init__.py            # 再导出
      base.py                # Trigger 基类（冷却/抑制收集）＋ TriggerRegistry
      channels.py            # 6 通道＋ScheduleItem/IncomingSignal/AmbientSignal
      # 未来落点：session.py（Kairos 独占源）、感知通道（Fairy 资产）
    decision/
      __init__.py
      importance.py          # compute_importance
      gates.py               # Gate/QuietHoursGate/FrequencyBudgetGate
      judge.py               # Judge＋阈值/权重常量 → 未来：(k) 分层裁决（rule/llm/probe band）
      engine.py              # DecisionEngine＋EXPIRY_BY_FORM
    telemetry/
      __init__.py
      recorder.py            # JsonlTelemetry（record/record_suppressed）
      counterfactual.py      # counterfactual_proxy
    calibration/
      __init__.py
      core.py                # Calibrator（有界在线更新）
      feedback.py            # FeedbackSignal/SyntheticFeedbackSource → 未来：真信号源插这里
  collect/                   # 支撑环：采集层（管线外一端）
    __init__.py
    system.py                # SystemBackend/WinSystemBackend/FakeSystemBackend
    sources.py               # CalendarEntry/IcsCalendarSource/FocusShift/IdleTransition/LockSession
    privacy.py               # PrivacyPolicy/OffSwitch
    synthetic.py             # 合成夹具（build_day/DayScript/mod）
  store/
    __init__.py
    tiers.py                 # StorageConfig/RingBuffer/EventLog/ProfileStore
  priors/
    __init__.py
    store.py                 # PriorEntry/PriorsStore（提案/人审/decay）
    validate.py              # validate_against_telemetry＋rhythm_ranges/domain_expectation（公共化）
  audit/
    __init__.py
    __main__.py              # CLI：python -m kairos.audit
    surface.py               # AuditSurface/Correction（分诊/归纳/mark/闸门提案）
    metrics.py               # 指标最小集 3
  demo.py · calibration_demo.py · live.py   # 驱动环：入口留根
tests/                       # 镜像包结构（见迁移原则 3）
  adaptive/ collect/ store/ priors/ audit/  ＋ test_live.py（根）
```

## 四、依赖规则与硬边界

- `adaptive/` 是纯内核：**不 import 外层任何包**（collect/store/priors/audit/入口）——可测试钉住（import 审计）。
- 依赖方向：`入口 → audit → {adaptive, priors, store}；collect → adaptive.triggers/models；adaptive 内部：triggers/decision/telemetry/calibration → models`（decision→calibration.core 读参、telemetry→decision.importance）。无环。
- `audit` 用 `priors.validate` 的区间解析器——`_rhythm_ranges`/`_domain_expectation` **升为公共** `rhythm_ranges`/`domain_expectation`（跨包私有 import 是坏味道）。
- 各包 `__init__.py` 再导出公共 API，消费方一律 `from kairos.X import NAME`（稳定 import 面，拆分不改消费方）。

## 五、未来预留地图（只画图，不建空目录）

| 未来落点 | 何时建 |
|---|---|
| `adaptive/decision/` 内拆 rule/llm/probe band | 轨 A 2.2 (k) 骨架 |
| `adaptive/calibration/feedback.py` 插真信号源 | 轨 A 2.3/2.4 |
| `kairos/present/`（档 3/4/5＋控制面） | 阶段 3 |
| `kairos/voice/`（tts＋mic/VAD） | 阶段 4 |
| `kairos/ecosystem/`（md-repo 裁决对接） | 轨 A 2.4 |
| `kairos/frontdesk/`（薄调度＋播报） | 统一前台调研后 |
| `collect/perception/`（Fairy 感知资产） | 按需 |

## 六、迁移原则

1. **纯结构迁移，零行为变更**——120 测试原样通过（除 import 重写）即验收。
2. **`git mv` 保历史**——非 copy+delete；`git log --follow` 可追溯。
3. **测试目录镜像**——`tests/{adaptive,collect,store,priors,audit}/` 对应包结构；入口测试 `tests/test_live.py` 留根（用户指令：「测试记得配套改目录」）。
4. **历史文档不动**——2026-12-06/07 的 spec/plan/决策日志记录当时事实，原路径保留；只更新「现状」活文档的路径指针（AGENTS.md、ROADMAP 现状注记、入口 docstring/usage 串）。
5. **活文档同步**——AGENTS.md 技术栈行、ROADMAP 出口闸门注记、入口 `python -m kairos.*` 用法串。

## 七、范围外（YAGNI）

- 不建未来空目录（present/voice/frontdesk/ecosystem/recovery）——对应阶段开启时再建。
- 不改任何行为逻辑（reeval 修复等已完成）。
- tests/ 不做更深嵌套镜像（9 文件尚可管理）。
- 不引入打包配置（pyproject.toml 等）——仓库根直跑模式不变（`python -m pytest`、`python -m kairos.live`）。
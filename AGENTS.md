# Kairos · 项目上下文

> 本文件是给 AI agent 的项目上下文。Kairos 当前处于**设计/地基期**（第一刀 testbed 已建），这里描述定位／目标／状态／生态，而非代码模块图。细节以需求文档与开发路线为准。

## 定位

Kairos 是旧项目 **Fairy** 的重启，是 opencode（代码/研发）与 md-repo（知识沉淀/复盘）两个团队之上的**锦上添花**——不底座、不取代。

重启的目的：**让我对 PA（个人助理）有更进一步的认识，在迭代飞轮中探索、学习、沉淀经验。**

## 核心目标

1. **校准主动性（「何时开口」）**——主研究线：PA 何时该说、何时该沉默。成功标准：**helpful 而不 intrusive**（不是"更主动"）。
2. **个性化 ambient 伴侣（见证者）**——ambient 观察，懂你的状态，提供个性化。
3. **生态前台**——缓解"入口太多"（一个人和三个 agent 聊）。前台要做**薄**（调度＋播报），不做大中台。
4. **旁路遥测飞轮**——以第三视角记录"何时开口"决策＋上下文，灌入 md-repo 沉淀为经验、反哺研究。

## 当前状态

- 🔧 **地基期（阶段 1）· 收尾**：需求文档已起草并修订（`docs/specs/2026-12-05-kairos-design.md`），开发路线已收敛（`docs/ROADMAP.md`）；阶段 1 静默部署地基机制已全部落地（2026-12-07）；**先验人审已完成**（2026-12-08，现 9 批准生效：rhythm.workhours 验证后按设计修正退役；审阅/验证 CLI 已补：`python -m kairos.priors`）；**真实遥测持续积累**（launchd `com.kairos.live` 每小时自动采集；`MacSystemBackend` 已补；149 测试绿）——闸门 4 已闭合（rhythm 被遥测验证后修正退役，「验证或修正」满足）。包结构已迁为 `kairos/` 同心包（2026-12-08：adaptive 内核＋collect/store/priors/audit＋根入口）。
- **迭代计划**：已收敛为开发路线（`docs/ROADMAP.md`，2026-12-07）；地基期策略＝静默部署（见 PRD §9）。
- **调度机制**（统一前台如何调度 opencode/md-repo）：待单独立项调研（不一定可行），暂不承诺具体方式。
- **技术栈**：Python（纯 stdlib，无新依赖）＋ pytest；代码在 `kairos/` 包（adaptive 内核：触发/决策/遥测/校准；collect/store/priors/audit 支撑；根入口 demo/live/calibration_demo/audit）。
- **隐私边界**：PRD §7 已给建议默认值（下班开关／只采决策不采原始流／本地化）；路线增补采集隐私口径（元数据默认、内容需显式授权），参数待确认。

## 生态关系

| 项目 | 角色 |
|------|------|
| opencode | 代码/研发 |
| md-repo | 知识沉淀/复盘 |
| voice-pipeline（`D:\myProject\voice-pipeline`） | 端到端语音 pipeline，单独成项，便于未来接入其他 agent |

三者目前未打通，唯一介质是 md。Kairos 作为第三个 agent ＋ 潜在统一前台，尝试整合入口。

## 可复用资产（来自旧仓库 Fairy，已归档）

旧仓库 `D:\myProject\Fairy`（分支 `archive/final-2026-12-05`，冻结）中有可按需移植的资产：

- `fairy/brain/fast_brain.py`——FastBrain 1FPS ＋ StateMachine 防抖，"何时开口"研究的天然 testbed（已有 20 测试）。
- `fairy/memory/loader.py`——markdown 原生记忆（与 md-repo 同构）。
- `fairy/prompt/assembler.py`——五层 prompt 组装（成熟）。
- 感知管线（情绪/手势/运动/突变检测）、意图路由（6 种 IntentType）。

## 关键文档

- [需求文档（PRD）](docs/specs/2026-12-05-kairos-design.md)
- [开发路线](docs/ROADMAP.md)——全景：阶段划分／出口闸门／横切红线（2026-12-07 收敛，含 oracle 评审）

## 注意

- 旧仓库已**归档冻结**，不要改动；Kairos 的一切工作都在本仓库进行。
- 本仓库的 vault 归档链路（md-archive）尚未配置，需求文档归档暂缓。
- **冻结文档相对日期惯例**（2026-12-08 口头讨论确立）：冻结文档（ROADMAP／design-decisions／research-synthesis／specs／plans 等 archive_frozen 件）**禁用「今天／明天／次日」等相对日期词、一律绝对化**——冻结后相对日期随时间失效；另有一条 watchdog 警告提案（对新入库冻结文档中的相对日期词发警告，工具未建）。
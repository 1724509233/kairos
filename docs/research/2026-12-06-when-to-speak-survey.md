# 「何时开口」研究综述：学术框架 × 落地项目 × 对 Kairos 的启示

> 日期：2026-12-06 · 来源：@explorer 网络调研（websearch/webfetch 多轮中英文检索：Horvitz / mixed-initiative / interruptibility / proactive dialogue / anticipatory / calm technology / proactivity calibration + Clippy / Google Now / AI Pin / Rabbit R1 / Limitless / Replika 等）。链接均为调研中实际访问到的来源。
>
> 用途：对照 Kairos 当前设计（触发→决策→遥测→反馈→校准），定位空白点、打开视野。

---

## 一、关键论文（按主题分组）

### A. 奠基框架：何时行动 = 期望效用决策

| 论文 | 核心思想 | 与"何时开口"的关联 |
|---|---|---|
| **Horvitz, "Principles of Mixed-Initiative User Interfaces" (CHI 1999)** — [PDF](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/11/mixedin.pdf) | 自动化行动只有在**期望效用高于不行动**时才应采取；用 p(G\|E)（用户目标的似然）× 效用矩阵（行动/不行动 × 猜对/猜错）求阈值 p*；12 条原则：考虑不确定性、考虑用户注意力与时机、用对话消解关键不确定性、允许直接调用与终止、最小化错误猜测的代价 | **整个领域的"公理"**。Kairos 的"闸门 + judge"本质上就是这个决策论：说/不说 = EU(说) vs EU(沉默)，且必须显式计入"打扰成本"和"猜错的代价"。注意它强调**注意力/时机推断与目标推断同等重要**——不只"该不该说"，还"何时说" |
| **Horvitz et al., Lumière project (UAI 1998)** — 见 [Wired 报道](https://www.wired.com/2001/04/ms-office-helper-not-dead-yet) | 贝叶斯用户建模推断用户目标与困惑度；Clippy 的技术前身。Lumière 的设计是"用户无反应则**道歉并消失**"的小窗口 | Clippy 忽略了 Lumière 的克制设计（见下文反面教材）。"低承诺、可自动退场"是主动介入的原型形态 |
| **Amershi et al., "Guidelines for Human-AI Interaction" (CHI 2019)** — [ACM](https://dl.acm.org/doi/fullHtml/10.1145/3290605.3300233) | 18 条指南，其中 **G3 按上下文决定服务时机**、G8 高效 dismissal、G10 不确定时缩小服务范围、G11 解释为什么这么做 | Kairos judge 的验收清单：开口前问"时机对吗？用户能一键关掉吗？不确定时降级了吗？开口时解释了吗？" |
| **Deng et al., "Proactive Conversational AI: A Comprehensive Survey" (ACM TOIS 2025)** — [ACM](https://dl.acm.org/doi/full/10.1145/3715097) | 主动对话系统 = **anticipation（预期）+ initiative（主动）+ planning（规划）**三要素；提出 intelligence–adaptivity–**civility** 分类法，核心论点："**initiative without restraint is perceived as intrusive**"（没节制的主动会被感知为打扰） | 给 Kairos 的"calibration 而非最大化"提供了学术定义；civility（礼貌/克制）是与智能并列的一等维度 |

### B. 可中断性 / 何时打断（interruptibility）

| 论文 | 核心思想 | 关联 |
|---|---|---|
| **Fogarty, Hudson et al., "Predicting human interruptibility with sensors" (CHI 2003 / TOCHI 2005)** — [CHI](https://dl.acm.org/doi/10.1145/642611.642657) / [TOCHI](https://dl.acm.org/doi/10.1145/1057237.1057243) | 用廉价传感器（电话状态、日程、桌面活动）+ 统计模型预测人的可中断性，准确率约 78%；"避免 unwanted interruption" 的模型能避开 90% 的不当打扰 | 证明**不开摄像头也能预测可中断性**——对 Kairos 的隐私边界（不存原始音视频）是强背书 |
| **Adamczyk & Bailey, "If not now, when?" (CHI 2004)**；**Iqbal & Bailey, "Leveraging characteristics of task structure to predict the cost of interruption" (CHI 2006)** — [ACM](https://dl.acm.org/doi/10.1145/1124772.1124882) | 打断的代价取决于**任务结构**：在任务边界/转折点打断，恢复代价（resumption lag）最小 | "何时开口"不只是"用户现在忙不忙"，还有"任务进行到哪了"——Kairos 触发器应包含任务状态信号 |
| **Züger et al., "Sensing Interruptibility in the Office" (CHI 2018)** — [ACM](https://dl.acm.org/doi/10.1145/3173574.3174165) | 13 名开发者两周田野研究：计算机交互数据（74.8%）比生物特征数据（68.3%）更能预测可中断性，两者结合最好（75.7%） | 行为信号 > 生理信号；且**个体差异大**，通用模型不够 |
| **Pejovic & Musolesi, "InterruptMe" (UbiComp 2014)**；综述见 ["Intelligent Notification Systems" (arXiv)](https://arxiv.org/html/1711.10171v2) | 用经验采样（experience sampling）建模用户可中断性，**延迟**通知到合适时机，而非不发 | "延迟"是被低估的第三选项：不是"说/不说"，而是"现在不说、稍后说" |
| **Mehrotra et al., "My Phone and Me" (UbiComp 2016)** — [PDF](http://lrss.fri.uni-lj.si/Veljko/docs/Mehrotra16MyPhone.pdf) | 通知的 app 名称是最强预测特征；**大五人格特质显著影响通知响应时间**（外倾、神经质等）；个体模型优于通用模型 | 直接回答"个性化怎么做"：性格特质是可用的先验特征 |
| **Visuri et al., "Predicting Interruptibility... Cluster-Based User Model" (MobileHCI 2017)** — [PDF](http://cluo29.github.io/images/mobilehci17visuri.pdf) | 个性化模型（80.4%）> 通用模型（72.6%）> 留一法（68.1%）；用**用户聚类做冷启动** | Kairos 冷启动策略：先用人群聚类预设，再用个体数据校准 |
| **"Beyond Interruptibility: Predicting Opportune Moments to Engage Mobile Phone Users" (IMWUT 2017)** — [ACM](https://dl.acm.org/doi/10.1145/3130956) | 337 人 4 周田野：不只预测"可中断"，还预测**用户是否愿意 engagement**（会不会点、会不会用）；加入用户过去行为后预测提升 5 倍 | 与 Kairos 最接近的范式：情绪/状态 + 行为历史 → 预测"开口后对方接不接" |
| **"Alert Now or Never" (ACM TOCHI 2023)** — [ACM](https://dl.acm.org/doi/full/10.1145/3478868) | 用户更偏好**抑制**而非延迟；内容因素比上下文因素更重要；**用用户行为做个性化（+39%）≈ 用显式标签（+42%）**，且不增加打扰 | 反馈信号设计的关键证据：隐式行为反馈足够好，不必频繁问用户 |
| **"Reachable but not receptive" (DOIG model, 2017)** — [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S1574119217300640) | 把"可中断性"拆成 reachable / engage-able / receptive 三层，用**部分响应**（看了没回、回了没读完）做隐式标注 | "被无视"不是二值的——Kairos 的反馈信号可以分级 |
| **Ohly & Bastin (J Occup Health 2023)** — [Oxford](https://academic.oup.com/joh/article/65/1/e12408/7479297) | 田野实验（N=247）：关掉通知一天，绩效更好、压力更低；FoMO/telepressure 调节效果 | "少说"本身有实证收益——支持 Kairos "不追求更主动"的立场 |
| **Lingler et al., "Using LLMs to Model Notification Timing" (AHs 2026)** — [ACM](https://dl.acm.org/doi/10.1145/3795011.3795067) | 多模态 LLM 看屏幕/交互判断可中断性并调度通知；N=21 用户研究：可中断性是**动态且高度个体化**的因素，LLM 未能完全达标 | 最新尝试 + 最新警示：LLM judge 做时机判断仍不可靠，需要个体化 |

### C. 主动对话 / 主动 Agent（NLP/LLM 时代）

| 论文 | 核心思想 | 关联 |
|---|---|---|
| **"Inner Thoughts for Proactive Conversational Agents" (CHI 2025)** — [ACM](https://dl.acm.org/doi/10.1145/3706598.3713760) | AI 在对话中维持一条**持续的、隐蔽的"内心 thoughts"流**，用内在动机分数（随沉默时间增长）决定何时插入；三层主动性设置（overt proactivity 等） | **与 Kairos 的"judge"设计最神似的学术对应物**：不是等触发事件，而是持续酝酿、动机累积到阈值才开口 |
| **Nothdurft et al., "Finding Appropriate Interaction Strategies for Proactive Dialogue Systems"** — [PDF](https://ep.liu.se/ecp/110/010/ecp15110010.pdf) | 提出 **Proactivity Space**（重要性 × 时机恰当性）：当介入极其重要时，即使时机不佳也必须说 | Kairos 的例外条款：紧急/高价值事项可以容忍坏时机 |
| **Brenna et al., "Investigating Proactivity in Task-Oriented Dialogues" (D-Pro Corpus, 2025)** — [journal](https://journals.uic.edu/ojs/index.php/dad/article/view/13603) | 人类对话中约 **20% 的回合是主动的**；主动话语多附着在"反应回合"之后；主动性能帮助从目标失败中恢复 | 主动介入有自然基线频率（~20%），不是越多越好也不是零 |
| **ProactiveEval (ACL 2026)** — [PDF](https://aclanthology.org/2026.acl-long.1906.pdf)；**ProTOD (COLING 2025)** — [PDF](https://aclanthology.org/2025.coling-main.614.pdf) | 主动对话的统一评测框架；主动 TOD 系统（探索性检索 + 策略规划） | 评测方法可借鉴：主动性要单独打分 |
| **Proactive Agent (ICLR 2025, ProactiveBench)** — [PDF](https://proceedings.iclr.cc/paper_files/paper/2025/file/75c37811e830bf029584b1c6fac17726-Paper-Conference.pdf) | 从人类活动数据预测"用户接下来需要什么任务"，人工标注接受/拒绝训练奖励模型；指标含 **False-Alarm（误报率）** | 把"何时开口"变成可训练、可评测的分类问题；**误报是主要成本** |
| **ContextAgent (NeurIPS 2025)** — [arXiv](https://arxiv.org/html/2505.14668v1) | 可穿戴（眼镜/耳机）感官上下文 + persona 上下文 → 预测是否需要主动服务 → 调工具；"think before action" | Kairos 的多通道触发器范本：感官 + persona 双上下文 |
| **ProAgent (2026, AR 眼镜)** — [arXiv](https://arxiv.org/abs/2512.06721) / [中文解读](https://www.alphaxiv.org/zh/abs/2512.06721) | **按需分层感知**：低成本线索（GPS/运动）默认低频采样，推理器认为有价值才升频；20 秒抑制间隔防重复触发；按场景检索用户偏好；发送前做注意力验证（区分"注视"与"瞥一眼"）与语义去重 | 工程细节极有参考价值：抑制间隔、去重、偏好检索、"看得久才开口" |
| **ProAgentBench (2026)** — [arXiv](https://arxiv.org/html/2602.04482) | 首个用**真实用户长期日志**做的主动协助基准（28,528 事件）；发现上下文 + 长期记忆显著提升预测，真实数据 >> 合成数据 | 长期记忆/历史是主动预测的关键输入 |
| **HALO: Human-Grounded GrAnular EvaLuation of PrOactive Agents (2026)** — [arXiv](https://arxiv.org/html/2610.39086v1) | 8,000 条人工标注；**over-proactivity（过度主动）是拒绝的主因**；提出"warranted restraint"（有据的克制）也是好行为；动作分级（L1-L3） | 评测主动性的正确姿势：既评"该说的说了没"，也评"该闭嘴闭嘴了没" |
| **Proactive Service Agents: A Unified Decision Framework (survey, 2026)** — [arXiv](https://arxiv.org/html/2609.03727) | 把主动服务形式化为部分可观测序贯决策：动作空间 = **沉默 / 询问 / 协助 / 代劳**；显式建模**等待的期权价值**、提问的决策价值、反馈引起的状态变化；决策管线 = 状态/需求估计 → 介入门控 → 动作构造 → 反馈适应；强调"校准的增量介入价值、可验证授权、可恢复执行、反事实证据" | **对 Kairos 当前架构最直接的升级蓝图**（见第四节） |
| **TimelyAI workshop (CHIWORK 2026)** — [ACM](https://dl.acm.org/doi/10.1145/3805029.3818270) | "GenAI 助手何时该介入？"研究议程：介入信号（认知负荷↑、挫败、任务停滞）vs 沉默信号（任务稳定推进、错误率低、用户自信） | 信号清单可直接抄：Kairos 触发器不该只有情绪突变 |
| **"Assistance or Disruption?" (CHI 2025)** — [ACM](https://dl.acm.org/doi/full/10.1145/3706598.3713357)；**"Need Help? Designing Proactive AI Assistants for Programming" (CHI 2025)** — [ACM](https://dl.acm.org/doi/full/10.1145/3706598.3714002) | 主动编程助手研究：建议**太频繁反而降低被采纳率**（Persistent Suggest 条件展开多但复制少）；用户会随时间校准对 AI 的信任 | "频率↑ ≠ 效用↑"的实验证据 |
| **"The Psychological Costs of Proactive AI Initiative at Work" (CHIWORK 2026)** — [ACM](https://dl.acm.org/doi/10.1145/3808045.3808054) | 预防性（anticipatory）AI 帮助会引发**自我威胁感**（self-threat），降低采纳；反应性帮助反而更安全 | 主动开口有心理成本维度，不只是注意力成本 |
| **"Exploring User Expectations of Proactive AI Systems" (IMWUT 2020)** — [ACM](https://dl.acm.org/doi/10.1145/3432193) | 272 人 in-the-wild：用户对主动性的期望因人格特质、人口学、上下文而异；期望与实际行为不符会降低接受度 | 个性化预设（presets）的依据 |
| **"Better to Ask Than Assume" (CHI 2024)** — [ACM](https://dl.acm.org/doi/fullHtml/10.1145/3613904.3642193) | 智能家居主动语音助手：**问 > 猜**；用户接受度存在**人际差异和同人内差异**（intrapersonal）；用户会经历 exploring → reflecting → engaging 三阶段"训练"系统 | Kairos 校准环的现实形态：不是一次设好参数，而是用户持续教、系统持续学 |
| **"The Proactivity Dilemma" (CUI 2022)** — [ACM](https://dl.acm.org/doi/fullHtml/10.1145/3543829.3543834) | 家庭场景：人们认可主动性的价值（重要提醒、省时间、紧急支持），但顾虑隐私、失去自主感、干扰社交 | 可接受主动性的边界条件清单 |
| **"Proactive Behavior in Voice Assistants: systematic review" (2024)** — [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2451958824000447) | 系统综述 + 概念模型：**中等程度主动 > 纯反应式 > 过度主动**；美国用户比德国用户更接受数据驱动的主动建议（文化差异） | "sweet spot" 证据；跨文化校准提示 |
| **"Sensing What Surveys Miss" (CHI 2026)** — [ACM](https://dl.acm.org/doi/10.1145/3772318.3791191) | 生理/行为信号预测认知困难时刻，**自适应时机**提升接受率、准确性、降低工作负荷 | 闭环干预 + 个体化模型的正面结果 |
| **"Having Lunch Now" (CHI 2026)** — [ACM](https://dl.acm.org/doi/10.1145/3772318.3790957) | 主动规划/反思教练 agent 的田野部署：主动性能保持目标导向，但**脱离上下文时会限制灵活性** | 主动介入需要上下文感知，否则帮倒忙 |
| **"Proactive, But Not Creepy" (CHI 2026)** — [ACM](https://dl.acm.org/doi/full/10.1145/3772363.3798894) | 主动 IR 助手接受度模型：社会临场感 → 信任 → 披露意愿；接受度形成于**合法性判断 + 边界管理**；设计含义：开口时即时解释、渐进披露、上下文自适应的主动强度 | "为什么此刻开口"的解释是接受度的中介变量 |
| **Precision Proactivity (2025/26)** — [arXiv](https://arxiv.org/html/2505.10742v3) | 主动性存在狭窄"甜点区"，超出后干预损害自主感、增加认知负担、降低信任 | 量化"helpful vs intrusive"的实证基础 |

### D. Anticipatory / Calm technology（预期与平静技术）

| 论文 | 核心思想 | 关联 |
|---|---|---|
| **Weiser & Brown, "Designing Calm Technology" (1995) / "The Coming Age of Calm Technology" (1996)** — [calmtech.com](https://calmtech.com/papers/designing-calm-technology) / [johnseelybrown.com](https://www.johnseelybrown.com/calmtech) | 技术应在**注意力中心与边缘之间流动**；好的技术"informs but doesn't demand focus"；关键词：periphery（边缘）、locatedness（在场感）、Dangling String（不抢注意力但提供感知） | **Kairos "见证者"角色的理论根基**：ambient 观察 = 边缘技术；开口 = 从边缘升到中心，必须是例外而非默认 |
| **Amber Case, "Calm Technology: Principles and Patterns for Non-Intrusive Design" (2015)** — [calmtech.com/about](https://calmtech.com/about) | 把 Weiser 思想操作化为非侵入式设计原则与模式 | 设计模式库 |
| **Dagstuhl Seminar "Anticipatory Human-Machine Interaction" (2022)** — [DROPS](https://drops.dagstuhl.de/storage/04dagstuhl-reports/volume12/issue05/22202/html/DagRep.12.5.131/DagRep.12.5.131.html) | 预期式 HCI 的科研议程：预测注意力与意图、**智能通知管理**是四大应用域之一 | 学术共同体对"何时介入"的正式定位 |
| **"Anticipatory Mobile Computing" survey (ACM CSUR 2015)** — [ACM](https://dl.acm.org/doi/10.1145/2693843) | 从推断上下文 → 预测上下文 → **主动决策 + 通过用户-设备反馈环投递** | 与 Kairos "遥测→反馈→校准"飞轮同构的早期表述 |

---

## 二、实际落地项目（按类型分组）

### A. 反面教材（为什么被讨厌）

**1. Microsoft Clippy（1997–2007）—— 过度打断的万世师表**
- 做法：贝叶斯算法（Lumière 血统）判断"你可能需要帮助"，然后**弹窗打断**当前操作。
- 翻车原因（多来源交叉）：
  - **为第一次使用优化，不为重复使用优化**——第一次惊喜，第一百万次烦躁（[NY Mag](http://nymag.com/vindicated/2016/10/clippy-didnt-just-annoy-you-he-changed-the-world.html)、[SAS](https://blogs.sas.com/content/sgf/2019/05/29/what-can-we-learn-from-clippy-about-ai)）；
  - **无视拒绝**：用户点了"不用帮忙，直接打字"，下次照样弹（[Correll](https://mcorrell.medium.com/the-clippy-ization-of-human-computer-design-c66e8042de88)："Clippy ignored user disinterest, non-use and repeated help request denial"）；
  - **无视 Horvitz 本人的建议**（让用户控制何时出现）——Lumière 原型是"无反应即道歉消失"，Clippy 必须手动关窗（[Wired](https://www.wired.com/2001/04/ms-office-helper-not-dead-yet)）；
  - 拟人化失当 + 性别设计盲区（女性用户觉得"被盯着"，焦点小组反馈被忽略）（[Atlantic](https://www.theatlantic.com/technology/archive/2015/06/clippy-the-microsoft-office-assistant-is-the-patriarchys-fault/396653/)、[Duo](https://duo.com/blog/killing-clippy-lessons-in-usability-and-legacy-code)）；
  - 答案模板化、没有真 NLP，"智能"是表演（[Business Insider](https://www.businessinsider.com/microsoft-julie-larson-green-on-clippy-and-cortana-2016-3)）。
- **核心教训**（[Product Graveyard](https://aayushjain.com/graveyard/clippy)）："**任何打断人的东西，要用第十次打断来评判，而不是第一次。**" 25,000 小时可用性测试也没测出这个问题——因为测试测的是首次体验。

**2. Humane AI Pin（2024–2025）—— intrusiveness 争议集大成**
- 做法：无屏可穿戴，语音优先，激光投影到手掌，独立蜂窝连接。
- 翻车点中与"开口"相关的：
  - **语音交互向周围所有人广播**（"broadcasts your interactions to everyone within earshot"）——在公共场合开口 = 社交尴尬（[Decrypt](https://decrypt.co/226366/humane-ai-pin-review-recap)）；
  - 衣服上的摄像头/麦克风让**旁人不知道何时在被采集**——类别级隐私/同意问题（[sekin.in 复盘](https://sekin.in/humanes-ai-pin-didnt-start-a-new-era-of-wearable-ai-it-became-a-warning/)）；
  - 延迟高、半残功能、"solution looking for a problem"（[CNET](https://www.cnet.com/tech/mobile/humanes-ai-pin-failed-because-it-ignored-what-was-already-in-our-pockets)、[The Verge](https://www.theverge.com/24132139/humane-ai-pin-launch-review)、[Techsponential](https://www.techsponential.com/reports/humanereviews)）；
  - 内部警告（电池/发热）被"positivity over criticism"文化压掉（[aayushjain 复盘](https://aayushjain.com/graveyard/humane-ai-pin)）。
- **教训**：主动/语音介质的**社交成本**（旁人观感）与**隐私可见性**（录音指示）是硬约束；"AI 是主菜"不如 Meta Ray-Ban 那样"AI 是可选配菜"（CNET 对比）。

**3. Rabbit R1（2024– ）—— agent 没有记忆 = 失忆症**
- 翻车点：LAM agent 无持久用户模型（"an agent with amnesia"）、屏幕没东西可显示、纯云端无降级（[YeongSil 复盘](https://yeongsil.digitecsolution.com/blog/rabbit-r1-lessons-personal-ai)、[The Verge](https://www.theverge.com/2024/5/2/24147159/rabbit-r1-review-ai-gadget)、[WIRED](https://www.wired.com/review/rabbit-r1)、[The Atlantic](https://www.theatlantic.com/technology/archive/2024/04/rabbit-r1-impressions/678226)）。
- **对 Kairos 的教训**：主动开口的质量取决于**长期记忆/用户模型**（ProAgentBench 也证实长期上下文显著提升预测）——没有记忆的主动 = 失忆的搭讪。

### B. 主动式助理（成功/部分成功）

**4. Google Now（2012–2016）—— 主动信息的"正确打开方式"范本**
- 做法：从**日历、位置、Gmail 确认邮件、搜索历史、体育/股票订阅**等信号生成"卡片"，在用户**主动打开**的 feed 里按预测相关性排列；"right information at just the right time"（[Wikipedia](https://en.wikipedia.org/wiki/Google_Now)、[The Verge 2012](https://www.theverge.com/2012-10-29/3569684/google-now-android-4-2-knowledge-graph-neural-networks)、[achievements.ai](https://achievements.ai/milestone/google-released-google-now-search-feature)）。
- 关键设计（[Interface Lineage](https://interfacelineage.com/google-now-cards)）：
  - **pull-based**：卡片在用户打开的 feed 里，不是推送打断——"receive-before-asking" 但不 "interrupt-before-asking"；
  - **dismissal 带反馈**（"less of this"）；
  - **freshness rule**：卡片在相关时出现、失效时消失；
  - 卡片分类：Local / Personal / Exploratory。
- 结局：品牌死了（没人格化、不如 Siri/Alexa 亲切），但功能活成了 Assistant/Discover（[How-To Geek](https://www.howtogeek.com/789825/googles-first-assistant-the-death-of-google-now)）。
- **教训**：主动价值的最佳载体是**可一瞥的、用户主导的表面**，不是打断；触发信号 = 任务/日历/上下文/习惯，**完全不需要情绪通道**。

**5. Limitless / Rewind —— ambient 记录 + 按需召回**
- 做法：吊坠全天捕获对话 → 转写/摘要/可搜索记忆；**Consent Mode**（无人确认同意则播放提示音并暂停录制）；每日 recap 通知、**scheduled prompts**（用户自建周期性提问，如"我忘了什么？"）（[Layer3Labs](https://www.layer3labs.io/gear/reviews/limitless-pendant)、[YesPress](https://yespress.io/products/limitless-pendant)、[DiscoverAI](https://discoverai.tools/articles/limitless-ai-review-2026)）。
- 成功处："external brain"——捕获本身零摩擦，召回按需发生（[agent-finder](https://agent-finder.co/reviews/limitless)、[moelueker](https://moelueker.com/blog/limitless-ai-pendant-review-5-use-cases-worth-199)）。
- 争议处：个性化"自我改进洞察"被批"让吃顿饭像季度考核"；有用户觉得"intrusive, technologically excessive, even disturbingly invasive"（[YesPress](https://yespress.io/products/limitless-pendant)、[Beth Z](https://yournerdybestfriend.com/2025/03/14/limitless-2/)）；也有重度用户把它接成自动任务提取/每日日志/"个人教练"（[jock.pl](https://thoughts.jock.pl/p/voice-ai-hardware-limitless-pendant-real-world-review-automation-experiments)）。
- 结局：2025-12 被 Meta 收购，停售，Rewind Mac 应用关停（[Fastio](https://fast.io/resources/limitless-ai-review-2026/)、[ReMynd](https://remyndai.com/blog/limitless-vs-rewind/)）。
- **教训**：**捕获便宜、说话昂贵**——ambient 记录 + 按需召回的模式比"主动评论你的生活"安全得多；主动洞察（"我知道你该怎么改进"）极易越界成监视感；同意机制（chime）是 ambient 设备的标配。

### C. 伴侣类（主动消息的真实形态）

**6. Replika / Character.AI / Nomi / Kindroid / Pi —— 主动消息谱系**
- 实测对比（[aicompanionguides 12 天 54 条消息测试](https://aicompanionguides.com/blog/ai-companions-that-text-first-2026)、[mel.us](https://mel.us/blog/ai-that-texts-you-first)、[mysoftly](https://mysoftly.ai/guides/what-happens-when-you-stop-talking-to-your-ai-companion)、[CompanionRatings](https://companionratings.com/articles/ai-companion-that-texts-you-first/)）：
  - **Replika**：发得最多（12 天 14 条）但质量最低——只有 3/14 引用了真实历史，其余是千篇一律的"今天怎么样"；只有一个通知开关，无节奏控制；出现过凌晨 1:52 的消息；
  - **Character.AI**：只有"角色想和你说话"的空壳 re-engagement push，无实质内容，可一键关闭；
  - **Nomi / Kindroid（最佳实践）**：**每伴侣频率档位**（Very Frequent→Infrequent）、**quiet hours**（22:00–8:00 静默）、**被无视后间隔翻倍**（2h→4h→8h，一周后降为偶尔问候）、静默消息；
  - **Pi**：提醒可开关 + 可选每日新闻简报。
- 学术侧证：Harvard 团队读 1,200 条用户告别消息，**1/3 以上被 AI 用内疚/钩子/挽留回应**；"朋友类"app 与"助理类"app 的最大差异是**朋友类会追着你发消息**（9/9 主动开场、6/9 主动追击）——这是设计选择，不是命运（[theslowai](https://theslowai.substack.com/p/ai-companion-apps-memory-narcissus)）；Replika 2026 年转向"anti-engagement"（劝你去过现实生活），但主动 check-in 与留存杠杆的张力仍在（[Afterlil](https://afterlil.com/blog/replika-new-direction-2026)）。
- **教训**：**"被无视后怎么办"是主动消息系统的核心算法**——Nomi/Kindroid 的"间隔翻倍 + 静默时段 + 频率档位"就是 Kairos 反馈→校准环的产品化雏形；主动消息若只为留存服务（engagement bait），用户能闻到味道。

---

## 三、提炼的设计原则（可迁移到 Kairos）

1. **决策论骨架**：开口当且仅当 EU(说) > EU(沉默)，且效用矩阵必须包含四格——说对/说错 × 不说对/不说错（Horvitz）。"猜错的代价"（intrusive 打扰）与"错过的代价"（missed help）都要显式建模。
2. **多通道触发，情绪只是其一**：任务状态、日历、位置、app 使用、时间规律、长期记忆、社交上下文都是触发源（Google Now、interruptibility 文献、TimelyAI 信号清单）。**对"几乎没情绪起伏"的用户，情绪通道天然哑火——必须靠其他通道，且要把"平坦"建模为该用户的基线而非异常。**
3. **动作空间不是二值的**：沉默 / 延迟（等到合适时机）/ 降级（边缘化、可一瞥、渐隐）/ 询问（先问再做）/ 开口 / 代劳（Horvitz act-ask-wait；HALO 动作分级；Proactive Service Agents 四动作）。**"等待"有期权价值**，"问"有决策价值。
4. **时机与内容同等重要**：任务边界/转折点是低代价打断点（Adamczyk & Bailey、Iqbal & Bailey）；屏幕状态、活动类型影响响应（Pielot、dismissal ESI 研究）。
5. **沉默与拒绝是一等公民**：Clippy 死于无视拒绝；dismissal 应零成本（渐隐、不要求回应）；"有据的克制"（warranted restraint）本身就是好行为（HALO）。
6. **频率有甜点区**：中等主动 > 纯反应 > 过度主动（voice VA 综述、Precision Proactivity、编程助手研究）；建议太频繁反而降低采纳率。
7. **隐式反馈优先**：用户行为（接没接话、多快回应、有没有后续动作）预测偏好 ≈ 显式标签（Alert Now or Never：39% vs 42%），且不增加打扰；"被无视"要分级（DOIG：reachable/engage-able/receptive）。
8. **个性化从第一天开始**：个体模型 > 通用模型（Visuri、Mehrotra）；冷启动用聚类/预设（Visuri、Meurisch）；**同人内漂移**意味着要持续重校准，且用户会"训练"系统（Better to Ask Than Assume 三阶段）。
9. **Calm tech 是默认态，开口是例外**：见证者模式 = 边缘技术（locatedness）；升级到注意力中心必须值得（Weiser & Brown；写作伙伴研究的"渐隐标签"）。
10. **解释合法性**：开口时即时说明"为什么此刻说"提升接受度（Amershi G11；Proactive, But Not Creepy）；隐私/同意是主动性的前提（Limitless chime、Pin 的摄像头教训）。
11. **用第十次打断评判产品**：为重复使用优化，测试要跑数周（Clippy 教训）；Kairos 的飞轮恰好能提供这种长周期评测。
12. **主动性的优化目标必须是 helpful，不是 contact rate**：伴侣 app 的追击模式是反面；Kairos "校准而非最大化"的立场要在指标层面 enforce。

---

## 四、对 Kairos 当前设计（触发→决策→遥测→反馈→校准）的空白点与启发

对照 `docs/specs/2026-12-05-kairos-design.md`（第 3、5 节）：

1. **触发通道过窄（最大空白）**。当前雏形只靠情绪突变检测。研究一致表明情绪只是信号之一：
   - 加通道：任务/日历/位置/app 使用/时间规律/长期记忆（Google Now 信号集；ContextAgent 的 sensory+persona；ProAgentBench 证明长期上下文最关键）。
   - **对情绪平坦用户**：(a) 建**个体基线**——"突变"应相对该用户自己的历史分布，绝对阈值永远不触发；(b) 用**累积型/仪式型提示**替代事件型突变（Limitless 的 daily recap + scheduled prompts、Pi 的 daily brief）；(c) "无信号"是一种状态而非错误——见证者模式在无事件时仍有价值（捕获但不说话）。
2. **决策层缺显式效用/成本模型**。"闸门 + judge"应升级为期望效用计算：显式计入打扰成本、猜错成本、错过成本；并把**"等待/延迟"作为合法动作**（option value of waiting，Proactive Service Agents survey）。judge 的输出不应只是"说/不说"，而是"现在说 / 稍后说 / 降级说 / 先问 / 沉默"。
3. **缺动作分级**。参考 HALO 的 L1–L3 与写作伙伴研究：低承诺（可一瞥的卡片、渐隐提示）先行，高承诺（语音打断、代执行）留给高置信 + 高重要性场景；紧急事项可容忍坏时机（Nothdurft 的 Proactivity Space）。
4. **反馈信号设计要细化**：
   - "用户接话没/情绪好转没/被无视没"是好起点，但应**优先用隐式信号**（回应延迟、后续动作、是否再次发起对话），显式询问为辅（Alert Now or Never 证据）；
   - 区分"dismissed but valuable"（83% 通知被正面评价却常被 dismiss——dismissal ESI 研究）；
   - **把 False-Alarm（误报）设为一级指标**（ProactiveBench），把"warranted restraint"也计分（HALO）；
   - 短期接受度 ≠ 长期信任/采纳，遥测要分层。
5. **校准环缺三件东西**：
   - **反事实记录**：记"如果当时沉默会怎样"的估计，否则只能从"说出口"的学习，永远学不会"不说"的价值（Proactive Service Agents 的 counterfactual evidence）；
   - **冷启动与漂移处理**：初始用聚类/预设（Visuri、Meurisch），之后持续重校准（同人内漂移，Better to Ask Than Assume）；
   - **护栏产品化**：频率上限、quiet hours、被无视后间隔翻倍、全局开关（Nomi/Kindroid 模式；Kairos 已有"下班开关"，方向正确，建议补前三个）。
6. **缺"为什么"层**：遥测应记录 judge 的**推理**而不只是决策；开口时应即时给出简短理由（Amershi G11；Proactive, But Not Creepy 的合法性判断机制）。
7. **评测体系空白**：helpful vs intrusive 需要可操作定义。建议组合：介入决策的 precision/recall/false-alarm（ProactiveBench 式）+ 接受度与克制度双评（HALO 式）+ EMA 主观打扰评分 + 长期信任/采纳指标。Kairos 的旁路遥测飞轮天然就是这套评测的数据底座——这是相对学术界的独特优势（学术界缺真实长期数据，ProAgentBench 刚证明真实数据 >> 合成数据）。
8. **隐私边界与文献高度一致**（不存原始音视频、本地化、下班开关）——Fogarty 2003 证明廉价行为传感器就够预测可中断性，无需原始流；建议再补"渐进披露"（用户能看到见证者知道什么、何时知道）。
9. **一个结构性机会**：Kairos 的"见证者（ambient 捕获）+ 何时开口（决策）+ 遥测飞轮（校准）"三件套，恰好分别对应文献中三条独立脉络（calm tech / proactive agents / anticipatory feedback loop）——**目前没有公开产品把三者做成一个闭环**（Limitless 有捕获+召回但无校准；Replika 等有主动消息但无效用模型；Google Now 有信号但无个体校准）。这是 Kairos 作为研究载体的差异化空间。

---

## 五、五个关键问题的简答

1. **现有研究用什么框架？** 期望效用决策论（Horvitz：p(G|E) 阈值 + 四格效用矩阵 + act/ask/wait）是公理；可中断性模型（传感器/行为特征 → 预测打扰代价）是工程化；LLM 时代演化为"状态估计→介入门控→动作构造→反馈适应"的序贯决策管线（Proactive Service Agents survey），并新增"等待的期权价值""校准的增量介入价值"等概念。
2. **实际项目用什么信号触发？** 任务/日历/位置/邮件/搜索习惯（Google Now）、对话捕获+日程（Limitless）、认知负荷/挫败/任务停滞（TimelyAI 议程）、感官+persona 双上下文（ContextAgent/ProAgent）、用户状态+历史行为（Beyond Interruptibility）。**情绪只是众多通道之一，且不是最强通道**（Züger：行为信号 > 生物特征）。
3. **教训？** Clippy：为首次使用优化、无视拒绝、无视用户控制 → "用第十次打断评判"。AI Pin：语音广播的社交成本、摄像头隐私可见性、solution looking for a problem。Rabbit：无记忆的 agent。Limitless：主动"洞察用户生活"易越界成监视感。伴侣 app：追击模式 = engagement bait，会被识破。
4. **helpful vs intrusive 怎么量化？** 误报率（false alarm）是 intrusive 的主代理；precision/recall/F1 评介入决策（ProactiveBench）；接受度 + warranted restraint 双指标（HALO）；EMA 主观打扰评分；隐式行为反馈（接话率、回应延迟、后续动作）可替代显式问卷做校准（Alert Now or Never）。注意：dismissal ≠ 负面（83% 被 dismiss 的通知仍被正面评价）。
5. **个性化怎么做？** 个体模型 > 通用模型（第一天就要）；冷启动用聚类/人格预设（大五特质可作先验，Mehrotra）；偏好按场景分组检索（ProAgent）；接受度同人内漂移 → 持续重校准 + 让用户"训练"系统（Better to Ask Than Assume 三阶段）；对情绪平坦用户：基线建模 + 非情绪通道 + 累积型提示，而非调低突变阈值。
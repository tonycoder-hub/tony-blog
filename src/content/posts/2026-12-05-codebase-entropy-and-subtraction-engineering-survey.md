---
title: "AI 写代码越快，代码库死得越快：理解债务、Slop Debt 与“无损砍半”减法工程综述"
published: 2026-12-05
description: "综述 2025–2026 年代码库熵增数据与 X 一线工程实践，拆解为何加文档治不住膨胀，并提炼六条可复用的“无损砍半”减法工程法则。"
tags: ["AI工程", "代码重构", "软件架构", "行业综述"]
series: "AI 时代的方法与验证"
featured: true
source: "ai-compiled"
---

2026 年 11 月 28 日，SpaceX Principal Engineer、Grok `@Bot` 核心工程师 Lauren Tan（`@poteto`）在 X 发了一组只有四行字、却迅速拿到 3.7 万赞的 **「Delusional Prompts（妄想式提示词）」**：

- 把这段代码提速 100 倍；
- **在不弄坏任何功能的前提下，把代码库删掉一半（delete half the codebase without breaking anything）；**
- 把修过的每一个历史 Bug 变成属性测试；
- 找出所有隐式不变量，给出形式化证明或反例。

引爆工程圈的并不是“提速 100 倍”，而是第二句。生成代码几乎免费后，为什么高产一线团队反而把“删掉一半”视作最高杠杆指令？

热潮在同个周末便迎来了冷酷检验。`@motatoeshq` 与 `@qflen00` 照搬尝试后晒出翻车截图；11 月 30 日，Victor Motricala（`@VictorMotricala`）补刀：**如果删掉一半代码后 CI 依然全绿，你证明的未必是代码多余，而是测试根本没覆盖另一半代码。**

一热一冷两面镜子，照出 AI 软件工程的真正张力：生成边际成本趋零后，默认路径天然通向膨胀与失控。决定代码库寿命的，不再是日均新增行数，而是**守住行为不变量下的“减法工程（Subtraction Engineering）”能力**。

---

## 一、数据画像：AI 编码为什么天生制造膨胀与“理解债务”

目前跨度最长、样本最大的两组遥测数据，来自 GitClear 的 2025 年 2 月报告（2.11 亿变更行，2020–2024）与 2026 年 6 月《The Maintainability Gap》（6.23 亿次变更，2023–2026 年初）。

先明确口径边界：**GitClear 统计的是其客户与自愿接入的企业开源仓库（报告点名含 Google、Microsoft、Meta 等），属厂商遥测而非全行业随机抽样**；此外，2025 年报告中“重复激增”对应三种不同切面（主标题称克隆增 `4×`，DevClass 引述 5 行以上重复块在 2024 年激增 `8×`、迁移行降 `39.9%`，另一摘要称含重复块提交两年增约 `10×`）。即便剔除传播混用，两期曲线指向完全一致：

| 指标（GitClear 2026 年 6 月，6.23 亿次变更） | 变化轨迹 / 增幅 | 结构信号 |
|---|---:|---|
| 重构迁移行（moved / refactored lines） | `21%` (2022) → `13%` (2023) → **`3.8%`** (2026 YTD，**`-70%`**) | 既有抽象的归并整理几乎停摆 |
| 复制粘贴行占比（copy/paste share） | `9.4%` (2022) → **`15.7%`** (2026 H1；提交内 **`+41%`**) | 2024 年在 2.11 亿行样本中已首次反超迁移行 |
| 5 行以上有效块重复（每百万变更行） | `40.3` (2023) → **`73.0`** (2026 YTD，**`+81%`**) | 相似代码成块滋生，改一处漏多处 |
| 跨文件调用（reuse proxy） | **`-35%`** | 宁可就地重写，不愿跨目录复用 |
| 触及 12 个月以上旧代码的变更 | **`-74%`**（较 2022） | 旧模块固化为无人敢碰的“化石区” |
| 掩盖错误结构（error-masking constructs） | **`+47%`** | 靠宽泛兜底和吞异常换取绿灯 |
| 两周内短周期返工（two-week churn） | **`+15%`** | 刚合入的代码很快被推倒重改 |

机理并不玄妙。默认 AI 工作流激励模型用最短路径交出一条能跑通的 happy path 并关单，税负全落在复用、收敛与错误暴露上。Dr. Milan Milanović（`@milan_milanovic`）拆解 2025 年报告时点出上下文局部性：工具只看见仓库一角，随手新写辅助函数比跨文件检索复用便宜得多。

比行数膨胀更致命的是掌控力流失。2026 年 1 月 26 日，Andrej Karpathy（`@karpathy`）复盘自己从约 80% 手写切到约 80% Agent 编码后的体验：模型很少犯语法错，犯的是**仓促初级工程师的错**——带着未验证假设狂奔、堆出臃肿 API、到处留死代码；一段 1,000 行代码追问一句“有没有更简单的做法”就能塌缩回约 100 行，写进 `CLAUDE.md` 也拦不住。他把 2026 年称为 **Slopacolypse**，并盛赞 **Comprehension Debt（理解债务）** 一词：LLM 一把跑通看似可用时，人极易直接跳过，留下满仓无人读懂的文件。

Arpit Bhayani（`@arpit_bhayani`）将其与传统技术债划清界限，命名为 **Slop Debt**——它不是有意识的权衡捷径，而是逐 token 拼出来、无人真正理解却凭测试绿灯合入主干的产物，能编译能跑，却从未被设计过（架构师 Bhuvnesh Arya `@Bhuvneshdot` 也称之为 *codebase cognitive debt*）。

后端架构师 Alex Vainshtein（`@Alex_Vainshtein`）揭示了熵增自繁殖机制：**Agent 默认只增不删。** 人类替换子系统会删掉旧的 300 行；Agent 则把旧路径标为 deprecated，在旁边并排写出新实现。几十个 PR 后满仓都是“幽灵处理器”，后继 Agent 又把它们当现成范例继续抄。微软杰出工程师 David Fowler（`@davidfowl`）在 4 月 18 日直言：重复代码的代价极高，**“你不可能靠再加更多 Agent 把它抽象掉。”**

传统文档防线同样失灵。Cloudflare 首席工程师 Eric Clemmons（`@ericclemmons`）8 月还认为架构决策记录（ADR）解决了 Agent 记忆问题，11 月 19 日便把 ADR 全删了——实测 **49% 已被推翻，中位寿命仅 3 天，7% 当天作废**。正如 Matt Pocock 与 Max Rozen 在帖下所言，过时 ADR 只会把早期粗糙决定冻死在脚手架里。

---

## 二、为什么“加规则写文档”治不住膨胀，反而更糟

代码库一旦失控，多数团队的本能是把 `AGENTS.md`、Cursor rules、Skill 文档和规范越写越厚。但高频落地团队的实证指向相反结论：散文不仅挡不住膨胀，还常常拖垮效果。

Lauren Tan 在 10 月 16 日提出 **“Make the codebase the prompt”** 的投入倒金字塔，重心从顶到底依次递减：

1. **Codebase（代码库本身，最高投入）**：架构边界、强类型、显式不变量。Agent 照抄既有代码并走最短路径，唯有让正确路径成为最短路径，在代码里消灭整类错误，才不必反复靠口舌纠偏。
2. **Static Analysis（静态分析与 CI）**：Lint、测试、CI、必要时的形式化检查。零 Token 消耗，确定性反复拦截。
3. **Prose（散文规则，保持极薄）**：注释、`AGENTS.md`、规则与 Skills。
4. **Human Review（人工逐行审 Diff，最难扩容）**：面对 Agent 落地速度，人力应投入环境建设，而非逐行救火。

Tan 在 11 月披露，团队 10 月约 230 人提交、单月合入 11,000 个 PR、至少每日切出稳定客户端，吞吐达 30 倍；她拒绝“软件工厂”噱头，认为守住质量的正是 fuzzing、属性测试、强类型与持续重构等确定性工具。

散文规则失效有两重硬伤。一是**补丁的上下文传染**（Tan，11 月 14 日）：旧时代打最小补丁是因为人缺时间；如今每一处权宜之计都会被下一次会话原样抄走扩散，有时直接做侵入式根因重构反而更省。二是**冗长散文直接拉低评测**（Tan，12 月 3 日）：她提出三步消融审计——先盘点所有文档、规则与 Skill，复述代码的一律删，可机检的一律先转 Lint/类型/测试进 CI 再删文，仅保留极短的判断准则；对剩余文本用三组独立重复实验做**盲测消融**，对比 **A（全量指令）/ B（仅领域规则）/ C（极简根指令 + 零 Skill）**，预登记剪枝线（如大文本组中位数若不能胜出小文本组至少 2 分即淘汰），由独立评审盲打 Diff，未过线者全部清除。

行业对高速生成的净收益仍有尖锐分歧。11 月由 Dex Horthy（`@dexhorthy`）与 AI Engineer Code Summit 参与者发起的 ***No AI Slop Manifesto*** 突破千人签名（含 OpenAI、编译器与 DNS 维护者），强调结果高于产出、理解高于速度、修系统高于打补丁（引 Jeffrey Huber：“审视某件事物永远存在超额收益”）。反方代表 Jerason Banes（`@ClassicGamerTWR`）在 12 月 2 日直言（属观点争鸣而非实证数据集）：Prompt 不是编程语言级的抽象；停下来读懂模型猜出的代码就会丢掉提速，不停下来就会跌进大泥球。

把 Banes 的警告与 Tan 的实践并置，分水岭反而清晰：**没有确定性护栏的狂奔必成泥潭；唯有把减法与约束推上倒金字塔顶层，高吞吐才具备工程可持续性。**

---

## 三、X 一线实践者正在收敛的“减法工程”六条法则

剥离口号，2025–2026 年 X 实践者反复印证的减法动作收敛为六条可复用工程法则。

![AI 时代的代码库熵增闭环与减法工程倒金字塔](/diagrams/codebase-entropy-subtraction-engineering.svg)

### 法则 1：先立行为不变量与“同构卡”，再动删减剪刀

Jeffrey Emanuel（`@doodlestein`）的 `simplify-and-refactor-code-isomorphically` 把简化视为严格**证明义务**：动刀前锁死基线测试、黄金输出（golden outputs）、行数与复杂度；给重复克隆分级（精确、参数化、语义、巧合），按收益与风险打分，并将否决项记账以免后续 Agent 重复返工；修改前填写 **Isomorphism Card（同构卡）** 对齐执行顺序、错误语义、日志、指标、副作用、取消语义、序列化与资源生命周期，坚持**单杠杆提交（one lever per commit）**。配合 Tan 11 月 29 日的实证刹车（要求 `"be empirical"` / `"prove empirically"`）与 Motricala 的覆盖率警示：未证明等价，就不能叫重构。

### 法则 2：四级下沉——架构 → 类型 → 带修法的 Lint → 测试

前苹果工程师 Ray Fernando（`@RayFernando1337`）提出、Tan 背书的 `/poteto-mode` 给日常代码园艺排出固定顺序：通读 git 历史、既往 Bug 与评审意见，按 **架构边界 → 类型系统 → 报错直接写明修法的 Lint → 测试** 逐级封死复发错误；删光复述代码的注释，用真实数据库与端到端校验替代锁死实现细节的脆弱单测。形式化验证则按收益分层——并发、重试或状态机真出过事故时，再写能复现历史 Bug 的形式化模型进 CI（呼应 Tan 11 月 5 日论述与 Fowler 11 月 30 日开始上手 TLA+）。

### 法则 3：把生成当一次性探针，提炼抽象后整批扔掉

Ghostty 作者、HashiCorp 联合创始人 Mitchell Hashimoto（`@mitchellh`）在 5 月 7 日展示了极清醒的边界：他让夜间循环 Agent 跑出约 15 个可运行插件，代码很糟；他只收割两样东西——**值得沉淀进真实 SDK 的重复模式**与**安装/API 手感**——随即**将 15 个插件全部扔掉**，按收紧后的 SDK 重建。他拒绝把未审初稿推给客户或开源上游，并在 11 月 15 日指出品味仍需人类合并把关；这与 Karpathy 2026 年 2 月将 *vibe coding* 限于一次性原型、将专业交付定名为 *agentic engineering* 一脉相承。

### 法则 4：脱离生成上下文的干净会话审 Diff，强制验命令回执

生成会话充满模型的自我合理化，自审几乎注定放水。Anthropic 的 Boris Cherny（`@bcherny`）在 1 月 27 日印证了模型爱留死代码、抗拒重构的问题，对策是每个 PR 起全新无上下文的 **`claude -p`** 独立复核清理。Sean Kwon（`@SeanJHKwon`）则补齐三道铁门：生成前先提交失败测试且禁改测试；任何测试、类型、Lint 或扫描非零退出即阻断；在从未见过生成对话的新会话里审 Diff，**只认真实命令输出，拒收口头“all tests pass”**。Simon Willison（`@simonw`）另将 AI 生成的长篇 PR 说明折叠进 `<details><summary>`，防评审注意力被散文耗尽。

### 法则 5：显式授予删旧权与长期所有者心智

要对抗只增不删的默认惯性，必须显式改写指令权限。Alex Vainshtein 的铁律是明写**“先剥离旧实现，再写新实现”**。Simon Willison 11 月 10–11 日追踪到 Anthropic Fable 5.2 提示词指南从 `"This codebase is yours"` 升级为 **`"You are the owner and long-term maintainer of this codebase, and its design is up to you."`**，显式破除模型大改结构时的畏缩。Vox（`@Voxyz_ai`）则分享了实测能压低行数的精简约束：更少但更深的模块、更小接口、入口一次性校验数据、一次性逻辑就地写清、能省则省地去掉无意义 `try/catch`。

### 法则 6：用复用率与可解释性替代行数指标

Milanović、TimeDecoded（`@TimeDecoded`）与 Amit Shrivastava（`@amitmuflis`）一致主张度量换轨：停用新增行数和 PR 数量衡量进展，改盯**迁移重构占比、块重复率、两周返工率与线上漏出缺陷**，把收敛减重排进迭代；守住两条人类底线——**不重开聊天记录就讲不清的 PR 不合并**，且每个关键模块保留至少一名不靠模型也能改懂它的人类负责人。需要量化卡口时，可参考 Quentin Cody（`@QuentinCody`）的硬阈值清单（限定单文件行数与圈/认知复杂度、零死代码、零冗余与零弱类型逃逸）。

---

## 四、来自多子系统实战的实证切面

这套方法放到多模块真实工程里，减重究竟来自哪里？

在一轮覆盖 **20 个异构工程子系统、总计十余万行活跃代码** 的系统瘦身中，我们以双运行时全套单元测试与上千条属性测试持续全绿为刚性约束，严格执行“先锁契约、分类剥离、单杠杆提交”，最终净减约 **55%** 活跃代码行数（LOC），外部可观测契约零回归。

真正值得拆看的是减重来源近乎**对半开的结构分布**：

- **约一半来自零逻辑风险的静态冗余回收**：整份拷入仓库的上游 SDK 源码、历史发布快照、签入版本库的自动生成产物，以及迭代遗留的手工 `.bak` 碎片。它们不承担任何现役业务，却是典型“上下文毒药”——长期污染仓库检索，诱使后续 Agent 反复照抄过期接口。
- **另一半来自结构级真减法**：将散落在多个子系统里各自维护的公共原语收拢成极简、零外部依赖的共享内核，同步铲除各处重复胶水、影子适配层与死分支——坚持先剥旧再立新，不留双轨幽灵实现。

核心体感很直白：**“无损砍半”从不是靠一句神提示词碰运气。** 先拿属性测试与黄金契约锁死行为边界，清掉污染上下文的静态死物，再借极简共享内核与单杠杆提交逐层剥离重复——确定性验证走在前面，大刀删减才真正安全。

---

## 结语

写代码不再昂贵之后，代码库的默认方向就是热力学熵增。放任增量路径会不断堆积幽灵实现、复制临时补丁、透支理解带宽；靠堆砌散文规则和静态文档挡路，往往三天就会沦为过时噪声。

跨过周期的解法，是把约束推向架构、类型与 CI，把快速生成当成可弃置探针，在干净会话里核验真实回执，让删旧与写新平权。**简化本身就是控制系统，而不是交付之后的事后大扫除。**

---

### 精选一手参考信源

- **行业遥测与复盘**：[GitClear · The Maintainability Gap (June 2026, 623M changes)](https://www.gitclear.com/the_ai_code_quality_maintainability_gap)；[TechCrunch 评 GitClear 2025 年 2.11 亿行报告](https://techcrunch.com/2025/02/21/report-ai-coding-assistants-arent-a-panacea/)；[Dr. Milan Milanović 拆解](https://x.com/milan_milanovic/status/1901903714710917419)
- **Lauren Tan (`@poteto`) 系列**：[倒金字塔](https://x.com/poteto/status/2111133080526495985)；[补丁传染](https://x.com/poteto/status/2121646643124809848)；[Delusional Prompts](https://x.com/poteto/status/2126754224843473374)；[“Be empirical”](https://x.com/poteto/status/2127183911050690606)；[散文消融方案](https://x.com/poteto/status/2128593148456898836)；[分层形式化验证](https://x.com/poteto/status/2118416074601545968)
- **理解债务与反检**：[Andrej Karpathy · Slopacolypse](https://x.com/karpathy/status/2015883857489522876) / [Comprehension Debt](https://x.com/karpathy/status/2015887919924617657)；[Arpit Bhayani · Slop Debt](https://x.com/arpit_bhayani/status/2090793734481084537)；[Victor Motricala 评测试覆盖](https://x.com/VictorMotricala/status/2127288909235462158)；[Eric Clemmons 删除 ADR 实测](https://x.com/ericclemmons/status/2123466481057038439)
- **减法工程实操**：[Jeffrey Emanuel 同构卡](https://x.com/doodlestein/status/2047808489838329993)；[Ray Fernando `/poteto-mode`](https://x.com/RayFernando1337/status/2124222002076733869)；[Mitchell Hashimoto 探针后整批重写](https://x.com/mitchellh/status/2052397933522506079)；[Boris Cherny 净窗 `claude -p`](https://x.com/bcherny/status/2015979257038831967)；[Sean Kwon 三道硬门禁](https://x.com/SeanJHKwon/status/2126393385409794284)；[Alex Vainshtein 先剥旧再写新](https://x.com/Alex_Vainshtein/status/2115429876484182266)；[David Fowler 论重复代价](https://x.com/davidfowl/status/2045611260465774628)；[Simon Willison 长期维护者提示](https://x.com/simonw/status/2120644009618215418)；[Vox 精简模块提示](https://x.com/Voxyz_ai/status/2119777023845417175)
- **行业争鸣与宣言**：[Dex Horthy · No AI Slop Manifesto](https://x.com/dexhorthy/status/2123569019374678055)；[Jerason Banes 质疑派观点](https://x.com/ClassicGamerTWR/status/2128096935642902609)

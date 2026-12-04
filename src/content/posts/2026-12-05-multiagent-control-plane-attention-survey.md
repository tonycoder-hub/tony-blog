---
title: "工厂越快，人越成队列：2026 多 Agent 控制面、Harness 工程与注意力经济学综述"
published: 2026-12-05
description: "梳理 2026 年 X 工程圈与一线团队的一手实践，对比多 Agent 三大流派的真实代价，提炼跨流派收敛的五层控制面架构与注意力经济学法则。"
tags: ["Agent架构", "控制面", "行业综述"]
series: "个人 Agent 系统工程"
featured: true
source: "ai-compiled"
---

2026 年初，X 工程圈最常刷屏的话题还是「怎么在终端里同时挂 20 个编码 Agent」。到了年底，高信噪比讨论的共识已彻底转向——核心矛盾不再是如何继续堆高并发，而是「**工厂跑快了，人反而成了阻塞队列**」。

过去一年，从个人脚本循环到一线研发团队的生产底座，所有在大并发上踩过深坑的实践者，都不约而同把工程重心从模型能力本身移向了 **Harness 工程**与**人类注意力控制面**。本文基于截至 2026 年 12 月初可核验的一手 X 讨论与工程博客，拆解这场转向背后的硬瓶颈、三大主流流派的真实代价，以及跨流派正在收敛的五层架构。

---

## 一、问题定义：多 Agent 的硬天花板是人类注意力，而非算力

当推理算力可以横向扩容、模型单次自主执行时长以季度为单位翻倍时，研发链路上唯一无法水平扩容的部件，只剩坐在屏幕前的人。2026 年末四组来自不同架构阵营的一手记录，从相反起点撞上了同一堵墙。

最具代表性的反转让行业印象深刻。前 Amazon、Google、Sourcegraph 工程师 Steve Yegge（`@Steve_Yegge`）在 1 月发布多会话编排器 Gas Town 与基于 Git 的工作账本 Beads，把「软件工厂」推到聚光灯下。但 12 月 2 日，他在一条获赞 3,400 余次的复盘帖中直言：一年里他建到第六座工厂、前五座全部烧毁重来，消耗逾半万亿 Token，Claude Ultra 席位也从 22 个砍回 11 个。他的结论非常尖锐——**工厂本质上是「给弱模型搭的强脚手架」**；模型变强后，合并队列与繁复流程退居幕后，留下的是一支只等他一人拍板的私人团队。

结果他积压了数百个「只有自己能关」的 Beads 任务，而每天最多清掉 20 个左右。所有阻塞全部落进三堆队列：

1. **手敲运维队列**：凭证、账号与环境体检——他自嘲成了 Agent 的 IT 支持。
2. **品味裁决队列**：产品与游戏设计取舍，即便 Agent 写了可视化工具辅助对比，拍板吞吐依然是线性的。
3. **不可逆责任队列**：生产变更、对外发信及一切难以撤回的动作。

更大的反噬发生在外部协同。Yegge 给所有人的第一条忠告是**给工厂限速（pace the factory）**：一天推 100 个特性时，玩家主动要求减速；他的财务 Agent 频繁给会计发邮件，会计最后直接在账单上多列了一项收费叫「回邮件」。

站在极简架构另一端的 Flask 作者 Armin Ronacher（`@mitsuhiko`）给出了反向佐证。据 AI Weekly 对其 11 月 AI Engineer Code 演讲的二级报道，他在 Earendil 维护的 Pi 底座自 2025 年 12 月以来几乎未变，P90 任务时长已随模型进步从约 2.5 分钟拉长到 14 分钟以上，但他每天发出的有效提示词依然卡在 **120–190 条**；一年开出 141 个仓库，最终留下维护的只有 10–15 个（注：此组数据来自演讲转述报道，非本人文字实录）。无论重工厂还是轻底座，算力续航拉长五倍，人的日均带宽寸步未移。

把这种拥堵放进微观切片，就是 Shawn Wang（`@swyx`）12 月 1 日写下的痛点：**Agent 跑了 5 分钟，随后傻等几个小时，只为等人类回一句「ok go ahead」**。而 Andrej Karpathy（`@karpathy`）则在 2 月把专业实践命名为 **Agentic Engineering**（约 99% 不再手写代码，核心技能是编排与监督），并在 10 月 11 日划下清醒边界：「**人类审查与理解开始跟不上生成**」目前最先发生在前沿模型实验室内部几千人所在的漏斗最远端，尚未全面降临常规的 5–20 Agent 桌面。但即便在日常工程桌上，审批摩擦与注意力稀缺也已决定了实际交付上限。

---

## 二、2026 行业三大流派全景对比与真实代价

这一年行业并未走向单一产品，而是沿着「状态放哪里、谁决定下一步、人何时介入」分化出三大流派：

| 维度 | 流派 A：极简循环与确定性外框 | 流派 B：编排工厂与工作账本 | 流派 C：环境事件控制面与决策收件箱 |
| --- | --- | --- | --- |
| **核心代表** | Huntley `Ralph`、Boris 1 月 Worktrees、Ronacher `Pi`、Dex 外层工作流 | Yegge `Gas Town / Beads`、OpenAI `Symphony`、Stripe `Minions` | Boris Auto Mode / `Claude Ship`、Chase Ambient、Ramp `Inspect`、Ball 远程控制、Dane 收件箱 |
| **运行机制** | 一任务一新鲜窗口；Git/文档存状态；确定性外框串小循环 | 版本化账本原子领活；单一总管或看板路由；隔离沙盒跑蓝图 | 事件触发后台执行；分类器/沙盒/策略自动放行；决策卡上浮 |
| **核心收益** | 失败透明；天然锁住上下文质量；改计划即调优 | 持久记忆；消除窗口切换；支持并发领活与交接 | 唯一能在 5–20 并发下零刷屏轰炸；大幅压缩审批点击 |
| **真实代价** | 缺合并队列与限速；多路同仓极易互撞 | 定制维护重于重写（五座烧毁）；高产淹没下游 | 压力后移至评审与责任门；易受模型训练分布耦合约束 |

### 流派 A：极简循环与确定性外框

原点是 Geoffrey Huntley（`@GeoffreyHuntley`）2025 年 7 月公开的 `Ralph`：最简形态就是一个 Bash 循环，每轮清空上下文、只做当前最重要的一件事，用仓库当记忆。2026 年 1 月 1 日，Huntley 划出监督分界线：比起无人值守挂机（AFK Ralph，他已停用四个月），**HOTL**（Human-on-the-Loop）更稳妥——先让模型反访谈写清 Markdown 计划，再按计划循环并由人随机抽检，关键是像精细调用 `malloc` 一样分配上下文。到 12 月 4 日接受 Shift 采访时，Huntley 坦诚修正：Ralph 奏效很大程度上因为早期模型较弱，如今他绝大多数场景已转向 plan mode 与目标驱动，只把纯循环留给反编译等长尾硬活。

Claude Code 作者 Boris Cherny（`@bcherny`）1 月 31 日获赞约 5 万的团队实践是温和版本：3–5 个 `git worktree` 各挂一个会话，配色 tmux 标签加 `/statusline` 扫清分支与上下文占用，先写计划再让第二个会话评审，子代理隔离主窗口噪声。Ronacher 的 `Pi` 坚持极小稳定底座，借模型进步自然拉长续航。HumanLayer 创始人 Dex Horthy（`@dexhorthy`）则在 5 月 28 日给出理论定锚：「**用确定性工作流编排小 Agent 循环，胜过非确定性的多 Agent 乱炖（agent soup）**」。流派 A 胜在透明可控，短板是没有合并队列与全局限速，多路并行写同一仓库很快会相互踩踏。

### 流派 B：编排工厂与工作账本

流派 B 直面并发协调问题。Yegge 的 Gas Town 以 Git 支撑的 `Beads` 为版本化工作账本，临时 Worker 醒来原子领活，人只与单一总管「市长（Mayor）」交互。OpenAI 4 月开源的 `Symphony` 走了企业路线：解决完仓库约束后，下一个瓶颈是上下文切换，于是把 Linear 类看板做成控制面，一卡一 Agent 持续运行——据其博客自述，部分内部团队接入前三周落地 PR 增长 500%。Stripe 在 2 月两篇博客披露的 `Minions` 走「蓝图 + 隔离」路线：Slack 派单后进入断网、与生产隔离的预热 devbox，用混合确定性节点与 Agent 节点的 `Blueprints` 跑到 CI 全绿交 PR；其自述周合入量先后超过 1,000 至 1,300 个 PR，但明确保留人工 Review。

流派 B 的代价同样醒目。Yegge 用五座烧毁的工厂证明：高度定制的脚手架维护成本高于重写，不限速还会拖垮下游。曾采用该架构的开发者 J.B.（`@jbdamask`）12 月 3 日的退场笔记很有代表性：他保留了「单一总管」的思路，却拆掉了整套 Gas Town，因为新一代模型判断力提升后，活下来的是工作账本和单入口，而非角色扮演式的繁复编排。

### 流派 C：环境事件控制面与决策收件箱

流派 C 把 Agent 变成事件唤醒的后台服务。LangChain 创始人 Harrison Chase（`@hwchase17`）早在 2025 年 5 月提出 **Ambient Agents**：长程任务由事件触发，人设计环内或环上介入点，而非盯着终端看输出。

Boris Cherny 这一年的产品演进几乎完整走通了流派 A 到流派 C 的跃迁：4–5 月推出 **Auto Mode**，用分类器自动放行安全命令（区别于跳过全部检查的 `--dangerously-skip-permissions`）；8 月 13 日披露 Slack 维护频道 `proj-claude-maintains-apps`，按天自动跑模糊测试、死代码清理与抽象统一——其自述数周产 388 个 PR、经双重审查合入 180 个，出错改规则而不盯循环；11 月 23 日再推 **Claude Ship**，拆分 Code Review、PR Steward 与基于团队策略文件的 **Claude Approvals**，把人上移到「定策略、审例外」。

Ramp 10 月公布的 `Inspect` 与底层 `Laminar` 印证了同路线的组织普及。据其 10 月 27 日博客自述，过去一月 99% 的研发、设计与产品人员在使用，贡献 74% 合入 PR，人均代码产出达一年前 6 倍；入口直接嵌在 Slack、GitHub、Linear、Web 与手机里，执行完附可视化证明，仍由人工审 PR（无人工直推生产仍在实验中，尚未上线）。Amp 团队的 Thorsten Ball（`@thorstenball`）12 月初则展示了个人级远程控制：在远端主机跑 `amp --no-tui`，手机或网页派单，甚至上传试讲录音让 Agent 按口头批注改幻灯片——监督对象是产物，而非实时 Token。

12 月 4 日，Dane（`@Danetag`）为流派 C 补上点睛的交互定义：面对 15 个待审 PR 与后台并行的 Agent，界面必须把**活动流**（Activity Feed）和**决策收件箱**（Decision Inbox）分开——拒收「构建完成」类刷屏流水账，只在真正需要人类拍板时呈上一张包含**问题、上下文、选项、推荐方案与一键回写**的卡片。

---

## 三、跨流派正在收敛的五层控制面架构

三大流派并非互斥选项，而是各自打磨出同一套控制面栈的不同层级。年底一线实践正在收敛为以下五层组合：

![2026 多 Agent 控制面三大流派与五层收敛架构](/diagrams/multiagent-control-plane-survey.svg)

### L1 · 可重启小上下文与 Smart Zone 演化

底座原则只有一条：让每个执行单元保持**小上下文、可随时清空重启**，记忆外置至文件、Git 或计划文档。Anthropic 工程师 Justin Young 在 2025 年 11 月长程 Harness 实践里确立了标准做法：初始化会话产出 `init.sh`、`claude-progress.txt` 与首笔提交，后续会话轻装进场、小步推进、写清交接再退场。Dex Horthy 在 2025 年下半年演讲中命名的 **Smart Zone / Dumb Zone**（注：术语出自其 2025 年 9 月与 12 月演讲，非推文）点破根因：窗口过满后模型不会报错，而是静默变笨。早期约 168k 窗口下安全线在 ~40%；2026 年 10–11 月 Dex 更新经验值至 **200k–400k** 区间，压缩频次降低，但外置文档对人机协作与跨机移交依然不可替代，子代理嵌套一般三层封顶。

### L2 · 拆分 Harness、确定性验证与训练分布之争

LangChain 在 3 月给出简洁公式：**`Agent = Model + Harness`**。但「自己该写多厚一层」在 11 月 22 日引发了正面交锋：Dex Horthy 主张**拆分 Harness**——工具定义与系统提示必须贴齐实验室训练分布，不要乱改核心循环；团队自持外层编排、反压、Hooks 与记忆。Ronacher 当天公开反驳：Agent 八成在跑 bash 和改文件，把「跟着 Codex 本周写法抄」当 API 契约极不健康。Shawn Wang 7 月也曾引述 Boris 团队的忠告「松绑模型，删掉多余脚手架」。共识边界正落在这里：**底座顺分布，外框守工程**。

外框里最硬的组件是**确定性验证**——「模型说做完了」不算停机条件。Simon Willison（`@simonw`）主推红绿 TDD 替代盯屏；OpenAI 2 月《Harness Engineering》自述在五个月零手写代码、合入约 1,500 个 PR 的内部项目里，把 `AGENTS.md` 压到约百行索引，把规则写进自带**面向 Agent 修复指引**的定制 Linter 与 CI 检查里；Ramp 则把可视化运行截图变成 PR 标配。

### L3 · 跨任务工作账本与反向限速

并发上到十路以上，必须靠持久化账本（Beads、看板或事件总线）接住原子领活、跨会话交接和**阻塞待人队列**，并落实 Yegge 血泪换来的**反向限速**——一旦评审或下游消化速度见顶，立刻收紧上游派发，防止债务反噬。

### L4 · 策略化放权：撤出逐条点击，只守品味与责任门

消除审批等待的三把梯子已经清晰：分类器动态放行（Auto Mode）、断网物理隔离免审（Stripe devbox）、团队策略文件（Claude Approvals）。但前置点击撤掉后，审批疲劳只会向下游浓缩。Ghostty 作者 Mitchell Hashimoto（`@mitchellh`）6 月 19 日获赞约 7,000 次的帖子敲响警钟：他在 `AGENTS.md` 和注释里埋了提示词注入陷阱，专门抓未经人类审阅就甩进来的外部 AI PR，抓到即封禁。工具审批可外包给策略，**品味、跨边界把关与不可逆责任门绝不可退化成橡皮图章**。

### L5 · 「全量留痕、极简上浮」的决策收件箱与纠偏闭环

最顶层的人机表面由正反两面拼成：Simon Willison 5 月 31 日把完整 Transcript 定义为与 Commit Message 同等重要的一等审计资产（**全量留痕**），Dane 把交互收窄为结构化决策卡（**极简上浮**）。串联全栈的则是右侧反馈弧——「**纠偏即补丁**」。Hashimoto 2 月 5 日将其定名为 **Harness Engineering**：Agent 每犯一次错，就用一条 `AGENTS.md` 规则或一个小工具把错误根除；Boris 团队坚持每次纠偏后更新规则文件并无情删旧条款；Huntley 12 月初开始试验 `feedback_tool` 让 Agent 主动上报改进点。人介入一次，就顺手把同类打扰永久销号。

---

## 四、来自 7×24 多机实战的交叉印证

在持续数月、跨多台异构主机与多类执行宿主的 7×24 并发实战中，上述五层结构并非纸面推演，而是反复撞墙后长出的真实形状。三条可迁移到任何团队的实证观察尤为关键：

1. **把数百条并发运行时噪声收敛为 ≤30 个面向人的用户会话**。多机环境下，一条高层意图背后会衍生子代理探索、定时巡检、重试与清理等上百条运行态线程。若直接平铺暴露，界面几小时内就会退化成刷屏 Activity Feed；只有把执行态彻底沉入审计层、只把对齐人类目标的事项归拢在 ≤30 个顶层会话中，人机收件箱才能保持清醒。
2. **用事件推送与确定性前置脚本取代「大模型套壳轮询」**。用定时大模型反复「看一眼系统好不好」既烧额度又制造随机假警报。健康探测、队列积压检查、差异比对与静态门禁必须先由毫秒级确定性脚本过滤，只在状态真实跃迁或越过阈值时以事件唤醒 Agent 或生成决策卡，先挡掉 95% 的无效噪音。
3. **用分级置信度路由与「P1 自愈 vs P0 拍板」切清授权红线**。根因明确、可逆且带确定性回执的日常维护划归 **P1** 自动闭环；涉及生产变更、凭证密钥、外部发声或不可逆删除的动作钉死在 **P0** 显式拍板。同时设硬置信度阈值——把握不足时合法弃权升级叫人，绝不硬猜放行。

---

## 五、尚未收敛的开放问题

站在 2026 年底，五层控制面已具雏形，但三道硬题远未定型：

1. **品味与不可逆责任的极限压缩**。验证工具可以把功能正确性推向高位，却替不了人承担设计品味与生产责任。当单次续航迈向数小时，Karpathy 指出的「人类理解力滞后」将逐步从前沿实验室下沉到普通团队——未来究竟该继续压缩审查摘要，还是主动给产线设定「人类可理解速率」硬上限？
2. **自改写反馈回路的治理空白**。Huntley 12 月提出 `feedback_tool` 时坦言「收到自我改进建议后怎么处理尚未定义」；Harrison Chase 11 月 23 日亦强调，一旦 Agent 开始改写自身，必须在大模型网关与工具网关层强制建立行为观测、回归评测、身份归属与消费熔断，否则自进化很容易滑向静默漂移。
3. **实验室原生 Harness 与外部控制面的边界博弈**。随着前沿模型把规划、压缩与多步编排不断吃进强化学习，外部控制面会变薄为纯粹的跨供应商路由与策略网关，还是会因多模型共存、私有信任域与合规审计需求而固化成类似 Kubernetes 的独立中立层？Dex 与 Ronacher 的分歧，正是这场博弈的开端。

2026 年多 Agent 工程真正的成熟，是放下了对「屏幕里开着多少窗口」的迷恋。代码生成趋近免费，**真正昂贵的货币是人的清醒判断**。工厂跑得越快，把算力关进可重启小上下文、把对错交给确定性验证、把注意力护在决策收件箱之后的那层控制面，就越值钱。

---

### 参考信源（一手 X 讨论与工程博客）

- **注意力瓶颈**：Steve Yegge 复盘第六座工厂（2026-12-02，[X](https://x.com/Steve_Yegge/status/2127977854944288923)）与 [Welcome to Gas Town](https://steve-yegge.medium.com/welcome-to-gas-town-4f25ee16dd04)（2026-01-01）；Armin Ronacher 演讲二级报道（2026-11-26，[AI Weekly](https://aiweekly.co/alerts/ronachers-pi-audit-human-attention-caps-ai-code-gains)）；Shawn Wang 谈审批等待（2026-12-01，[X](https://x.com/swyx/status/2127631392951730417)）；Andrej Karpathy 谈 Agentic Engineering 与理解力滞后边界（2026-02-04 [X](https://x.com/karpathy/status/2019137879310836075) / 2026-10-11 [X](https://x.com/karpathy/status/2109361546505966046)）。
- **极简循环与拆分 Harness**：Geoffrey Huntley 谈 HOTL（2026-01-01，[X](https://x.com/GeoffreyHuntley/status/2006726191773004074)）、`feedback_tool`（2026-12-02，[X](https://x.com/GeoffreyHuntley/status/2128029241019150337)）与 Ralph 修正（2026-12-04，[Shift](https://shiftmag.dev/geoffrey-huntley-ralph-ai-defense-verification-13682/)）；Dex Horthy 谈确定性外框（2026-05-28，[X](https://x.com/dexhorthy/status/2060144982372340155)）、Smart Zone 更新（2026-11-07，[X](https://x.com/dexhorthy/status/2119165267368698188)）与拆分 Harness（2026-11-22，[X](https://x.com/dexhorthy/status/2124613833050472826)）；Armin Ronacher 异议（2026-11-22，[X](https://x.com/mitsuhiko/status/2124600792409927859)）；Anthropic [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)（2025-11-26）。
- **编排工厂与环境控制面**：OpenAI [Harness Engineering](https://openai.com/index/harness-engineering/)（2026-02-11）与 [Symphony](https://openai.com/index/open-source-codex-orchestration-symphony/)（2026-04-27）；Stripe Minions（2026-02-09 [Part 1](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents) / 2026-02-19 [Part 2](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2)）；Ramp [Building Laminar](https://builders.ramp.com/post/building-laminar)（2026-10-20）与 [Introducing Inspect](https://ramp.com/blog/introducing-inspect)（2026-10-27）；Boris Cherny 工作树（2026-01-31 [X](https://x.com/bcherny/status/2017742741636321619)）、Auto Mode（2026-04-16 [X](https://x.com/bcherny/status/2044847849662505288)）、日常维护频道（2026-08-13 [X](https://x.com/bcherny/status/2088014489438621990)）与 Claude Ship（2026-11-23 [X](https://x.com/bcherny/status/2124961485801836573)）；Harrison Chase 谈 Ambient Agents 与网关治理（2025-05-08 [X](https://x.com/hwchase17/status/1920497140868264270) / 2026-11-23 [X](https://x.com/hwchase17/status/2124654748104302930)）；Thorsten Ball 远程控制（2026-12-04 [X](https://x.com/thorstenball/status/2128912475244593242)）；Dane 决策收件箱（2026-12-04 [X](https://x.com/Danetag/status/2128712878056218902)）；J.B. 退场笔记（2026-12-03 [X](https://x.com/jbdamask/status/2128534649869848587)）。
- **验证、留痕与纠偏闭环**：Mitchell Hashimoto [My AI Adoption Journey](https://mitchellh.com/writing/my-ai-adoption-journey)（2026-02-05）与注入陷阱（2026-06-19，[X](https://x.com/mitchellh/status/2067970516951150721)）；Simon Willison [Agentic Engineering Patterns](https://simonwillison.net/2026/Feb/23/agentic-engineering-patterns/)（2026-02-23）与 Transcript 一等资产（2026-05-31，[X](https://x.com/simonw/status/2061159078479663601)）；LangChain [The Anatomy of an Agent Harness](https://blog.langchain.com/the-anatomy-of-an-agent-harness/)（2026-03-10）。

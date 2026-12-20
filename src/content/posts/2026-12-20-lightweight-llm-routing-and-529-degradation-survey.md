---
title: "能按模型分流，何必重写消息？编码 Agent 时代的轻量级本地 LLM 路由与 529 语义降级综述"
published: 2026-12-20
description: "综述 2026 年重型翻译网关的供应链事故与协议演进税、本地推理引擎原生 Messages API 化拐点，拆解透明字节分流与 HTTP 200/529 协议提交边界下的语义责任划分。"
tags: ["AI工程", "LLM路由", "Agent架构", "行业综述"]
series: "个人 Agent 系统工程"
featured: true
source: "ai-compiled"
---

2026 年 7 月，开源 AI 网关 LiteLLM 在一次 Bedrock 适配改动中统一重排了系统消息位置，导致热会话提示词缓存命中率从约 `90%` 骤降至 `25%–45%`、团队日均账单翻至 `2–3×`——而整整六天里，网关返回的始终是 **HTTP 200**。同年九个月内，同一生态又接连经历两次 PyPI/镜像供应链投毒与 12 月 18 日集中披露的五项高危代理漏洞。

另一侧，`vLLM`、`llama.cpp`、`Ollama`、`LM Studio`、`SGLang` 与 `mlx-lm` 在 2025 年 11 月至 2026 年 11 月间陆续原生支持 Anthropic `/v1/messages`。当云端与本地推理后端开始说同一种协议，编码 Agent 究竟还需要多厚的中间层？本文基于截至 2026 年 12 月 20 日的公开事故复盘、协议规范、基准与工程观察，拆解重型翻译网关的失灵机理、三类路由路径的语义责任划分，以及 **HTTP 200 响应提交边界**两侧的 `529` 语义降级与流式中止法则。

---

## 一、重型翻译网关为何在 2026 年撞墙：凭据汇聚、协议演进税与实测开销

多协议 AI 网关诞生于客户端与供应商方言割裂的时期，但放入高频演进的编码 Agent 工作流后，它在安全边界、协议保真与运行时开销三个维度同时承压。

### 1. 最高权限凭据汇聚点与供应链爆炸半径

AI 网关天然位于全栈最高权限的凭据汇流点——云端 API Key、组织令牌乃至代理数据库凭据常集中于此。当网关同时背负庞大的传递依赖树与复杂多协议解析面，单点失守便意味着全域凭据暴露：

- **2026-03-24（PyPI `litellm` `1.82.7` / `1.82.8`，`MAL-2026-2144` / `PYSEC-2026-2`）**：攻击组织 TeamPCP 经 3 月 19 日上游 Trivy 扫描器 CI 污染窃取发布凭据并投毒 PyPI（官方说明未波及源码主干及锁定依赖的官方代理 Docker 镜像）。其中 `1.82.8` 夹带 34,628 字节 `litellm_init.pth`，**无需 `import litellm`**，只要正常加载受影响环境 `site-packages` 的 Python 解释器启动即执行环境变量、SSH 与云密钥窃取。不同机构记录的暴露窗口存在差异（BerriAI 称约 40 分钟、FutureSearch 记 46 分钟、Snyk 与 Wiz 记约 3 小时）；FutureSearch 当日依赖快照显示 **2,337 个下游包**依赖 `litellm`（**88%** 暴露于依赖解析范围，**1,671 个**未锁版本，不等同于已确认沦陷数），Wiz 统计其存在于约 **36%** 的云环境，`@karpathy` 当日亦点出其由 `dspy` 等框架传递引入的扩散效应。
- **2026-10-21（PyPI 全七个 wheel 与 Docker Hub / GHCR `v1.107.0`、`latest`、`main-stable`）**：BerriAI 事后复盘坦承，3 月后补齐的 Trusted Publishing、cosign 与不可变标签仍未能阻挡此次攻击——5 月 27 日误提交至公开仓库且未吊销的管理员密钥，在 10 月 10 日被用于从内部 Agent 平台读出 GitHub 组织所有者 CLI OAuth 令牌（Socket 追踪到提前 11 天的恶意工作流潜伏），攻击者经仿冒仓库 `Berri-AI/litellm` 借正式流水线签发恶意构建，植入 12 字节 `cook.pth`（`import cook`）、会顺手转储 `DATABASE_URL` 代理数据库的 `privcollect`（16 模块）及每小时拉取远端代码的 `sitecustomize.py`。Wiz 统计窗口下载约 4.9 万次；安全研究者 `@AnzalAbidi` 直指根因：**一台开启响应体日志并暴露在外的中心 AI 网关，失守一次即泄露全部上游凭据**。
- **2026-12-18（代理层自身解析漏洞）**：BerriAI 集中披露五项代理安全通告，其中 Vero Security 报告的 `GHSA-6g5v-v6mm-qqfv`（CVSS **9.9**）利用混合大小写表单 `Content-Type` 在鉴权层与路由层之间的解析差异，令任意虚拟 Key 可将真实供应商密钥导向攻击者地址，并读取 `LITELLM_MASTER_KEY`、数据库与云凭据。此外，`@stretchcloud`（12 月 13 日）亦警示高频升级期已出现 PyPI 仿冒包风险。

这并非某一个项目的偶发失误，而是「**高权限密钥汇聚 + 大规模传递依赖 + 复杂多协议解析面**」叠加后的结构性脆弱。

### 2. 协议演进税与「HTTP 200 下的静默击穿」

2026 年的编码 Agent 请求高度耦合周级演进的协议特性：`anthropic-beta` 特性标志（如 `prompt-caching-scope-2026-01-05`、`interleaved-thinking-2025-05-14`、`dangerous-tool-use-2026-09-03`、`compact-2026-01-12`）、`output_config.effort` 与扩展思考（`thinking`）的区分、`safeguards` 护栏字段以及 `cache_control` 断点。只要网关走「反序列化 → 统一中间模型 → 按白名单重组载荷」的翻译路径，就**存在持续的同步滞后风险**，且常把故障掩盖在 HTTP 200 之下：

- **Beta 头与新字段静默剥离（官方记录）**：LiteLLM `Issue #22398`（2026-02）记录 OAuth 预处理覆盖 `anthropic-beta`，击穿 `prompt-caching-scope-2026-01-05`；官方白名单 `anthropic_beta_headers_config.json` 仅放行映射非空项，使 `PR #25913` 与 `#42152` 持续追赶补洞。9 月 Claude Code `v2.1.278` 发送 `safeguards` 与 `dangerous-tool-use-2026-09-03` 时，网关剥离未知字段与头值，导致服务端自动审批静默退回客户端计费分类器。
- **HTTP 200 下的提示词缓存雪崩（官方事故报告）**：2026 年 7 月 4–10 日，LiteLLM `v1.91.0`/`v1.91.1`（归因于 `PR #31364`，见官方 7 月 13 日事故复盘）在 Bedrock Invoke 路径重排 `role:"system"`，击穿工具与系统提示后的缓存断点——响应保持 **HTTP 200**，热会话命中率却从约 **`90%` 跌至 `25%–45%`**，日消费增至 **`2–3×`**；普通负载均衡未配置缓存亲和性同样会破坏多轮前缀复用。
- **推理参数错配与一线回归（发版记录与实践者报告）**：从 `Issue #18243`（`reasoning_effort` 与 `thinking` 混淆）到 12 月 16 日 `v1.114.0` 发布说明记录的 `#55707`/`#55848`/`#55803` 修复，参数映射摩擦贯穿全年；实践者 `@gheware_rajesh`（11 月 14 日）亦报告其 `/v1/messages` 路由忽略自定义单价记为 `$0`，且回退模型漏进密钥白名单导致主模型故障时恰报 `401`；12 月 13–14 日，`@stretchcloud` 与 `@ClaudeCodeLog` 同步记录快速发版对 `/v1/messages` 与透传路由的影响，以及 Claude Code `2.1.347` 针对代理回退、改写 `effort` 与未知 beta 头 `400` 降级（重试一次后关闭可选特性直至 `/clear`）的适配修复。

### 3. 性能基准与反稻草人校准：分水岭不在语言，而在是否重写消息

资源与尾延迟差距确实存在。下表摘自独立复现基准仓库 `ENTERPILOT/ai-gateway-reproducible-benchmark`（`2026-12-14` 运行记录，AWS `c7i.large` 2 vCPU，3 轮汇总；**须注意口径边界**：表中 `p50`/`p99` 测于固定 `concurrency=10` 负载，而 `Peak req/s` 为基准独立峰值压测阶段产出——例如 TensorZero 在 `c=10` 下 `49.99 ms` 中位延迟受 TCP 延迟 ACK 交互影响，按 Little 定律在同一稳态负载下不可能达到 `4,878 req/s`，两者不可混为同一工况）：

| 网关实现 | 语言 / 版本 | `c=10` p50 | `c=10` p99 | 独立峰值吞吐 (req/s) | 峰值内存 (RAM) | 口径与项目状态备注 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| **GoModel** | Go `0.2.13` | `2.29 ms` | `6.94 ms` | `4,292` | `79.8 MB` | 同基准下最低延迟与内存 |
| **Bifrost (Maxim AI)** | Go `2.9.1` | `4.47 ms` | `20.01 ms` | `1,936` | `433.1 MB` | 冷启 `12.69 s`；厂商自报 `11 µs` 仅计进程内开销，不含上游 HTTP |
| **Portkey** | Node/Edge `1.15.2` | `8.86 ms` | `27.22 ms` | `1,030` | `131.7 MB` | 开源网关镜像测试 |
| **TensorZero** | Rust `2026.6.0` | `49.99 ms` | `60.07 ms` | `4,878` | `108.7 MB` | 仅测 2/6 变体；`c=10` 受延迟 ACK 影响；**仓库已于 2026-06-12 归档** |
| **LiteLLM** | Python+Rust `1.113.4` | `130.79 ms` | `147.13 ms` | `123` | `2,048 MB` | 2 workers；冷启 `32.69 s`，镜像 `785.7 MB` |

但绝不能把架构争论简化为「Python 慢、Go/Rust 快」。必须同时看见两条反稻草人事实：其一，**LiteLLM 自身已大力 Rust 化并本就提供透传端点**——2026 年 12 月官方迁移页披露 **61% 的主要 API** 已进入 Rust 迁移进度，12 月 7 日 `LITELLM_RUST_FIRST=1` 基准显示合格的 `/v1/messages` 请求可端到端运行于 Rust（2 核模拟压测单次 CPU 从 `16.1 ms` 降至 `0.7 ms` 约 **`23×`**，长流从 `34.2 ms` 降至 `1.15 ms` 约 **`29.7×`**）；其二，**哪怕把翻译网关重写到微秒级，只要仍执行「解析 → 统一 IR → 重建」，协议演进税就不会消失**。NVIDIA 的 `@johnnygreco` 撤下网关改用直连自适应限流客户端，与社区涌现大量极轻 Go/Rust 代理，本质上都是在重新切割中间件的**语义责任**。

---

## 二、协议趋同拐点与三类路由架构的语义责任划分

过去翻译网关不可替代，是因为编码 Agent 说 Anthropic Messages API，而本地引擎只说 OpenAI `/v1/chat/completions`。2025 年 11 月至 2026 年 11 月，六大本地推理引擎陆续原生落地 `POST /v1/messages`，把协议适配下沉到了离 Tokenizer 与聊天模板最近的推理服务端边缘（同时必须诚实注明：**端点可用不等于全特性对等**）：

- **`vLLM`**（2025-11-01，`PR #27882`）：在统一 OpenAI 兼容服务端内集成 `POST /v1/messages` 并移除独立分支服务（工具调用仍依赖对应模型的 parser 配置，而非仅开 `--enable-auto-tool-choice` 即通用）。
- **`llama.cpp`**（2025-11-28，`PR #17570`；2026-01-06 `b7644` `PR #18551` 补齐 `thinking_delta`/`signature_delta`；2026-01-19 ggml-org 博客）：`llama-server` 原生提供 `/v1/messages` 与 `count_tokens`，覆盖 SSE、工具调用（`--jinja`）、视觉与扩展思考（`@Kanojiyaaakash1`、`@xiangxiang103`）。
- **`Ollama`**（2026-01-09，`PR #13600`）：本地默认监听原生暴露 `POST /v1/messages`；但其官方文档明确注明**子集边界**——暂不支持 `count_tokens`、`tool_choice`、`metadata` 与 `cache_control`，且实践者提醒须手动调大上下文长度防默认截断。
- **`LM Studio`**（2026-01-30，`v0.4.1`）与 **`SGLang`**（2026-02-21，`PR #18630`，零开关默认注册 `/v1/messages` 与 `count_tokens`）随后跟进。
- **`mlx-lm`**（2026-11-24，`PR #2040` `Server V2` 实验版）：提供 `/v1/messages`、`thinking` 与 `output_config.effort` 映射，但尚不支持图像、文档与部分 `tool_choice`。

多轮编码 Agent 的本地性能特征同样站在「字节保真」一边。实测显示单轮请求进入正文前即携带约 `17.5K`（多轮可达 `20K–40K`）Token 的系统提示与工具定义（`@sudoingX`、`@XBToshi`）；前缀 KV 缓存复用（取决于分词后前缀一致性与引擎缓存实现）在 Apple Silicon 上可将次轮 TTFT 从 `4.20 s` 压至 `0.21 s`（`@rapidmlx`），在并发评测中实现 `99.3%` 命中率并将总耗时从 `845 s` 降至 `476 s`（`@XBToshi`）；`@xiangxiang103` 亦观测到，因客户端默认注入易变的归因头进入前缀参与路径，关闭该头（`CLAUDE_CODE_ATTRIBUTION_HEADER=0`）避免了本地推理约 `90%` 的速度损失。中间层任何多余的载荷规范化，都可能无声破坏前缀复用。

### 三类路由路径的语义责任对照

同一产品完全可以同时提供翻译与透传双轨（例如 `shunt` 仅对映射模型翻译、其余直透 Anthropic，`claude-proxy` 在订阅模式下零翻译直透，LiteLLM 亦提供透传路由）。按**请求处理路径**对比三类架构，利弊一目了然：

| 比较维度 | A · 多协议翻译网关<br>（LiteLLM / Bifrost 翻译态 / `claude-code-router` 转换态） | B · 极简透明本地路由<br>（低/零依赖回环反向代理：窥探 `model` + 隔离凭据 + 字节透传） | C · 客户端直连单端点<br>（`ANTHROPIC_BASE_URL` 直指单一兼容服务端） |
| --- | --- | --- | --- |
| **核心语义职责** | 协议适配、模型重写、集中治理与计量 | 按模型名选上游、按上游隔离凭据、字节保真 | 零中间层直连单一兼容服务端 |
| **上游异构容忍度** | **高**：可桥接 Anthropic / OpenAI / Bedrock / Gemini | **低**：要求上游已原生兼容同 API 族（缺特性不代补） | 取决于客户端自身适配 |
| **新字段与 Beta 演进** | 需持续追踪白名单与字段等价映射 | **原样透传**（前提是目标上游自身支持） | 原生支持最直接 |
| **工具调用与思考签名** | 须持续维护跨协议转换正确性 | 正常路径保持应用层消息体字节保真 | 无中间转换 |
| **模型别名重命名** | 可自由重写请求内 `model` 与参数 | 严格零改写时**无法重写** JSON 内 `model` ID | 仅由客户端指定 |
| **流式与完整性感知** | 可解析、过滤或改写 SSE 事件 | 只转发字节，**无法判定正常关流是否缺 `message_stop`** | 客户端原生状态机消费 |
| **故障恢复与容灾** | 可集中负载均衡、熔断与网关内换路 | 响应提交前表达故障，换模交还 Agent 决策 | 完全依赖客户端自身策略 |
| **成本计量与审计** | 可解析 usage 统一分账与内容级 DLP | 不解析响应体即难以精确计量 Token 与费用 | 分散在客户端与各供应商账单 |
| **凭据与信任边界** | 集中托管便于组织审计，但单点爆炸半径大 | **按上游严格剥离/重注**，新增本机轻量信任边界 | 单端点单密钥，云/本地混用易串钥 |
| **故障域与依赖面** | 共享基础设施，传递依赖树与解析面大 | 新增单机进程故障点，但 TCB 极小 | 中间故障点最少 |
| **最适工程场景** | 多租户组织、异构协议混用、强 DLP/分账合规 | **个人/团队工作站混跑云端与原生 Messages 本地引擎** | 单一稳定云端或单一本地模型 |

谈论「零依赖」时须区分语言生态边界：**Go 标准库原生内置完整的 HTTP/1.1、HTTP/2、TLS、`encoding/json` 与 `httputil.ReverseProxy`**，确实可做到零第三方依赖；而 **Rust 标准库（`std::net`）不包含 HTTP/TLS 栈**，Rust 路由实现（常选用如 `hyper`/`rustls`/`tokio` 等生态 crate）虽内存与吞吐优异，但不属于无依赖标准库形态。

### 透明分流器的四条工程不变量与隐蔽陷阱

必须把「零改写」严格界定为**正常路径上的应用层消息体字节保真**——HTTP 分帧、连接生命周期、鉴权头与故障响应依然由路由器全权治理：

**1. 顶层模型识别与缓冲边界。**
按 RFC 8259 §4，JSON 对象键无固定顺序且规范建议键名唯一但不强制定义重复键语义。对于任意合法 JSON，路由器无法同时实现固定前缀窥探、100% 识别任意位置顶层 `model`、排除后置重复键与零缓冲立即转发。工程上必须公开折中契约：先以 `http.MaxBytesReader` 限定最大读取字节（如参照 Anthropic Messages API 文档标明的 128 MB 上限或更紧的本地上限；注意 `MaxBytesReader` 只限读取量，本身不提供缓冲与重放），读入有界缓冲仅解析顶层 `model` 并**显式拒绝顶层重复 `model` 键**，再将完整原始字节无损重放给上游（若用 `json.Decoder`，须连同内部预读字节一并恢复并保留底层 `Close`）；同时严格约束并发内存——`8 × 128 MiB` **仅请求体载荷即达 `1 GiB`，计入分配与复制开销后更高**，绝不可按 `200K token` 做静态字节换算。

**2. 纵深凭据隔离与零响应体日志。**
这一结构正与安全界快速汇流：Anthropic 2026-12-16 发布的 `Agent Containment` 指南明确推荐**沙盒外凭据代理（Credential Proxy）**——沙盒内只放占位符密钥，外部代理对非授权主机返 `403`、**无条件剥离入站鉴权头**并注入真实凭据；Simon Willison（`@simonw`）总结的沙盒出网凭据替换代理，以及 `@WanTouAi`、`1mb-dev/shim`、`ansg191/claude-auth-proxy` 均走向 `127.0.0.1` 回环绑定与入/出站密钥解耦。实现上须守住四点：入站鉴权 fail-closed（注意 `crypto/subtle.ConstantTimeCompare` 在长度不等时会立即返回，宜配合定长摘要或长度规范）；出站先彻底剥离 `X-Api-Key` 与 `Authorization` 再按目标上游重建（本地引擎不注入云密钥）；虽然 Go 默认环境代理已跳过回环地址，仍应对本地及内网上游显式禁用 `HTTP_PROXY` 继承作为**纵深防御**；日志只记录脱敏元数据，**绝不落盘原始请求/响应体**。

**3. 跨上游 `/v1/models` 聚合与静默换模观测边界。**
路由器可聚合云端与本地的 `/v1/models` 列表，但实践者多次记录短别名漂移：`@not_sacke` 指出短名权重一夜替换可改变并行工具调用行为，`@emollick` 与 `@aarunbhardwaj` 均记录别名静默切换导致评测漂移。由于纯字节代理不解析 JSON/SSE 载荷，**无法在响应体层面可靠获取上游实际模型 ID**——诚实的做法是在审计日志记录**请求模型名与命中上游标识**，仅在响应头或非侵入观测字段可得时补充实际返回模型，并推动客户端直接锁定带日期后缀的模型快照。

**4. Go `ReverseProxy` 的 HTTP/SSE 暗礁。**
优先使用 `Rewrite` 钩子配合 `SetURL` 重建目标 `Host` 与鉴权头，切勿手抄 `Transfer-Encoding` 或把 HTTP/1.1 连接专属头带入 HTTP/2（`TE: trailers` 为有限例外）；Go 标准库已对识别出的 `text/event-stream` 与未知长度响应自动即时刷新，`FlushInterval: -1` 的作用是要求每次写入后主动刷新（但无法决定下游网络或中间缓冲的交付延迟）；仅设 `DisableCompression` 并不会自动移除已显式透传的 `Accept-Encoding`，须显式防上游 gzip 压缩吞掉逐 token 刷新；超时应拆为拨号、TLS 握手、`ResponseHeaderTimeout` 与流空闲读超时，绝不设固定整请求总超时；且外层 panic 恢复中间件不得吞掉 `http.ErrAbortHandler` 并补写正常响应。

---

## 三、HTTP 529 语义降级与 HTTP 200 提交边界：路由器该说清什么、绝不能替谁做主

在云端与本地混跑场景下，透明路由最核心的难题是故障表达——前提是严格区分 **HTTP 标准、Anthropic 协议约定、特定版本客户端实现，以及本文建议的路由策略**。

### 校准四条客户端故障契约（截至 2026-12 文档）

1. **三类状态码语义不同**：HTTP `529 overloaded_error` 未进入 IANA 注册表，属 Anthropic 应用协议约定；按截至 2026 年 12 月的 Claude Code 错误文档，529 代表跨用户容量过载且不计入租户配额。实践者 `@waldekm` 亦提醒区分带 `retry-after` 的组织限流 `429` 与不带 `retry-after` 的配额/上限类 `429`（注：缺少 `retry-after` 本身并非协议层对月度上限的唯一判定依据，具体以响应错误体为准）。
2. **SDK 重试与 CLI/子 Agent 重试分层**：Anthropic API 文档记载通用 SDK 默认最多重试 **2 次**（0.5 s–8 s 退避，遵循 `x-should-retry`）；Claude Code 2026 年 12 月文档显示 CLI 自有重试预算默认可达 **10 次**，`529` 退避基线与上限可通过 `CLAUDE_CODE_OVERLOADED_RETRY_BASE_DELAY_MS`（默认 `500 ms`）及 `MAX_DELAY_MS`（默认 `32 s`，新版本可配至 `300 s`）调节，且 fast mode 与 watchdog 有独立例外。
3. **`fallbackModel` 触发边界（按 2026-12 文档）**：Claude Code 的 `fallbackModel` / `--fallback-model`（去重后上限 **3** 个）在主模型过载（`529`）、不可用或遇到其他不可重试服务端错误时切换，**不在鉴权错（`401`/`403`）、限流（`429`）、超大请求（`413`）或传输层连接故障（transport errors）时触发**；主会话中切换仅持续当前一轮（下一轮重探主模型，可能遭遇冷缓存；子 Agent 与上下文压缩各有独立约束，`@tidyowl`、`@Vijayd6yt`）。文档将网关 HTML `502` 单列于 5xx 展示路径，但不同版本 CLI 对原始 `502`/`503` 是否触发回退链仍须以实机故障注入验证，不可单凭展示文案倒推。
4. **原始 `400` 错误体必须保留**：Claude Code《LLM Gateway Protocol》指南明确要求代理层保留原始错误体，以便客户端按错误文案自动关闭不兼容的实验 beta 特性。

整条数据面被一条绝对不可逆的红线劈为两半——**路由器向下游写入最终响应状态码（包括隐式 `WriteHeader(200)`）的那一刻**（无须等到网络层物理刷新，状态码在代理语义上即已提交）：

![编码 Agent 本地路由三架构语义责任与 HTTP 200/529 协议提交边界](/diagrams/2026-12-20-lightweight-llm-routing.svg)

### 边界左侧（状态码未提交）：有界 529 策略与三权分离

**最危险的反模式，是把所有上游报错一律包成 `529` 并宣称「透明容灾」**。下表以 [RFC 9209](https://www.rfc-editor.org/rfc/rfc9209.html) 的代理错误推荐状态为参考基线，再单独标注本文建议的 Anthropic `529` 兼容策略（合成时须附带路由器独立生成的 `request_id` 与内部故障日志，绝不冒充上游供应商 ID）：

| 状态码提交前的故障情形 | 建议 HTTP 状态（参考 RFC 9209，含本文策略） | 是否允许合成 `529`？ | 关键理由与风险边界 |
| --- | :---: | :---: | --- |
| 本地模型池耗尽 / 已知无可用实例 | `503` | **推荐** | 最贴合「容量暂时不可用」语义 |
| 本地端口 `ECONNREFUSED`（请求未送达） | `502` | **按策略可选** | 本地引擎离线时可避免传输错直接阻断回退链 |
| 拨号 / TLS 握手超时（请求未送达） | `504` | **按策略可选** | 确认未发出业务载荷且属瞬态不可达时可用 |
| 请求已送达后的上游 OOM 断连 / TTFB 超时 | `502` / `504` | **高度谨慎** | **未收响应头不等于上游未执行或未计费**；RFC 9110 §9.2.2 明确要求代理**不得自动重试**非幂等请求 |
| DNS 解析失败 / TLS 证书校验失败 | `502` | **禁止** | 属配置错或信任链失败，不可伪装过载 |
| **路由器自身缺上游密钥文件 / 本地配置错** | **`500`** | **默认禁止** | 确定性配置缺陷伪装 `529` 会引发无效重试并污染监控；且须注意 **`500` 本身仍可能被客户端重试或换模，数据出境限制必须由路由层独立策略强制执行，而非寄望状态码** |
| 入站鉴权无效 / 出境策略拒绝 | `401` / `403` | **严禁** | 须立即 fail-closed 阻断 |
| 上游已返回 `400`/`401`/`403`/`413`/`429` | 原样透传 | **严禁** | 保留原错误体，供客户端识别 beta 降级与限流/鉴权语义 |
| 上游返回 `502`/`503`/`504` 或 `200` + HTML 登录页 | 保留 / 拒为 `502` | **默认不改写** | 仅按需将上游 HTML 错误页规整 JSON；`200`+HTML 属协议错配，须在提交前截停为 `502` |
| 调用方取消请求 | 传播取消 | **禁止** | 取消上游上下文，无需制造响应 |

同时必须破除对 `x-should-retry: false` 的常见误解：支持该头的 SDK 可直接据此抑制重试，但应用层是否立即切换 `fallbackModel`、中止本轮或触发更高层恢复属于独立决策，**并无跨版本立即换模的契约保证**。稳健的做法是分离三项控制权：**重试权**归客户端（防双层重试放大风暴）、**换模权**归编码 Agent（唯有 Agent 掌握上下文窗口与工具能力）、**熔断权**归路由器（对确定离线端口实施短期熔断与有限探测）。

### 边界右侧（HTTP 200 已提交）：不可逆流式区间的唯一透明法则

一旦下游状态码落定为 `200 text/event-stream`，流中过载只能以 SSE `event: error` 帧传出（HTTP 仍为 `200`；SDK 层不自动重试流中错误，应用层是否按已完成块重新请求由客户端决定）。此时透明路由器必须守住四条底线：

1. **上游发来完整 `event: error`**：收到后立即原样转发。
2. **工具参数 `input_json_delta` 半截崩溃或读超时**：取消上游并立即中止下游响应。在 HTTP/2 下应发送 `RST_STREAM` 而不影响同连接其他流（RFC 9113）；在 HTTP/1.1 下断开连接对分块传输（chunked）可暴露不完整分帧（RFC 9112 §8），而无长度的 close-delimited 响应则可能静默截断，须由客户端应用层识别。
3. **绝对禁止合成 `tool_result`、伪造 `message_stop` 或私自切去备用模型续接字节**：半截工具参数可能是非法 JSON，`tool_result` 语义归属工具执行方，已完成工具调用可能存在不可逆副作用，新模型的消息 ID、内容块索引与思考签名亦无法拼接；即便想由代理补发一帧 SSE `event: error`，缺乏完整 SSE 帧边界解析也极易拼坏未结束的 `data:` 行。
4. **坦承纯字节代理的完整性盲区**：若上游在正常生成中途闭合 HTTP 200 却漏发 `message_stop`，纯字节代理无法察觉（合法错误流本就会以 `event: error` 结束而无 `message_stop`），完整性终裁必须留在客户端 SSE 状态机。

---

## 四、来自极简参考实现的实证切面

我们在混跑云端旗舰模型与原生 `/v1/messages` 本地引擎的工作站场景中，沉淀过一套零依赖参考实现：核心收敛在 **466 行纯 Go 标准库单文件**（**0 第三方依赖**），在 `http.MaxBytesReader` 上限内仅窥视顶层 `model` 字段做前缀路由，经 `httputil.ReverseProxy`（`FlushInterval: -1`）无损透传原始消息体与 SSE 流；监听面锁死在 `127.0.0.1`，入站常量时间鉴权 fail-closed，出站先清旧鉴权头再按上游热加载独立密钥文件，并对本地回环上游显式关闭代理环境继承以做纵深防御，同时聚合 `/v1/models`。配套进程内 `httptest` 套件（10 组子测试，零外网、零真实密钥）覆盖了多前缀分流、跨上游密钥隔离、非法鉴权拒绝、请求体字节保真、模型聚合与死上游合成 `529 overloaded_error` 载荷等行为。

这套切面同样暴露出两项须诚实交代的未闭合边界：第一，初版实现曾将「本地上游密钥缺失」与拨号断连一并映射为 `529`，该问题在协议审视中已被标为**待收紧的架构修正项**——确定性配置缺失应改返 `500` 告警，并由独立出境策略阻断本地敏感流量意外落入云端回退链；第二，进程内测试证明的是字节保真与 `529` 线缆格式，尚未替代面向真实客户端版本的端到端故障注入矩阵。

---

## 五、给工程团队的四步选型决策与开放问题

1. **同协议优先透传，跨协议才谈翻译**：先盘点主力 Agent 与云/本地引擎是否均已原生支持 `/v1/messages`（或 `/v1/responses`），同协议场景优先走透明分流或双轨网关的透传模式，把协议翻译锁在窄通道内。
2. **凭据与日志先行收敛**：将真实密钥移出 Agent 运行环境并交给回环或沙盒外凭据代理，强制入站鉴权、出站剥离重注与数据出境策略，生产默认禁止落盘原始请求与响应体。
3. **以 HTTP 200 提交线划清故障权责并做实机注入**：提交前仅对明确本地离线/容量故障按策略转译 `529`、保留 `400`/`401`/`413`/`429` 原错误体，提交后只透传或中止流；上线前针对固定客户端版本跑通六组故障注入对照（原始 `502`/`503`/`504`、省略与携带 `x-should-retry: false` 的 `529`、`200` 后首帧即 `error`、工具参数半截断流、正常关流缺失 `message_stop`，以及连续两轮主模型不可用下的缓存与计费开销）。
4. **保留重型网关的真实领地**：多租户虚拟 Key 分账、异构协议桥接或集中内容级 DLP 仍应交由重型网关（优先依赖面与内存更可控的 Go/Rust 实现或双轨透传通道），并纳入锁版本、验摘要与最小权限隔离的发布纪律。

站在 2026 年底，两道开放问题仍在演进：一是 OpenAI Responses API 与 Anthropic Messages API 双极并存下，本地路由应走向「按协议分端口的零改写双透传」还是极薄条件分流（如 `shunt`）；二是本地故障信号能否从非标准的 Anthropic `529` 沉淀为跨厂商共享的结构化重试/换模协议头。无论答案如何演进，基本判断已经足够清晰：**能按模型分流，就不要轻易重写消息；路由器可以选择上游，可以在响应提交前表达故障，但无法撤回已经交付的生成过程。**

---

### 参考资料与工程观察

- **2026 重型网关供应链与安全通告**：BerriAI 3·24 事故说明（[docs.litellm.ai, 2026-03-24](https://docs.litellm.ai/blog/security-update-march-2026)）、[Issue #24512](https://github.com/BerriAI/litellm/issues/24512)、[OSV MAL-2026-2144（含 PYSEC-2026-2 别名）](https://api.osv.dev/v1/vulns/MAL-2026-2144)；第三方安全复盘（[Snyk](https://snyk.io/blog/poisoned-security-scanner-backdooring-litellm/)、[Wiz](https://www.wiz.io/blog/threes-a-crowd-teampcp-trojanizes-litellm-in-continuation-of-campaign)、[FutureSearch Checker](https://futuresearch.ai/tools/litellm-checker/)、[StepSecurity](https://www.stepsecurity.io/blog/litellm-credential-stealer-hidden-in-pypi-wheel)、[@karpathy, 2026-03-24](https://x.com/karpathy/status/2036487306585268612)）；10·21 投毒与攻击链（[BerriAI Incident](https://docs.litellm.ai/blog/security-incident-oct-21-2026)、[Attack Chain](https://docs.litellm.ai/blog/security-incident-oct-21-2026-attack-chain)、[Post-Oct Changes](https://docs.litellm.ai/blog/security-changes-after-oct-21-2026)、[Wiz](https://www.wiz.io/blog/litellm-compromised-steals-credentials)、[Socket 11-day Timeline](https://socket.dev/blog/litellm-attack-timeline)、[Datadog Security Labs](https://securitylabs.datadoghq.com/articles/litellm-compromised-pypi-docker/)、[@AnzalAbidi, 2026-10-22](https://x.com/AnzalAbidi/status/2113201944869347713)）；12·18 五项代理漏洞通告索引（[BerriAI Security Advisories](https://github.com/BerriAI/litellm/security/advisories)、[GHSA-6g5v-v6mm-qqfv](https://github.com/BerriAI/litellm/security/advisories/GHSA-6g5v-v6mm-qqfv)、[Vero Security, 2026-12-18](https://www.vero.security/blog/litellm-api-key-to-rce-on-every-coding-agent)）。
- **协议演进税、缓存击穿与实测基准**：LiteLLM 翻译与缓存记录（[Issue #22398](https://github.com/BerriAI/litellm/issues/22398)、[Issue #18243](https://github.com/BerriAI/litellm/issues/18243)、[PR #25913](https://github.com/BerriAI/litellm/pull/25913)、[#42152](https://github.com/BerriAI/litellm/issues/42152)、[Bedrock Prompt Caching Incident, 2026-07-13](https://docs.litellm.ai/blog/bedrock-invoke-prompt-caching-incident)、[Server-side Auto Mode, 2026-09-21](https://docs.litellm.ai/blog/claude-code-server-side-auto-mode)、[Beta Headers Doc](https://docs.litellm.ai/docs/tutorials/claude_code_beta_headers)、[v1.114.0 Release Notes, 2026-12-16](https://docs.litellm.ai/release_notes/v1.114.0/v1-114-0)）；Rust 化与多网关基准（[LiteLLM Rust Migration](https://docs.litellm.ai/rust-migration)、[Rust `/v1/messages` Path, 2026-12-07](https://docs.litellm.ai/blog/rust-messages-native-gateway)、[Supported Endpoints](https://docs.litellm.ai/docs/supported_endpoints)、[ENTERPILOT Reproducible Benchmark, 2026-12-14](https://github.com/ENTERPILOT/ai-gateway-reproducible-benchmark)、[Bifrost Benchmarking](https://docs.getbifrost.ai/benchmarking/getting-started)、[TensorZero Repo](https://github.com/tensorzero/tensorzero)、[musistudio/claude-code-router](https://github.com/musistudio/claude-code-router)、[shunt Comparison](https://shunt.sh/getting-started/comparison/)、[claude-proxy crate](https://crates.io/crates/claude-proxy)）；X 工程观察（[@stretchcloud, 2026-12-13](https://x.com/stretchcloud/status/2132088395132526756)、[@ClaudeCodeLog, 2026-12-14](https://x.com/ClaudeCodeLog/status/2132569146609070149)、[@gheware_rajesh, 2026-11-14](https://x.com/gheware_rajesh/status/2121478239159758903)、[@johnnygreco, 2026-04-02](https://x.com/johnnygreco/status/2039749538437550344)）。
- **本地推理原生 Messages API 与 KV 缓存**：[vLLM PR #27882](https://github.com/vllm-project/vllm/pull/27882)（2025-11-01）；[llama.cpp PR #17570](https://github.com/ggml-org/llama.cpp/pull/17570)（2025-11-28）、[PR #18551](https://github.com/ggml-org/llama.cpp/pull/18551)（2026-01-06）、[ggml-org Blog](https://huggingface.co/blog/ggml-org/anthropic-messages-api-in-llamacpp)（2026-01-19）；[Ollama PR #13600](https://github.com/ollama/ollama/pull/13600)（2026-01-09）与 [Anthropic Compatibility Docs](https://docs.ollama.com/api/anthropic-compatibility)；[LM Studio 0.4.1 Blog](https://lmstudio.ai/blog/claudecode)（2026-01-30）；[SGLang PR #18630](https://github.com/sgl-project/sglang/pull/18630)（2026-02-21）；[mlx-lm PR #2040](https://github.com/ml-explore/mlx-lm/pull/2040) 与 [SERVER_V2.md](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/SERVER_V2.md)（2026-11-24）；本地对接与缓存观察（[@Kanojiyaaakash1, 2026-12-11](https://x.com/Kanojiyaaakash1/status/2131329672516685901)、[@xiangxiang103, 2026-12-20](https://x.com/xiangxiang103/status/2134563382590312882)、[@sudoingX, 2026-02-21](https://x.com/sudoingX/status/2025266203670061528)、[@rapidmlx, 2026-08-26](https://x.com/rapidmlx/status/2092473322143682981)、[@XBToshi, 2026-12-06](https://x.com/XBToshi/status/2129619407894987025)）。
- **凭据隔离、静默换模与协议/RFC 规范**：Anthropic [Agent Containment Best Practices](https://support.claude.com/en/articles/17316105-agent-containment-best-practices-sandboxing-private-beta)（2026-12-16）；[@simonw, 2026-11-17](https://x.com/simonw/status/2122500317187330279)；[@WanTouAi, 2026-12-16](https://x.com/WanTouAi/status/2133021991590576190)；[1mb-dev/shim](https://github.com/1mb-dev/shim)；[ansg191/claude-auth-proxy](https://github.com/ansg191/claude-auth-proxy)；模型漂移观察（[@not_sacke, 2026-12-14](https://x.com/not_sacke/status/2132513323996311614)、[@emollick, 2026-12-05](https://x.com/emollick/status/2129268121307414610)、[@aarunbhardwaj, 2026-12-06](https://x.com/aarunbhardwaj/status/2129425801762517120)）；Anthropic & Claude Code 协议与版本文档（[API Errors](https://platform.claude.com/docs/en/api/errors)、[Streaming](https://platform.claude.com/docs/en/build-with-claude/streaming)、[Handle Errors](https://platform.claude.com/docs/en/api/handle-errors)、[Claude Code Errors](https://code.claude.com/docs/en/errors)、[Model Config](https://code.claude.com/docs/en/model-config)、[LLM Gateway Protocol](https://code.claude.com/docs/en/llm-gateway-protocol)、[Changelog](https://code.claude.com/docs/en/changelog)、[@waldekm, 2026-12-11](https://x.com/waldekm/status/2131340724159250663)、[@Vijayd6yt, 2026-12-13](https://x.com/Vijayd6yt/status/2132026959215665221)、[@tidyowl, 2026-10-24](https://x.com/tidyowl/status/2114049833417789538)）；底层标准与语言文档（[RFC 8259](https://www.rfc-editor.org/rfc/rfc8259.html)、[RFC 9209](https://www.rfc-editor.org/rfc/rfc9209.html)、[RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html)、[RFC 9112](https://www.rfc-editor.org/rfc/rfc9112.html)、[RFC 9113](https://www.rfc-editor.org/rfc/rfc9113.html)、[IANA HTTP Status Codes](https://www.iana.org/assignments/http-status-codes/http-status-codes.xhtml)、[Go `net/http`](https://pkg.go.dev/net/http)、[Go `encoding/json`](https://pkg.go.dev/encoding/json)、[Go ReverseProxy Source](https://go.dev/src/net/http/httputil/reverseproxy.go)、[Rust `std::net`](https://doc.rust-lang.org/std/net/index.html)）。

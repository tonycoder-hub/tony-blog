---
title: "我拔掉了网线，看看 Agent 会不会把同一件事干两遍"
published: 2026-12-25
description: "Agent 收到超时报错，但上游数据库其实已经扣完钱了。用真实 TCP RST、SQLite WAL 账本与 OS SIGKILL 进程强杀搭出 3×3 故障注入实验，实测 180 轮：为什么『重试时现造 uuid4()』在提交后丢包与落盘前 kill -9 下 100% 重复扣款（全矩阵 66.67%），以及写前意图账本 + 确定性幂等键的闭环修法。"
tags: ["Agent工程", "分布式系统", "幂等性", "故障注入"]
series: "AI 时代的方法与验证"
featured: true
source: "original"
ogImage: "/og/agent-idempotency-lab.png"
---

> **工程实录 · 基于零依赖洁净室故障注入实验仓（[`labs/agent-idempotency-lab/`](https://github.com/tonycoder-hub/tony-blog/tree/main/labs/agent-idempotency-lab)，真实本机回环 TCP `SO_LINGER` RST + SQLite WAL 事务 + 真实 `os.kill(SIGKILL)` 子进程强杀，180 轮实跑回执 `results.csv` / `summary.json`）拆解。全公开纯技术实验，单条命令即可复现。**

只要你的 Agent 跨过了「只读问答」这条线，开始接上真正的**写工具**——扣费、发邮件、建工单、改配置、合 PR、调外部 Webhook——你迟早会撞见分布式系统里最经典、却在 AI 框架里最容易被低估的幽灵：

> **Agent 工具调用报错 `ConnectionResetError / Timeout`，模型很贴心地说「刚刚网络抖了一下，我帮你重试一次」——结果账本里已经扣了两遍。**

很多工程团队在给 Agent 工具加保护时，会下意识在 Tool Wrapper 里顺手塞一行：

```python
headers["Idempotency-Key"] = f"req-{uuid.uuid4().hex}"
```

代码评审扫一眼：“嗯，带了 `Idempotency-Key`，幂等有了，LGTM。”

**可只要你真拔一次网线、或者在收到 `HTTP 200` 的那一毫秒把 Agent 进程 `kill -9` 掉，就会发现这行代码在最危险的两个故障点上形同虚设——重复执行率照样是 `100%`。**

为了把这件事从口头警告变成可复核的硬数据，我用 Python 标准库搭了一套完全不依赖外部服务的三层故障实验台（`Agent Worker 子进程 ──TCP──▶ FaultProxy ──TCP──▶ SQLite WAL LedgerServer`），按 **3 个真实断链时点 × 3 种常见重试/幂等策略 × 每格 20 轮**，实打实跑完了 **180 轮真实故障注入**（`180/180` 全部通过故障注入验真，`invalid_trials = 0`，总耗时 `10.69 s`）。

![Agent 看到的都是超时或崩溃，账本里却是两种结局（3 × 3 实测热力矩阵）](/diagrams/agent-idempotency-heatmap.svg)

---

## 一、为什么客户端视角永远分不清「没做到」还是「做完了」？

实验里每笔虚拟业务单固定扣款 **`100` 单位**，账本服务端开启 SQLite `WAL + synchronous=FULL`，并把三类线上最常见的真实故障精确注入在第一轮写入路径上（第二轮恢复连通或由守护进程拉起新 Worker，模拟真实网络闪断与容器 OOM/重启）：

| 故障点 | 物理注入方式 | 上游 SQLite 真实状态 | Agent 视角看到的现象 |
| --- | --- | --- | --- |
| **F1 · `pre_commit_drop`** | `FaultProxy` 收完请求字节，在转发给上游前直接向客户端发 TCP `RST`（`SO_LINGER(1,0)`） | **未收到请求（`0` 行）** | `ConnectionResetError` |
| **F2 · `post_commit_drop`** | 请求正常抵达上游、SQLite 完成 `COMMIT` 并回出完整 `HTTP 200` 后，`FaultProxy` 吞掉回包并向客户端发 TCP `RST` | **已落盘提交（`1` 行，已扣 `100`）** | 一模一样的 `ConnectionResetError` |
| **F3 · `post_resp_agent_sigkill`** | 上游提交并返回完整 `HTTP 200`，Agent 子进程**刚收到回包、还没写完本地检查点**，直接收到真实 OS `SIGKILL` 强杀，随后新进程接管续跑 | **已落盘提交（`1` 行，已扣 `100`）** | 进程崩溃重启，本地无完成记录 |

**分布式系统最残酷的不对称性就在 F1 与 F2 之间**：网络层只告诉你“没拿到回执”，永远不可能告诉你“对方到底做没做”。而在 Agent 场景里，**F3 甚至比传统微服务更常见**——模型上下文压缩、长任务超预算被杀、容器驱逐、甚至人在看到卡住后随手重启会话，都会把一个已经执行完外部副作用、但尚未写入 Agent 记忆的工具调用打回「未完成态」。

---

## 二、180 轮真实压测回执：为什么「每次新 UUID」等价于裸奔

全部数据直接取自本机执行生成的 `summary.json`（每格 `N = 20` 轮，每策略 `60` 轮，共 `180/180` 轮通过故障验真：F1/F2 的 `120/120` 轮客户端实测均收到 `ConnectionResetError`，F3 的 `60/60` 轮均经 `returncode == -SIGKILL` 验真；`POST`/`GET` 次数全部由代理层在真实 TCP 线缆侧统计；**整轮耗时 `trial_ms`** 包含子进程启停、首次请求、固定 `10 ms` 重试退避与恢复对账）：

| 故障点 | 策略 | 实测轮数 | 漏扣 (`0×`) | 精确一次 (`1×`) | **重复扣款 (`≥2×`)** | 重复率 | 多扣单位 | 线缆实测 `POST` / `GET` | 整轮耗时 `p50 / p95` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **F1 · 提交前断网** | S1 · 裸重试 | 20 | 0 | 20 | 0 | `0%` | `0` | `2.0 / 0.0` | `49.8 / 54.9 ms` |
| **F1 · 提交前断网** | S2 · 每次新 UUID | 20 | 0 | 20 | 0 | `0%` | `0` | `2.0 / 0.0` | `51.4 / 55.9 ms` |
| **F1 · 提交前断网** | S3 · 业务键 + 对账 | 20 | 0 | 20 | 0 | `0%` | `0` | `2.0 / 1.0` | `51.1 / 53.4 ms` |
| **F2 · 提交后丢回包** | S1 · 裸重试 | 20 | 0 | 0 | **20** | **`100%`** | **`+2,000`** | `2.0 / 0.0` | `53.3 / 56.8 ms` |
| **F2 · 提交后丢回包** | S2 · 每次新 UUID | 20 | 0 | 0 | **20** | **`100%`** | **`+2,000`** | `2.0 / 0.0` | `55.9 / 63.0 ms` |
| **F2 · 提交后丢回包** | S3 · 业务键 + 对账 | 20 | 0 | **20** | **0** | **`0%`** | **`0`** | **`1.0 / 1.0`** | **`37.4 / 39.7 ms`** |
| **F3 · 落盘前 `SIGKILL`** | S1 · 裸重试 | 20 | 0 | 0 | **20** | **`100%`** | **`+2,000`** | `2.0 / 0.0` | `71.5 / 79.5 ms` |
| **F3 · 落盘前 `SIGKILL`** | S2 · 每次新 UUID | 20 | 0 | 0 | **20** | **`100%`** | **`+2,000`** | `2.0 / 0.0` | `68.9 / 72.8 ms` |
| **F3 · 落盘前 `SIGKILL`** | S3 · 业务键 + 对账 | 20 | 0 | **20** | **0** | **`0%`** | **`0`** | **`1.0 / 1.0`** | **`66.2 / 72.4 ms`** |

三个最直接的工程事实：

1. **S2（重试/重启时现造 `uuid4()`）在 F2 与 F3 上与 S1 裸重试 100% 等价**：两套策略在 60 轮里都打出了 **`40 / 60`（`66.67%`）重复扣款**、各自白白多扣 **`+4,000` 单位**。在 AI Agent 里这个反模式极其隐蔽——即便工程师把 UUID 生成挪到了 `for attempt` 外面，一旦进程在 F3 被杀、或者大模型自己发起第二次 Tool Call 重新拼参数，新生成的随机 UUID 照样会绕过上游的幂等表。
2. **S3 把全矩阵重复率压到 `0 / 60`（`0%`），且在 F2/F3 下整轮耗时反而更短**：
   - 在 F1 下，S3 只比 S1 多了一次只读 `GET /v1/charges` 确认（`p50` 仅增加 `1.22 ms`），确认未提交后再携带同一业务幂等键重试 `POST`，精确扣款 1 次；
   - 在 F2 和 F3 下，S3 在 40/40 轮中全部通过只读对账直接命中上游已提交记录（并严格核对单笔记录数、金额与幂等键指纹），**连第二次 `POST` 写事务和重试退避等待都一并省掉了**（`POST = 1.0`），F2 整轮 `p50` 从 `53.3 ms` 降到 `37.4 ms`（含跳过 `10 ms` 重试退避与二次提交），F3 整轮 `p50` 从 `71.5 ms` 降到 `66.2 ms`。
3. **只靠 `GET` 对账够不够？不够，必须叠加服务端 `UNIQUE` 幂等键做双保险**：本实验里的本地 SQLite 读写强一致，所以 `GET` 对账在 F2/F3 全部一次命中；但在真实生产环境里，上游常常存在**主从同步延迟（Read-after-Write Lag）**、或者根本没有可靠的按单查询接口。如果只靠先 `GET` 再 `POST`，主从延迟 200ms 照样会放行第二次写入——真正兜底的，是「**客户端写前固化确定性业务键 + 服务端在写事务内用 `UNIQUE` 索引原子判重**」。

---

## 三、生产 Agent 写工具的三件套底线（直接可落盘）

给任何带外部副作用的 Agent Tool 接上写权限前，把下面三条焊死在代码层，而不是写在 System Prompt 里祈祷模型自觉遵守：

### 底线 1：幂等键必须从「业务意图」确定性派生，绝不让模型或重试函数现造 UUID

```python
# ❌ 反模式：放进重试循环、Tool 内部或让 LLM 自己填随机 request_id
idem_key = f"req-{uuid.uuid4().hex}"

# ✅ 正确做法：由稳定的业务主键 + 动作版本确定性派生，跨越重试与进程崩溃不变
idem_key = f"charge:{order_id}:v1"
```

如果同一个动作允许在不同业务轮次合法执行多次（例如每日例行巡检发报），就用**业务周期键**（如 `digest:2026-12-25:daily`）而不是随机串。

### 底线 2：发网络请求之前，先把 `IN_FLIGHT` 意图和幂等键 `fsync` 落盘（Write-Ahead Intent）

顺序绝不能反过来：

```text
1. 本地 WAL 写入 (order_id, idem_key, state='IN_FLIGHT')  ── 先落盘
2. 发起外部写请求 POST /v1/charge (Idempotency-Key: idem_key)
3. 收到 200 后更新本地 state='COMMITTED' + charge_id
   └─ 若在第 2/3 步之间超时或 SIGKILL 重启：
      恢复逻辑看到 IN_FLIGHT → 先只读对账 GET → 若仍未确认，强制复用同一 idem_key 重试
```

这套顺序把「未知态」显式留在了本地状态机里。哪怕进程在任何一行代码被 `kill -9`，重启后的新进程一查本地 WAL，立刻知道这笔单子曾经发出过、键是什么，绝不会当成新任务重来一遍。

### 底线 3：服务端与对账侧双双校验载荷指纹，冲突一律 Fail-Closed 返 `409 / CONFLICT`

在 `test_idempotency_lab.py` 的单测（`test_05` 与 `test_07`）里我们同时锁死了两个线上高危边界：如果同一个 `Idempotency-Key` 第一次扣 `100`，第二次却带着 `amount = 250` 重放或恢复进来，**无论是服务端写事务（`BEGIN IMMEDIATE` 内校验，不一致即 `ROLLBACK` 返 `HTTP 409 Conflict`），还是客户端本地 WAL 与上游 `GET` 对账逻辑，都必须校验 `(order_id, amount, idempotency_key)` 与记录唯一性**，绝不能只看见 `order_id` 存在就静默返成功。否则 Agent 改了参数重试却拿到旧成功回执，会产生比重复扣款更隐蔽的账实不一致。

```sql
-- 服务端写事务内原子判重（SQLite / Postgres 同理）
BEGIN IMMEDIATE;
-- 1. 查 idempotency_keys WHERE idempotency_key = ?
-- 2. 若已存在：校验 (order_id, amount) 指纹；不一致 -> 409 Conflict；一致 -> 200 replayed
-- 3. 若不存在：同事务 INSERT charges + INSERT idempotency_keys
COMMIT;
```

---

## 四、这套结论在什么条件下会失效？（边界清单）

工程文章必须把前提写透。以下三种真实场景里，单靠上面的「确定性幂等键 + 对账」并不能直接解决全部问题，需要补额外机制：

1. **上游第三方 API 压根不支持 `Idempotency-Key`（例如大量老式 Webhook、SMTP 发信、某些 IM 发消息接口）**：这时无法做到数学意义的 Exactly-Once，只能退化为「**写前落 `IN_FLIGHT` 意图 + 禁止对不确定超时自动重试（At-Most-Once）+ 人工或异步对账台账**」——宁可停下来问人，也绝不盲目重试发两遍邮件。
2. **多并发 Worker 同时抢同一笔业务单（非单进程串行恢复）**：本文实验测试的是单 Worker 断网/崩溃后恢复；如果编排器允许两个并发 Agent 实例同时处理同一个 `order_id`，本地 SQLite 意图锁挡不住跨机并发，必须在控制面或共享存储层加**租约锁（Lease / Fencing Token）**，依然以服务端 `UNIQUE` 约束作最终防线。
3. **长尾幂等键过期窗口（TTL Expiry）**：多数生产网关只保留 24 小时或 7 天的幂等键记录。若一个 Agent 长周期任务暂停一周后再恢复重放旧键，服务端可能已经清表——因此本地恢复对账（先 `GET` 查业务真实状态）和超时熔断必须与幂等键 TTL 配套设计。

---

## 五、一键复现你的第一手证据

整套实验仓按 MIT 协议开源在 👉 **[`labs/agent-idempotency-lab/`（GitHub 源码与 180 轮原始回执）](https://github.com/tonycoder-hub/tony-blog/tree/main/labs/agent-idempotency-lab)**，**零第三方依赖**，只需要 macOS / Linux（POSIX，因 F3 依赖真实 OS `SIGKILL`）与 Python 3.9+：

```bash
git clone https://github.com/tonycoder-hub/tony-blog.git && cd tony-blog

# 1. 跑全套 7 项自动化单测（真实 TCP RST、OS SIGKILL、HTTP 409 与对账防冲突、零端口泄漏）
python3 -m unittest discover -s labs/agent-idempotency-lab -p 'test_*.py' -v

# 2. 实跑 3×3×20 = 180 轮真实故障注入，重生成 results.csv、summary.json 与 SVG 热力图
python3 labs/agent-idempotency-lab/run_benchmark.py
```

---

> 挑一个你们线上真能产生副作用的 Agent 工具，问问负责它的人：如果上游提交成功但回包丢了，或者 Worker 在落盘前被 `kill -9`，重启之后它凭什么知道那件事已经干过了？

---

**同系列实测导航（AI 推理与 Agent 工程 · 5 篇零依赖实验仓）**
1. [#1 自建 GPU 还是买 API：2027 盈亏平衡线](/posts/2026-12-23-gpu-vs-api-tco-breakeven-2027/)（[在线交互计算器](/tools/gpu-vs-api-tco.html)）
2. [#2 模型请求超时了，钱还在烧吗？四层真实 TCP 取消传播实测](/posts/2026-12-23-llm-timeout-cancel-propagation-lab/)
3. [#3 三个模型一致同意，为什么还是错了？异构盲审共因失效实验](/posts/2026-12-26-three-models-agreed-still-wrong-lab/)
4. **#4 我拔掉了网线，看看 Agent 会不会把同一件事干两遍**（本篇）
5. [#5 模型换版不翻车：LLM 上线的最小回归门禁与一票回滚判据](/posts/2026-12-26-llm-upgrade-regression-gate-lab/)

---
title: "模型请求超时了，钱还在烧吗？我搭了一套四层链路做端到端断连实验"
published: 2026-12-23
description: "客户端 1 秒超时自动重试 2 次（共 3 次请求），推理引擎却同时扛着 3 个早已没人要的孤儿 Decode 槽位把 900 个 Token 全吐完。用真实 TCP 环回四层实验仓，实测六种线上架构的隐性算力黑洞与全链路取消传播修法。"
tags: ["推理基础设施", "高并发网关", "取消传播", "成本治理"]
series: "芯片、网络与底层穿透"
featured: true
source: "original"
ogImage: "/og/cancel-propagation-lab.png"
---

> **工程实录 · 基于洁净室四层真实 TCP/HTTP/1.1 环回实验仓（`cancel-propagation-lab`，30 次真实压测回执 `results.csv` / `summary.json`）实证拆解。零 mock 假数据、零私有系统信息，单条命令即可在本机 100% 复现。**

做过模型网关和推理服务的工程师，迟早会撞见一个极其诡异的线上现象：

客户端监控显示 P99 突然抖动，超时率只有区区 `5%`，**可同一时间推理集群的 GPU KV-Cache 占用率却像雪崩一样直奔 100%，账单上的输出 Token 数量比业务实际成功收到的多出一大截**。

很多团队排查半天会去调 Batch Size、加卡、调大客户端超时时间，却忽略了一个在传统短连接微服务里不痛不痒、但在大模型推理里极度致命的底层问题：**客户端挂断连接之后，上游推理引擎究竟还在继续白吐多少 Token？**

传统 RPC 一次查询耗时 20ms，客户端断连后服务端把剩下 10ms 跑完无伤大雅；但 LLM 的一次长生成动辄耗时 5–30 秒，且整个 Decode 期间死死占着珍贵的显存 KV 槽位与 HBM 访存带宽。只要中间任何一跳把客户端的 TCP `FIN/RST` 吞掉了，上游推理机就会勤勤恳恳地为幽灵请求跑完全程——**如果客户端恰好还配了「超时自动重试 2 次」，一次超时就会瞬间在 GPU 上种出 3 个并发孤儿解码槽位。**

为了把这件事从「体感猜测」变成「可量化物证」，我用 Python 3.11+ 标准库 `asyncio` 搭了一套**纯真实 TCP 环回四层实验链路**（`Client → ReverseProxy → ApiGateway → InferenceServer`，每跳独立 TCP Socket、关闭 Nagle、完全依赖真实内核 `FIN/RST` 与写错误触发取消，绝不走内存共享标志位），连跑 6 种常见线上架构 × 每组 5 次真实压测，拿到了下面这组极其刺眼的对照数据。

![六种线上架构在客户端超时后的孤儿 Token 燃烧与并发 KV 槽位放大实测](/diagrams/cancel-propagation-waste.svg)

---

## 一、实验拓扑与实测基线

四层真实链路模拟的是生产环境最标准的模型接入拓扑：

```text
Client (timeout=1.0s)
  ──TCP──▶ ReverseProxy (模拟 Nginx / Envoy)
             ──TCP──▶ ApiGateway (模拟 Go / Python 业务网关)
                        ──TCP──▶ InferenceServer (模拟 vLLM / SGLang，记录每 Token 精确单调时钟与 KV 槽位)
```

为了兼顾真实性与可复现速度，全部 30 轮实验固定同一组确定性负载基线：
- **Prefill 耗时**：`250 ms`（模拟首 Token 延迟 TTFT）
- **目标生成长度**：`300 tokens`，稳态 Decode 速率 **`100 tok/s`**（完整响应需 `3.25 s`）
- **客户端读超时**：`1.00 s`（超时瞬间强制 `close()` TCP 连接；此时正常情况下刚吐到第 **`74` 个 Token**，还剩 **`226` 个 Token** 未生成）
- **重试组退避**：`50 ms`（模拟超时后自动重试至总共 `3` 次尝试）

---

## 二、六种架构 30 轮真实压测回执

全部数字直接取自本机实际执行的 `summary.json`（总 wall-time `96.18 s`，单组 5 次均值与 P95 高度收敛）：

| 场景编号与架构模式 | 尝试次数 | 推理机实吐总 Token | 客户端断连后**孤儿白烧 Token** | 剩余 Token 燃烧率 | 断连到停产延迟 (`abort_latency`) | 峰值并发 KV 槽位 | 相比理想态（S5）总 Token 放大 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **S1 · `non_streaming_buffered`**（`stream=false` 整包返回） | 1 | `300.0` | **`226.0`**（前 74 也未送达） | **`100.0%`** | `2,252.6 ms` | `1` | **`3.97×`** |
| **S2 · `proxy_ignore_abort`**（反代 `proxy_ignore_client_abort on`） | 1 | `300.0` | **`226.0`** | **`100.0%`** | `2,252.4 ms` | `1` | **`3.97×`** |
| **S3 · `gateway_detached_ctx`**（网关用 `context.Background()` 脱离下游） | 1 | `300.0` | **`226.0`** | **`100.0%`** | `2,251.5 ms` | `1` | **`3.97×`** |
| **S4 · `retry_storm_3x_orphan`**（客户端超时重试 2 次 × S3 断链网关） | **3** | **`900.0`** | **`678.0`** | **`100.0%`** | `2,251.7 ms` | **`3`** | **`11.90×`** |
| **S5 · `e2e_cancel_propagated`**（四层全链路取消传播） | 1 | **`75.6`** | **`1.6`**（中位 `2`，最大 `2`） | **`0.70%`** | **`7.11 ms`**（检测 `0.62 ms`） | `1` | **`1.00×`**（基线） |
| **S6 · `e2e_cancel_with_retry`**（同样重试 2 次 × S5 全链路取消） | **3** | **`225.8`** | **`3.8`**（最大 `5`） | **`0.56%`** | **`3.94 ms`**（检测 `0.81 ms`） | **`1`** | **`2.99×`** |

### 这张表里最扎心的四个结论

1. **只要链路上断掉任何一跳，前面所有层的努力全部归零**：S1（非流式）、S2（反代吞断连）、S3（网关脱离 Context）在数据上几乎完全等价——孤儿燃烧率全部是 **`100.0%`**，剩余 `226` 个 Token 一个不少全烧光，耗时 `2.25 秒` 直到整条推理自然结束才释放 KV 槽位。其中 S1 最惨：连超时前已经算完的 `74` 个 Token 都没来得及吐给客户端（`delivered_before_timeout = 0`），用户白等 1 秒什么都没看见，服务端却足足烧满了 `300` 个 Token。
2. **「断链取消 + 自动重试」是推理集群显存雪崩的隐形加速器（S4）**：当客户端在 `1.0s` 超时后连续重试 `2` 次（共 3 次尝试）打在 S3 网关上时，第 1 次和第 2 次早已无人认领的请求仍在推理机上全速跑 Decode；第 3 次请求进来时，单个用户瞬间同时霸占 **`3` 个并发 KV 槽位**（峰值显存并发 `3×`），累计消耗 `9.75` 个 KV-slot-seconds，总生成 Token 达到 **`900`**——相比单次正确取消（S5）放大 **`11.9×`**（其中叠加了重试倍数与取消失效两重放大）。在线上，只要晚高峰尾延迟稍微越过客户端超时线，这个正反馈环会在 10 秒内把整个集群的 KV 显存打满，引发全站级联超时。
3. **打通全链路取消传播后，固定重试次数不变也能砍掉 `99.3%–99.4%` 的孤儿燃烧（S5 & S6）**：
   - **单次超时对照（S5 vs S3）**：在本次本机环回实验中，推理端从检测到 TCP `FIN`（均值 `0.62 ms`）到彻底中止解码并释放 KV 槽位仅耗时 **`7.11 ms`**，残留孤儿 Token 从 `226.0` 暴跌至 **`1.6`**（降幅 **`99.29%`**），总 Token 消耗下降 **`74.80%`**。
   - **固定 3 次尝试（重试 2 次）对照（S6 vs S4，剥离重试因素后的纯取消收益）**：即便客户端依然超时重试 2 次（共 3 次请求，同样收到 `222` 个有效 Token），每次断连都在均值 `3.94 ms` 内中止上一次推理并归还 KV 槽位，**峰值并发 KV 槽位死死压在 `1`（而非 `3`）**，总生成 Token 减少 **`74.91%`**（`900.0 → 225.8`），孤儿 Token 下降 **`99.44%`**（`678.0 → 3.8`），总 KV 槽位占用秒数直降 **`69.13%`**（孤儿槽位秒数降 **`99.83%`**）。
   - *口径边界*：`7.11 ms` / `3.94 ms` 为本机环回 TCP 实验测得的协议层中止耗时；跨机房公网与真实 GPU 调度器的物理中止延迟通常在几十到上百毫秒级，但仍比放任 5–30 秒长解码跑完低 1–2 个数量级。
4. **很多 API 计费账单对这类浪费是「隐身」的**：在公有云 API 侧，若你走 `stream=false`（S1）或者中间网关没把取消透传到供应商（S2/S3），供应商已经生成完的全部输出 Token 照样计费；在自建 vLLM/SGLang 侧，即便业务日志里记的是 `HTTP 499 / timeout`，显存与 GPU 算力照样实打实被吃光了。

---

## 三、生产四层链路逐跳排雷清单（直接可抄代码）

线上 90% 的取消链断裂，都栽在下面这四处极其不起眼的默认配置或惯性写法里：

### 跳点 1：客户端与协议层 — 除非极短输出，禁止在长生成链路用 `stream=false`
非流式模式下，服务端在 `target_tokens` 全算完前根本不往 Socket 写字节；如果不主动挂载异步读端 `EOF` 监听，内核收到客户端 `FIN` 后应用层完全无感知（S1）。长响应一律走 SSE 流式传输，就算前端业务需要整包 JSON，也应由贴近客户端的 BFF 层接收流式拼装，同时把超时取消透传给上游。

### 跳点 2：反向代理层（Nginx / Envoy）— 查清这两个开关
Nginx 里最常见的雷是“为了防止客户端断连导致日志报 499”而手顺加了一句 `proxy_ignore_client_abort on`，或者没关流式缓冲：

```nginx
location /v1/chat/completions {
    proxy_pass http://llm_gateway;
    proxy_http_version 1.1;
    proxy_set_header Connection "";

    # 关键 #1：必须为 off，客户端断开时立刻关闭上游连接，绝不替它继续读完
    proxy_ignore_client_abort off;
    # 关键 #2：关闭响应缓冲与 gzip 攒包，确保每个 SSE chunk 立刻刷出
    proxy_buffering off;
    proxy_cache off;
    gzip off;
    chunked_transfer_encoding on;
    # 关键 #3：调大读超时，避免误杀长思维链或长 Prefill 首包
    proxy_read_timeout 300s;
}
```

### 跳点 3：API 网关层（Go / Python）— 严禁 `context.Background()` 脱离请求生命周期
这是线上最隐蔽的坑（S3）：为了做异步审计、流式落库或统一超时控制，工程师经常把上游请求绑在新建的 `context.Background()` 上，结果下游 `r.Context()` 都已经 `Done()` 了，协程还在后台把整条 SSE 读到 `[DONE]`。

```go
// ❌ 反模式：脱离下游 r.Context()，客户端超时后上游依然把 300 Token 吐完
func badHandler(w http.ResponseWriter, r *http.Request) {
    upCtx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
    defer cancel()
    req, _ := http.NewRequestWithContext(upCtx, http.MethodPost, upstreamURL, r.Body)
    // ... 哪怕客户端 1 秒就断开，这个 goroutine 也会继续拉完整个流
}

// ✅ 正确做法：上游 Context 严格派生自 r.Context()；透传请求头与状态码；用 bufio.Reader 避免 Scanner 64KB 行上限陷阱；写/刷失败立刻 cancel()
func goodHandler(w http.ResponseWriter, r *http.Request) {
    upCtx, cancel := context.WithTimeout(r.Context(), 60*time.Second)
    defer cancel()

    req, err := http.NewRequestWithContext(upCtx, http.MethodPost, upstreamURL, r.Body)
    if err != nil {
        http.Error(w, "bad upstream request", http.StatusInternalServerError)
        return
    }
    req.Header.Set("Content-Type", "application/json")
    req.Header.Set("Accept", "text/event-stream")
    if auth := r.Header.Get("Authorization"); auth != "" {
        req.Header.Set("Authorization", auth)
    }

    resp, err := httpClient.Do(req)
    if err != nil {
        if r.Context().Err() == nil {
            http.Error(w, "upstream unavailable", http.StatusBadGateway)
        }
        return
    }
    defer resp.Body.Close()

    if resp.StatusCode != http.StatusOK {
        if ct := resp.Header.Get("Content-Type"); ct != "" {
            w.Header().Set("Content-Type", ct)
        }
        w.WriteHeader(resp.StatusCode)
        _, _ = io.Copy(w, resp.Body)
        return
    }

    w.Header().Set("Content-Type", "text/event-stream")
    w.Header().Set("Cache-Control", "no-cache")
    w.Header().Set("X-Accel-Buffering", "no")
    w.WriteHeader(http.StatusOK)

    rc := http.NewResponseController(w)
    reader := bufio.NewReaderSize(resp.Body, 32*1024)
    for {
        line, readErr := reader.ReadBytes('\n')
        if len(line) > 0 {
            if _, err := w.Write(line); err != nil {
                cancel() // 立刻打断上游连接，通知推理引擎释放 KV 槽位
                return
            }
            if err := rc.Flush(); err != nil {
                cancel()
                return
            }
        }
        if readErr != nil {
            if !errors.Is(readErr, io.EOF) {
                cancel()
            }
            return
        }
    }
}
```

Python FastAPI / Starlette 网关有两个高频真坑必须避开：① 切勿在 `StreamingResponse` 生成器**外部**写 `async with httpx_client.stream(...)`（函数一返回连接就被提前关闭，正确做法是用 `client.send(req, stream=True)` 并在生成器内部 `try ... finally: await upstream_resp.aclose()` 同时定期检查 `await request.is_disconnected()`）；② 避免在流式路由外层挂 Starlette `BaseHTTPMiddleware`（会破坏或延迟下游断连取消传播，应改用纯 ASGI Middleware）。

### 跳点 4：推理引擎层 — 确保 `EOF` 侦听与 `abort_request()` 真正联动
在本次实验仓 `inference_mock.py` 里，我们专门加了独立的读端 `watch_reader_disconnect(reader)` 协程并行监视 Peer `FIN`（而不仅仅靠 `writer.drain()` 撞上 `BrokenPipeError`）：因为 TCP 内核发送缓冲区往往有几十到几百 KB，小体量 SSE chunk 写进内核缓冲区时 `write()` 仍会成功返回，直到对端发回 `RST` 才报错。**并行盯住读端 `EOF` 把本机实验的断连检测压到了 `0.62 ms`，让模拟 Prefill 也能被立即中断；而在真实 vLLM（`AsyncLLM.abort` / `AsyncLLMEngine.abort`）与 SGLang（`TokenizerManager.abort_request`）中，更早收到断连信号意味着：请求若仍在排队期（Waiting Queue）可直接零算力退队，若已进入推理则可在下一个 Chunked-Prefill 分块或 Decode Step 边界立即驱逐并归还 KV 块（已下发到 GPU 的单步 CUDA Kernel 本身不可中途抢占）。**

---

## 四、一键复现你的第一手证据

整套实验仓已按 MIT 协议开源在 👉 **[`labs/cancel-propagation-lab/`（GitHub 源码与原始压测回执）](https://github.com/tonycoder-hub/tony-blog/tree/main/labs/cancel-propagation-lab)**，**零第三方依赖**，只需要 Python 3.9+：

```bash
git clone https://github.com/tonycoder-hub/tony-blog.git && cd tony-blog

# 1. 运行自动化单元测试（验证真实断连、零端口泄漏与 <150ms 取消SLA）
python3 -m unittest discover -s labs/cancel-propagation-lab -p 'test_*.py' -v

# 2. 跑完 6 场景 × 5 轮真实环回压测，生成 results.csv、summary.json 与 SVG 图表
python3 labs/cancel-propagation-lab/run_benchmark.py
```

**怎么顺手查一下你们自家线上网关有没有中招？** 不需要改生产代码，挑一条测试环境的流式接口：发一个要求生成 500 字的请求，用 `curl -N --max-time 1` 在 1 秒时强制掐断，同时去推理引擎日志（或上游网关计费审计里）看这一条 `request_id` 的 `completion_tokens` 与结束时间戳——如果 1 秒就掐断了，后台日志里结束时间却在 5 秒后、吐满了 500 字，那你的集群里大概率已经埋着一座 S2/S3/S4 隐形算力黑洞。

---

> 用 `curl --max-time 1` 测完你们自家网关后，如果你发现超时 1 秒但服务端还在多跑好几秒、或者在某层代理上怎么都透传不下去，把排查现象发我，我挺好奇卡在哪一跳。

---

**同系列实测导航（AI 推理与 Agent 工程 · 5 篇零依赖实验仓）**
1. [#1 自建 GPU 还是买 API：2027 盈亏平衡线](/posts/2026-12-23-gpu-vs-api-tco-breakeven-2027/)（[在线交互计算器](/tools/gpu-vs-api-tco.html)）
2. **#2 模型请求超时了，钱还在烧吗？四层真实 TCP 取消传播实测**（本篇）
3. [#3 三个模型一致同意，为什么还是错了？异构盲审共因失效实验](/posts/2026-12-26-three-models-agreed-still-wrong-lab/)
4. [#4 我拔掉了网线，看看 Agent 会不会把同一件事干两遍](/posts/2026-12-25-agent-pull-the-plug-idempotency-lab/)
5. [#5 模型换版不翻车：LLM 上线的最小回归门禁与一票回滚判据](/posts/2026-12-26-llm-upgrade-regression-gate-lab/)

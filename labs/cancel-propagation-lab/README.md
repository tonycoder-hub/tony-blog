# LLM Timeout & End-to-End Cancellation Propagation Lab

> Clean-room, zero-dependency Python (`asyncio`, stdlib only) benchmark proving over **real loopback TCP sockets & HTTP/1.1 SSE streams** how many orphan decode tokens and GPU KV-cache slot-seconds get burned after a client hits a read timeout—and how full end-to-end cancellation propagation fixes it.
>
> 零第三方依赖、纯真实本机回环 TCP + HTTP/1.1 SSE 流式压测实验：用真实 socket FIN/RST 传播实测客户端超时断开后 6 种常见生产架构的 **孤儿 Token 燃烧量**、**并发 KV Slot 放大倍数** 与 **中止延迟（Abort Latency）**。

## Architecture (Real 3-Hop Loopback TCP)

Every request traverses three genuinely separate `127.0.0.1` ephemeral TCP connections (`TCP_NODELAY=1`, real HTTP/1.1 `Transfer-Encoding: chunked` SSE or `Content-Length` JSON). **Zero shared in-memory cancel flags** exist between client and inference server—cancellation must physically propagate hop-by-hop via TCP FIN/RST:

```text
Client ──(TCP #1)──▶ ReverseProxy ──(TCP #2)──▶ ApiGateway ──(TCP #3)──▶ InferenceServer
         HTTP/1.1     (Nginx/Envoy)              (Go/FastAPI)             (vLLM/SGLang)
```

## Quickstart (1-Command Reproduction)

Requires only Python 3.9+ (tested on Python 3.9.6 & Python 3.13.18, zero `pip install`):

```bash
# 1. Run automated verification suite (10 tests: real TCP cancel, KV slots, zero port leaks)
python3 -m unittest -v test_cancel_lab.py

# 2. Run all 6 scenarios × 5 trials (30 real TCP trials, ~96s)
#    Writes results.csv, summary.json, and ../../public/diagrams/cancel-propagation-waste.svg
python3 run_benchmark.py
```

Custom workload parameters are supported via CLI flags:

```bash
python3 run_benchmark.py \
  --trials 5 \
  --prefill-ms 250 \
  --target-tokens 300 \
  --decode-tok-per-sec 100 \
  --client-timeout-s 1.0 \
  --retry-backoff-ms 50
```

## Verified Benchmark Results (Real Executed Measurements)

Workload: `prefill = 250 ms`, `target_tokens = 300` @ `100 tok/s` (`3.25 s` full decode), `client_timeout = 1.0 s`, `retry_backoff = 50 ms`, `N = 5` trials per scenario (`96.18 s` wall time):

| ID | Scenario | Attempts | Gen Tok (mean) | Delivered | Orphan Tok (mean) | Orphan Burn % | Peak KV Slots | Abort Latency (mean) | Total KV Slot-s | Amplification (vs S5) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **S1** | `non_streaming_buffered` | 1 | 300.0 | **0.0** | **226.0** | **100.0%** | `1×` | 2,252.6 ms | 3.25 s | 3.97× |
| **S2** | `proxy_ignore_abort` | 1 | 300.0 | 74.0 | **226.0** | **100.0%** | `1×` | 2,252.4 ms | 3.25 s | 3.97× |
| **S3** | `gateway_detached_ctx` | 1 | 300.0 | 74.0 | **226.0** | **100.0%** | `1×` | 2,251.5 ms | 3.25 s | 3.97× |
| **S4** | `retry_storm_3x_orphan` | 3 | **900.0** | 222.0 | **678.0** | **100.0%** | **`3×`** | 2,251.7 ms | **9.75 s** | **11.90×** |
| **S5** | `e2e_cancel_propagated` | 1 | **75.6** | 74.0 | **1.6** | **0.7%** | **`1×`** | **7.1 ms** | **1.01 s** | **1.00×** |
| **S6** | `e2e_cancel_with_retry` | 3 | **225.8** | 222.0 | **3.8** | **0.6%** | **`1×`** | **3.9 ms** | **3.01 s** | **2.99×** |

Key takeaways directly from [`summary.json`](./summary.json):

- **S5 vs S3 (single timed-out request):** End-to-end TCP cancellation aborts GPU decode in **7.1 ms** (disconnect observed in **0.62 ms**), cutting orphan tokens by **99.29%** (`226.0 → 1.6`) and total GPU tokens by **74.80%** (`300.0 → 75.6`).
- **S4 vs S6 (3-attempt timeout + retry storm):** Without cancellation, retries stack into **`3×` concurrent KV slots** for one user (`900.0` total tokens, `678.0` orphan tokens, `9.75` KV slot-seconds). With E2E cancellation (S6), **Peak KV Slots stays at `1×`**, total GPU tokens drop **74.91%** (`900.0 → 225.8`), orphan tokens drop **99.44%** (`678.0 → 3.8`), and orphan KV slot-seconds drop **99.83%** (`6.7551s → 0.0118s`).

## Mapping Lab Scenarios to Real Production Stacks

Cancellation is an **AND-chain**: if *any* single hop breaks propagation, `~100%` of remaining tokens are burned.

| Scenario | Broken / Fixed Layer | Real Production Equivalent & Fix |
|---|---|---|
| **S1** `non_streaming_buffered` | Endpoint protocol (`stream=false`) | Non-streaming JSON endpoints buffer the full completion until the final HTTP write. **Fix:** Use `stream=true` (SSE) internally even if your edge aggregates chunks, and bind cancellation to client EOF. |
| **S2** `proxy_ignore_abort` | Reverse Proxy (Nginx / Envoy / ALB) | Nginx `proxy_ignore_client_abort on;` or response buffering keeps draining upstream after the client closes TCP. **Fix:** Set `proxy_ignore_client_abort off;`, `proxy_buffering off;`, and `proxy_cache off;` on LLM streaming locations. |
| **S3** `gateway_detached_ctx` | API Gateway (Go / Python / Node) | Go handler calls `http.NewRequestWithContext(context.Background(), ...)` (or FastAPI spawns an uncancelled background task for logging/billing). **Fix:** Propagate `r.Context()` in Go or watch `await request.is_disconnected()` in FastAPI and close the upstream HTTP client stream immediately. |
| **S4** `retry_storm_3x_orphan` | Client Retry × Broken Gateway | SDK auto-retries (`max_retries=2`) when `timeout < full_generation_time` against S3 amplify one user into `3×` concurrent GPU KV slots and `3×` orphan tokens. |
| **S5 / S6** `e2e_cancel_*` | Full Stack (Proxy + Gateway + Engine) | Client FIN → Proxy closes upstream → Gateway cancels request context & closes upstream → **vLLM** (`raw_request.is_disconnected()` → `engine.abort(request_id)`) / **SGLang** (`abort_request`) immediately evicts the sequence before the next decode step and frees KV-cache blocks. |

### Production Configuration Checklist

**1. Nginx (`proxy_ignore_client_abort off` + unbuffered SSE)**
```nginx
location /v1/chat/completions {
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_buffering off;
    proxy_cache off;
    proxy_ignore_client_abort off;   # Critical: close upstream TCP on client FIN!
    chunked_transfer_encoding on;
    proxy_pass http://llm_gateway;
}
```

**2. Go API Gateway (`r.Context()`, never `context.Background()`)**
```go
// GOOD: upstream HTTP request cancels the instant Proxy closes downstream TCP.
upReq, err := http.NewRequestWithContext(r.Context(), http.MethodPost, engineURL, body)
```

**3. Python FastAPI / Starlette Gateway (`request.is_disconnected()`)**
```python
async def stream_proxy(request: Request, upstream_resp: httpx.Response):
    try:
        async for chunk in upstream_resp.aiter_bytes():
            if await request.is_disconnected():
                break
            yield chunk
    finally:
        await upstream_resp.aclose()  # Critical: sends TCP FIN to vLLM/SGLang!
```

**4. vLLM / SGLang Inference Engine**
- **vLLM OpenAI API Server**: Monitors `await raw_request.is_disconnected()` on streaming requests and triggers `engine_client.abort(request_id)` to evict the sequence from continuous batching and reclaim paged KV-cache blocks on the next scheduler step.
- **SGLang**: Detects closed streaming client sockets (or explicit `/abort_request`) and frees radix-attention KV slots immediately.

## Files in This Lab

- `http_wire.py` — Minimal stdlib HTTP/1.1 framing, chunked SSE codec, `TCP_NODELAY`, and real TCP EOF watcher.
- `inference_mock.py` — Real TCP/HTTP/1.1 streaming & non-streaming inference server tracking `kv_slots_active`, `peak_kv_slots`, per-token monotonic timestamps, `abort_reason`, and disconnect detection.
- `proxy_gateway.py` — Real 3-hop `ReverseProxy`, `ApiGateway`, `PipelineStack`, and HTTP/1.1 timeout client.
- `run_benchmark.py` — Runs S1–S6 × 5 trials, writes `results.csv`, `summary.json`, and invokes `render_chart.py`.
- `render_chart.py` — Generates `../../public/diagrams/cancel-propagation-waste.svg` (`960×540`) directly from `summary.json`.
- `test_cancel_lab.py` — 10-test `unittest` suite verifying cancel behavior, orphan accounting invariants, and zero port/KV-slot leaks.

## License

MIT — see [`LICENSE`](./LICENSE).

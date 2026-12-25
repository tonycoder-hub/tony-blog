# Agent "Pull-the-Plug" Idempotency & Crash-Recovery Lab

> Clean-room, zero-dependency Python 3.9+ (POSIX: macOS / Linux for `SIGKILL` fault F3) lab proving over **real loopback TCP RST (`SO_LINGER`)**, **real SQLite WAL transactions**, and **real OS `SIGKILL` subprocess crashes** why naive retries and per-attempt `uuid4()` idempotency keys double-execute side effects — and how Write-Ahead Intent + deterministic business keys + fail-closed reconciliation achieve **0% duplicate execution across all 180 tested single-worker fault trials** (with concurrency/TTL/non-idempotent API boundaries documented in the companion article).

## Quickstart (Zero Dependencies)

```bash
git clone https://github.com/tonycoder-hub/tony-blog.git && cd tony-blog

# 1. Run all 7 unit tests (real TCP RST, SQLite WAL, OS SIGKILL, HTTP 409 & reconcile conflict, zero port leaks)
python3 -m unittest discover -s labs/agent-idempotency-lab -p 'test_*.py' -v

# 2. Execute full 3x3 matrix x 20 trials = 180 real executions (~12-20s)
#    Writes results.csv, summary.json, and public/diagrams/agent-idempotency-heatmap.svg
python3 labs/agent-idempotency-lab/run_benchmark.py
```

## Fault Points × Strategies Matrix

| Fault Point | Physical Mechanism | What the Agent Sees |
|---|---|---|
| **F1 · `pre_commit_drop`** | Proxy sends TCP RST before forwarding request to ledger | `ConnectionResetError` / timeout |
| **F2 · `post_commit_drop`** | Ledger commits SQLite WAL row + sends HTTP 200; proxy drops wire with TCP RST | Identical `ConnectionResetError`! |
| **F3 · `post_resp_agent_sigkill`** | Ledger commits & returns HTTP 200; Agent subprocess receives real OS `SIGKILL` before saving local state | Supervisor restarts worker from incomplete state |

| Strategy | Implementation | Outcome on F1 / F2 / F3 |
|---|---|---|
| **S1 · `naive_retry`** | No idempotency key; retry on error/restart | F1: 1× · **F2: 2×** · **F3: 2×** |
| **S2 · `per_attempt_uuid`** | Fresh `uuid4()` generated inside retry/restart handler | F1: 1× · **F2: 2×** · **F3: 2×** |
| **S3 · `business_key_reconcile`** | Write-Ahead Intent (`IN_FLIGHT`) + deterministic `charge:{order_id}:v1` + `GET` reconciliation before retry | **F1: 1× · F2: 1× · F3: 1× (0% duplicate)** |

## License

MIT — see [`LICENSE`](./LICENSE).

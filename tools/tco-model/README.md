# 2027 GPU Self-Hosting vs API TCO Break-Even Model

> Clean-room, zero-dependency Python 3.9+ TCO engine & scenario suite accompanying the blog post:
> [自建 GPU 还是买 API：把峰谷、高可用、长上下文和人头算进去后，2027 盈亏平衡线翻了 30 倍](https://blog.tonyaeth.top/posts/2026-12-23-gpu-vs-api-tco-breakeven-2027/)
> and the [Interactive Single-Page Calculator](https://blog.tonyaeth.top/tools/gpu-vs-api-tco.html).

## Quickstart

```bash
# Run all 17 deterministic unit tests (monotonicity, discrete stepping, KV decay, never-break-even)
python3 -m unittest discover -s tools/tco-model -p 'test_*.py' -v

# Re-generate scenarios JSON and static SVG chart
python3 tools/tco-model/tco_model.py --write-scenarios tools/tco-model/tco_scenarios.json
python3 tools/tco-model/render_breakeven_svg.py
```

## Files

- `tco_model.py` — Pure stdlib mathematical TCO model with diurnal peak-to-average sizing, `N+1` HA redundancy, long-context KV-cache throughput attenuation, prefix-cache pricing scissors, and exact sustained break-even solver.
- `test_tco_model.py` — 17 unit tests verifying numerical invariants and edge cases.
- `tco_scenarios.json` — Deterministic scenario outputs and curve points consumed by the SVG renderer.
- `render_breakeven_svg.py` — Generates `public/diagrams/gpu-vs-api-breakeven.svg` (`960×520`).

## License

MIT — see [`LICENSE`](./LICENSE).

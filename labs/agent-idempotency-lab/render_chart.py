"""Generate publication-grade 960x540 editorial heatmap SVG from summary.json."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Tuple
from xml.sax.saxutils import escape

FAULTS = [
    ("F1", "F1 · Pre-Commit Drop", "TCP RST before server commits"),
    ("F2", "F2 · Post-Commit Drop", "SQLite committed, resp dropped"),
    ("F3", "F3 · Post-Resp SIGKILL", "HTTP 200 received, worker killed"),
]

STRATEGIES = [
    ("S1", "S1 · Naive Retry", "No idempotency key"),
    ("S2", "S2 · Per-Attempt UUID", "Fresh uuid4() on retry/restart"),
    ("S3", "S3 · Business Key + Reconcile", "WAL intent + UNIQUE key + GET check"),
]


def _cell_style(dup_pct: float, exact_pct: float) -> Tuple[str, str, str, str]:
    if dup_pct >= 50.0:
        return "#FEF2F2", "#FCA5A5", "#991B1B", "#DC2626"  # red: duplicate debit catastrophe
    if exact_pct >= 99.9:
        return "#ECFDF5", "#6EE7B7", "#065F46", "#059669"  # green: 100% exactly-once
    return "#FFFBEB", "#FCD34D", "#92400E", "#D97706"      # amber: partial


def render_svg(summary: Dict[str, Any], output_path: Path) -> None:
    cfg = summary["config"]
    cells = {(c["fault_id"], c["strategy_id"]): c for c in summary["cells"]}
    totals = summary["totals"]

    W, H = 960, 540
    left_w = 244
    top_y = 148
    col_w = 222
    row_h = 94
    gap = 12

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="Agent Pull-the-Plug Idempotency Fault Matrix">',
        "  <defs>",
        "    <style>",
        '      .sans { font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Segoe UI", Roboto, sans-serif; }',
        '      .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }',
        "    </style>",
        "  </defs>",
        f'  <rect x="0" y="0" width="{W}" height="{H}" fill="#FAF9F6"/>',
        f'  <rect x="14" y="12" width="{W - 28}" height="{H - 24}" rx="12" fill="#FFFFFF" stroke="#E5E1D8" stroke-width="1"/>',
        '  <text x="32" y="44" class="sans" font-size="16.8" font-weight="700" fill="#18181B">'
        "Agent 看到的都是超时/崩溃，账本却是两种结局（3×3 实测矩阵）</text>",
        f'  <text x="32" y="66" class="sans" font-size="11.2" fill="#52525B">'
        f'Real loopback TCP RST + SQLite WAL + OS SIGKILL · {cfg["amount_per_order"]} units/order · '
        f'N={cfg["trials_per_cell"]} trials/cell ({cfg["valid_trials"]}/{cfg["total_trials"]} verified)</text>',
    ]

    # Legend pills (right-aligned, generous separation from title)
    lx = 640
    for fill, stroke, txt_c, label in (
        ("#ECFDF5", "#6EE7B7", "#065F46", "100% 精确扣款 1 次"),
        ("#FEF2F2", "#FCA5A5", "#991B1B", "100% 重复扣款 (2×)"),
    ):
        lines.append(f'  <rect x="{lx}" y="28" width="140" height="24" rx="12" fill="{fill}" stroke="{stroke}"/>')
        lines.append(f'  <text x="{lx + 70}" y="44" text-anchor="middle" class="sans" font-size="10.8" font-weight="600" fill="{txt_c}">{label}</text>')
        lx += 150

    # Column headers
    for ci, (sid, stitle, ssub) in enumerate(STRATEGIES):
        cx = left_w + ci * (col_w + gap)
        lines.append(f'  <rect x="{cx}" y="86" width="{col_w}" height="48" rx="8" fill="#F4F2EC" stroke="#E5E1D8"/>')
        lines.append(f'  <text x="{cx + col_w / 2:.1f}" y="106" text-anchor="middle" class="sans" font-size="12.5" font-weight="700" fill="#18181B">{escape(stitle)}</text>')
        lines.append(f'  <text x="{cx + col_w / 2:.1f}" y="123" text-anchor="middle" class="sans" font-size="10.2" fill="#52525B">{escape(ssub)}</text>')

    # Rows + heatmap cells
    for ri, (fid, ftitle, fsub) in enumerate(FAULTS):
        ry = top_y + ri * (row_h + gap)
        lines.append(f'  <rect x="28" y="{ry}" width="{left_w - 38}" height="{row_h}" rx="8" fill="#F8F7F4" stroke="#E5E1D8"/>')
        lines.append(f'  <text x="40" y="{ry + 35}" class="sans" font-size="12.2" font-weight="700" fill="#18181B">{escape(ftitle)}</text>')
        lines.append(f'  <text x="40" y="{ry + 54}" class="sans" font-size="9.8" fill="#52525B">{escape(fsub)}</text>')
        hint = "Server never saw req" if fid == "F1" else ("Wire died AFTER commit" if fid == "F2" else "Worker SIGKILL'd pre-save")
        lines.append(f'  <text x="40" y="{ry + 72}" class="mono" font-size="9.2" fill="#71717A">{escape(hint)}</text>')

        for ci, (sid, _, _) in enumerate(STRATEGIES):
            c = cells[(fid, sid)]
            cx = left_w + ci * (col_w + gap)
            bg, bd, fg, accent = _cell_style(float(c["duplicate_rate_pct"]), float(c["exact_once_rate_pct"]))
            lines.append(f'  <rect x="{cx}" y="{ry}" width="{col_w}" height="{row_h}" rx="9" fill="{bg}" stroke="{bd}" stroke-width="1.4"/>')

            if float(c["duplicate_rate_pct"]) > 0:
                headline = f'重复扣款 {c["duplicate_rate_pct"]:.0f}%'
                badge = f'avg {c["avg_charges"]:.2f}×  (+{c["overcharged_units"]} units)'
            else:
                headline = f'精确一次 {c["exact_once_rate_pct"]:.0f}%'
                badge = f'avg {c["avg_charges"]:.2f}×  (0 overcharge)'

            dist = f'0:{c["count_zero"]}  1:{c["count_once"]}  ≥2:{c["count_dup"]}'
            extra = f'p50 {c["trial_ms_p50"]:.1f}ms · POST {c["avg_post_calls"]:.1f} · GET {c["avg_get_calls"]:.1f}'

            lines.append(f'  <text x="{cx + col_w / 2:.1f}" y="{ry + 28}" text-anchor="middle" class="sans" font-size="14.5" font-weight="700" fill="{fg}">{escape(headline)}</text>')
            lines.append(f'  <text x="{cx + col_w / 2:.1f}" y="{ry + 49}" text-anchor="middle" class="mono" font-size="11" font-weight="600" fill="{accent}">{escape(badge)}</text>')
            lines.append(f'  <text x="{cx + col_w / 2:.1f}" y="{ry + 67}" text-anchor="middle" class="mono" font-size="10" fill="#3F3F46">charges [{escape(dist)}]</text>')
            lines.append(f'  <text x="{cx + col_w / 2:.1f}" y="{ry + 83}" text-anchor="middle" class="mono" font-size="9.3" fill="#71717A">{escape(extra)}</text>')

    # Bottom takeaway banner
    by = top_y + 3 * (row_h + gap) + 6
    lines.append(f'  <rect x="28" y="{by}" width="{W - 56}" height="56" rx="9" fill="#18181B"/>')
    s1_dup = totals["by_strategy"]["S1"]["duplicate_trials"]
    s2_dup = totals["by_strategy"]["S2"]["duplicate_trials"]
    s3_dup = totals["by_strategy"]["S3"]["duplicate_trials"]
    s1_over = totals["by_strategy"]["S1"]["overcharged_units"]
    s2_over = totals["by_strategy"]["S2"]["overcharged_units"]
    s3_over = totals["by_strategy"]["S3"]["overcharged_units"]
    s1_n = totals["by_strategy"]["S1"]["trials"]
    s2_n = totals["by_strategy"]["S2"]["trials"]
    s3_n = totals["by_strategy"]["S3"]["trials"]
    lines.append(
        f'  <text x="{W / 2:.0f}" y="{by + 23}" text-anchor="middle" class="sans" font-size="12.2" font-weight="700" fill="#FAF9F6">'
        f'实测总账：S1 裸重试 {s1_dup}/{s1_n} 笔重复 (+{s1_over}) · S2 每次新 UUID {s2_dup}/{s2_n} 笔重复 (+{s2_over}) · S3 业务键+对账 {s3_dup}/{s3_n} 重复 (+{s3_over})</text>'
    )
    lines.append(
        f'  <text x="{W / 2:.0f}" y="{by + 43}" text-anchor="middle" class="sans" font-size="10.8" fill="#D4D4D8">'
        f'结论：在重试函数或 Agent 进程重启时现造 uuid4() 与裸重试完全等价；唯一防线是「写前落意图 + 确定性业务幂等键 + 恢复先对账」。</text>'
    )
    lines.append("</svg>")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Render agent-idempotency-heatmap.svg from summary.json")
    ap.add_argument("--summary", type=Path, default=Path(__file__).resolve().parent / "summary.json")
    ap.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "public" / "diagrams" / "agent-idempotency-heatmap.svg",
    )
    args = ap.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    render_svg(summary, args.output)
    print(f"Rendered SVG heatmap -> {args.output}")


if __name__ == "__main__":
    main()

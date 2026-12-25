"""Generate publication-grade 960x540 static SVG chart from summary.json."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape


SCENARIO_DISPLAY: dict[str, tuple[str, str]] = {
    "S1": ("S1  Non-Streaming Buffered", "stream=false · 0 tok delivered"),
    "S2": ("S2  Proxy Ignore Abort", "Nginx proxy_ignore_client_abort on"),
    "S3": ("S3  Gateway Detached Ctx", "Go context.Background() leak"),
    "S4": ("S4  Retry Storm (3× Orphan)", "3 attempts × S3 detached ctx"),
    "S5": ("S5  E2E Cancel Propagated", "FIN → Proxy → GW → Engine"),
    "S6": ("S6  E2E Cancel + 3× Retry", "3 attempts × S5 full cancel"),
}


def _fmt_ms(ms: float) -> str:
    if ms >= 1000.0:
        return f"{ms:,.0f} ms"
    if ms >= 100.0:
        return f"{ms:.0f} ms"
    return f"{ms:.1f} ms"


def _fmt_tok(val: float) -> str:
    if abs(val - round(val)) < 0.05:
        return f"{int(round(val))}"
    return f"{val:.1f}"


def render_svg(summary: dict[str, Any], output_path: Path) -> None:
    """Render a crisp 960x540 editorial horizontal stacked bar SVG directly from summary.json."""
    cfg = summary["config"]
    scenarios: list[dict[str, Any]] = summary["scenarios"]
    comparisons: dict[str, Any] = summary.get("comparisons", {})

    width, height = 960, 540
    plot_x = 256.0
    plot_w = 432.0
    max_tokens_data = max(float(s["tokens_generated_mean"]) for s in scenarios)
    # Choose a crisp x-axis ceiling with breathing room for end-of-bar labels.
    x_scale_max = max(1080.0, ((int(max_tokens_data) // 200) + 2) * 200.0)
    px_per_tok = plot_w / x_scale_max

    row_y0 = 142.0
    row_pitch = 51.0
    bar_h = 24.0

    # Subtitle built directly from executed benchmark config.
    full_s = (cfg["prefill_ms"] / 1000.0) + (cfg["target_tokens"] / cfg["decode_tok_per_sec"])
    subtitle = (
        f"Real loopback TCP (Client → Proxy → Gateway → Engine) · "
        f"Prefill {cfg['prefill_ms']:.0f}ms + {cfg['target_tokens']} tok @ "
        f"{cfg['decode_tok_per_sec']:.0f} tok/s ({full_s:.2f}s full) · "
        f"Timeout {cfg['client_timeout_s']:.1f}s · N={cfg['trials_per_scenario']} trials"
    )

    lines: list[str] = []
    lines.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="LLM Request Timeout and End-to-End Cancellation Propagation Token Waste">'
    )
    lines.append("  <defs>")
    lines.append("    <style>")
    lines.append(
        '      .sans { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }'
    )
    lines.append(
        '      .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }'
    )
    lines.append("    </style>")
    lines.append("  </defs>")

    # Background & outer card
    lines.append(f'  <rect x="0" y="0" width="{width}" height="{height}" fill="#FAFBFD"/>')
    lines.append(
        f'  <rect x="14" y="12" width="{width - 28}" height="{height - 24}" rx="12" '
        f'fill="#FFFFFF" stroke="#E2E8F0" stroke-width="1"/>'
    )

    # Header
    lines.append(
        '  <text x="30" y="42" class="sans" font-size="18.5" font-weight="700" fill="#0F172A">'
        "LLM Timeout &amp; End-to-End Cancellation Propagation: GPU Token Waste</text>"
    )
    lines.append(
        f'  <text x="30" y="62" class="sans" font-size="11.5" fill="#475569">{escape(subtitle)}</text>'
    )

    # Legend strip
    legend_y = 84
    legend_items = [
        ("#0F766E", "Delivered before timeout"),
        ("#D97706", "Buffered pre-timeout (0 delivered)"),
        ("#DC2626", "Orphan burned (after client hung up)"),
    ]
    lx = 30
    for color, label in legend_items:
        lines.append(
            f'  <rect x="{lx}" y="{legend_y - 9}" width="11" height="11" rx="2.5" fill="{color}"/>'
        )
        lines.append(
            f'  <text x="{lx + 16}" y="{legend_y}" class="sans" font-size="11.5" '
            f'font-weight="500" fill="#334155">{escape(label)}</text>'
        )
        lx += 205 if "Buffered" not in label else 235

    # Column headers
    header_y = 118
    lines.append(
        f'  <line x1="28" y1="101" x2="{width - 28}" y2="101" stroke="#F1F5F9" stroke-width="1"/>'
    )
    lines.append(
        f'  <text x="30" y="{header_y}" class="sans" font-size="10.5" font-weight="700" '
        f'letter-spacing="0.05em" fill="#64748B">SCENARIO / ARCHITECTURE</text>'
    )
    lines.append(
        f'  <text x="{plot_x:.0f}" y="{header_y}" class="sans" font-size="10.5" font-weight="700" '
        f'letter-spacing="0.05em" fill="#64748B">GPU DECODE TOKENS GENERATED (MEAN PER TRIAL)</text>'
    )
    lines.append(
        f'  <text x="767" y="{header_y}" text-anchor="middle" class="sans" font-size="10.5" '
        f'font-weight="700" letter-spacing="0.05em" fill="#64748B">PEAK KV SLOTS</text>'
    )
    lines.append(
        f'  <text x="881" y="{header_y}" text-anchor="middle" class="sans" font-size="10.5" '
        f'font-weight="700" letter-spacing="0.05em" fill="#64748B">ABORT LATENCY</text>'
    )

    # Vertical gridlines & X-axis ticks
    grid_top = 128.0
    grid_bottom = row_y0 + len(scenarios) * row_pitch - 6.0
    tick_step = 200
    tick_val = 0
    while tick_val <= 1000:
        tx = plot_x + tick_val * px_per_tok
        stroke = "#CBD5E1" if tick_val == 0 else "#E2E8F0"
        dash = "" if tick_val == 0 else ' stroke-dasharray="3 3"'
        lines.append(
            f'  <line x1="{tx:.1f}" y1="{grid_top:.1f}" x2="{tx:.1f}" y2="{grid_bottom:.1f}" '
            f'stroke="{stroke}" stroke-width="1"{dash}/>'
        )
        lines.append(
            f'  <text x="{tx:.1f}" y="{grid_bottom + 15:.1f}" text-anchor="middle" '
            f'class="mono" font-size="10.5" fill="#64748B">{tick_val}</text>'
        )
        tick_val += tick_step

    lines.append(
        f'  <text x="{plot_x + 500 * px_per_tok:.1f}" y="{grid_bottom + 29:.1f}" text-anchor="middle" '
        f'class="sans" font-size="10" fill="#94A3B8">Decode Tokens Generated by Inference Engine</text>'
    )

    # Subtle row separator between broken stacks (S1-S4) and E2E cancel stacks (S5-S6)
    sep_y = row_y0 + 4 * row_pitch - 9.0
    lines.append(
        f'  <line x1="28" y1="{sep_y:.1f}" x2="{width - 28}" y2="{sep_y:.1f}" '
        f'stroke="#E2E8F0" stroke-width="1" stroke-dasharray="5 4"/>'
    )

    # Render scenario rows
    for idx, s in enumerate(scenarios):
        sid = s["scenario_id"]
        title_txt, sub_txt = SCENARIO_DISPLAY.get(sid, (sid, s.get("mode", "")))
        ry = row_y0 + idx * row_pitch
        by = ry + 6.0

        # Subtle highlight band for S4 (disaster) and S5/S6 (propagated win)
        if sid == "S4":
            lines.append(
                f'  <rect x="24" y="{ry - 3:.1f}" width="{width - 48}" height="{row_pitch - 6:.1f}" '
                f'rx="6" fill="#FFF5F5"/>'
            )
        elif sid in ("S5", "S6"):
            lines.append(
                f'  <rect x="24" y="{ry - 3:.1f}" width="{width - 48}" height="{row_pitch - 6:.1f}" '
                f'rx="6" fill="#F0FDF9"/>'
            )

        # Left text labels
        title_color = "#991B1B" if sid == "S4" else ("#065F46" if sid in ("S5", "S6") else "#0F172A")
        lines.append(
            f'  <text x="30" y="{ry + 15:.1f}" class="sans" font-size="12" font-weight="700" '
            f'fill="{title_color}">{escape(title_txt)}</text>'
        )
        lines.append(
            f'  <text x="30" y="{ry + 30:.1f}" class="sans" font-size="10.2" fill="#64748B">'
            f"{escape(sub_txt)}</text>"
        )

        # Stacked bar segments: delivered + buffered_pre_timeout + orphan
        delivered = float(s["delivered_before_timeout_mean"])
        buffered = float(s["undelivered_pre_timeout_mean"])
        orphan = float(s["orphan_tokens_mean"])
        total = float(s["tokens_generated_mean"])

        w_deliv = delivered * px_per_tok
        w_buf = buffered * px_per_tok
        # Keep tiny non-zero orphan counts visibly represented (min 2.5px when orphan > 0).
        w_orph = max(2.5, orphan * px_per_tok) if orphan > 0 else 0.0

        cx = plot_x
        if w_deliv > 0.5:
            lines.append(
                f'  <rect x="{cx:.1f}" y="{by:.1f}" width="{w_deliv:.1f}" height="{bar_h:.1f}" '
                f'rx="2" fill="#0F766E"/>'
            )
            if w_deliv >= 26:
                fs = "10.5" if w_deliv >= 36 else "9.5"
                lines.append(
                    f'  <text x="{cx + w_deliv / 2:.1f}" y="{by + 15.8:.1f}" text-anchor="middle" '
                    f'class="mono" font-size="{fs}" font-weight="700" fill="#FFFFFF">'
                    f"{_fmt_tok(delivered)}</text>"
                )
            cx += w_deliv

        if w_buf > 0.5:
            lines.append(
                f'  <rect x="{cx:.1f}" y="{by:.1f}" width="{w_buf:.1f}" height="{bar_h:.1f}" '
                f'rx="2" fill="#D97706"/>'
            )
            if w_buf >= 26:
                fs = "10.5" if w_buf >= 36 else "9.5"
                lines.append(
                    f'  <text x="{cx + w_buf / 2:.1f}" y="{by + 15.8:.1f}" text-anchor="middle" '
                    f'class="mono" font-size="{fs}" font-weight="700" fill="#FFFFFF">'
                    f"{_fmt_tok(buffered)}</text>"
                )
            cx += w_buf

        if w_orph > 0.5:
            lines.append(
                f'  <rect x="{cx:.1f}" y="{by:.1f}" width="{w_orph:.1f}" height="{bar_h:.1f}" '
                f'rx="2" fill="#DC2626"/>'
            )
            if w_orph >= 84:
                orph_inside = f"{_fmt_tok(orphan)} orphan" if w_orph >= 120 else _fmt_tok(orphan)
                lines.append(
                    f'  <text x="{cx + w_orph / 2:.1f}" y="{by + 16:.1f}" text-anchor="middle" '
                    f'class="mono" font-size="10.5" font-weight="700" fill="#FFFFFF">'
                    f"{escape(orph_inside)}</text>"
                )
            elif w_orph >= 32:
                lines.append(
                    f'  <text x="{cx + w_orph / 2:.1f}" y="{by + 16:.1f}" text-anchor="middle" '
                    f'class="mono" font-size="10.5" font-weight="700" fill="#FFFFFF">'
                    f"{_fmt_tok(orphan)}</text>"
                )
            cx += w_orph

        # End-of-bar summary label
        if cx <= 525:
            bar_label = f"{_fmt_tok(total)} tok ({_fmt_tok(orphan)} orphan)"
        else:
            bar_label = f"{_fmt_tok(total)} tok"
        lbl_color = "#991B1B" if sid == "S4" else ("#065F46" if sid in ("S5", "S6") else "#334155")
        lines.append(
            f'  <text x="{cx + 8:.1f}" y="{by + 16:.1f}" class="mono" font-size="10.8" '
            f'font-weight="600" fill="{lbl_color}">{escape(bar_label)}</text>'
        )

        # Peak KV Slots badge
        peak_kv = int(s["peak_kv_slots_max"])
        if peak_kv >= 3:
            kv_bg, kv_stroke, kv_fg = "#FEE2E2", "#F87171", "#B91C1C"
            kv_text = f"{peak_kv}× slots"
        elif sid in ("S5", "S6"):
            kv_bg, kv_stroke, kv_fg = "#D1FAE5", "#34D399", "#065F46"
            kv_text = f"{peak_kv}× slot"
        else:
            kv_bg, kv_stroke, kv_fg = "#F1F5F9", "#CBD5E1", "#475569"
            kv_text = f"{peak_kv}× slot"

        lines.append(
            f'  <rect x="723" y="{by:.1f}" width="88" height="{bar_h:.1f}" rx="12" '
            f'fill="{kv_bg}" stroke="{kv_stroke}" stroke-width="1"/>'
        )
        lines.append(
            f'  <text x="767" y="{by + 15.8:.1f}" text-anchor="middle" class="mono" '
            f'font-size="11" font-weight="700" fill="{kv_fg}">{escape(kv_text)}</text>'
        )

        # Abort Latency badge
        abort_ms = float(s["abort_latency_ms_mean"])
        if abort_ms < 100.0:
            ab_bg, ab_stroke, ab_fg = "#D1FAE5", "#34D399", "#065F46"
        else:
            ab_bg, ab_stroke, ab_fg = "#FEE2E2", "#FCA5A5", "#B91C1C"

        lines.append(
            f'  <rect x="831" y="{by:.1f}" width="100" height="{bar_h:.1f}" rx="12" '
            f'fill="{ab_bg}" stroke="{ab_stroke}" stroke-width="1"/>'
        )
        lines.append(
            f'  <text x="881" y="{by + 15.8:.1f}" text-anchor="middle" class="mono" '
            f'font-size="11" font-weight="700" fill="{ab_fg}">{escape(_fmt_ms(abort_ms))}</text>'
        )

    # Bottom takeaway banner derived straight from summary.json
    s4 = next(s for s in scenarios if s["scenario_id"] == "S4")
    s5 = next(s for s in scenarios if s["scenario_id"] == "S5")
    s6 = next(s for s in scenarios if s["scenario_id"] == "S6")
    tok_drop = comparisons.get("s6_vs_s4_total_tokens_reduction_pct", 0.0)
    orph_drop = comparisons.get("s6_vs_s4_orphan_tokens_reduction_pct", 0.0)

    banner_y = 486
    lines.append(
        f'  <rect x="24" y="{banner_y}" width="{width - 48}" height="32" rx="6" '
        f'fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>'
    )
    takeaway = (
        f"E2E cancel (S5) aborts in {_fmt_ms(s5['abort_latency_ms_mean'])} "
        f"({_fmt_tok(s5['orphan_tokens_mean'])} orphan tok). "
        f"With 3× retries (S4 → S6): Peak KV slots {s4['peak_kv_slots_max']}× → {s6['peak_kv_slots_max']}×, "
        f"total tokens −{tok_drop:.1f}%, orphans −{orph_drop:.1f}%."
    )
    lines.append(
        f'  <text x="{width / 2:.0f}" y="{banner_y + 20}" text-anchor="middle" class="sans" '
        f'font-size="10.8" font-weight="600" fill="#1E293B">{escape(takeaway)}</text>'
    )

    lines.append("</svg>")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render cancel-propagation-waste.svg from summary.json")
    parser.add_argument(
        "--summary",
        type=Path,
        default=Path(__file__).resolve().parent / "summary.json",
        help="Path to summary.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "public" / "diagrams" / "cancel-propagation-waste.svg",
        help="Path to output SVG file",
    )
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    render_svg(summary, args.output)
    print(f"Rendered SVG chart -> {args.output}")


if __name__ == "__main__":
    main()

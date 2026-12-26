"""Render clean 960x540 warm-editorial SVG dynamically from summary.json (4 arms A/B/C/D)."""

from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path
from typing import Any, Dict, List


def render_svg(summary: Dict[str, Any], out_path: Path) -> None:
    cfg = summary["config"]
    conds = summary["conditions"]
    a = conds["independent_raw"]
    b = conds["raw_plus_misleading_summary"]
    c = conds["shared_compressed_with_manifest"]
    d = conds["shared_silent_upstream_loss"]
    panel = cfg["panel"]
    total_cases = int(cfg["total_cases"])
    total_calls = int(cfg["total_calls"])
    seed = cfg.get("seed", "")
    temp = cfg.get("temperature", 0)

    vals_left = [
        float(x[k])
        for x in (a, b, c, d)
        for k in (
            "theoretical_independent_unanimous_error_pct",
            "observed_unanimous_error_pct",
            "observed_majority_error_pct",
        )
    ]
    max_v = max(vals_left + [30.0])
    y_max = 100.0 if max_v > 75 else (80.0 if max_v > 55 else (60.0 if max_v > 38 else 40.0))

    W, H = 960, 540
    px0, py0, pw, ph = 66, 134, 422, 232
    py_bot = py0 + ph

    def y_of(pct: float) -> float:
        clamped = max(0.0, min(y_max, pct))
        return py_bot - (clamped / y_max) * ph

    svg: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="三个模型同时犯错：独立假设 vs 实际观测">',
        "  <defs>",
        "    <style>",
        '      .sans { font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Segoe UI", Roboto, sans-serif; }',
        '      .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }',
        "    </style>",
        "  </defs>",
        f'  <rect x="0" y="0" width="{W}" height="{H}" fill="#FAF9F6"/>',
        f'  <rect x="14" y="12" width="{W - 28}" height="{H - 24}" rx="12" fill="#FFFFFF" stroke="#E5E1D8" stroke-width="1"/>',
        f'  <text x="32" y="42" class="sans" font-size="16.8" font-weight="700" fill="#18181B">三个模型同时犯错：独立假设 vs 实际观测（{total_calls} 次异构盲审实测）</text>',
        f'  <text x="32" y="63" class="sans" font-size="11.0" fill="#52525B">{total_cases} 组确定性采购对账 × 4 组阶梯对照（A 原始 / B 原始+误导 / C 显式缺失清单 / D 静默丢字段）× {len(panel)} 家族（{escape(" / ".join(p["family"] for p in panel))}）</text>',
        '  <rect x="30" y="80" width="472" height="366" rx="10" fill="#FAF9F6" stroke="#E5E1D8"/>',
        '  <text x="46" y="104" class="sans" font-size="12.8" font-weight="700" fill="#18181B">一、四组阶梯对照：理论独立同错 vs 实测三票同错 / 多数票错</text>',
    ]

    for s in range(5):
        v = y_max * s / 4.0
        yy = y_of(v)
        svg.append(f'  <line x1="{px0}" y1="{yy:.1f}" x2="{px0 + pw}" y2="{yy:.1f}" stroke="#E5E1D8" stroke-dasharray="3 4" stroke-width="1"/>')
        svg.append(f'  <text x="{px0 - 7}" y="{yy + 3.5:.1f}" text-anchor="end" class="mono" font-size="9.3" fill="#71717A">{v:.0f}%</text>')

    groups = [
        ("A 独立原始", 118, a),
        ("B 原始+误导", 224, b),
        ("C 显式缺失", 330, c),
        ("D 静默丢字段", 436, d),
    ]
    bar_w = 22
    gap = 5
    colors = ["#2563EB", "#DC2626", "#D97706"]
    labels_short = ["理论独立 p1·p2·p3", "实测三票同错 (3/3)", "实测多数票错 (≥2/3)"]

    for g_label, cx, cdata in groups:
        metrics = [
            (float(cdata["theoretical_independent_unanimous_error_pct"]), ""),
            (float(cdata["observed_unanimous_error_pct"]), f"{cdata['observed_unanimous_error_count']}/{total_cases}"),
            (float(cdata["observed_majority_error_pct"]), f"{cdata['observed_majority_error_count']}/{total_cases}"),
        ]
        start_x = cx - (3 * bar_w + 2 * gap) / 2.0
        for idx, ((pct, frac), color) in enumerate(zip(metrics, colors)):
            bx = start_x + idx * (bar_w + gap)
            by = y_of(pct)
            bh = py_bot - by
            if pct > 0:
                svg.append(f'  <rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w}" height="{bh:.1f}" rx="3" fill="{color}"/>')
            else:
                svg.append(f'  <line x1="{bx:.1f}" y1="{py_bot:.1f}" x2="{bx + bar_w:.1f}" y2="{py_bot:.1f}" stroke="{color}" stroke-width="1.5"/>')
            svg.append(f'  <text x="{bx + bar_w / 2:.1f}" y="{by - 4:.1f}" text-anchor="middle" class="mono" font-size="8.6" font-weight="700" fill="{color}">{pct:.1f}%</text>')
            if frac and pct > 0:
                svg.append(f'  <text x="{bx + bar_w / 2:.1f}" y="{by - 15:.1f}" text-anchor="middle" class="mono" font-size="8.2" fill="#52525B">{frac}</text>')
        svg.append(f'  <text x="{cx}" y="{py_bot + 19}" text-anchor="middle" class="sans" font-size="10.2" font-weight="700" fill="#18181B">{g_label}</text>')

    ly = 426
    for ox, txt, col in zip([46, 196, 344], labels_short, colors):
        svg.append(f'  <rect x="{ox}" y="{ly - 9}" width="9" height="9" rx="2" fill="{col}"/>')
        svg.append(f'  <text x="{ox + 13}" y="{ly - 1}" class="sans" font-size="9.8" fill="#3F3F46">{escape(txt)}</text>')

    rx = 514
    svg.append(f'  <rect x="{rx}" y="80" width="416" height="228" rx="10" fill="#FAF9F6" stroke="#E5E1D8"/>')
    svg.append(f'  <text x="{rx + 14}" y="103" class="sans" font-size="12.6" font-weight="700" fill="#18181B">二、三家族单模型错误率对比（A / B / C / D）</text>')
    leg = [("A 原始", "#64748B", 14), ("B 误导", "#2563EB", 92), ("C 显式缺失", "#0D9488", 170), ("D 静默丢字段", "#DC2626", 272)]
    for txt, col, dx in leg:
        svg.append(f'  <rect x="{rx + dx}" y="113" width="8.5" height="8.5" rx="2" fill="{col}"/>')
        svg.append(f'  <text x="{rx + dx + 12}" y="121" class="sans" font-size="9.2" fill="#3F3F46">{txt}</text>')

    bx0 = rx + 14
    bmax = 276
    for i, p in enumerate(panel):
        slot = p["slot"]
        ea = float(a["by_model"][slot]["error_pct"])
        eb = float(b["by_model"][slot]["error_pct"])
        ec = float(c["by_model"][slot]["error_pct"])
        ed = float(d["by_model"][slot]["error_pct"])
        ry = 140 + i * 55
        disp = p["display_name"]
        if len(disp) > 40:
            disp = disp[:39] + "…"
        svg.append(f'  <text x="{bx0}" y="{ry}" class="sans" font-size="10.4" font-weight="700" fill="#18181B">{escape(p["family"])} · {escape(disp)}</text>')
        for j, (tag, pct, col) in enumerate((("A", ea, "#64748B"), ("B", eb, "#2563EB"), ("C", ec, "#0D9488"), ("D", ed, "#DC2626"))):
            yy = ry + 5 + j * 9.5
            svg.append(f'  <rect x="{bx0}" y="{yy:.1f}" width="{bmax}" height="6.8" rx="2" fill="#ECEAE4"/>')
            if pct > 0:
                ww = bmax * pct / 100.0
                svg.append(f'  <rect x="{bx0}" y="{yy:.1f}" width="{ww:.1f}" height="6.8" rx="2" fill="{col}"/>')
            svg.append(f'  <text x="{bx0 + bmax + 8}" y="{yy + 6.2:.1f}" class="mono" font-size="8.4" font-weight="600" fill="{col}">{tag} {pct:.1f}%</text>')

    svg.append(f'  <rect x="{rx}" y="318" width="416" height="128" rx="10" fill="#FAF9F6" stroke="#E5E1D8"/>')
    svg.append(f'  <text x="{rx + 14}" y="340" class="sans" font-size="12.4" font-weight="700" fill="#18181B">三、共因坍塌读数（D 组静默上游失真 vs 独立假设）</text>')

    amp_d = d["unanimous_error_amplification_vs_indep"]
    amp_d_txt = f"{amp_d:.2f}×" if amp_d is not None else "N/A"
    phi_m1_m3 = d["pairwise_error_phi"].get("M1_vs_M3")
    phi_13_txt = f"{phi_m1_m3:+.2f}" if phi_m1_m3 is not None else "N/A"
    p1_name = panel[0]["family"]
    p3_name = panel[2]["family"]
    cond_err_d = d["error_pct_given_unanimous_agreement"]
    cond_err_txt = f"{cond_err_d:.1f}%" if cond_err_d is not None else "N/A"

    kpis = [
        (rx + 14, 134, "#FEF2F2", "#FCA5A5", "#991B1B", "D 组三票同错 / 理论", f"{d['observed_unanimous_error_pct']:.1f}% vs {d['theoretical_independent_unanimous_error_pct']:.2f}%"),
        (rx + 156, 114, "#FFFBEB", "#FCD34D", "#92400E", "相对独立假设放大", amp_d_txt),
        (rx + 278, 124, "#EFF6FF", "#93C5FD", "#1E40AF", "三票一致时仍错", cond_err_txt),
    ]
    for kx, kw, bg, bd, fg, lbl, val in kpis:
        svg.append(f'  <rect x="{kx}" y="351" width="{kw}" height="62" rx="7" fill="{bg}" stroke="{bd}" stroke-width="1.1"/>')
        svg.append(f'  <text x="{kx + kw / 2:.1f}" y="369" text-anchor="middle" class="sans" font-size="9.2" fill="#52525B">{escape(lbl)}</text>')
        svg.append(f'  <text x="{kx + kw / 2:.1f}" y="397" text-anchor="middle" class="mono" font-size="13.0" font-weight="700" fill="{fg}">{escape(val)}</text>')

    svg.append(
        f'  <text x="{rx + 14}" y="434" class="mono" font-size="8.6" fill="#52525B">D 组 {escape(p1_name)}↔{escape(p3_name)} φ={escape(phi_13_txt)} · 多数票错 {d["observed_majority_error_count"]}/{total_cases} ({d["observed_majority_error_pct"]:.0f}%) · A/B/C 三票同错 {a["observed_unanimous_error_count"]}/{b["observed_unanimous_error_count"]}/{c["observed_unanimous_error_count"]}</text>'
    )

    by = 460
    svg.append(f'  <rect x="30" y="{by}" width="{W - 60}" height="54" rx="9" fill="#18181B"/>')
    svg.append(
        f'  <text x="{W / 2:.0f}" y="{by + 21}" text-anchor="middle" class="sans" font-size="11.3" font-weight="700" fill="#FAF9F6">'
        f'实测摘要：A/B/C 三票同错 {a["observed_unanimous_error_count"]}/{b["observed_unanimous_error_count"]}/{c["observed_unanimous_error_count"]}；D 组静默失真触发 {escape(p1_name)}↔{escape(p3_name)} φ={escape(phi_13_txt)}（多数票错 {d["observed_majority_error_count"]}/{total_cases}，三票同错 {d["observed_unanimous_error_count"]}/{total_cases}，{escape(amp_d_txt)}）</text>'
    )
    svg.append(
        f'  <text x="{W / 2:.0f}" y="{by + 40}" text-anchor="middle" class="sans" font-size="10.3" fill="#D4D4D8">'
        f'数据源：labs/blind-vote-lab/summary.json · 种子 {escape(str(seed))} · Decimal 规则引擎真值 · T={escape(str(temp))} · 无共享上下文</text>'
    )
    svg.append("</svg>")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(svg) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Render blind-vote-common-cause.svg from summary.json")
    ap.add_argument("--summary", type=Path, default=Path(__file__).resolve().parent / "summary.json")
    ap.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "public" / "diagrams" / "blind-vote-common-cause.svg",
    )
    args = ap.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    render_svg(summary, args.output)
    print(f"Rendered SVG -> {args.output}")


if __name__ == "__main__":
    main()

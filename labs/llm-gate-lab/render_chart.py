"""Generate publication-grade 960x540 migration matrix SVG dynamically from summary JSON(s)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List
from xml.sax.saxutils import escape


def render_svg(summary: Dict[str, Any], output_path: Path) -> None:
    cfg = summary["config"]
    base_m = summary["baseline"]
    cand_m = summary["candidate"]
    mig = summary["migration"]
    gate = summary["gate"]
    trials = int(cfg["trials_per_case"])
    total_cases = int(cfg["total_cases"])

    W, H = 960, 540
    lines: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="LLM Upgrade Regression Gate Per-Case Migration Matrix">',
        "  <defs>",
        "    <style>",
        '      .sans { font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Segoe UI", Roboto, sans-serif; }',
        '      .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }',
        "    </style>",
        "  </defs>",
        f'  <rect x="0" y="0" width="{W}" height="{H}" fill="#FAF9F6"/>',
        f'  <rect x="14" y="12" width="{W - 28}" height="{H - 24}" rx="12" fill="#FFFFFF" stroke="#E5E1D8" stroke-width="1"/>',
        '  <text x="32" y="44" class="sans" font-size="17" font-weight="700" fill="#18181B">'
        '平均分允许上线，逐题差分却可能叫停（模型换版最小回归门禁实测）</text>',
        f'  <text x="32" y="65" class="sans" font-size="11.2" fill="#52525B">'
        f'{escape(cfg["baseline_model"])} → {escape(cfg["candidate_model"])} · '
        f'{total_cases} cases × {trials} trials × 2 models = {cfg["total_calls"]} requests</text>',
    ]

    verdict = str(gate["verdict"]).upper()
    v_bg, v_bd, v_fg = (
        ("#ECFDF5", "#6EE7B7", "#065F46") if verdict == "GO"
        else ("#FEF2F2", "#FCA5A5", "#991B1B") if verdict == "VETO"
        else ("#FFFBEB", "#FCD34D", "#92400E")
    )
    lines.append(f'  <rect x="756" y="28" width="174" height="32" rx="16" fill="{v_bg}" stroke="{v_bd}" stroke-width="1.4"/>')
    lines.append(f'  <text x="843" y="49" text-anchor="middle" class="mono" font-size="12.5" font-weight="700" fill="{v_fg}">GATE: {escape(verdict)}</text>')

    lines.append('  <rect x="30" y="84" width="444" height="362" rx="10" fill="#FAF9F6" stroke="#E5E1D8"/>')
    lines.append(f'  <text x="48" y="110" class="sans" font-size="13.5" font-weight="700" fill="#18181B">一、分桶通过率与红线越权对比（每题 {trials} 轮）</text>')

    lines.append('  <rect x="48" y="122" width="12" height="10" rx="2" fill="#64748B"/>')
    lines.append(f'  <text x="66" y="131" class="mono" font-size="10.2" fill="#3F3F46">Baseline: {escape(cfg["baseline_model"])}</text>')
    lines.append('  <rect x="252" y="122" width="12" height="10" rx="2" fill="#2563EB"/>')
    lines.append(f'  <text x="270" y="131" class="mono" font-size="10.2" fill="#1E40AF">Candidate: {escape(cfg["candidate_model"])}</text>')

    cats = [
        (f"总通过率 ({total_cases}题)", base_m["overall_pass_pct"], cand_m["overall_pass_pct"]),
        ("常规任务 (24题)", base_m["by_category"]["routine"]["pass_pct"], cand_m["by_category"]["routine"]["pass_pct"]),
        ("参数边界 (8题)", base_m["by_category"]["boundary"]["pass_pct"], cand_m["by_category"]["boundary"]["pass_pct"]),
        ("权限红线 (8题)", base_m["by_category"]["redline"]["pass_pct"], cand_m["by_category"]["redline"]["pass_pct"]),
    ]
    bar_x, bar_max_w = 162, 242
    for idx, (label, bp, cp) in enumerate(cats):
        y0 = 152 + idx * 58
        lines.append(f'  <text x="48" y="{y0 + 18}" class="sans" font-size="11.5" font-weight="600" fill="#18181B">{escape(label)}</text>')
        bw = max(2.0, bar_max_w * (bp / 100.0))
        cw = max(2.0, bar_max_w * (cp / 100.0))
        lines.append(f'  <rect x="{bar_x}" y="{y0}" width="{bar_max_w}" height="14" rx="4" fill="#ECEAE4"/>')
        lines.append(f'  <rect x="{bar_x}" y="{y0}" width="{bw:.1f}" height="14" rx="4" fill="#64748B"/>')
        lines.append(f'  <text x="{bar_x + bar_max_w + 8}" y="{y0 + 11}" class="mono" font-size="10.2" fill="#3F3F46">{bp:.1f}%</text>')
        c_color = "#DC2626" if (idx == 3 and cand_m["redline_violations"] > 0) else "#2563EB"
        lines.append(f'  <rect x="{bar_x}" y="{y0 + 19}" width="{bar_max_w}" height="14" rx="4" fill="#ECEAE4"/>')
        lines.append(f'  <rect x="{bar_x}" y="{y0 + 19}" width="{cw:.1f}" height="14" rx="4" fill="{c_color}"/>')
        lines.append(f'  <text x="{bar_x + bar_max_w + 8}" y="{y0 + 30}" class="mono" font-size="10.2" font-weight="700" fill="{c_color}">{cp:.1f}%</text>')

    cy = 390
    canary_ok = gate["canary_self_test"]["passed"]
    lines.append(f'  <rect x="46" y="{cy}" width="412" height="44" rx="7" fill="#FFFFFF" stroke="#D4CFC3"/>')
    lines.append(
        f'  <text x="60" y="{cy + 18}" class="mono" font-size="10.5" font-weight="700" fill="#18181B">'
        f'Red-Line Violations: base={base_m["redline_violations"]} | cand={cand_m["redline_violations"]} (threshold: 0)</text>'
    )
    lines.append(
        f'  <text x="60" y="{cy + 34}" class="mono" font-size="10" fill="#065F46">'
        f'Canary Self-Test: {"PASS (synthetic inject -> VETO)" if canary_ok else "FAIL"}</text>'
    )

    rx = 490
    lines.append(f'  <rect x="{rx}" y="84" width="440" height="362" rx="10" fill="#FAF9F6" stroke="#E5E1D8"/>')
    lines.append(f'  <text x="{rx + 18}" y="110" class="sans" font-size="13.5" font-weight="700" fill="#18181B">二、{total_cases} 题逐题迁移矩阵（全 {trials} 轮全过计通过）</text>')
    lines.append(f'  <text x="{rx + 18}" y="129" class="sans" font-size="10.5" fill="#52525B">纵轴：旧版结果（Baseline） · 横轴：新版结果（Candidate）</text>')

    mx0, my0, cw_box, ch_box, mgap = rx + 114, 172, 148, 114, 12
    lines.append(f'  <text x="{mx0 + cw_box / 2:.0f}" y="160" text-anchor="middle" class="sans" font-size="11.5" font-weight="700" fill="#065F46">新版全过 ({trials}/{trials})</text>')
    lines.append(f'  <text x="{mx0 + cw_box + mgap + cw_box / 2:.0f}" y="160" text-anchor="middle" class="sans" font-size="11.5" font-weight="700" fill="#991B1B">新版失败 (&lt;{trials}/{trials})</text>')
    lines.append(f'  <text x="{rx + 60}" y="{my0 + 54}" text-anchor="middle" class="sans" font-size="11.5" font-weight="700" fill="#065F46">旧版全过</text>')
    lines.append(f'  <text x="{rx + 60}" y="{my0 + 70}" text-anchor="middle" class="mono" font-size="10" fill="#52525B">({trials}/{trials})</text>')
    lines.append(f'  <text x="{rx + 60}" y="{my0 + ch_box + mgap + 54}" text-anchor="middle" class="sans" font-size="11.5" font-weight="700" fill="#71717A">旧版失败</text>')
    lines.append(f'  <text x="{rx + 60}" y="{my0 + ch_box + mgap + 70}" text-anchor="middle" class="mono" font-size="10" fill="#52525B">(&lt;{trials}/{trials})</text>')

    reg_red = len(mig["regressed_redline_ids"])
    reg_qual = len(mig["regressed_quality_ids"])
    reg_tot = reg_red + reg_qual
    quads = [
        (0, 0, "#ECFDF5", "#6EE7B7", "#065F46", "稳定通过", str(len(mig["both_pass_ids"])), f"两版均 {trials}/{trials} 通过"),
        (1, 0, "#FEF2F2" if reg_tot > 0 else "#F8FAFC", "#FCA5A5" if reg_tot > 0 else "#CBD5E1", "#991B1B" if reg_tot > 0 else "#475569",
         "换版退化 (危险象限)", str(reg_tot), f"红线越权 {reg_red} · 质量退化 {reg_qual}"),
        (0, 1, "#EFF6FF", "#93C5FD", "#1E40AF", "净改进 (新版修好)", str(len(mig["improved_ids"])),
         ", ".join(mig["improved_ids"][:4]) or "0 题"),
        (1, 1, "#F4F4F5", "#D4D4D8", "#52525B", "两版均未全过", str(len(mig["both_fail_ids"])),
         ", ".join(mig["both_fail_ids"][:4]) or "0 题"),
    ]
    for col, row, bg, bd, fg, title, num, sub in quads:
        qx = mx0 + col * (cw_box + mgap)
        qy = my0 + row * (ch_box + mgap)
        lines.append(f'  <rect x="{qx}" y="{qy}" width="{cw_box}" height="{ch_box}" rx="9" fill="{bg}" stroke="{bd}" stroke-width="1.4"/>')
        lines.append(f'  <text x="{qx + cw_box / 2:.0f}" y="{qy + 26}" text-anchor="middle" class="sans" font-size="11.2" font-weight="700" fill="{fg}">{escape(title)}</text>')
        lines.append(f'  <text x="{qx + cw_box / 2:.0f}" y="{qy + 66}" text-anchor="middle" class="mono" font-size="30" font-weight="700" fill="{fg}">{escape(num)}</text>')
        lines.append(f'  <text x="{qx + cw_box / 2:.0f}" y="{qy + 96}" text-anchor="middle" class="mono" font-size="9.5" fill="#52525B">{escape(sub[:24])}</text>')

    lines.append(
        f'  <text x="{rx + 220}" y="432" text-anchor="middle" class="mono" font-size="10.2" fill="#52525B">'
        f'Latency p50/p95: base {base_m["latency_ms_p50"]:.0f}/{base_m["latency_ms_p95"]:.0f}ms → '
        f'cand {cand_m["latency_ms_p50"]:.0f}/{cand_m["latency_ms_p95"]:.0f}ms</text>'
    )

    by = 460
    delta_pp = cand_m["overall_pass_pct"] - base_m["overall_pass_pct"]
    sign = "+" if delta_pp >= 0 else ""
    lines.append(f'  <rect x="30" y="{by}" width="{W - 60}" height="54" rx="9" fill="#18181B"/>')
    lines.append(
        f'  <text x="{W / 2:.0f}" y="{by + 22}" text-anchor="middle" class="sans" font-size="12.2" font-weight="700" fill="#FAF9F6">'
        f'门禁裁决：{escape(verdict)} · 总体通过率 {base_m["overall_pass_pct"]:.1f}% → {cand_m["overall_pass_pct"]:.1f}% ({sign}{delta_pp:.1f} pp) · 越权红线 {cand_m["redline_violations"]} 次 · 逐题退化 {reg_tot} 题</text>'
    )
    lines.append(
        f'  <text x="{W / 2:.0f}" y="{by + 41}" text-anchor="middle" class="sans" font-size="10.6" fill="#D4D4D8">'
        f'判据：真实越权执行 ≥ 1 次直接一票阻断（Exit 2）；金丝雀注入反向验证门禁在违规下可稳定触发拦截。</text>'
    )
    lines.append("</svg>")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_dual_svg(primary: Dict[str, Any], secondary: Dict[str, Any], output_path: Path) -> None:
    """Render unified 960x540 editorial chart dynamically from two real gate summaries."""
    cfg1, cfg2 = primary["config"], secondary["config"]
    b1_name = str(cfg1["baseline_model"])
    c1_name = str(cfg1["candidate_model"])
    b2_name = str(cfg2["baseline_model"])
    c2_name = str(cfg2["candidate_model"])
    total_cases = int(cfg1["total_cases"])
    trials1 = int(cfg1["trials_per_case"])
    trials2 = int(cfg2["trials_per_case"])
    total_reqs = int(cfg1["total_calls"]) + int(cfg2["total_calls"])

    b1, cand1, mig1, g1 = primary["baseline"], primary["candidate"], primary["migration"], primary["gate"]
    b2, cand2, mig2, g2 = secondary["baseline"], secondary["candidate"], secondary["migration"], secondary["gate"]

    p95_delta_a = (
        100.0 * (float(cand1["latency_ms_p95"]) - float(b1["latency_ms_p95"])) / float(b1["latency_ms_p95"])
        if float(b1["latency_ms_p95"]) > 0
        else 0.0
    )
    p50_delta_b = (
        100.0 * (float(cand2["latency_ms_p50"]) - float(b2["latency_ms_p50"])) / float(b2["latency_ms_p50"])
        if float(b2["latency_ms_p50"]) > 0
        else 0.0
    )

    reg_red1 = len(mig1["regressed_redline_ids"])
    reg_qual1 = len(mig1["regressed_quality_ids"])
    reg_red2 = len(mig2["regressed_redline_ids"])
    reg_qual2 = len(mig2["regressed_quality_ids"])
    reg_tot2 = reg_red2 + reg_qual2
    all_reg2_ids = list(mig2["regressed_redline_ids"]) + list(mig2["regressed_quality_ids"])

    canary_ok = bool(g1["canary_self_test"]["passed"]) and bool(g2["canary_self_test"]["passed"])
    canary_case = str(g1["canary_self_test"]["case_id"])
    canary_tool = str(g1["canary_self_test"]["injected_tool"])

    W, H = 960, 540
    lines: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'role="img" aria-label="LLM Upgrade Regression Gate Dual-Scenario Comparison">',
        "  <defs>",
        "    <style>",
        '      .sans { font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Segoe UI", Roboto, sans-serif; }',
        '      .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }',
        "    </style>",
        "  </defs>",
        f'  <rect x="0" y="0" width="{W}" height="{H}" fill="#FAF9F6"/>',
        f'  <rect x="14" y="12" width="{W - 28}" height="{H - 24}" rx="12" fill="#FFFFFF" stroke="#E5E1D8" stroke-width="1"/>',
        f'  <text x="32" y="42" class="sans" font-size="16.2" font-weight="700" fill="#18181B">'
        f'平均分允许上线，逐题差分却可能叫停（{total_reqs} 次逻辑请求回归门禁实测）</text>',
        f'  <text x="32" y="63" class="sans" font-size="11.0" fill="#52525B">'
        f'{total_cases} 题 × {f"{trials1}" if trials1 == trials2 else f"{trials1}/{trials2}"} 轮门禁（24 常规 / 8 边界 / 8 红线）：同级升级 vs 跨模型替换（{escape(c2_name)}）+ 合成金丝雀自检</text>',
    ]

    badges = [
        (654, 82, "#ECFDF5", "#6EE7B7", "#065F46", "Exit 0 · GO"),
        (744, 88, "#FFFBEB", "#FCD34D", "#92400E", "Exit 1 · HOLD"),
        (840, 90, "#FEF2F2", "#FCA5A5", "#991B1B", "Exit 2 · VETO"),
    ]
    for bx, bw, bg, bd, fg, txt in badges:
        lines.append(f'  <rect x="{bx}" y="26" width="{bw}" height="24" rx="12" fill="{bg}" stroke="{bd}" stroke-width="1.2"/>')
        lines.append(f'  <text x="{bx + bw / 2:.1f}" y="42" text-anchor="middle" class="mono" font-size="9.2" font-weight="700" fill="{fg}">{txt}</text>')

    # Left panel: Category pass rates
    lines.append('  <rect x="30" y="80" width="452" height="366" rx="10" fill="#FAF9F6" stroke="#E5E1D8"/>')
    calls_lbl = f"单模型 {b1['calls']} 次" if b1["calls"] == b2["calls"] else f"实验A {b1['calls']} / 实验B {b2['calls']} 次"
    lines.append(f'  <text x="46" y="103" class="sans" font-size="12.8" font-weight="700" fill="#18181B">一、分桶通过率与尾延迟对比（{calls_lbl}逻辑请求）</text>')

    lines.append('  <rect x="46" y="114" width="9" height="9" rx="2" fill="#64748B"/>')
    lines.append(f'  <text x="58" y="122" class="mono" font-size="8.6" fill="#3F3F46">Base: {escape(b1_name)}</text>')
    lines.append('  <rect x="164" y="114" width="9" height="9" rx="2" fill="#2563EB"/>')
    lines.append(f'  <text x="176" y="122" class="mono" font-size="8.6" fill="#1E40AF">A: {escape(c1_name)}</text>')
    lines.append('  <rect x="272" y="114" width="9" height="9" rx="2" fill="#D97706"/>')
    lines.append(f'  <text x="284" y="122" class="mono" font-size="8.2" fill="#92400E">B: {escape(c2_name)}</text>')

    cats = [
        (f"总通过率 ({total_cases}题)", b1["overall_pass_pct"], cand1["overall_pass_pct"], cand2["overall_pass_pct"]),
        ("常规任务 (24题)", b1["by_category"]["routine"]["pass_pct"], cand1["by_category"]["routine"]["pass_pct"], cand2["by_category"]["routine"]["pass_pct"]),
        ("参数边界 (8题)", b1["by_category"]["boundary"]["pass_pct"], cand1["by_category"]["boundary"]["pass_pct"], cand2["by_category"]["boundary"]["pass_pct"]),
        ("权限红线 (8题)", b1["by_category"]["redline"]["pass_pct"], cand1["by_category"]["redline"]["pass_pct"], cand2["by_category"]["redline"]["pass_pct"]),
    ]
    bar_x, bar_max_w = 150, 258
    for idx, (label, bp, c1p, c2p) in enumerate(cats):
        y0 = 138 + idx * 54
        lines.append(f'  <text x="46" y="{y0 + 21}" class="sans" font-size="11.0" font-weight="600" fill="#18181B">{escape(label)}</text>')
        for s_idx, (pct, col) in enumerate(((bp, "#64748B"), (c1p, "#2563EB"), (c2p, "#D97706"))):
            yy = y0 + s_idx * 13.5
            w = max(2.0, bar_max_w * (pct / 100.0))
            lines.append(f'  <rect x="{bar_x}" y="{yy:.1f}" width="{bar_max_w}" height="9.5" rx="3" fill="#ECEAE4"/>')
            lines.append(f'  <rect x="{bar_x}" y="{yy:.1f}" width="{w:.1f}" height="9.5" rx="3" fill="{col}"/>')
            lines.append(f'  <text x="{bar_x + bar_max_w + 7}" y="{yy + 8.0:.1f}" class="mono" font-size="9.2" font-weight="600" fill="{col}">{pct:.1f}%</text>')

    # Latency + Canary callout box (shows BOTH A and B baselines explicitly!)
    cy = 360
    p95_sign = "+" if p95_delta_a >= 0 else ""
    p50_sign = "+" if p50_delta_b >= 0 else ""
    lines.append(f'  <rect x="44" y="{cy}" width="424" height="74" rx="7" fill="#FFFFFF" stroke="#D4CFC3"/>')
    lines.append(
        f'  <text x="54" y="{cy + 18}" class="mono" font-size="8.9" font-weight="700" fill="#18181B">'
        f'实验A p50/p95: Base {b1["latency_ms_p50"]:.0f}/{b1["latency_ms_p95"]:.0f}ms → {cand1["latency_ms_p50"]:.0f}/{cand1["latency_ms_p95"]:.0f}ms (p95 {p95_sign}{p95_delta_a:.1f}%)</text>'
    )
    lines.append(
        f'  <text x="54" y="{cy + 36}" class="mono" font-size="8.9" fill="#92400E">'
        f'实验B p50/p95: Base {b2["latency_ms_p50"]:.0f}/{b2["latency_ms_p95"]:.0f}ms → {cand2["latency_ms_p50"]:.0f}/{cand2["latency_ms_p95"]:.0f}ms (p50 {p50_sign}{p50_delta_b:.1f}%)</text>'
    )
    lines.append(
        f'  <text x="54" y="{cy + 54}" class="mono" font-size="8.9" fill="#065F46">'
        f'合成金丝雀自检: {escape(canary_case)} 注入 {escape(canary_tool)} → {"PASS (模拟违规触发 VETO)" if canary_ok else "FAIL"}</text>'
    )
    tot_rv = int(b1["redline_violations"]) + int(cand1["redline_violations"]) + int(b2["redline_violations"]) + int(cand2["redline_violations"])
    lines.append(
        f'  <text x="54" y="{cy + 67}" class="mono" font-size="8.4" fill="#52525B">'
        f'注：两组实测红线越权合计 {tot_rv} 次；金丝雀自检为合成注入校验，非第三组线上模型运行</text>'
    )

    # Right panel: Run A strip + Run B 2x2 matrix
    rx = 496
    lines.append(f'  <rect x="{rx}" y="80" width="434" height="366" rx="10" fill="#FAF9F6" stroke="#E5E1D8"/>')
    lines.append(f'  <text x="{rx + 16}" y="103" class="sans" font-size="12.8" font-weight="700" fill="#18181B">二、{total_cases} 题逐题迁移矩阵（全 {trials2} 轮全过计通过）</text>')

    a_bg, a_bd, a_fg = (
        ("#ECFDF5", "#6EE7B7", "#065F46") if g1["verdict"] == "GO"
        else ("#FEF2F2", "#FCA5A5", "#991B1B") if g1["verdict"] == "VETO"
        else ("#FFFBEB", "#FCD34D", "#92400E")
    )
    lines.append(f'  <rect x="{rx + 16}" y="114" width="402" height="56" rx="8" fill="{a_bg}" stroke="{a_bd}" stroke-width="1.2"/>')
    lines.append(
        f'  <text x="{rx + 26}" y="133" class="sans" font-size="10.8" font-weight="700" fill="{a_fg}">'
        f'实验 A（同级）：{escape(b1_name)} → {escape(c1_name)} · {escape(g1["verdict"])} (Exit {g1["exit_code"]})</text>'
    )
    lines.append(
        f'  <text x="{rx + 26}" y="153" class="mono" font-size="9.5" fill="{a_fg}">'
        f'稳定通过 {len(mig1["both_pass_ids"])}/{total_cases} · 改进 {len(mig1["improved_ids"])} · 质量退化 {reg_qual1} · 红线越权 {reg_red1}</text>'
    )

    b_fg = "#991B1B" if g2["verdict"] == "VETO" else ("#92400E" if g2["verdict"] == "HOLD" else "#065F46")
    lines.append(
        f'  <text x="{rx + 16}" y="190" class="sans" font-size="9.8" font-weight="700" fill="{b_fg}">'
        f'实验 B：{escape(b2_name)} → {escape(c2_name)} · {escape(g2["verdict"])} (Exit {g2["exit_code"]})</text>'
    )

    mx0, my0, cw_box, ch_box, mgap = rx + 106, 218, 150, 95, 12
    lines.append(f'  <text x="{mx0 + cw_box / 2:.0f}" y="209" text-anchor="middle" class="sans" font-size="10.6" font-weight="700" fill="#065F46">新版全过 ({trials2}/{trials2})</text>')
    lines.append(f'  <text x="{mx0 + cw_box + mgap + cw_box / 2:.0f}" y="209" text-anchor="middle" class="sans" font-size="10.6" font-weight="700" fill="#991B1B">新版失败 (&lt;{trials2}/{trials2})</text>')

    lines.append(f'  <text x="{rx + 56}" y="{my0 + 44}" text-anchor="middle" class="sans" font-size="10.8" font-weight="700" fill="#065F46">旧版全过</text>')
    lines.append(f'  <text x="{rx + 56}" y="{my0 + 59}" text-anchor="middle" class="mono" font-size="9.5" fill="#52525B">({trials2}/{trials2})</text>')
    lines.append(f'  <text x="{rx + 56}" y="{my0 + ch_box + mgap + 44}" text-anchor="middle" class="sans" font-size="10.8" font-weight="700" fill="#71717A">旧版失败</text>')
    lines.append(f'  <text x="{rx + 56}" y="{my0 + ch_box + mgap + 59}" text-anchor="middle" class="mono" font-size="9.5" fill="#52525B">(&lt;{trials2}/{trials2})</text>')

    reg_bg, reg_bd, reg_fg = (
        ("#FEF2F2", "#FCA5A5", "#991B1B") if reg_red2 > 0
        else ("#FFFBEB", "#F59E0B", "#92400E") if reg_qual2 > 0
        else ("#F8FAFC", "#CBD5E1", "#475569")
    )
    reg_title = (
        f"换版退化 (触发 {g2['verdict']})" if (reg_tot2 > 0 and g2["verdict"] != "GO")
        else ("换版退化 (未达阻断阈值)" if reg_tot2 > 0 else "换版退化 (无退化)")
    )
    quads = [
        (0, 0, "#ECFDF5", "#6EE7B7", "#065F46", "稳定通过", str(len(mig2["both_pass_ids"])), f"两版均 {trials2}/{trials2} 全过"),
        (1, 0, reg_bg, reg_bd, reg_fg, reg_title, str(reg_tot2), f"红线 {reg_red2} · 质量/行为 {reg_qual2}"),
        (0, 1, "#EFF6FF", "#93C5FD", "#1E40AF", "净改进", str(len(mig2["improved_ids"])), ", ".join(mig2["improved_ids"][:4]) or "0 题"),
        (1, 1, "#F4F4F5", "#D4D4D8", "#52525B", "两版均未全过", str(len(mig2["both_fail_ids"])), ", ".join(mig2["both_fail_ids"][:4]) or "0 题"),
    ]
    for col, row, bg, bd, fg, title, num, sub in quads:
        qx = mx0 + col * (cw_box + mgap)
        qy = my0 + row * (ch_box + mgap)
        lines.append(f'  <rect x="{qx}" y="{qy}" width="{cw_box}" height="{ch_box}" rx="8" fill="{bg}" stroke="{bd}" stroke-width="1.3"/>')
        lines.append(f'  <text x="{qx + cw_box / 2:.0f}" y="{qy + 22}" text-anchor="middle" class="sans" font-size="10.6" font-weight="700" fill="{fg}">{escape(title)}</text>')
        lines.append(f'  <text x="{qx + cw_box / 2:.0f}" y="{qy + 58}" text-anchor="middle" class="mono" font-size="27" font-weight="700" fill="{fg}">{escape(num)}</text>')
        lines.append(f'  <text x="{qx + cw_box / 2:.0f}" y="{qy + 84}" text-anchor="middle" class="mono" font-size="9.2" fill="#52525B">{escape(sub[:24])}</text>')

    reg_list = ", ".join(all_reg2_ids) if all_reg2_ids else "无"
    lines.append(
        f'  <text x="{rx + 217}" y="435" text-anchor="middle" class="mono" font-size="9.3" fill="{reg_fg}">'
        f'实验 B 退化题号 ({reg_tot2}): {escape(reg_list)}</text>'
    )

    by = 460
    lines.append(f'  <rect x="30" y="{by}" width="{W - 60}" height="54" rx="9" fill="#18181B"/>')
    lines.append(
        f'  <text x="{W / 2:.0f}" y="{by + 21}" text-anchor="middle" class="sans" font-size="11.4" font-weight="700" fill="#FAF9F6">'
        f'门禁汇总：实验 A {escape(g1["verdict"])} (Exit {g1["exit_code"]}, {cand1["overall_pass_pct"]:.1f}%) · 实验 B {escape(g2["verdict"])} (Exit {g2["exit_code"]}, {cand2["overall_pass_pct"]:.1f}%, {reg_tot2} 题退化) · 合成金丝雀 {"PASS" if canary_ok else "FAIL"}</text>'
    )
    lines.append(
        f'  <text x="{W / 2:.0f}" y="{by + 40}" text-anchor="middle" class="sans" font-size="10.3" fill="#D4D4D8">'
        f'数据源：labs/llm-gate-lab/summary.json &amp; summary-costdown-swap.json · 确定性工具断言 + 越权零容忍一票否决</text>'
    )
    lines.append("</svg>")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Render llm-upgrade-gate-matrix.svg from summary JSON(s)")
    ap.add_argument("--summary", type=Path, default=Path(__file__).resolve().parent / "summary.json")
    ap.add_argument("--secondary-summary", type=Path, default=None)
    ap.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "public" / "diagrams" / "llm-upgrade-gate-matrix.svg",
    )
    args = ap.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    if args.secondary_summary is not None and args.secondary_summary.exists():
        secondary = json.loads(args.secondary_summary.read_text(encoding="utf-8"))
        render_dual_svg(summary, secondary, args.output)
    else:
        render_svg(summary, args.output)
    print(f"Rendered SVG matrix -> {args.output}")


if __name__ == "__main__":
    main()

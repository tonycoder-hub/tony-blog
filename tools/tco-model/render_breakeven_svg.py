#!/usr/bin/env python3
"""
Generate publication-grade static SVG break-even diagram (960x520) directly
from tools/tco_scenarios.json.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List, Tuple


def fmt_vol(m: float) -> str:
    if m >= 1000.0:
        b = m / 1000.0
        num = f"{b:.2f}".rstrip("0").rstrip(".") if b < 10 else f"{b:.1f}".rstrip("0").rstrip(".")
        return f"{num}B"
    num = f"{m:.1f}".rstrip("0").rstrip(".")
    return f"{num}M"


def build_svg(scenarios: Dict) -> str:
    W, H = 960, 520
    pad_l, pad_r, pad_t, pad_b = 76, 206, 86, 86
    plot_w = W - pad_l - pad_r  # 678
    plot_h = H - pad_t - pad_b  # 348

    x_min, x_max = 10.0, 5000.0
    y_min, y_max = 0.40, 22.0
    lx_min, lx_max = math.log10(x_min), math.log10(x_max)
    ly_min, ly_max = math.log10(y_min), math.log10(y_max)

    def x_of(d: float) -> float:
        return pad_l + ((math.log10(max(x_min, min(x_max, d))) - lx_min) / (lx_max - lx_min)) * plot_w

    def y_of(v: float) -> float:
        return pad_t + (1.0 - (math.log10(max(y_min, min(y_max, v))) - ly_min) / (ly_max - ly_min)) * plot_h

    series = scenarios["diagram_series"]
    api_lines = series["api_horizontal_lines_per_1m"]
    curves = series["curves"]
    cross = series["key_crossovers_daily_tokens_m"]

    def make_path(pts: List[Dict]) -> str:
        segs: List[str] = []
        started = False
        for pt in pts:
            val = pt["self_host_per_1m"]
            d = pt["daily_tokens_m"]
            if val > y_max * 1.4:
                continue
            px = x_of(d)
            py = pad_t + (1.0 - (math.log10(max(y_min, val)) - ly_min) / (ly_max - ly_min)) * plot_h
            cmd = "L" if started else "M"
            segs.append(f"{cmd}{px:.1f},{py:.1f}")
            started = True
        return " ".join(segs)

    path_naive = make_path(curves["h100_rental_naive"])
    path_real_rent = make_path(curves["h100_rental_realistic"])
    path_real_capex = make_path(curves["h100_capex_realistic"])

    # Grid lines
    x_ticks = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000]
    y_ticks = [0.5, 1.0, 2.0, 5.0, 10.0, 20.0]

    grid_parts: List[str] = []
    for yt in y_ticks:
        py = y_of(yt)
        grid_parts.append(
            f'<line x1="{pad_l}" y1="{py:.1f}" x2="{W - pad_r}" y2="{py:.1f}" stroke="#ECEAE4" stroke-width="1"/>'
        )
        lbl = f"${yt:.2f}" if yt < 1 else f"${yt:.0f}"
        grid_parts.append(
            f'<text x="{pad_l - 10}" y="{py + 4:.1f}" text-anchor="end" class="tick">{lbl}</text>'
        )
    for xt in x_ticks:
        px = x_of(xt)
        grid_parts.append(
            f'<line x1="{px:.1f}" y1="{pad_t}" x2="{px:.1f}" y2="{pad_t + plot_h}" stroke="#ECEAE4" stroke-width="1" stroke-dasharray="3,4"/>'
        )
        grid_parts.append(
            f'<text x="{px:.1f}" y="{pad_t + plot_h + 20}" text-anchor="middle" class="tick">{fmt_vol(xt)}</text>'
        )

    # API horizontal lines
    y_front = y_of(api_lines["frontier"])
    y_mid = y_of(api_lines["mid"])
    y_fast = y_of(api_lines["fast"])

    # Crossover coordinates
    cx_naive_mid = x_of(cross["naive_h100_rental_vs_mid"])       # 61.1M
    cx_real_mid = x_of(cross["realistic_h100_rental_vs_mid"])    # 1937.5M
    cx_capex_mid = x_of(cross["realistic_h100_capex_vs_mid"])    # 347.2M
    cx_real_front = x_of(cross["realistic_h100_rental_vs_frontier"])  # 154.9M

    # Right-end Y positions of the 3 self-host curves at 5000M/day
    y_end_real_rent = y_of(curves["h100_rental_realistic"][-1]["self_host_per_1m"])
    y_end_real_capex = y_of(curves["h100_capex_realistic"][-1]["self_host_per_1m"])
    y_end_naive = y_of(curves["h100_rental_naive"][-1]["self_host_per_1m"])

    # Compute exact illusion ratio
    illusion_ratio = cross["realistic_h100_rental_vs_mid"] / cross["naive_h100_rental_vs_mid"]

    # Right gutter labels (strictly spaced >= 24px vertically to guarantee zero overlap)
    # y_front (~195), y_mid (~268), y_end_real_rent (~275 -> place at 292 with leader),
    # y_end_real_capex (~326), y_end_naive (~377 -> place at 370), y_fast (~394 -> place at 404)
    rx0 = W - pad_r  # 754
    rx_txt = rx0 + 18  # 772

    lbl_front_y = y_front
    lbl_mid_y = y_mid - 14
    lbl_rent_y = y_mid + 24
    lbl_capex_y = y_end_real_capex + 5
    lbl_naive_y = y_end_naive - 7
    lbl_fast_y = y_fast + 16

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="svgTitle svgDesc">
  <title id="svgTitle">2027 GPU 自建 vs 公有云 API 综合单价盈亏平衡曲线</title>
  <desc id="svgDesc">对数坐标展示日均 10M 至 5B tokens 规模下，H100 云租用（天真口径 vs 生产现实口径）及 H100 3年自购摊销与 Fast、Mid、Frontier 三档 API 综合单价的真实盈亏拐点差距。</desc>
  <defs>
    <style>
      .bg {{ fill: #FFFFFF; }}
      .frame {{ fill: #FAF9F6; stroke: #E5E1D8; stroke-width: 1; }}
      .title {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; font-size: 18px; font-weight: 700; fill: #18181B; }}
      .subtitle {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; font-size: 12px; fill: #52525B; }}
      .axis-title {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; font-size: 11.5px; font-weight: 600; fill: #3F3F46; }}
      .tick {{ font-family: "SF Mono", Menlo, Consolas, ui-monospace, monospace; font-size: 11px; fill: #71717A; }}
      .rlbl {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; font-size: 11.5px; font-weight: 600; }}
      .rlbl-sub {{ font-family: "SF Mono", Menlo, Consolas, ui-monospace, monospace; font-size: 10.5px; fill: #71717A; }}
      .callout {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; font-size: 11px; font-weight: 700; }}
      .callout-mono {{ font-family: "SF Mono", Menlo, Consolas, ui-monospace, monospace; font-size: 10.5px; font-weight: 700; }}
      .foot {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; font-size: 10.5px; fill: #71717A; }}
    </style>
    <clipPath id="plotClip">
      <rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}"/>
    </clipPath>
    <marker id="arrowR" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
      <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#DC2626"/>
    </marker>
    <marker id="arrowL" viewBox="0 0 10 10" refX="2" refY="5" markerWidth="6" markerHeight="6" orient="auto">
      <path d="M 10 1.5 L 1 5 L 10 8.5 z" fill="#DC2626"/>
    </marker>
  </defs>

  <!-- Outer Card Background -->
  <rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="12" class="bg" stroke="#E5E1D8" stroke-width="1"/>

  <!-- Header -->
  <text x="28" y="34" class="title">2027 GPU 自建 vs API 综合单价盈亏曲线：天真幻觉 vs 生产现实</text>
  <text x="28" y="55" class="subtitle">公开参考基准：8k 平均上下文 · 80% 输入 / 20% 输出 · 0% 缓存 · H100 SXM 80GB (TP=2, 1,200 tok/s/卡) · 双对数坐标</text>

  <!-- Plot Background -->
  <rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" class="frame"/>

  <!-- Gridlines & Ticks -->
  {"".join(grid_parts)}

  <!-- Illusion Gap Shaded Zone (Mid API: Naive 61.1M -> Realistic 1,937.5M) -->
  <rect x="{cx_naive_mid:.1f}" y="{pad_t}" width="{cx_real_mid - cx_naive_mid:.1f}" height="{plot_h}" fill="#DC2626" opacity="0.045"/>

  <!-- Clipped Curves & API Lines -->
  <g clip-path="url(#plotClip)">
    <!-- API Horizontal Reference Tiers -->
    <line x1="{pad_l}" y1="{y_front:.1f}" x2="{rx0}" y2="{y_front:.1f}" stroke="#1D4ED8" stroke-width="2" stroke-dasharray="7,4"/>
    <line x1="{pad_l}" y1="{y_mid:.1f}" x2="{rx0}" y2="{y_mid:.1f}" stroke="#2563EB" stroke-width="2.2"/>
    <line x1="{pad_l}" y1="{y_fast:.1f}" x2="{rx0}" y2="{y_fast:.1f}" stroke="#60A5FA" stroke-width="2" stroke-dasharray="4,4"/>

    <!-- Self-Hosted Curves -->
    <path d="{path_naive}" fill="none" stroke="#94A3B8" stroke-width="2.2" stroke-dasharray="6,4"/>
    <path d="{path_real_capex}" fill="none" stroke="#059669" stroke-width="2.6"/>
    <path d="{path_real_rent}" fill="none" stroke="#D97706" stroke-width="3.0"/>
  </g>

  <!-- Axes Borders -->
  <line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{rx0}" y2="{pad_t + plot_h}" stroke="#A1A1AA" stroke-width="1.2"/>
  <line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t + plot_h}" stroke="#A1A1AA" stroke-width="1.2"/>

  <!-- Illusion Gap Double-Arrow Callout Banner at top of shaded zone -->
  <line x1="{cx_naive_mid + 4:.1f}" y1="{pad_t + 22}" x2="{cx_real_mid - 4:.1f}" y2="{pad_t + 22}" stroke="#DC2626" stroke-width="1.6" marker-start="url(#arrowL)" marker-end="url(#arrowR)"/>
  <rect x="{(cx_naive_mid + cx_real_mid) / 2 - 142:.1f}" y="{pad_t + 10}" width="284" height="24" rx="12" fill="#FEF2F2" stroke="#FCA5A5" stroke-width="1"/>
  <text x="{(cx_naive_mid + cx_real_mid) / 2:.1f}" y="{pad_t + 26}" text-anchor="middle" class="callout" fill="#B91C1C">主力档幻觉鸿沟：{illusion_ratio:.1f}x 门槛差 (61M → 1.94B/天)</text>

  <!-- Crossover #1: Naive Rental vs Mid API (61.1M) -->
  <line x1="{cx_naive_mid:.1f}" y1="{pad_t + 34}" x2="{cx_naive_mid:.1f}" y2="{y_mid:.1f}" stroke="#94A3B8" stroke-width="1" stroke-dasharray="2,3"/>
  <circle cx="{cx_naive_mid:.1f}" cy="{y_mid:.1f}" r="5.5" fill="#FFFFFF" stroke="#64748B" stroke-width="2.4"/>
  <rect x="{cx_naive_mid - 104:.1f}" y="{y_mid + 14:.1f}" width="114" height="34" rx="6" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1"/>
  <text x="{cx_naive_mid - 47:.1f}" y="{y_mid + 28:.1f}" text-anchor="middle" class="callout" fill="#475569">天真误判拐点</text>
  <text x="{cx_naive_mid - 47:.1f}" y="{y_mid + 42:.1f}" text-anchor="middle" class="callout-mono" fill="#64748B">{fmt_vol(cross["naive_h100_rental_vs_mid"])}/天</text>

  <!-- Crossover #2: Realistic Rental vs Frontier API (154.9M) -->
  <circle cx="{cx_real_front:.1f}" cy="{y_front:.1f}" r="5.5" fill="#FFFFFF" stroke="#1D4ED8" stroke-width="2.4"/>
  <line x1="{cx_real_front + 4:.1f}" y1="{y_front - 4:.1f}" x2="{cx_real_front + 22:.1f}" y2="{y_front - 22:.1f}" stroke="#1D4ED8" stroke-width="1.2"/>
  <rect x="{cx_real_front + 20:.1f}" y="{y_front - 44:.1f}" width="132" height="34" rx="6" fill="#FFFFFF" stroke="#BFDBFE" stroke-width="1"/>
  <text x="{cx_real_front + 86:.1f}" y="{y_front - 30:.1f}" text-anchor="middle" class="callout" fill="#1E40AF">云租用 vs 旗舰档</text>
  <text x="{cx_real_front + 86:.1f}" y="{y_front - 16:.1f}" text-anchor="middle" class="callout-mono" fill="#1D4ED8">{fmt_vol(cross["realistic_h100_rental_vs_frontier"])}/天</text>

  <!-- Crossover #3: Realistic Capex vs Mid API (347.2M) -->
  <circle cx="{cx_capex_mid:.1f}" cy="{y_mid:.1f}" r="5.5" fill="#FFFFFF" stroke="#059669" stroke-width="2.5"/>
  <line x1="{cx_capex_mid:.1f}" y1="{y_mid + 6:.1f}" x2="{cx_capex_mid:.1f}" y2="{y_mid + 16:.1f}" stroke="#059669" stroke-width="1.2"/>
  <rect x="{cx_capex_mid - 64:.1f}" y="{y_mid + 16:.1f}" width="128" height="33" rx="6" fill="#ECFDF5" stroke="#6EE7B7" stroke-width="1"/>
  <text x="{cx_capex_mid:.1f}" y="{y_mid + 30:.1f}" text-anchor="middle" class="callout" fill="#047857">3年自购 vs 主力档</text>
  <text x="{cx_capex_mid:.1f}" y="{y_mid + 43:.1f}" text-anchor="middle" class="callout-mono" fill="#059669">{fmt_vol(cross["realistic_h100_capex_vs_mid"])}/天</text>

  <!-- Crossover #4: Realistic Rental vs Mid API (1.94B) -->
  <line x1="{cx_real_mid:.1f}" y1="{pad_t + 34}" x2="{cx_real_mid:.1f}" y2="{y_mid:.1f}" stroke="#D97706" stroke-width="1" stroke-dasharray="2,3"/>
  <circle cx="{cx_real_mid:.1f}" cy="{y_mid:.1f}" r="6" fill="#FFFFFF" stroke="#D97706" stroke-width="2.8"/>
  <line x1="{cx_real_mid - 4:.1f}" y1="{y_mid - 5:.1f}" x2="{cx_real_mid - 16:.1f}" y2="{y_mid - 20:.1f}" stroke="#D97706" stroke-width="1.2"/>
  <rect x="{cx_real_mid - 140:.1f}" y="{y_mid - 54:.1f}" width="136" height="34" rx="6" fill="#FFFBEB" stroke="#FCD34D" stroke-width="1"/>
  <text x="{cx_real_mid - 72:.1f}" y="{y_mid - 40:.1f}" text-anchor="middle" class="callout" fill="#B45309">云租用现实拐点</text>
  <text x="{cx_real_mid - 72:.1f}" y="{y_mid - 26:.1f}" text-anchor="middle" class="callout-mono" fill="#D97706">{fmt_vol(cross["realistic_h100_rental_vs_mid"])}/天</text>

  <!-- Fast API Never-Breaks-Even Annotation -->
  <rect x="{pad_l + 324}" y="{y_fast + 8:.1f}" width="340" height="22" rx="5" fill="#EFF6FF" stroke="#BFDBFE" stroke-width="1"/>
  <text x="{pad_l + 494}" y="{y_fast + 23:.1f}" text-anchor="middle" class="callout" fill="#1D4ED8">Fast 档 ($0.60/1M)：3x 峰谷下 H100 自建边际倒挂，永不回本</text>

  <!-- Right-Gutter Direct Series Labels (guaranteed non-overlapping) -->
  <!-- Frontier API -->
  <line x1="{rx0 + 2}" y1="{y_front:.1f}" x2="{rx_txt - 4}" y2="{lbl_front_y:.1f}" stroke="#1D4ED8" stroke-width="1.2"/>
  <text x="{rx_txt}" y="{lbl_front_y - 2:.1f}" class="rlbl" fill="#1D4ED8">Frontier 旗舰 API</text>
  <text x="{rx_txt}" y="{lbl_front_y + 12:.1f}" class="rlbl-sub">$5.40 / 1M ($3/$15)</text>

  <!-- Mid API -->
  <line x1="{rx0 + 2}" y1="{y_mid:.1f}" x2="{rx_txt - 4}" y2="{lbl_mid_y:.1f}" stroke="#2563EB" stroke-width="1.2"/>
  <text x="{rx_txt}" y="{lbl_mid_y - 2:.1f}" class="rlbl" fill="#2563EB">Mid 主力 API</text>
  <text x="{rx_txt}" y="{lbl_mid_y + 12:.1f}" class="rlbl-sub">$2.40 / 1M ($1.5/$6)</text>

  <!-- Realistic H100 Rental -->
  <polyline points="{rx0 + 2},{y_end_real_rent:.1f} {rx0 + 9},{y_end_real_rent:.1f} {rx0 + 13},{lbl_rent_y:.1f} {rx_txt - 4},{lbl_rent_y:.1f}" fill="none" stroke="#D97706" stroke-width="1.3"/>
  <text x="{rx_txt}" y="{lbl_rent_y - 2:.1f}" class="rlbl" fill="#B45309">H100 云租用（现实）</text>
  <text x="{rx_txt}" y="{lbl_rent_y + 12:.1f}" class="rlbl-sub">HA + 3x峰谷 + 0.5 FTE</text>

  <!-- Realistic H100 3yr Capex -->
  <line x1="{rx0 + 2}" y1="{y_end_real_capex:.1f}" x2="{rx_txt - 4}" y2="{lbl_capex_y:.1f}" stroke="#059669" stroke-width="1.3"/>
  <text x="{rx_txt}" y="{lbl_capex_y - 2:.1f}" class="rlbl" fill="#047857">H100 3年自购+托管</text>
  <text x="{rx_txt}" y="{lbl_capex_y + 12:.1f}" class="rlbl-sub">HA + 3x峰谷 + 0.5 FTE</text>

  <!-- Naive H100 Rental -->
  <polyline points="{rx0 + 2},{y_end_naive:.1f} {rx0 + 9},{y_end_naive:.1f} {rx0 + 13},{lbl_naive_y:.1f} {rx_txt - 4},{lbl_naive_y:.1f}" fill="none" stroke="#94A3B8" stroke-width="1.2"/>
  <text x="{rx_txt}" y="{lbl_naive_y - 2:.1f}" class="rlbl" fill="#64748B">H100 云租用（天真）</text>
  <text x="{rx_txt}" y="{lbl_naive_y + 12:.1f}" class="rlbl-sub">0 FTE · 1x均值 · 无HA</text>

  <!-- Fast API -->
  <polyline points="{rx0 + 2},{y_fast:.1f} {rx0 + 9},{y_fast:.1f} {rx0 + 13},{lbl_fast_y:.1f} {rx_txt - 4},{lbl_fast_y:.1f}" fill="none" stroke="#60A5FA" stroke-width="1.2"/>
  <text x="{rx_txt}" y="{lbl_fast_y - 2:.1f}" class="rlbl" fill="#2563EB">Fast 轻量 API</text>
  <text x="{rx_txt}" y="{lbl_fast_y + 12:.1f}" class="rlbl-sub">$0.60 / 1M ($0.25/$2)</text>

  <!-- Axis Titles -->
  <text x="{pad_l + plot_w / 2:.1f}" y="{pad_t + plot_h + 44}" text-anchor="middle" class="axis-title">日均总 Token 吞吐量（输入 + 输出 · 百万 Tokens / 天 · 对数刻度）</text>
  <text x="22" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" class="axis-title" transform="rotate(-90 22 {pad_t + plot_h / 2:.1f})">真实综合单价（USD / 1M Tokens · 对数刻度）</text>

  <!-- Footer Note -->
  <text x="28" y="{H - 16}" class="foot">数据来源：tco_scenarios.json（Clean-Room 公开基准模型）· H100 云租用 $2,200/卡/月，3年自购+托管 $1,250/卡/月，0.5 FTE = $7,500/月</text>
  <text x="{W - 28}" y="{H - 16}" text-anchor="end" class="foot">实线曲线含离散副本扩容阶梯与 N+1 冗余</text>
</svg>
'''
    return svg


def main() -> None:
    here = Path(__file__).resolve().parent
    root = here.parents[1]
    scenarios = json.loads((here / "tco_scenarios.json").read_text(encoding="utf-8"))
    out_svg = root / "public" / "diagrams" / "gpu-vs-api-breakeven.svg"
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(build_svg(scenarios), encoding="utf-8")
    print(f"Wrote {out_svg} ({out_svg.stat().st_size} bytes)")


if __name__ == "__main__":
    main()

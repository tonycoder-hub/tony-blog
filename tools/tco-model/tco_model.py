#!/usr/bin/env python3
"""
2027 GPU Self-Hosting vs API TCO Break-Even Model (Clean-Room Public Benchmark Edition)

All default prices, hardware rates, and serving throughputs are transparent,
publicly observable cloud/hardware reference ranges designed to be adjusted
by the user for their specific workload.

Core Mathematical Equations
---------------------------
Let:
  D           = daily_tokens_m (total daily tokens in millions: input + output)
  r_in        = input_ratio in [0, 1], r_out = 1 - r_in
  h_cache     = prefix_cache_hit_rate in [0, 1] (fraction of input tokens hitting prefix cache)
  C           = avg_context_k (average prompt/context length in thousands of tokens)
  P           = peak_to_avg_ratio >= 1.0 (diurnal peak-to-24h-average traffic multiplier)
  days        = days_per_month (default 30.0)

1. Monthly API Cost:
   api_blended_per_1m = r_in * ((1 - h_cache) * p_in + h_cache * p_cached_in) + r_out * p_out
   api_monthly_usd    = (D * days) * api_blended_per_1m

2. Effective Sustained Throughput per GPU (SLO-constrained online serving):
   Normalized to 1.0 at reference workload (C = 8k, r_in = 0.80, h_cache = 0.0):
     prefill_unit(C)        = (1 + 0.30 * (C / 32)) / (1 + 0.30 * (8 / 32))
     decode_unit(C)         = 4.0 * ((1 + 1.00 * (C / 32)) / (1 + 1.00 * (8 / 32)))
     kv_vram_factor(C)      = (1 + 0.30 * (8 / 32)) / (1 + 0.30 * (C / 32))
     cached_prefill_unit(C) = 0.20 * prefill_unit(C)
     workload_weight        = r_in * ((1 - h_cache) * prefill_unit(C)
                                      + h_cache * cached_prefill_unit(C))
                              + r_out * decode_unit(C)
     eff_multiplier         = (1.60 / workload_weight) * kv_vram_factor(C)
     effective_tps_per_gpu  = base_sustained_tps_per_gpu * eff_multiplier

3. Peak-Driven Capacity Sizing & HA Redundancy:
   avg_tps          = (D * 1e6) / 86400
   peak_tps         = avg_tps * P
   replica_tps      = effective_tps_per_gpu * gpus_per_replica
   active_replicas  = max(1, ceil(peak_tps / replica_tps - 1e-12))
   required_replicas = max(2, active_replicas + 1) if ha_enabled else active_replicas
   required_gpus    = required_replicas * gpus_per_replica

4. Monthly Self-Hosted Cost:
   gpu_monthly_usd       = required_gpus * gpu_monthly_cost_usd
   ops_monthly_usd       = ops_fte * (fte_annual_cost_usd / 12)
   self_host_monthly_usd = gpu_monthly_usd + ops_monthly_usd
   self_host_blended_1m  = self_host_monthly_usd / (D * days)

5. Exact Sustained Break-Even Point (breakeven_daily_tokens_m):
   Let s_gpu       = gpus_per_replica * gpu_monthly_cost_usd
       d_step      = (replica_tps / P) * 86400 / 1e6     (daily M tokens per active replica)
       c_api_daily = api_blended_per_1m * days           (monthly API USD per 1M daily tokens)
       s_api       = c_api_daily * d_step                (monthly API USD for 1 replica step)
       ha_extra    = 1 if ha_enabled else 0
   Asymptotic marginal GPU floor ($/1M) = s_gpu / (d_step * days).
   If s_api <= s_gpu: self-hosting NEVER beats API at any finite volume -> None.
   Otherwise, the smallest active replica tier r_s such that self-hosting remains
   cheaper at EVERY higher replica step (no flip-back on subsequent capacity jumps) is:
       r_s = max(1, ceil(((1 + ha_extra) * s_gpu + ops_monthly_usd) / (s_api - s_gpu) - 1e-12))
   And the exact sustained crossover inside step r_s is:
       breakeven_daily_tokens_m = ((r_s + ha_extra) * s_gpu + ops_monthly_usd) / c_api_daily
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Explicit Model Physics Constants (mirrored verbatim in the HTML JS engine)
# ---------------------------------------------------------------------------
SECONDS_PER_DAY: float = 86_400.0
DEFAULT_DAYS_PER_MONTH: float = 30.0
REF_CONTEXT_K: float = 8.0
CTX_SCALE_K: float = 32.0
PREFILL_CTX_ALPHA: float = 0.30
DECODE_CTX_ALPHA: float = 1.00
KV_VRAM_CTX_ALPHA: float = 0.30
CACHED_PREFILL_WEIGHT: float = 0.20
DECODE_BASE_WEIGHT: float = 4.0
REF_WORKLOAD_WEIGHT: float = 1.60  # 0.80 * 1.0 + 0.20 * 4.0 at C = 8k, cache = 0
EPS: float = 1e-12

# ---------------------------------------------------------------------------
# Public Reference Presets (clearly labeled adjustable reference defaults)
# ---------------------------------------------------------------------------
API_TIERS: Dict[str, Dict[str, Any]] = {
    "fast": {
        "id": "fast",
        "label": "Fast / Mini (轻量高速档)",
        "api_input_per_1m": 0.25,
        "api_cached_input_per_1m": 0.05,
        "api_output_per_1m": 2.00,
        "notes": "Public reference fast/mini API tier ($0.25 in / $0.05 cached / $2.00 out per 1M tokens)",
    },
    "mid": {
        "id": "mid",
        "label": "Mid / Workhorse (主力推理档)",
        "api_input_per_1m": 1.50,
        "api_cached_input_per_1m": 0.30,
        "api_output_per_1m": 6.00,
        "notes": "Public reference mid/workhorse API tier ($1.50 in / $0.30 cached / $6.00 out per 1M tokens)",
    },
    "frontier": {
        "id": "frontier",
        "label": "Frontier (旗舰推理档)",
        "api_input_per_1m": 3.00,
        "api_cached_input_per_1m": 0.30,
        "api_output_per_1m": 15.00,
        "notes": "Public reference frontier API tier ($3.00 in / $0.30 cached / $15.00 out per 1M tokens)",
    },
}

GPU_PRESETS: Dict[str, Dict[str, Any]] = {
    "h100_rental": {
        "id": "h100_rental",
        "label": "H100 SXM 80GB · 云租用 (~$3.01/hr)",
        "gpu_monthly_cost_usd": 2200.0,
        "base_sustained_tps_per_gpu": 1200.0,
        "gpus_per_replica": 2,
        "notes": "Public cloud rental reference ~$2,200/GPU/mo; TP=2 per 70B FP8 replica with KV headroom",
    },
    "h100_capex": {
        "id": "h100_capex",
        "label": "H100 SXM 80GB · 3年自购摊销+机柜电费",
        "gpu_monthly_cost_usd": 1250.0,
        "base_sustained_tps_per_gpu": 1200.0,
        "gpus_per_replica": 2,
        "notes": "36-mo capex amortization (~$35k/36=$972) + ~$278/mo power/cooling/colo/network",
    },
    "h200_rental": {
        "id": "h200_rental",
        "label": "H200 SXM 141GB · 云租用 (~$3.90/hr)",
        "gpu_monthly_cost_usd": 2850.0,
        "base_sustained_tps_per_gpu": 1550.0,
        "gpus_per_replica": 1,
        "notes": "Public cloud rental reference ~$2,850/GPU/mo; 141GB HBM3e fits 70B FP8 on 1 GPU/replica",
    },
    "h200_capex": {
        "id": "h200_capex",
        "label": "H200 SXM 141GB · 3年自购摊销+机柜电费",
        "gpu_monthly_cost_usd": 1550.0,
        "base_sustained_tps_per_gpu": 1550.0,
        "gpus_per_replica": 1,
        "notes": "36-mo capex amortization (~$44k/36=$1,222) + ~$328/mo power/cooling/colo/network",
    },
    "l40s_rental": {
        "id": "l40s_rental",
        "label": "L40S 48GB · 云租用 (~$1.30/hr)",
        "gpu_monthly_cost_usd": 950.0,
        "base_sustained_tps_per_gpu": 550.0,
        "gpus_per_replica": 2,
        "notes": "Public cloud rental reference ~$950/GPU/mo; TP=2 for mid-sized 32B-class quantized serving",
    },
    "l40s_capex": {
        "id": "l40s_capex",
        "label": "L40S 48GB · 3年自购摊销+机柜电费",
        "gpu_monthly_cost_usd": 520.0,
        "base_sustained_tps_per_gpu": 550.0,
        "gpus_per_replica": 2,
        "notes": "36-mo capex amortization (~$13k/36=$361) + ~$159/mo power/cooling/colo/network",
    },
}


@dataclass(frozen=True)
class TCOParams:
    daily_tokens_m: float = 300.0
    input_ratio: float = 0.80
    prefix_cache_hit_rate: float = 0.0
    avg_context_k: float = 8.0
    peak_to_avg_ratio: float = 3.0
    ha_enabled: bool = True
    gpu_monthly_cost_usd: float = 2200.0
    base_sustained_tps_per_gpu: float = 1200.0
    gpus_per_replica: int = 2
    ops_fte: float = 0.5
    fte_annual_cost_usd: float = 180000.0
    api_input_per_1m: float = 1.50
    api_cached_input_per_1m: float = 0.30
    api_output_per_1m: float = 6.00
    days_per_month: float = DEFAULT_DAYS_PER_MONTH

    def validate(self) -> None:
        if self.daily_tokens_m <= 0:
            raise ValueError("daily_tokens_m must be > 0")
        if not (0.0 <= self.input_ratio <= 1.0):
            raise ValueError("input_ratio must be in [0, 1]")
        if not (0.0 <= self.prefix_cache_hit_rate <= 1.0):
            raise ValueError("prefix_cache_hit_rate must be in [0, 1]")
        if self.avg_context_k <= 0:
            raise ValueError("avg_context_k must be > 0")
        if self.peak_to_avg_ratio < 1.0:
            raise ValueError("peak_to_avg_ratio must be >= 1.0")
        if self.gpu_monthly_cost_usd < 0:
            raise ValueError("gpu_monthly_cost_usd must be >= 0")
        if self.base_sustained_tps_per_gpu <= 0:
            raise ValueError("base_sustained_tps_per_gpu must be > 0")
        if self.gpus_per_replica < 1:
            raise ValueError("gpus_per_replica must be >= 1")
        if self.ops_fte < 0:
            raise ValueError("ops_fte must be >= 0")
        if self.fte_annual_cost_usd < 0:
            raise ValueError("fte_annual_cost_usd must be >= 0")
        if self.api_input_per_1m < 0 or self.api_cached_input_per_1m < 0 or self.api_output_per_1m < 0:
            raise ValueError("API token prices must be >= 0")
        if self.days_per_month <= 0:
            raise ValueError("days_per_month must be > 0")


@dataclass(frozen=True)
class TCOResult:
    api_monthly_usd: float
    self_host_monthly_usd: float
    self_host_gpu_monthly_usd: float
    self_host_ops_monthly_usd: float
    api_effective_cost_per_1m_blended: float
    self_host_effective_cost_per_1m_blended: float
    self_host_marginal_floor_per_1m: float
    required_active_replicas: int
    required_replicas: int
    required_gpus: int
    avg_tps: float
    peak_tps: float
    effective_tps_per_gpu: float
    context_efficiency_multiplier: float
    avg_gpu_utilization_pct: float
    peak_gpu_utilization_pct: float
    monthly_tokens_m: float
    monthly_savings_self_host_usd: float
    breakeven_daily_tokens_m: Optional[float]
    winner: str

    def to_dict(self, round_digits: Optional[int] = None) -> Dict[str, Any]:
        raw = asdict(self)
        if round_digits is None:
            return raw
        out: Dict[str, Any] = {}
        for k, v in raw.items():
            if isinstance(v, float):
                out[k] = round(v, round_digits)
            else:
                out[k] = v
        return out


def compute_effective_tps_per_gpu(
    base_sustained_tps_per_gpu: float,
    avg_context_k: float,
    input_ratio: float,
    prefix_cache_hit_rate: float,
) -> Tuple[float, float]:
    """Return (effective_tps_per_gpu, context_efficiency_multiplier)."""
    prefill_unit = (1.0 + PREFILL_CTX_ALPHA * (avg_context_k / CTX_SCALE_K)) / (
        1.0 + PREFILL_CTX_ALPHA * (REF_CONTEXT_K / CTX_SCALE_K)
    )
    decode_unit = DECODE_BASE_WEIGHT * (
        (1.0 + DECODE_CTX_ALPHA * (avg_context_k / CTX_SCALE_K))
        / (1.0 + DECODE_CTX_ALPHA * (REF_CONTEXT_K / CTX_SCALE_K))
    )
    kv_vram_factor = (1.0 + KV_VRAM_CTX_ALPHA * (REF_CONTEXT_K / CTX_SCALE_K)) / (
        1.0 + KV_VRAM_CTX_ALPHA * (avg_context_k / CTX_SCALE_K)
    )
    cached_prefill_unit = CACHED_PREFILL_WEIGHT * prefill_unit
    output_ratio = 1.0 - input_ratio
    workload_weight = (
        input_ratio
        * ((1.0 - prefix_cache_hit_rate) * prefill_unit + prefix_cache_hit_rate * cached_prefill_unit)
        + output_ratio * decode_unit
    )
    eff_multiplier = (REF_WORKLOAD_WEIGHT / workload_weight) * kv_vram_factor
    return base_sustained_tps_per_gpu * eff_multiplier, eff_multiplier


def compute_api_blended_per_1m(
    input_ratio: float,
    prefix_cache_hit_rate: float,
    api_input_per_1m: float,
    api_cached_input_per_1m: float,
    api_output_per_1m: float,
) -> float:
    """Blended API price in USD per 1M total tokens (input + output)."""
    effective_input_price = (
        (1.0 - prefix_cache_hit_rate) * api_input_per_1m
        + prefix_cache_hit_rate * api_cached_input_per_1m
    )
    return input_ratio * effective_input_price + (1.0 - input_ratio) * api_output_per_1m


def compute_breakeven_daily_tokens_m(
    params: TCOParams,
    effective_tps_per_gpu: float,
    api_blended_per_1m: float,
) -> Optional[float]:
    """
    Compute exact sustained daily million-token crossover where self-hosting
    becomes cheaper than API and stays cheaper for ALL higher volumes (never
    flipping back on subsequent discrete replica additions).

    Returns None if self-hosting can never beat API under these parameters.
    """
    ops_monthly = params.ops_fte * (params.fte_annual_cost_usd / 12.0)
    s_gpu = params.gpus_per_replica * params.gpu_monthly_cost_usd
    c_api_daily = api_blended_per_1m * params.days_per_month
    replica_tps = effective_tps_per_gpu * params.gpus_per_replica
    d_step = (replica_tps / params.peak_to_avg_ratio) * SECONDS_PER_DAY / 1_000_000.0
    s_api = c_api_daily * d_step

    if c_api_daily <= 0.0:
        return None
    if s_gpu <= 0.0 and ops_monthly <= 0.0:
        return 0.0
    if s_api <= s_gpu + EPS:
        return None

    ha_extra = 1 if params.ha_enabled else 0
    raw_r = ((1 + ha_extra) * s_gpu + ops_monthly) / (s_api - s_gpu)
    r_sustained = max(1, int(math.ceil(raw_r - EPS)))
    c_self_r = (r_sustained + ha_extra) * s_gpu + ops_monthly
    return c_self_r / c_api_daily


def evaluate_tco(params: TCOParams) -> TCOResult:
    """Evaluate complete monthly TCO, sizing, utilization, and break-even metrics."""
    params.validate()

    effective_tps_per_gpu, eff_multiplier = compute_effective_tps_per_gpu(
        base_sustained_tps_per_gpu=params.base_sustained_tps_per_gpu,
        avg_context_k=params.avg_context_k,
        input_ratio=params.input_ratio,
        prefix_cache_hit_rate=params.prefix_cache_hit_rate,
    )

    api_blended = compute_api_blended_per_1m(
        input_ratio=params.input_ratio,
        prefix_cache_hit_rate=params.prefix_cache_hit_rate,
        api_input_per_1m=params.api_input_per_1m,
        api_cached_input_per_1m=params.api_cached_input_per_1m,
        api_output_per_1m=params.api_output_per_1m,
    )

    monthly_tokens_m = params.daily_tokens_m * params.days_per_month
    api_monthly_usd = monthly_tokens_m * api_blended

    avg_tps = (params.daily_tokens_m * 1_000_000.0) / SECONDS_PER_DAY
    peak_tps = avg_tps * params.peak_to_avg_ratio
    replica_tps = effective_tps_per_gpu * params.gpus_per_replica

    active_replicas = max(1, int(math.ceil(peak_tps / replica_tps - EPS)))
    required_replicas = max(2, active_replicas + 1) if params.ha_enabled else active_replicas
    required_gpus = required_replicas * params.gpus_per_replica

    gpu_monthly_usd = required_gpus * params.gpu_monthly_cost_usd
    ops_monthly_usd = params.ops_fte * (params.fte_annual_cost_usd / 12.0)
    self_host_monthly_usd = gpu_monthly_usd + ops_monthly_usd
    self_host_blended = self_host_monthly_usd / monthly_tokens_m

    d_step_gpu = (effective_tps_per_gpu / params.peak_to_avg_ratio) * SECONDS_PER_DAY / 1_000_000.0
    marginal_floor_per_1m = params.gpu_monthly_cost_usd / (d_step_gpu * params.days_per_month)

    cluster_tps_capacity = required_gpus * effective_tps_per_gpu
    avg_util_pct = (avg_tps / cluster_tps_capacity) * 100.0
    peak_util_pct = (peak_tps / cluster_tps_capacity) * 100.0

    breakeven = compute_breakeven_daily_tokens_m(
        params=params,
        effective_tps_per_gpu=effective_tps_per_gpu,
        api_blended_per_1m=api_blended,
    )

    diff = api_monthly_usd - self_host_monthly_usd
    if abs(diff) <= 1e-6:
        winner = "tie"
    elif diff > 0:
        winner = "self_host"
    else:
        winner = "api"

    return TCOResult(
        api_monthly_usd=api_monthly_usd,
        self_host_monthly_usd=self_host_monthly_usd,
        self_host_gpu_monthly_usd=gpu_monthly_usd,
        self_host_ops_monthly_usd=ops_monthly_usd,
        api_effective_cost_per_1m_blended=api_blended,
        self_host_effective_cost_per_1m_blended=self_host_blended,
        self_host_marginal_floor_per_1m=marginal_floor_per_1m,
        required_active_replicas=active_replicas,
        required_replicas=required_replicas,
        required_gpus=required_gpus,
        avg_tps=avg_tps,
        peak_tps=peak_tps,
        effective_tps_per_gpu=effective_tps_per_gpu,
        context_efficiency_multiplier=eff_multiplier,
        avg_gpu_utilization_pct=avg_util_pct,
        peak_gpu_utilization_pct=peak_util_pct,
        monthly_tokens_m=monthly_tokens_m,
        monthly_savings_self_host_usd=diff,
        breakeven_daily_tokens_m=breakeven,
        winner=winner,
    )


def build_params(
    gpu_preset_id: str = "h100_rental",
    api_tier_id: str = "mid",
    **overrides: Any,
) -> TCOParams:
    gpu = GPU_PRESETS[gpu_preset_id]
    api = API_TIERS[api_tier_id]
    base_kwargs: Dict[str, Any] = {
        "gpu_monthly_cost_usd": gpu["gpu_monthly_cost_usd"],
        "base_sustained_tps_per_gpu": gpu["base_sustained_tps_per_gpu"],
        "gpus_per_replica": gpu["gpus_per_replica"],
        "api_input_per_1m": api["api_input_per_1m"],
        "api_cached_input_per_1m": api["api_cached_input_per_1m"],
        "api_output_per_1m": api["api_output_per_1m"],
    }
    base_kwargs.update(overrides)
    return TCOParams(**base_kwargs)


def generate_scenarios_payload() -> Dict[str, Any]:
    """Generate comprehensive verified benchmark scenario tables and diagram data."""
    daily_volumes_m = [10, 50, 100, 300, 1000, 3000]

    profiles = [
        {
            "id": "h100_rental_naive_0fte_8k_0c",
            "label": "Naive H100 Rental (0 FTE, 1x avg, No HA, 8k, 0% cache)",
            "gpu_preset": "h100_rental",
            "overrides": {
                "ops_fte": 0.0,
                "peak_to_avg_ratio": 1.0,
                "ha_enabled": False,
                "avg_context_k": 8.0,
                "prefix_cache_hit_rate": 0.0,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h100_rental_prod_05fte_8k_0c",
            "label": "Realistic H100 Rental (0.5 FTE, 3x peak, HA N+1, 8k, 0% cache)",
            "gpu_preset": "h100_rental",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 8.0,
                "prefix_cache_hit_rate": 0.0,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h100_rental_prod_10fte_8k_0c",
            "label": "Realistic H100 Rental (1.0 FTE, 3x peak, HA N+1, 8k, 0% cache)",
            "gpu_preset": "h100_rental",
            "overrides": {
                "ops_fte": 1.0,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 8.0,
                "prefix_cache_hit_rate": 0.0,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h100_rental_prod_05fte_8k_60c",
            "label": "Realistic H100 Rental (0.5 FTE, 3x peak, HA N+1, 8k, 60% cache)",
            "gpu_preset": "h100_rental",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 8.0,
                "prefix_cache_hit_rate": 0.60,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h100_rental_prod_05fte_64k_0c",
            "label": "Realistic H100 Rental (0.5 FTE, 3x peak, HA N+1, 64k, 0% cache)",
            "gpu_preset": "h100_rental",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 64.0,
                "prefix_cache_hit_rate": 0.0,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h100_rental_prod_05fte_64k_60c",
            "label": "Realistic H100 Rental (0.5 FTE, 3x peak, HA N+1, 64k, 60% cache)",
            "gpu_preset": "h100_rental",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 64.0,
                "prefix_cache_hit_rate": 0.60,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h100_capex_prod_05fte_8k_0c",
            "label": "Owned 3yr Capex H100 (0.5 FTE, 3x peak, HA N+1, 8k, 0% cache)",
            "gpu_preset": "h100_capex",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 8.0,
                "prefix_cache_hit_rate": 0.0,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h100_capex_prod_05fte_8k_60c",
            "label": "Owned 3yr Capex H100 (0.5 FTE, 3x peak, HA N+1, 8k, 60% cache)",
            "gpu_preset": "h100_capex",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 8.0,
                "prefix_cache_hit_rate": 0.60,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h100_capex_prod_05fte_64k_60c",
            "label": "Owned 3yr Capex H100 (0.5 FTE, 3x peak, HA N+1, 64k, 60% cache)",
            "gpu_preset": "h100_capex",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 64.0,
                "prefix_cache_hit_rate": 0.60,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h200_rental_prod_05fte_8k_0c",
            "label": "Realistic H200 Rental (0.5 FTE, 3x peak, HA N+1, 8k, 0% cache)",
            "gpu_preset": "h200_rental",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 8.0,
                "prefix_cache_hit_rate": 0.0,
                "input_ratio": 0.80,
            },
        },
        {
            "id": "h200_capex_prod_05fte_8k_0c",
            "label": "Owned 3yr Capex H200 (0.5 FTE, 3x peak, HA N+1, 8k, 0% cache)",
            "gpu_preset": "h200_capex",
            "overrides": {
                "ops_fte": 0.5,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "avg_context_k": 8.0,
                "prefix_cache_hit_rate": 0.0,
                "input_ratio": 0.80,
            },
        },
    ]

    breakeven_summary: Dict[str, Any] = {}
    volume_matrix: Dict[str, Any] = {}

    for prof in profiles:
        pid = prof["id"]
        breakeven_summary[pid] = {
            "label": prof["label"],
            "gpu_preset": prof["gpu_preset"],
            "assumptions": prof["overrides"],
            "tiers": {},
        }
        volume_matrix[pid] = {
            "label": prof["label"],
            "by_daily_tokens_m": {},
        }
        for tier_id in ("fast", "mid", "frontier"):
            sample_p = build_params(
                gpu_preset_id=prof["gpu_preset"],
                api_tier_id=tier_id,
                daily_tokens_m=300.0,
                **prof["overrides"],
            )
            sample_r = evaluate_tco(sample_p)
            breakeven_summary[pid]["tiers"][tier_id] = {
                "api_effective_cost_per_1m_blended": round(sample_r.api_effective_cost_per_1m_blended, 4),
                "self_host_marginal_floor_per_1m": round(sample_r.self_host_marginal_floor_per_1m, 4),
                "effective_tps_per_gpu": round(sample_r.effective_tps_per_gpu, 2),
                "breakeven_daily_tokens_m": (
                    round(sample_r.breakeven_daily_tokens_m, 2)
                    if sample_r.breakeven_daily_tokens_m is not None
                    else None
                ),
            }

        for vol in daily_volumes_m:
            row_tiers: Dict[str, Any] = {}
            base_self_info: Dict[str, Any] = {}
            for tier_id in ("fast", "mid", "frontier"):
                p = build_params(
                    gpu_preset_id=prof["gpu_preset"],
                    api_tier_id=tier_id,
                    daily_tokens_m=float(vol),
                    **prof["overrides"],
                )
                r = evaluate_tco(p)
                if not base_self_info:
                    base_self_info = {
                        "self_host_monthly_usd": round(r.self_host_monthly_usd, 2),
                        "self_host_gpu_monthly_usd": round(r.self_host_gpu_monthly_usd, 2),
                        "self_host_ops_monthly_usd": round(r.self_host_ops_monthly_usd, 2),
                        "self_host_effective_cost_per_1m_blended": round(
                            r.self_host_effective_cost_per_1m_blended, 4
                        ),
                        "required_replicas": r.required_replicas,
                        "required_gpus": r.required_gpus,
                        "avg_gpu_utilization_pct": round(r.avg_gpu_utilization_pct, 2),
                        "peak_gpu_utilization_pct": round(r.peak_gpu_utilization_pct, 2),
                    }
                row_tiers[tier_id] = {
                    "api_monthly_usd": round(r.api_monthly_usd, 2),
                    "api_effective_cost_per_1m_blended": round(r.api_effective_cost_per_1m_blended, 4),
                    "monthly_savings_self_host_usd": round(r.monthly_savings_self_host_usd, 2),
                    "winner": r.winner,
                    "breakeven_daily_tokens_m": (
                        round(r.breakeven_daily_tokens_m, 2)
                        if r.breakeven_daily_tokens_m is not None
                        else None
                    ),
                }
            volume_matrix[pid]["by_daily_tokens_m"][str(vol)] = {
                "daily_tokens_m": vol,
                "monthly_tokens_m": vol * int(DEFAULT_DAYS_PER_MONTH),
                "self_host": base_self_info,
                "api_tiers": row_tiers,
            }

    # 4 Interactive UI Quick Scenario Presets
    ui_presets_spec = [
        {
            "id": "startup_50m",
            "label": "初创团队 · 50M/天",
            "gpu_preset": "h100_rental",
            "api_tier": "mid",
            "overrides": {
                "daily_tokens_m": 50.0,
                "input_ratio": 0.80,
                "prefix_cache_hit_rate": 0.20,
                "avg_context_k": 8.0,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "ops_fte": 0.5,
                "fte_annual_cost_usd": 180000.0,
            },
        },
        {
            "id": "mid_300m_peak3x",
            "label": "中型业务 · 300M/天 · 峰谷 3x",
            "gpu_preset": "h100_rental",
            "api_tier": "mid",
            "overrides": {
                "daily_tokens_m": 300.0,
                "input_ratio": 0.80,
                "prefix_cache_hit_rate": 0.30,
                "avg_context_k": 8.0,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "ops_fte": 0.5,
                "fte_annual_cost_usd": 180000.0,
            },
        },
        {
            "id": "long_ctx_agent_64k",
            "label": "长上下文 Agent · 64k · 高缓存 70%",
            "gpu_preset": "h100_rental",
            "api_tier": "frontier",
            "overrides": {
                "daily_tokens_m": 300.0,
                "input_ratio": 0.90,
                "prefix_cache_hit_rate": 0.70,
                "avg_context_k": 64.0,
                "peak_to_avg_ratio": 3.0,
                "ha_enabled": True,
                "ops_fte": 0.5,
                "fte_annual_cost_usd": 180000.0,
            },
        },
        {
            "id": "heavy_selfhost_2b",
            "label": "重度自建候选 · 2B/天",
            "gpu_preset": "h100_capex",
            "api_tier": "mid",
            "overrides": {
                "daily_tokens_m": 2000.0,
                "input_ratio": 0.80,
                "prefix_cache_hit_rate": 0.20,
                "avg_context_k": 8.0,
                "peak_to_avg_ratio": 2.5,
                "ha_enabled": True,
                "ops_fte": 1.0,
                "fte_annual_cost_usd": 180000.0,
            },
        },
    ]

    ui_presets: Dict[str, Any] = {}
    for spec in ui_presets_spec:
        p = build_params(
            gpu_preset_id=spec["gpu_preset"],
            api_tier_id=spec["api_tier"],
            **spec["overrides"],
        )
        r = evaluate_tco(p)
        ui_presets[spec["id"]] = {
            "label": spec["label"],
            "gpu_preset": spec["gpu_preset"],
            "api_tier": spec["api_tier"],
            "params": asdict(p),
            "result": r.to_dict(round_digits=4),
        }

    # Log-spaced curve data (10M -> 5,000M/day) for the publication SVG diagram
    log_min = math.log10(10.0)
    log_max = math.log10(5000.0)
    n_points = 120
    curve_volumes = [
        round(10.0 ** (log_min + (log_max - log_min) * i / (n_points - 1)), 4)
        for i in range(n_points)
    ]

    def sample_curve(gpu_preset_id: str, **ov: Any) -> List[Dict[str, float]]:
        pts: List[Dict[str, float]] = []
        for v in curve_volumes:
            p = build_params(gpu_preset_id=gpu_preset_id, api_tier_id="mid", daily_tokens_m=v, **ov)
            r = evaluate_tco(p)
            pts.append(
                {
                    "daily_tokens_m": v,
                    "self_host_per_1m": round(r.self_host_effective_cost_per_1m_blended, 4),
                    "self_host_monthly_usd": round(r.self_host_monthly_usd, 2),
                    "required_gpus": r.required_gpus,
                    "avg_gpu_utilization_pct": round(r.avg_gpu_utilization_pct, 2),
                }
            )
        return pts

    diagram_series = {
        "x_range_daily_tokens_m": [10.0, 5000.0],
        "reference_workload": "8k avg context, 80% input / 20% output, 0% prefix cache, 30 days/month",
        "api_horizontal_lines_per_1m": {
            tier_id: round(
                compute_api_blended_per_1m(
                    0.80,
                    0.0,
                    API_TIERS[tier_id]["api_input_per_1m"],
                    API_TIERS[tier_id]["api_cached_input_per_1m"],
                    API_TIERS[tier_id]["api_output_per_1m"],
                ),
                4,
            )
            for tier_id in ("fast", "mid", "frontier")
        },
        "curves": {
            "h100_rental_naive": sample_curve(
                "h100_rental", ops_fte=0.0, peak_to_avg_ratio=1.0, ha_enabled=False, avg_context_k=8.0, prefix_cache_hit_rate=0.0
            ),
            "h100_rental_realistic": sample_curve(
                "h100_rental", ops_fte=0.5, peak_to_avg_ratio=3.0, ha_enabled=True, avg_context_k=8.0, prefix_cache_hit_rate=0.0
            ),
            "h100_capex_realistic": sample_curve(
                "h100_capex", ops_fte=0.5, peak_to_avg_ratio=3.0, ha_enabled=True, avg_context_k=8.0, prefix_cache_hit_rate=0.0
            ),
        },
        "key_crossovers_daily_tokens_m": {
            "naive_h100_rental_vs_mid": breakeven_summary["h100_rental_naive_0fte_8k_0c"]["tiers"]["mid"]["breakeven_daily_tokens_m"],
            "naive_h100_rental_vs_frontier": breakeven_summary["h100_rental_naive_0fte_8k_0c"]["tiers"]["frontier"]["breakeven_daily_tokens_m"],
            "realistic_h100_rental_vs_mid": breakeven_summary["h100_rental_prod_05fte_8k_0c"]["tiers"]["mid"]["breakeven_daily_tokens_m"],
            "realistic_h100_rental_vs_frontier": breakeven_summary["h100_rental_prod_05fte_8k_0c"]["tiers"]["frontier"]["breakeven_daily_tokens_m"],
            "realistic_h100_capex_vs_mid": breakeven_summary["h100_capex_prod_05fte_8k_0c"]["tiers"]["mid"]["breakeven_daily_tokens_m"],
            "realistic_h100_capex_vs_frontier": breakeven_summary["h100_capex_prod_05fte_8k_0c"]["tiers"]["frontier"]["breakeven_daily_tokens_m"],
        },
    }

    return {
        "schema_version": "1.0.0",
        "title": "2027 GPU Self-Hosting vs API TCO Break-Even Verified Scenarios",
        "disclaimer": (
            "All GPU rental/capex rates, throughput baselines, FTE costs, and API tiers "
            "are transparent public benchmark reference assumptions, not proprietary pricing."
        ),
        "constants": {
            "seconds_per_day": SECONDS_PER_DAY,
            "days_per_month": DEFAULT_DAYS_PER_MONTH,
            "ref_context_k": REF_CONTEXT_K,
            "ctx_scale_k": CTX_SCALE_K,
            "prefill_ctx_alpha": PREFILL_CTX_ALPHA,
            "decode_ctx_alpha": DECODE_CTX_ALPHA,
            "kv_vram_ctx_alpha": KV_VRAM_CTX_ALPHA,
            "cached_prefill_weight": CACHED_PREFILL_WEIGHT,
            "decode_base_weight": DECODE_BASE_WEIGHT,
            "ref_workload_weight": REF_WORKLOAD_WEIGHT,
            "default_fte_annual_cost_usd": 180000.0,
        },
        "api_tiers": API_TIERS,
        "gpu_presets": GPU_PRESETS,
        "breakeven_summary": breakeven_summary,
        "volume_matrix": volume_matrix,
        "ui_presets": ui_presets,
        "diagram_series": diagram_series,
    }


def write_scenarios_json(output_path: str) -> Dict[str, Any]:
    payload = generate_scenarios_payload()
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="2027 GPU Self-Hosting vs API TCO Engine")
    parser.add_argument(
        "--write-scenarios",
        type=str,
        default="",
        help="Write verified benchmark scenarios JSON to the given path.",
    )
    parser.add_argument(
        "--eval-json",
        type=str,
        default="",
        help="Evaluate a JSON array of TCOParams dicts and print results as JSON (for cross-language parity checks).",
    )
    args = parser.parse_args()

    if args.write_scenarios:
        write_scenarios_json(args.write_scenarios)
        print(f"Wrote scenarios JSON to {args.write_scenarios}")
    elif args.eval_json:
        vectors = json.loads(args.eval_json)
        results = [evaluate_tco(TCOParams(**v)).to_dict() for v in vectors]
        print(json.dumps(results))
    else:
        default_res = evaluate_tco(TCOParams())
        print(json.dumps(default_res.to_dict(round_digits=4), indent=2))


if __name__ == "__main__":
    main()

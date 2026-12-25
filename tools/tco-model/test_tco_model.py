#!/usr/bin/env python3
"""Comprehensive unit test suite for tco_model.py (>= 16 tests)."""

from __future__ import annotations

import math
import unittest

from tco_model import (
    API_TIERS,
    GPU_PRESETS,
    TCOParams,
    build_params,
    compute_api_blended_per_1m,
    compute_effective_tps_per_gpu,
    evaluate_tco,
    generate_scenarios_payload,
)


class TestTCOModel(unittest.TestCase):
    def test_01_reference_workload_calibration(self) -> None:
        """At reference 8k context, 80/20 input/output, 0% cache, multiplier is exact 1.0."""
        eff_tps, mult = compute_effective_tps_per_gpu(1200.0, 8.0, 0.80, 0.0)
        self.assertAlmostEqual(mult, 1.0, places=12)
        self.assertAlmostEqual(eff_tps, 1200.0, places=12)

    def test_02_api_blended_pricing_all_tiers(self) -> None:
        """Verify exact blended API prices with 0% and 60% prefix cache across Fast/Mid/Frontier."""
        # 80% input, 20% output, 0% cache
        fast_0 = compute_api_blended_per_1m(0.80, 0.0, 0.25, 0.05, 2.00)
        mid_0 = compute_api_blended_per_1m(0.80, 0.0, 1.50, 0.30, 6.00)
        frontier_0 = compute_api_blended_per_1m(0.80, 0.0, 3.00, 0.30, 15.00)
        self.assertAlmostEqual(fast_0, 0.60, places=10)
        self.assertAlmostEqual(mid_0, 2.40, places=10)
        self.assertAlmostEqual(frontier_0, 5.40, places=10)

        # 60% prefix cache strictly reduces API price on every tier
        mid_60 = compute_api_blended_per_1m(0.80, 0.60, 1.50, 0.30, 6.00)
        expected_mid_60 = 0.80 * (0.40 * 1.50 + 0.60 * 0.30) + 0.20 * 6.00
        self.assertAlmostEqual(mid_60, expected_mid_60, places=10)
        self.assertLess(mid_60, mid_0)

    def test_03_monotonicity_in_daily_tokens(self) -> None:
        """API cost strictly increases and self-host cost is non-decreasing with daily volume."""
        vols = [5, 10, 50, 100, 300, 1000, 3000, 10000]
        prev_api = 0.0
        prev_self = 0.0
        prev_gpus = 0
        for v in vols:
            res = evaluate_tco(build_params("h100_rental", "mid", daily_tokens_m=float(v)))
            self.assertGreater(res.api_monthly_usd, prev_api)
            self.assertGreaterEqual(res.self_host_monthly_usd, prev_self)
            self.assertGreaterEqual(res.required_gpus, prev_gpus)
            self.assertGreater(res.self_host_effective_cost_per_1m_blended, res.self_host_marginal_floor_per_1m)
            prev_api = res.api_monthly_usd
            prev_self = res.self_host_monthly_usd
            prev_gpus = res.required_gpus

    def test_04_ha_minimum_replicas_and_n_plus_1(self) -> None:
        """Production HA enforces min 2 replicas at tiny volume and active+1 at higher volumes."""
        tiny_ha = evaluate_tco(build_params("h100_rental", "mid", daily_tokens_m=1.0, ha_enabled=True))
        tiny_no_ha = evaluate_tco(build_params("h100_rental", "mid", daily_tokens_m=1.0, ha_enabled=False))
        self.assertEqual(tiny_ha.required_active_replicas, 1)
        self.assertEqual(tiny_ha.required_replicas, 2)
        self.assertEqual(tiny_ha.required_gpus, 4)  # 2 replicas * 2 H100
        self.assertEqual(tiny_no_ha.required_replicas, 1)
        self.assertEqual(tiny_no_ha.required_gpus, 2)

        med_ha = evaluate_tco(build_params("h100_rental", "mid", daily_tokens_m=300.0, ha_enabled=True))
        med_no_ha = evaluate_tco(build_params("h100_rental", "mid", daily_tokens_m=300.0, ha_enabled=False))
        self.assertEqual(med_ha.required_active_replicas, med_no_ha.required_active_replicas)
        self.assertEqual(med_ha.required_replicas, med_ha.required_active_replicas + 1)
        self.assertEqual(med_no_ha.required_replicas, med_no_ha.required_active_replicas)

    def test_05_peak_to_average_scaling_and_utilization_bound(self) -> None:
        """Higher diurnal peak_to_avg_ratio increases GPUs, bounds avg utilization, and shifts breakeven right."""
        peaks = [1.0, 2.0, 3.0, 4.0]
        prev_gpus = 0
        prev_be = 0.0
        for p in peaks:
            res = evaluate_tco(
                build_params("h100_rental", "frontier", daily_tokens_m=300.0, peak_to_avg_ratio=p)
            )
            self.assertGreaterEqual(res.required_gpus, prev_gpus)
            self.assertLessEqual(res.avg_gpu_utilization_pct, 100.0 / p + 1e-9)
            self.assertLessEqual(res.peak_gpu_utilization_pct, 100.0 + 1e-9)
            self.assertIsNotNone(res.breakeven_daily_tokens_m)
            assert res.breakeven_daily_tokens_m is not None
            self.assertGreaterEqual(res.breakeven_daily_tokens_m, prev_be)
            prev_gpus = res.required_gpus
            prev_be = res.breakeven_daily_tokens_m

    def test_06_long_context_kv_cache_degradation(self) -> None:
        """Longer average context strictly reduces effective tok/s/GPU and raises self-host cost/floor."""
        contexts = [4.0, 8.0, 16.0, 32.0, 64.0, 128.0]
        prev_tps = float("inf")
        prev_floor = 0.0
        for ctx in contexts:
            res = evaluate_tco(build_params("h100_rental", "frontier", daily_tokens_m=300.0, avg_context_k=ctx))
            self.assertLess(res.effective_tps_per_gpu, prev_tps)
            self.assertGreater(res.self_host_marginal_floor_per_1m, prev_floor)
            prev_tps = res.effective_tps_per_gpu
            prev_floor = res.self_host_marginal_floor_per_1m

        # 64k context should drop sustained throughput by more than 50% vs 8k at 0% cache
        res_8k = evaluate_tco(build_params("h100_rental", "frontier", avg_context_k=8.0, prefix_cache_hit_rate=0.0))
        res_64k = evaluate_tco(build_params("h100_rental", "frontier", avg_context_k=64.0, prefix_cache_hit_rate=0.0))
        self.assertLess(res_64k.effective_tps_per_gpu, 0.5 * res_8k.effective_tps_per_gpu)

    def test_07_prefix_cache_impact_api_vs_self_host(self) -> None:
        """Higher prefix cache lowers API bill and boosts self-host prefill, yet shifts Frontier/Mid breakeven right."""
        r0 = evaluate_tco(build_params("h100_rental", "frontier", daily_tokens_m=300.0, prefix_cache_hit_rate=0.0))
        r60 = evaluate_tco(build_params("h100_rental", "frontier", daily_tokens_m=300.0, prefix_cache_hit_rate=0.60))
        self.assertLess(r60.api_monthly_usd, r0.api_monthly_usd)
        self.assertGreater(r60.effective_tps_per_gpu, r0.effective_tps_per_gpu)
        assert r0.breakeven_daily_tokens_m is not None and r60.breakeven_daily_tokens_m is not None
        self.assertGreater(r60.breakeven_daily_tokens_m, r0.breakeven_daily_tokens_m)

    def test_08_ops_fte_shift(self) -> None:
        """Increasing MLOps FTE strictly increases self-host cost and shifts breakeven monotonically rightward."""
        r0 = evaluate_tco(build_params("h100_rental", "frontier", ops_fte=0.0))
        r05 = evaluate_tco(build_params("h100_rental", "frontier", ops_fte=0.5))
        r10 = evaluate_tco(build_params("h100_rental", "frontier", ops_fte=1.0))
        self.assertEqual(r0.self_host_ops_monthly_usd, 0.0)
        self.assertAlmostEqual(r05.self_host_ops_monthly_usd, 7500.0, places=6)
        self.assertAlmostEqual(r10.self_host_ops_monthly_usd, 15000.0, places=6)
        assert r0.breakeven_daily_tokens_m is not None
        assert r05.breakeven_daily_tokens_m is not None
        assert r10.breakeven_daily_tokens_m is not None
        self.assertLess(r0.breakeven_daily_tokens_m, r05.breakeven_daily_tokens_m)
        self.assertLess(r05.breakeven_daily_tokens_m, r10.breakeven_daily_tokens_m)

    def test_09_naive_illusion_vs_production_reality_gap(self) -> None:
        """Realistic HA + 3x peak + 0.5 FTE pushes Mid-API H100 rental breakeven >20x above naive estimate."""
        naive = evaluate_tco(
            build_params("h100_rental", "mid", ops_fte=0.0, peak_to_avg_ratio=1.0, ha_enabled=False)
        )
        real = evaluate_tco(
            build_params("h100_rental", "mid", ops_fte=0.5, peak_to_avg_ratio=3.0, ha_enabled=True)
        )
        assert naive.breakeven_daily_tokens_m is not None and real.breakeven_daily_tokens_m is not None
        self.assertGreater(real.breakeven_daily_tokens_m / naive.breakeven_daily_tokens_m, 20.0)

    def test_10_crossover_exactness_and_no_flipback(self) -> None:
        """At breakeven_daily_tokens_m, API == self-host; strictly above it, self-host wins across all next steps."""
        cases = [
            build_params("h100_rental", "frontier", ops_fte=0.5, peak_to_avg_ratio=3.0, ha_enabled=True),
            build_params("h100_rental", "mid", ops_fte=0.5, peak_to_avg_ratio=3.0, ha_enabled=True),
            build_params("h100_capex", "mid", ops_fte=1.0, peak_to_avg_ratio=2.5, ha_enabled=True),
            build_params("h200_rental", "frontier", ops_fte=0.5, peak_to_avg_ratio=3.0, ha_enabled=True),
            build_params("h100_rental", "mid", ops_fte=0.0, peak_to_avg_ratio=1.0, ha_enabled=False),
        ]
        for base in cases:
            res = evaluate_tco(base)
            self.assertIsNotNone(res.breakeven_daily_tokens_m)
            be = res.breakeven_daily_tokens_m
            assert be is not None

            # Exact equality at crossover
            at_be = evaluate_tco(TCOParams(**{**base.__dict__, "daily_tokens_m": be}))
            self.assertAlmostEqual(at_be.api_monthly_usd, at_be.self_host_monthly_usd, places=5)

            # Strictly cheaper slightly below? At be * 0.9999 on same step, API must be cheaper
            below = evaluate_tco(TCOParams(**{**base.__dict__, "daily_tokens_m": be * 0.9999}))
            self.assertLess(below.api_monthly_usd, below.self_host_monthly_usd)

            # Sustained win: check right above breakeven AND immediately after next 5 replica boundaries
            replica_tps = res.effective_tps_per_gpu * base.gpus_per_replica
            d_step = (replica_tps / base.peak_to_avg_ratio) * 86400.0 / 1e6
            start_r = at_be.required_active_replicas
            probe_vols = [be * 1.0001, be * 1.05, be * 2.0, be * 5.0]
            for k in range(start_r, start_r + 6):
                probe_vols.append(k * d_step + 1e-4)
            for v in probe_vols:
                if v > be:
                    probe = evaluate_tco(TCOParams(**{**base.__dict__, "daily_tokens_m": v}))
                    self.assertLess(
                        probe.self_host_monthly_usd,
                        probe.api_monthly_usd,
                        f"Self-host flipped back to more expensive at D={v} (be={be})",
                    )

    def test_11_never_breaks_even_returns_none(self) -> None:
        """Fast API vs H100 Rental at 3x peak never breaks even; even 100B/day stays cheaper on API."""
        fast_case = build_params("h100_rental", "fast", daily_tokens_m=100_000.0, peak_to_avg_ratio=3.0)
        res = evaluate_tco(fast_case)
        self.assertIsNone(res.breakeven_daily_tokens_m)
        self.assertEqual(res.winner, "api")
        self.assertLess(res.api_monthly_usd, res.self_host_monthly_usd)

        # 64k context H100 Rental vs Frontier also never breaks even
        ctx64_case = build_params(
            "h100_rental", "frontier", daily_tokens_m=50_000.0, avg_context_k=64.0, peak_to_avg_ratio=3.0
        )
        res64 = evaluate_tco(ctx64_case)
        self.assertIsNone(res64.breakeven_daily_tokens_m)
        self.assertEqual(res64.winner, "api")

    def test_12_capex_vs_rental_ordering(self) -> None:
        """3-year owned Capex+Colo yields lower monthly cost and earlier breakeven than cloud rental."""
        rent = evaluate_tco(build_params("h100_rental", "mid", daily_tokens_m=500.0))
        capex = evaluate_tco(build_params("h100_capex", "mid", daily_tokens_m=500.0))
        self.assertLess(capex.self_host_monthly_usd, rent.self_host_monthly_usd)
        assert rent.breakeven_daily_tokens_m is not None and capex.breakeven_daily_tokens_m is not None
        self.assertLess(capex.breakeven_daily_tokens_m, rent.breakeven_daily_tokens_m)

    def test_13_h200_single_gpu_replica_advantage(self) -> None:
        """H200 (1 GPU/replica) requires 2 HA minimum GPUs vs H100 (2 GPUs/replica) requiring 4 GPUs."""
        h100 = evaluate_tco(build_params("h100_rental", "mid", daily_tokens_m=20.0, ha_enabled=True))
        h200 = evaluate_tco(build_params("h200_rental", "mid", daily_tokens_m=20.0, ha_enabled=True))
        self.assertEqual(h100.required_gpus, 4)
        self.assertEqual(h200.required_gpus, 2)
        self.assertLess(h200.self_host_gpu_monthly_usd, h100.self_host_gpu_monthly_usd)

    def test_14_output_heavy_ratio_increases_both_api_and_gpu_load(self) -> None:
        """Lower input_ratio (more output decode tokens) increases API cost and lowers GPU tok/s."""
        in_heavy = evaluate_tco(build_params("h100_rental", "mid", input_ratio=0.90))
        balanced = evaluate_tco(build_params("h100_rental", "mid", input_ratio=0.50))
        self.assertGreater(balanced.api_effective_cost_per_1m_blended, in_heavy.api_effective_cost_per_1m_blended)
        self.assertLess(balanced.effective_tps_per_gpu, in_heavy.effective_tps_per_gpu)

    def test_15_edge_cases_zero_cost_and_extreme_volumes(self) -> None:
        """Verify extreme small/large volumes and zero-ops/free-API boundary behavior."""
        # Very small volume
        tiny = evaluate_tco(build_params("h100_rental", "mid", daily_tokens_m=0.05))
        self.assertEqual(tiny.required_replicas, 2)
        self.assertGreater(tiny.avg_gpu_utilization_pct, 0.0)

        # Free API -> breakeven is None
        free_api = evaluate_tco(
            TCOParams(api_input_per_1m=0.0, api_cached_input_per_1m=0.0, api_output_per_1m=0.0)
        )
        self.assertIsNone(free_api.breakeven_daily_tokens_m)
        self.assertEqual(free_api.api_monthly_usd, 0.0)

        # Zero self-host cost -> breakeven is 0.0
        free_gpu = evaluate_tco(TCOParams(gpu_monthly_cost_usd=0.0, ops_fte=0.0))
        self.assertEqual(free_gpu.breakeven_daily_tokens_m, 0.0)
        self.assertEqual(free_gpu.winner, "self_host")

    def test_16_validation_rejects_invalid_inputs(self) -> None:
        """Invalid parameters raise ValueError."""
        bad_cases = [
            {"daily_tokens_m": 0.0},
            {"daily_tokens_m": -10.0},
            {"input_ratio": 1.2},
            {"prefix_cache_hit_rate": -0.1},
            {"avg_context_k": 0.0},
            {"peak_to_avg_ratio": 0.5},
            {"gpu_monthly_cost_usd": -100.0},
            {"base_sustained_tps_per_gpu": 0.0},
            {"gpus_per_replica": 0},
            {"ops_fte": -0.5},
            {"api_output_per_1m": -1.0},
            {"days_per_month": 0.0},
        ]
        for kwargs in bad_cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    evaluate_tco(TCOParams(**kwargs))

    def test_17_scenarios_payload_completeness(self) -> None:
        """Generated scenario JSON contains all required volumes, tiers, presets, and diagram curves."""
        payload = generate_scenarios_payload()
        self.assertEqual(set(payload["api_tiers"].keys()), {"fast", "mid", "frontier"})
        self.assertEqual(len(payload["gpu_presets"]), 6)
        self.assertEqual(len(payload["ui_presets"]), 4)
        self.assertIn("h100_rental_prod_05fte_8k_0c", payload["volume_matrix"])
        vols = set(payload["volume_matrix"]["h100_rental_prod_05fte_8k_0c"]["by_daily_tokens_m"].keys())
        self.assertEqual(vols, {"10", "50", "100", "300", "1000", "3000"})
        self.assertEqual(len(payload["diagram_series"]["curves"]["h100_rental_realistic"]), 120)
        # Ensure zero NaN/Inf values
        for pt in payload["diagram_series"]["curves"]["h100_rental_realistic"]:
            self.assertTrue(math.isfinite(pt["self_host_per_1m"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)

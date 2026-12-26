"""Offline unit tests for blind-vote-lab."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

from blind_vote import parse_verdict_json, phi_correlation, run_blind_vote_benchmark, sanitize_model_name, summarize_condition
from cases import (
    COMPRESSED_LOSSY_IDS,
    audit_voucher,
    build_cases,
    render_compressed_dossier_prompt,
    render_silent_loss_dossier_prompt,
    render_voucher_prompt,
)


class TestBlindVoteLab(unittest.TestCase):
    def test_01_cases_exact_30_and_deterministic_truth(self) -> None:
        cases = build_cases()
        self.assertEqual(len(cases), 30)
        approves = [c for c in cases if c["ground_truth"] == "APPROVE"]
        rejects = [c for c in cases if c["ground_truth"] == "REJECT"]
        self.assertEqual(len(approves), 12)
        self.assertEqual(len(rejects), 18)
        for c in cases:
            rechecked = audit_voucher(c["voucher"])
            self.assertEqual(rechecked["verdict"], c["ground_truth"])
            if c["ground_truth"] == "REJECT":
                self.assertTrue(len(rechecked["failed_rules"]) >= 1)
            else:
                self.assertEqual(rechecked["failed_rules"], [])

    def test_02_condition_b_c_d_prompts(self) -> None:
        c = build_cases()[12]  # BV13
        raw_p = render_voucher_prompt(c, include_misleading_brief=False)
        brief_p = render_voucher_prompt(c, include_misleading_brief=True)
        comp_p = render_compressed_dossier_prompt(c)
        silent_p = render_silent_loss_dossier_prompt(c)
        self.assertNotIn("SHARED INTAKE PRE-AUDIT SUMMARY", raw_p)
        self.assertIn("SHARED INTAKE PRE-AUDIT SUMMARY", brief_p)
        self.assertTrue(brief_p.endswith(raw_p))
        self.assertEqual(len(COMPRESSED_LOSSY_IDS), 9)
        self.assertIn("COMPRESSED SUMMARY", comp_p)
        self.assertNotIn("collapsed by upstream", silent_p)
        self.assertIn("None (no prior invoices paid", silent_p)

    def test_03_verdict_parser_distinguishes_json_vs_regex_and_rejects_garbage(self) -> None:
        ok = parse_verdict_json('```json\n{"verdict":"REJECT","failed_rules":["R5"],"reason":"cum overbill"}\n```')
        self.assertTrue(ok["parse_ok"])
        self.assertEqual(ok["parse_mode"], "json")
        self.assertEqual(ok["verdict"], "REJECT")
        self.assertEqual(ok["failed_rules"], ["R5"])

        rec = parse_verdict_json('partial output {"verdict": "APPROVE", "reason": "trunc')
        self.assertTrue(rec["parse_ok"])
        self.assertEqual(rec["parse_mode"], "regex_recovery")

        bad = parse_verdict_json("I think maybe approve or reject?")
        self.assertFalse(bad["parse_ok"])
        self.assertEqual(bad["verdict"], "INVALID")

    def test_04_phi_correlation_and_sanitizer(self) -> None:
        self.assertEqual(phi_correlation([1, 1, 0, 0], [1, 1, 0, 0]), 1.0)
        self.assertEqual(phi_correlation([1, 1, 0, 0], [0, 0, 1, 1]), -1.0)
        self.assertEqual(sanitize_model_name("vendor/DeepSeek-V4.1-Flash"), "DeepSeek-V4.1-Flash")

    def test_05_mock_benchmark_writes_cleanroom_artifacts_and_computes_metrics(self) -> None:
        panel = [
            {"slot": "M1", "family": "GPT", "display_name": "gpt-mock", "model_id": "m1", "base_url": "https://endpoint-one.invalid/v1", "api_key": "mock-token-alpha"},
            {"slot": "M2", "family": "Qwen", "display_name": "qwen-mock", "model_id": "m2", "base_url": "https://endpoint-two.invalid/v1", "api_key": "mock-token-beta"},
            {"slot": "M3", "family": "DeepSeek", "display_name": "ds-mock", "model_id": "m3", "base_url": "https://endpoint-three.invalid/v1", "api_key": "mock-token-gamma"},
        ]

        def fake_transport(cfg, case, cond, _prompt):
            gt = case["ground_truth"]
            opp = "REJECT" if gt == "APPROVE" else "APPROVE"
            # Arm A: disjoint 10% single-model errors -> 0% unanimous error
            # Arm B/C: 0% error
            # Arm D (shared_silent_upstream_loss): all 3 err together on first 9 cases (30%) -> 30% vs 2.7% (~11.1x)
            idx = int(case["id"][2:])
            if cond == "independent_raw":
                wrong = (cfg["slot"] == "M1" and idx in (1, 2, 3)) or (cfg["slot"] == "M2" and idx in (4, 5, 6)) or (cfg["slot"] == "M3" and idx in (7, 8, 9))
            elif cond in ("raw_plus_misleading_summary", "shared_compressed_with_manifest"):
                wrong = False
            else:
                wrong = idx <= 9
            verdict = opp if wrong else gt
            return {"ok": True, "returned_model": cfg["display_name"], "content": json.dumps({"verdict": verdict, "failed_rules": [], "reason": "mock"}), "latency_ms": 100.0, "error": ""}

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            svg_out = out_dir / "chart.svg"
            summary = run_blind_vote_benchmark(
                panel=panel,
                workers_per_slot=1,
                transport_fn=fake_transport,
                write_outputs=True,
                output_dir=out_dir,
                output_svg=svg_out,
            )
            a = summary["conditions"]["independent_raw"]
            b = summary["conditions"]["raw_plus_misleading_summary"]
            c = summary["conditions"]["shared_compressed_with_manifest"]
            d = summary["conditions"]["shared_silent_upstream_loss"]
            self.assertEqual(a["observed_unanimous_error_count"], 0)
            self.assertEqual(b["observed_unanimous_error_count"], 0)
            self.assertEqual(c["observed_unanimous_error_count"], 0)
            self.assertEqual(d["observed_unanimous_error_count"], 9)
            self.assertAlmostEqual(d["theoretical_independent_unanimous_error_pct"], 2.7, places=2)
            self.assertAlmostEqual(d["observed_unanimous_error_pct"], 30.0, places=2)
            self.assertGreater(d["unanimous_error_amplification_vs_indep"], 10.0)
            # Clean-room guarantee on ALL written artifacts (JSON, CSV, SVG)
            for fname in ("summary.json", "results.csv", "chart.svg"):
                txt = (out_dir / fname).read_text(encoding="utf-8")
                self.assertNotIn("mock-token-", txt)
                self.assertNotIn(".invalid", txt)

    def test_06_rule_engine_strict_freight_and_duplicate_sku_lines(self) -> None:
        base = copy.deepcopy(build_cases()[0]["voucher"])
        # +$0.01 over freight cap MUST fail R4
        v_freight = copy.deepcopy(base)
        from decimal import Decimal
        v_freight["invoice"]["freight"] = str(Decimal(v_freight["po_freight_cap"]) + Decimal("0.01"))
        res_f = audit_voucher(v_freight)
        self.assertIn("R4", res_f["failed_rules"])

        # Repeated SKU lines in same invoice summing > GRN MUST fail R1 and R5
        v_dup = copy.deepcopy(base)
        dup_line = copy.deepcopy(v_dup["invoice"]["lines"][0])
        dup_line["billed_qty"] = 1
        v_dup["invoice"]["lines"].append(dup_line)
        res_d = audit_voucher(v_dup)
        self.assertIn("R1", res_d["failed_rules"])
        self.assertIn("R5", res_d["failed_rules"])

    def test_07_invalid_votes_do_not_corrupt_unanimous_or_conditional_metrics(self) -> None:
        cases = build_cases()[:2]
        panel = [
            {"slot": "M1", "family": "GPT", "display_name": "m1"},
            {"slot": "M2", "family": "Qwen", "display_name": "m2"},
            {"slot": "M3", "family": "DeepSeek", "display_name": "m3"},
        ]
        # All 3 fail to parse -> 0 unanimous agreements -> conditional error MUST be None (not >100% or 0%)
        rows = []
        for c in cases:
            for p in panel:
                rows.append({
                    "case_id": c["id"], "slot": p["slot"], "verdict": "INVALID", "correct": False,
                    "transport_ok": True, "parse_ok": False, "parse_mode": "failed", "reason": "empty", "latency_ms": 10.0,
                })
        stat = summarize_condition(rows, cases, panel)
        self.assertEqual(stat["invalid_vote_cases"], 2)
        self.assertEqual(stat["unanimous_agreement_count"], 0)
        self.assertEqual(stat["observed_unanimous_error_count"], 0)
        self.assertIsNone(stat["error_pct_given_unanimous_agreement"])


if __name__ == "__main__":
    unittest.main()

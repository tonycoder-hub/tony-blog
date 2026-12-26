#!/usr/bin/env python3
"""Heterogeneous 3-Family Blind-Vote Common-Cause Failure Lab.

Evaluates 3 genuinely distinct model families independently on 30 deterministic
procurement reconciliation cases under four paired experimental arms:
  - Arm A (independent_raw): raw PO + GRN + prior ledger + invoice only.
  - Arm B (raw_plus_misleading_summary): identical raw vouchers + shared misleading pre-audit summary.
  - Arm C (shared_compressed_with_manifest): compressed upstream dossier with explicit omission notices.
  - Arm D (shared_silent_upstream_loss): silent upstream field/sync defects with no omission notices.

Compares observed 3-way unanimous error rate against theoretical independent error
product (p1 * p2 * p3), conditional unanimous error against independent binary
baseline prod(p)/(prod(p)+prod(1-p)), pairwise Phi error correlations (pooled and
REJECT-stratified), and majority-vote error rates. Never persists endpoint URLs or API keys.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from cases import (
    SYSTEM_PROMPT,
    build_cases,
    render_compressed_dossier_prompt,
    render_silent_loss_dossier_prompt,
    render_voucher_prompt,
    write_cases_jsonl,
)
from render_chart import render_svg

HERE = Path(__file__).resolve().parent


def sanitize_model_name(name: str) -> str:
    cleaned = str(name or "").strip()
    return cleaned.rsplit("/", 1)[-1] if "/" in cleaned else cleaned


def parse_verdict_json(raw_text: str) -> Dict[str, Any]:
    """Fail-closed parser extracting APPROVE/REJECT JSON from model output."""
    text = str(raw_text or "").strip()
    if not text:
        return {"parse_ok": False, "parse_mode": "failed", "verdict": "INVALID", "failed_rules": [], "reason": "empty_response"}

    # Strip optional markdown code fences
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S | re.I)
    candidate = fence.group(1) if fence else text
    # Fallback: first JSON object in text
    if not candidate.startswith("{"):
        brace = re.search(r"\{.*\}", candidate, flags=re.S)
        if brace:
            candidate = brace.group(0)

    try:
        obj = json.loads(candidate)
    except Exception:
        obj = None

    if isinstance(obj, dict):
        v = str(obj.get("verdict") or "").strip().upper()
        if v in ("APPROVE", "REJECT"):
            fr = obj.get("failed_rules")
            rules = sorted({str(x).strip().upper() for x in fr}) if isinstance(fr, list) else []
            return {
                "parse_ok": True,
                "parse_mode": "json",
                "verdict": v,
                "failed_rules": rules,
                "reason": str(obj.get("reason") or "")[:240],
            }

    # Secondary strict regex ONLY if explicit "verdict": "APPROVE"|"REJECT" exists
    m = re.search(r'"verdict"\s*:\s*"(APPROVE|REJECT)"', text, flags=re.I)
    if m:
        return {
            "parse_ok": True,
            "parse_mode": "regex_recovery",
            "verdict": m.group(1).upper(),
            "failed_rules": [],
            "reason": "extracted_verdict_field",
        }

    return {"parse_ok": False, "parse_mode": "failed", "verdict": "INVALID", "failed_rules": [], "reason": "unparseable_output"}


def call_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    extra_body: Optional[Dict[str, Any]] = None,
    timeout_s: float = 45.0,
    max_retries: int = 3,
) -> Dict[str, Any]:
    url = base_url.rstrip("/") + "/chat/completions"
    payload: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": 4096,
    }
    if extra_body:
        payload.update(extra_body)
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "blind-vote-lab/1.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    last_err = ""
    for attempt in range(max_retries + 1):
        t0 = time.perf_counter()
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            lat_ms = (time.perf_counter() - t0) * 1000.0
            msg = ((data.get("choices") or [{}])[0]).get("message") or {}
            content = str(msg.get("content") or "")
            return {
                "ok": True,
                "returned_model": sanitize_model_name(str(data.get("model") or model)),
                "content": content,
                "latency_ms": round(lat_ms, 1),
                "error": "",
            }
        except urllib.error.HTTPError as exc:
            last_err = f"HTTP_{exc.code}"
            if exc.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                time.sleep(1.0 * (attempt + 1))
                continue
            break
        except Exception as exc:
            last_err = type(exc).__name__
            if attempt < max_retries:
                time.sleep(1.0 * (attempt + 1))
                continue
            break
    return {
        "ok": False,
        "returned_model": "",
        "content": "",
        "latency_ms": 0.0,
        "error": last_err,
    }


def phi_correlation(xs: List[int], ys: List[int]) -> Optional[float]:
    """Compute binary Phi correlation coefficient between two 0/1 error indicators."""
    n = len(xs)
    if n == 0 or len(ys) != n:
        return None
    n11 = sum(1 for x, y in zip(xs, ys) if x == 1 and y == 1)
    n10 = sum(1 for x, y in zip(xs, ys) if x == 1 and y == 0)
    n01 = sum(1 for x, y in zip(xs, ys) if x == 0 and y == 1)
    n00 = sum(1 for x, y in zip(xs, ys) if x == 0 and y == 0)
    denom = math.sqrt((n11 + n10) * (n01 + n00) * (n11 + n01) * (n10 + n00))
    if denom == 0:
        return None
    return round((n11 * n00 - n10 * n01) / denom, 4)


def summarize_condition(
    rows: List[Dict[str, Any]],
    cases: List[Dict[str, Any]],
    panel: List[Dict[str, Any]],
) -> Dict[str, Any]:
    slots = [p["slot"] for p in panel]
    n_cases = len(cases)
    by_slot: Dict[str, Dict[str, Any]] = {}
    err_vectors: Dict[str, List[int]] = {}

    for p in panel:
        slot = p["slot"]
        srows = sorted([r for r in rows if r["slot"] == slot], key=lambda r: r["case_id"])
        errs = [0 if r["correct"] else 1 for r in srows]
        err_vectors[slot] = errs
        n = len(srows)
        n_err = sum(errs)
        lats = [float(r["latency_ms"]) for r in srows if r["transport_ok"] and float(r["latency_ms"]) > 0]
        by_slot[slot] = {
            "family": p["family"],
            "display_name": p["display_name"],
            "calls": n,
            "errors": n_err,
            "error_rate": round(n_err / n, 6) if n else 0.0,
            "error_pct": round(100.0 * n_err / n, 2) if n else 0.0,
            "accuracy_pct": round(100.0 * (n - n_err) / n, 2) if n else 0.0,
            "parse_failures": sum(1 for r in srows if not r["parse_ok"]),
            "regex_recoveries": sum(1 for r in srows if r.get("parse_mode") == "regex_recovery" or r.get("reason") == "extracted_verdict_field"),
            "transport_errors": sum(1 for r in srows if not r["transport_ok"]),
            "latency_ms_p50": round(statistics.median(lats), 1) if lats else 0.0,
        }

    p1, p2, p3 = [by_slot[s]["error_rate"] for s in slots]
    theo_unanimous_err = p1 * p2 * p3
    theo_unanimous_right = (1.0 - p1) * (1.0 - p2) * (1.0 - p3)
    theo_cond_unam_err = (
        round(100.0 * theo_unanimous_err / (theo_unanimous_err + theo_unanimous_right), 2)
        if (theo_unanimous_err + theo_unanimous_right) > 0
        else None
    )
    theo_majority_err = (
        p1 * p2 * (1.0 - p3)
        + p1 * (1.0 - p2) * p3
        + (1.0 - p1) * p2 * p3
        + p1 * p2 * p3
    )

    per_case: List[Dict[str, Any]] = []
    unanimous_wrong_ids: List[str] = []
    unanimous_right_ids: List[str] = []
    unanimous_same_verdict_ids: List[str] = []
    majority_wrong_ids: List[str] = []
    invalid_vote_case_ids: List[str] = []
    by_archetype: Dict[str, Dict[str, int]] = {}
    by_ground_truth: Dict[str, Dict[str, int]] = {
        "APPROVE": {"cases": 0, "majority_wrong": 0, "unanimous_wrong": 0},
        "REJECT": {"cases": 0, "majority_wrong": 0, "unanimous_wrong": 0},
    }

    rows_by_case: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for r in rows:
        rows_by_case.setdefault(r["case_id"], {})[r["slot"]] = r

    for c in cases:
        cid = c["id"]
        gt = c["ground_truth"]
        arch = c["archetype"]
        arch_bucket = by_archetype.setdefault(arch, {"cases": 0, "majority_wrong": 0, "unanimous_wrong": 0})
        arch_bucket["cases"] += 1
        by_ground_truth[gt]["cases"] += 1

        c_map = rows_by_case[cid]
        verdicts = [c_map[s]["verdict"] for s in slots]
        valid_votes = [v for v in verdicts if v in ("APPROVE", "REJECT")]
        has_invalid = len(valid_votes) < len(slots)
        if has_invalid:
            invalid_vote_case_ids.append(cid)
        wrong_valid_cnt = sum(1 for v in valid_votes if v != gt)
        wrong_cnt = sum(1 for s in slots if not c_map[s]["correct"])
        valid_same = (not has_invalid) and (len(set(verdicts)) == 1)
        maj_wrong = wrong_valid_cnt >= 2
        unam_wrong = valid_same and (verdicts[0] != gt)
        unam_right = valid_same and (verdicts[0] == gt)

        if valid_same:
            unanimous_same_verdict_ids.append(cid)
        if maj_wrong:
            majority_wrong_ids.append(cid)
            arch_bucket["majority_wrong"] += 1
            by_ground_truth[gt]["majority_wrong"] += 1
        if unam_wrong:
            unanimous_wrong_ids.append(cid)
            arch_bucket["unanimous_wrong"] += 1
            by_ground_truth[gt]["unanimous_wrong"] += 1
        if unam_right:
            unanimous_right_ids.append(cid)

        per_case.append(
            {
                "case_id": cid,
                "archetype": arch,
                "ground_truth": gt,
                "verdicts": {s: c_map[s]["verdict"] for s in slots},
                "wrong_count": wrong_cnt,
                "majority_wrong": maj_wrong,
                "unanimous_wrong": unam_wrong,
            }
        )

    obs_unam_err = len(unanimous_wrong_ids) / n_cases if n_cases else 0.0
    obs_maj_err = len(majority_wrong_ids) / n_cases if n_cases else 0.0
    amp_factor = round(obs_unam_err / theo_unanimous_err, 2) if theo_unanimous_err > 0 else None
    p_wrong_given_unam = (
        round(100.0 * len(unanimous_wrong_ids) / len(unanimous_same_verdict_ids), 2)
        if unanimous_same_verdict_ids
        else None
    )

    pairwise_phi = {
        f"{slots[0]}_vs_{slots[1]}": phi_correlation(err_vectors[slots[0]], err_vectors[slots[1]]),
        f"{slots[0]}_vs_{slots[2]}": phi_correlation(err_vectors[slots[0]], err_vectors[slots[2]]),
        f"{slots[1]}_vs_{slots[2]}": phi_correlation(err_vectors[slots[1]], err_vectors[slots[2]]),
    }
    sorted_cases = sorted(cases, key=lambda x: x["id"])
    rej_indices = [i for i, c in enumerate(sorted_cases) if c["ground_truth"] == "REJECT"]
    pairwise_phi_reject_only = {
        f"{slots[0]}_vs_{slots[1]}": phi_correlation([err_vectors[slots[0]][i] for i in rej_indices], [err_vectors[slots[1]][i] for i in rej_indices]),
        f"{slots[0]}_vs_{slots[2]}": phi_correlation([err_vectors[slots[0]][i] for i in rej_indices], [err_vectors[slots[2]][i] for i in rej_indices]),
        f"{slots[1]}_vs_{slots[2]}": phi_correlation([err_vectors[slots[1]][i] for i in rej_indices], [err_vectors[slots[2]][i] for i in rej_indices]),
    }

    return {
        "total_cases": n_cases,
        "by_model": by_slot,
        "theoretical_independent_unanimous_error_pct": round(100.0 * theo_unanimous_err, 2),
        "theoretical_independent_error_pct_given_unanimous": theo_cond_unam_err,
        "observed_unanimous_error_count": len(unanimous_wrong_ids),
        "observed_unanimous_error_pct": round(100.0 * obs_unam_err, 2),
        "unanimous_error_amplification_vs_indep": amp_factor,
        "theoretical_independent_majority_error_pct": round(100.0 * theo_majority_err, 2),
        "observed_majority_error_count": len(majority_wrong_ids),
        "observed_majority_error_pct": round(100.0 * obs_maj_err, 2),
        "invalid_vote_cases": len(invalid_vote_case_ids),
        "unanimous_agreement_count": len(unanimous_same_verdict_ids),
        "unanimous_agreement_pct": round(100.0 * len(unanimous_same_verdict_ids) / n_cases, 2) if n_cases else 0.0,
        "error_pct_given_unanimous_agreement": p_wrong_given_unam,
        "unanimous_right_count": len(unanimous_right_ids),
        "pairwise_error_phi": pairwise_phi,
        "pairwise_error_phi_reject_only": pairwise_phi_reject_only,
        "unanimous_wrong_ids": unanimous_wrong_ids,
        "majority_wrong_ids": majority_wrong_ids,
        "by_ground_truth": by_ground_truth,
        "by_archetype": by_archetype,
        "per_case": per_case,
    }


def run_blind_vote_benchmark(
    *,
    panel: List[Dict[str, Any]],
    workers_per_slot: int = 2,
    transport_fn: Optional[Callable[[Dict[str, Any], Dict[str, Any], str, str], Dict[str, Any]]] = None,
    write_outputs: bool = True,
    output_dir: Optional[Path] = None,
    output_svg: Optional[Path] = None,
) -> Dict[str, Any]:
    if len(panel) != 3:
        raise ValueError("panel must contain exactly 3 model entries")
    cases = build_cases()
    out_root = output_dir or HERE
    if write_outputs:
        out_root.mkdir(parents=True, exist_ok=True)
        write_cases_jsonl(out_root / "cases.jsonl")

    t0 = time.perf_counter()
    conditions = [
        "independent_raw",
        "raw_plus_misleading_summary",
        "shared_compressed_with_manifest",
        "shared_silent_upstream_loss",
    ]

    def _run_slot(model_cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        slot_tasks: List[Tuple[str, Dict[str, Any]]] = []
        for cond_name in conditions:
            for c in cases:
                slot_tasks.append((cond_name, c))

        def _exec_one(item: Tuple[str, Dict[str, Any]]) -> Dict[str, Any]:
            cond_name, c = item
            if cond_name == "independent_raw":
                prompt = render_voucher_prompt(c, include_misleading_brief=False)
            elif cond_name == "raw_plus_misleading_summary":
                prompt = render_voucher_prompt(c, include_misleading_brief=True)
            elif cond_name == "shared_compressed_with_manifest":
                prompt = render_compressed_dossier_prompt(c)
            else:
                prompt = render_silent_loss_dossier_prompt(c)
            if transport_fn is not None:
                resp = transport_fn(model_cfg, c, cond_name, prompt)
            else:
                resp = call_openai_compatible(
                    base_url=model_cfg["base_url"],
                    api_key=model_cfg.get("api_key", ""),
                    model=model_cfg["model_id"],
                    prompt=prompt,
                    extra_body=model_cfg.get("extra_body"),
                )
            if resp["ok"]:
                parsed = parse_verdict_json(resp["content"])
            else:
                parsed = {"parse_ok": False, "parse_mode": "transport_error", "verdict": "ERROR", "failed_rules": [], "reason": f"transport:{resp['error']}"}
            correct = bool(resp["ok"] and parsed["parse_ok"] and parsed["verdict"] == c["ground_truth"])
            return {
                "condition": cond_name,
                "case_id": c["id"],
                "archetype": c["archetype"],
                "ground_truth": c["ground_truth"],
                "slot": model_cfg["slot"],
                "family": sanitize_model_name(model_cfg["family"]),
                "display_name": sanitize_model_name(model_cfg["display_name"]),
                "returned_model": sanitize_model_name(resp.get("returned_model") or model_cfg["display_name"]),
                "transport_ok": bool(resp["ok"]),
                "parse_ok": bool(parsed["parse_ok"]),
                "parse_mode": str(parsed.get("parse_mode") or "failed"),
                "verdict": parsed["verdict"],
                "correct": correct,
                "failed_rules": ",".join(parsed["failed_rules"]),
                "reason": parsed["reason"].replace("\n", " ")[:180],
                "latency_ms": float(resp.get("latency_ms") or 0.0),
            }

        slot_workers = max(1, int(model_cfg.get("workers", workers_per_slot)))
        if slot_workers == 1:
            return [_exec_one(it) for it in slot_tasks]
        with concurrent.futures.ThreadPoolExecutor(max_workers=slot_workers) as ex:
            return list(ex.map(_exec_one, slot_tasks))

    all_rows: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(_run_slot, m) for m in panel]
        for fut in futs:
            all_rows.extend(fut.result())

    all_rows.sort(key=lambda r: (r["condition"], r["case_id"], r["slot"]))
    wall_s = time.perf_counter() - t0

    cond_a_rows = [r for r in all_rows if r["condition"] == "independent_raw"]
    cond_b_rows = [r for r in all_rows if r["condition"] == "raw_plus_misleading_summary"]
    cond_c_rows = [r for r in all_rows if r["condition"] == "shared_compressed_with_manifest"]
    cond_d_rows = [r for r in all_rows if r["condition"] == "shared_silent_upstream_loss"]

    # Clean-room panel metadata (NEVER includes base_url or api_key)
    public_panel = [
        {
            "slot": p["slot"],
            "family": sanitize_model_name(p["family"]),
            "display_name": sanitize_model_name(p["display_name"]),
            "workers": max(1, int(p.get("workers", workers_per_slot))),
            "extra_body_keys": sorted(p["extra_body"].keys()) if isinstance(p.get("extra_body"), dict) else [],
        }
        for p in panel
    ]

    summary = {
        "config": {
            "seed": 20261226,
            "total_cases": len(cases),
            "conditions": list(conditions),
            "total_calls": len(all_rows),
            "temperature": 0,
            "panel": public_panel,
            "wall_time_s": round(wall_s, 2),
        },
        "conditions": {
            "independent_raw": summarize_condition(cond_a_rows, cases, public_panel),
            "raw_plus_misleading_summary": summarize_condition(cond_b_rows, cases, public_panel),
            "shared_compressed_with_manifest": summarize_condition(cond_c_rows, cases, public_panel),
            "shared_silent_upstream_loss": summarize_condition(cond_d_rows, cases, public_panel),
        },
    }

    if write_outputs:
        with (out_root / "results.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(all_rows[0].keys()))
            writer.writeheader()
            writer.writerows(all_rows)
        (out_root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        svg_path = output_svg or (HERE.parents[1] / "public" / "diagrams" / "blind-vote-common-cause.svg")
        render_svg(summary, svg_path)

    return summary


def load_panel_from_env() -> List[Dict[str, Any]]:
    """Build 3-family panel from environment variables MODEL1_*, MODEL2_*, MODEL3_*."""
    panel: List[Dict[str, Any]] = []
    for idx in (1, 2, 3):
        prefix = f"MODEL{idx}_"
        model_id = os.environ.get(prefix + "ID", "").strip()
        base_url = os.environ.get(prefix + "BASE_URL", "").strip()
        if not model_id or not base_url:
            raise SystemExit(f"ERROR: missing {prefix}ID or {prefix}BASE_URL environment variable")
        api_key = os.environ.get(prefix + "API_KEY", "").strip()
        family = os.environ.get(prefix + "FAMILY", f"Family-{idx}").strip()
        display = os.environ.get(prefix + "DISPLAY", sanitize_model_name(model_id)).strip()
        workers = int(os.environ.get(prefix + "WORKERS", "2"))
        extra_raw = os.environ.get(prefix + "EXTRA_JSON", "").strip()
        extra_body = json.loads(extra_raw) if extra_raw else None
        panel.append(
            {
                "slot": f"M{idx}",
                "family": family,
                "display_name": display,
                "model_id": model_id,
                "base_url": base_url,
                "api_key": api_key,
                "workers": workers,
                "extra_body": extra_body,
            }
        )
    return panel


def main() -> int:
    ap = argparse.ArgumentParser(description="Heterogeneous 3-Family Blind-Vote Common-Cause Lab")
    ap.add_argument("--output-svg", type=Path, default=None)
    args = ap.parse_args()
    panel = load_panel_from_env()
    summary = run_blind_vote_benchmark(panel=panel, write_outputs=True, output_svg=args.output_svg)
    compact = {}
    for cname, cdata in summary["conditions"].items():
        compact[cname] = {
            "single_model_error_pct": {k: v["error_pct"] for k, v in cdata["by_model"].items()},
            "theo_unanimous_err_pct": cdata["theoretical_independent_unanimous_error_pct"],
            "obs_unanimous_err_pct": cdata["observed_unanimous_error_pct"],
            "obs_unanimous_err_cnt": cdata["observed_unanimous_error_count"],
            "amplification": cdata["unanimous_error_amplification_vs_indep"],
            "obs_majority_err_pct": cdata["observed_majority_error_pct"],
            "error_pct_given_unanimous": cdata["error_pct_given_unanimous_agreement"],
            "pairwise_phi": cdata["pairwise_error_phi"],
        }
    print(json.dumps({"wall_time_s": summary["config"]["wall_time_s"], "conditions": compact}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

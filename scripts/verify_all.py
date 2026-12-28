#!/usr/bin/env python3
"""Run all 58 public lab/tool/gate unit tests in isolated subprocesses + clean-room gate."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

SUITES = (
    ("scripts", 4),
    ("tools/tco-model", 17),
    ("labs/cancel-propagation-lab", 10),
    ("labs/agent-idempotency-lab", 7),
    ("labs/blind-vote-lab", 7),
    ("labs/llm-gate-lab", 9),
    ("labs/acceptance-lab", 4),
)


def main() -> int:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    # 1. Run clean-room, OG PNG (1200x630), asset, and internal-link verifier
    cr = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "cleanroom_check.py")],
        cwd=str(REPO_ROOT),
        env=env,
    )
    if cr.returncode != 0:
        return cr.returncode

    # 2. Run all 7 unit-test suites in isolated subprocesses (avoiding cross-lab module name collisions)
    total_run = 0
    for directory, min_tests in SUITES:
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", directory, "-p", "test_*.py", "-v"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )
        m = re.search(r"Ran (\d+) tests? in ", (proc.stdout or "") + "\n" + (proc.stderr or ""))
        ran = int(m.group(1)) if m else 0
        print(f"[verify] {directory:30s} rc={proc.returncode} tests={ran} (min={min_tests})", flush=True)
        if proc.returncode != 0 or ran < min_tests:
            if proc.stdout:
                print(proc.stdout, end="", flush=True)
            if proc.stderr:
                print(proc.stderr, end="", file=sys.stderr, flush=True)
            print(f"FAIL: {directory} rc={proc.returncode} tests={ran} < {min_tests}", file=sys.stderr)
            return 1
        total_run += ran

    print(f"VERIFY_ALL_PASS: {total_run} unit tests + clean-room gate passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Turns a unittest log into GitHub annotations, so a failure on a runner can be read without credentials. Used only by .github/workflows/tests.yml.

    python scripts/ci_report.py <log file> <title>
"""
import re
import sys
from pathlib import Path

log = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
title = sys.argv[2] if len(sys.argv) > 2 else "tests"
blocks = re.split(r"\n={70}\n", log)
failures = [b for b in blocks if b.startswith(("FAIL:", "ERROR:"))]
summary = re.findall(r"^(Ran \d+ tests.*|FAILED.*|OK.*)$", log, re.M)
print(f"::error title={title} summary::{' | '.join(summary)[:900]}")
for block in failures[:9]:                                  # a step may carry ten annotations
    text = block.strip().replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::error title={title} failure::{text[:1500]}")

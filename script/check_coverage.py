"""Fail unless every module meets the quality-scale coverage bar.

Reads coverage.json (``pytest --cov --cov-report=json``). Every module needs
95% (Silver: test-coverage); the config flow needs 100%
(Bronze: config-flow-test-coverage).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

MINIMUM = 95.0
FULL = {"custom_components/irrf_control/config_flow.py"}


def main(path: str = "coverage.json") -> int:
    """Print each short module and return 1 if any is."""
    files = json.loads(Path(path).read_text())["files"]
    failed = False
    for name, data in sorted(files.items()):
        pct = data["summary"]["percent_covered"]
        need = 100.0 if name in FULL else MINIMUM
        if pct < need:
            failed = True
            print(f"{name}: {pct:.1f}% < {need:.0f}%")
    if not failed:
        print(f"{len(files)} modules meet the coverage bar")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))

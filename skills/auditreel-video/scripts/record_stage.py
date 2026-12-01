#!/usr/bin/env python3
"""Record one immutable AuditReel stage result."""

from __future__ import annotations

import argparse
import json

from auditreel.stage_chain import AuditReelChain, STAGES


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--stage", choices=STAGES, required=True)
    parser.add_argument("--input")
    parser.add_argument("--output", required=True)
    parser.add_argument("--status", choices=("passed", "blocked", "human_review_required"),
                        required=True)
    parser.add_argument("--reason", action="append", default=[])
    args = parser.parse_args()
    result = AuditReelChain(args.ledger).record(
        args.stage, args.input, args.output, args.status, reasons=args.reason
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

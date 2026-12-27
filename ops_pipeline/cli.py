"""Command line interface with separate deterministic and optional AI stages."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .pipeline import InputError, run_pipeline
from .summary import SummaryError, summarize


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ops-pipeline", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="validate CSV and publish auditable outputs")
    run.add_argument("source", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--strict", action="store_true", help="exit 2 when any source record is rejected")
    ai = commands.add_parser("summarize", help="optionally send aggregate counts to an AI endpoint")
    ai.add_argument("report", type=Path)
    ai.add_argument("--endpoint", required=True, help="explicit compatible chat completions endpoint")
    ai.add_argument("--model", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            report = run_pipeline(args.source, args.out)
            print(json.dumps({"accepted": report["accepted_records"], "rejected": report["rejected_records"]}))
            return 2 if args.strict and report["rejected_records"] else 0
        report = json.loads(args.report.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise SummaryError("report must be a JSON object")
        print(summarize(report, args.endpoint, args.model))
        return 0
    except (InputError, SummaryError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

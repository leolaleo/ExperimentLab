"""Command line entry point.

python -m experimentlab run --source real --seed 42
python -m experimentlab run --source real --csv data/raw/hillstrom.csv.gz
python -m experimentlab run --source synthetic --seed 42
"""

from __future__ import annotations

import argparse
import sys

from . import report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="experimentlab")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run the full analysis and save artifacts.")
    run.add_argument("--source", choices=["real", "synthetic"], default="real")
    run.add_argument("--seed", type=int, default=None)
    run.add_argument("--csv", type=str, default=None, help="Explicit local Hillstrom CSV/CSV.GZ.")

    args = parser.parse_args(argv)
    if args.command == "run":
        results = report.run(source=args.source, seed=args.seed, csv=args.csv)
        memo = report.decision_memo(results)
        print("\n" + memo + "\n")
        out_dir = "reports/" if args.source == "real" else "reports/synthetic/"
        if args.source != "real":
            print("NOTE: synthetic run. Real campaign conclusion is pending.")
        print(f"Artifacts written under {out_dir}. Source: {results['run']['source']}.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())

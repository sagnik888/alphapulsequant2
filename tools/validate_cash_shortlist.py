"""Run offline shortlist validation or reconcile forward shadow decisions."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cash_shortlist_validation import evaluate, evaluate_holdout, evaluate_shadow
from cash_quote_replay import evaluate_quote_tape


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("--report", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--shadow-db", type=Path)
    mode.add_argument("--open-holdout", type=Path, metavar="FROZEN_REPORT")
    mode.add_argument("--quote-tape", action="store_true", help="Replay runtime rules on books and decision frames")
    args = parser.parse_args()
    try:
        if args.packet.stat().st_size > 120_000_000:
            raise ValueError("Replay packet exceeds 120 MB")
        packet = json.loads(args.packet.read_text(encoding="utf-8-sig"))
        if args.shadow_db:
            with closing(sqlite3.connect(args.shadow_db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                result = evaluate_shadow(conn, packet)
        elif args.open_holdout:
            result = evaluate_holdout(packet, json.loads(args.open_holdout.read_text(encoding="utf-8-sig")))
        elif args.quote_tape:
            result = evaluate_quote_tape(packet)
        else:
            result = evaluate(packet)
        report = json.dumps(result, indent=2, allow_nan=False) + "\n"
        if args.report:
            with args.report.open("x", encoding="utf-8") as file:
                file.write(report)
            print(f"{result['status']} {args.report}")
        else:
            print(report, end="")
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

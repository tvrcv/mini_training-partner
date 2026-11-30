#!/usr/bin/env python3
"""Build the firm's usage benchmark from people's Token Steward exports.

Input: one CSV per person, as saved by /token-steward:export (no names are needed or read; one
file = one person). Output: a small JSON file of percentile breakpoints for weekly tokens and
weekly API-list-price cost. Publish it at an internal https address or shared path and set
`benchmarks.source` in the firm's Token Steward config.

Privacy: the output holds only percentile breakpoints and a head count. It refuses to build from
fewer than --min-people files (default 5), so no single person can be read off it.

  python3 tools/build_benchmarks.py exports/*.csv -o benchmarks.json
  python3 tools/build_benchmarks.py exports/*.csv --days 7 --as-of 2026-11-30
"""

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta, timezone

PERCENTILES = [10, 25, 50, 75, 90, 99]
TOKEN_COLS = ("input", "output", "cache_write", "cache_read")


def parse_date(text):
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def person_totals(path, start, end):
    tokens = cost = 0.0
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                when = parse_date(row["date"])
            except (KeyError, ValueError):
                continue
            if start <= when < end:
                tokens += sum(float(row.get(c) or 0) for c in TOKEN_COLS)
                cost += float(row.get("cost") or 0)
    return tokens, cost


def breakpoints(values):
    values = sorted(values)
    out = {}
    for p in PERCENTILES:
        k = (len(values) - 1) * p / 100
        lo, hi = int(k), min(int(k) + 1, len(values) - 1)
        out[str(p)] = round(values[lo] + (values[hi] - values[lo]) * (k - lo), 4)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="one Token Steward export CSV per person")
    ap.add_argument("-o", "--output", default="benchmarks.json")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--as-of", help="end date YYYY-MM-DD (default: now)")
    ap.add_argument("--min-people", type=int, default=5)
    ap.add_argument("--include-inactive", action="store_true",
                    help="count people with no usage in the period as zero (default: leave them out)")
    args = ap.parse_args(argv)

    end = parse_date(args.as_of) + timedelta(days=1) if args.as_of else datetime.now(timezone.utc)
    start = end - timedelta(days=args.days)
    totals = [person_totals(f, start, end) for f in args.files]
    if not args.include_inactive:
        totals = [t for t in totals if t[0] > 0]
    if len(totals) < args.min_people:
        print(f"Only {len(totals)} people with usage in the period; need at least {args.min_people}. "
              "Nothing written.", file=sys.stderr)
        return 1
    out = {
        "generated": end.date().isoformat(),
        "period_days": args.days,
        "people": len(totals),
        "weekly_tokens": breakpoints([t[0] for t in totals]),
        "weekly_cost_usd": breakpoints([t[1] for t in totals]),
    }
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    print(f"Wrote {args.output} from {len(totals)} people ({args.days} days to {out['generated']}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

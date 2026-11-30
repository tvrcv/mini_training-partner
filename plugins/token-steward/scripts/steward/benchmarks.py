"""Firm benchmarks: where one person's usage sits among everyone's, without sharing anyone's data.

The firm publishes a small JSON file of percentile breakpoints (built with
tools/build_benchmarks.py from people's exported usage) at an internal https address or a shared
path, and sets `benchmarks.source` to it. Reports read the file and place the person on it. Nothing
about the person is sent anywhere: the file is only downloaded.

File format:
{
  "generated": "2026-11-30",
  "period_days": 7,
  "people": 412,
  "weekly_tokens":   {"10": 1200000, "25": 3100000, "50": 6800000, "75": 14000000, "90": 26000000, "99": 61000000},
  "weekly_cost_usd": {"10": 0.9, "25": 2.4, "50": 5.1, "75": 11.0, "90": 21.0, "99": 48.0}
}
"""

import json
import os
import time
import urllib.request

from .config import data_dir


def load(cfg):
    b = cfg.get("benchmarks") or {}
    source = (b.get("source") or "").strip()
    if not source:
        return None
    cache = data_dir() / "benchmarks-cache.json"
    max_age = float(b.get("cache_hours", 24)) * 3600
    try:
        if cache.exists() and time.time() - cache.stat().st_mtime < max_age:
            return json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        if source.startswith("https://"):
            with urllib.request.urlopen(source, timeout=float(b.get("timeout_seconds", 3))) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        else:
            with open(os.path.expanduser(source), encoding="utf-8") as fh:
                data = json.load(fh)
    except Exception:
        # Unreachable or malformed: fall back to the last good copy, else no comparison.
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    try:
        cache.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return data


def percentile(value, breakpoints):
    """Interpolated percentile of `value` on {"10": v10, "50": v50, ...}; None if unusable.

    Returns a number, or the strings "below" / "above" when outside the published range.
    """
    try:
        points = sorted((float(p), float(v)) for p, v in (breakpoints or {}).items())
    except (TypeError, ValueError):
        return None
    if len(points) < 2:
        return None
    if value < points[0][1]:
        return "below"
    if value > points[-1][1]:
        return "above"
    for (p1, v1), (p2, v2) in zip(points, points[1:]):
        if v1 <= value <= v2:
            return p1 if v2 == v1 else p1 + (p2 - p1) * (value - v1) / (v2 - v1)
    return None


def ordinal(n):
    n = int(round(n))
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def sentence(cfg, week_tokens, week_cost):
    """'You're in the 72nd percentile of token use at the firm (412 people, last 7 days).' or a note."""
    data = load(cfg)
    if not data:
        return ("Firm comparison: not available yet. It appears once the firm publishes a usage benchmark "
                "(see the admin guide).")
    who = f"{data.get('people', '?')} people, last {data.get('period_days', 7)} days"
    p = percentile(week_tokens, data.get("weekly_tokens"))
    if p is None:
        return "Firm comparison: the published benchmark couldn't be read."
    if p == "below":
        where = f"below the {ordinal(min(map(float, data['weekly_tokens'])))} percentile"
    elif p == "above":
        where = f"above the {ordinal(max(map(float, data['weekly_tokens'])))} percentile"
    else:
        where = f"in the {ordinal(p)} percentile"
    text = f"You're {where} of token use at the firm ({who})."
    pc = percentile(week_cost, data.get("weekly_cost_usd"))
    if isinstance(pc, float):
        text += f" For cost, you're in the {ordinal(pc)} percentile."
    return text

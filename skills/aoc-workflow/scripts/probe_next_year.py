#!/usr/bin/env python3
"""Check whether a given AoC year is published yet, via a bare existence
check against its day-1 puzzle page (no parsing, no caching -- that's
aoc-gather's job for years actually being worked). If it is published, also
discover exactly how many days it has, once and for all, right now -- so
the part1-sweep that follows never has to guess (or worse, 404-and-retry
forever) on a day that doesn't exist.

Used by the year-probe-claim phase (see aoc-workflow SKILL.md) once every
known year is fully accepted, to decide whether to bootstrap year+1 or
record that nothing is there yet and pause the automation.

Usage: python3 probe_next_year.py --year 2026
Requires AOC_SESSION in the environment.
Exit codes: 0 = year exists (stdout also carries a day_count=<n> line); 1 =
HTTP 404, doesn't exist yet; 2 = AOC_SESSION not set; 3 = other fetch error.
"""
import argparse
import os
import sys
import time
import urllib.error
import urllib.request

USER_AGENT = "rolandtritsch/oh-aoc-solver-scala (personal solver)"
MAX_DAY = 25  # AoC has never published more than 25 days in a year.


def _exists(year, day, session):
    url = f"https://adventofcode.com/{year}/day/{day}"
    req = urllib.request.Request(
        url, headers={"Cookie": f"session={session}", "User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(req, timeout=30):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def _discover_day_count(year, session):
    """Binary search the highest published day for a year already confirmed
    to exist (day 1 always does by the time this is called). Checks day 25
    first -- the common case is a full-length year, so this is just one
    extra request -- and only binary-searches 1..24 for the boundary if
    that 404s.
    """
    time.sleep(1)  # be polite to adventofcode.com
    if _exists(year, MAX_DAY, session):
        return MAX_DAY

    lo, hi = 1, MAX_DAY - 1  # day 1 already known to exist
    while lo < hi:
        mid = (lo + hi + 1) // 2
        time.sleep(1)
        if _exists(year, mid, session):
            lo = mid
        else:
            hi = mid - 1
    return lo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    args = ap.parse_args()

    session = os.environ.get("AOC_SESSION")
    if not session:
        print("error: AOC_SESSION is not set", file=sys.stderr)
        return 2

    try:
        exists = _exists(args.year, 1, session)
    except urllib.error.HTTPError as e:
        print(f"error probing {args.year}: HTTP {e.code}", file=sys.stderr)
        return 3

    if not exists:
        print(f"{args.year} not published yet (HTTP 404)")
        return 1

    day_count = _discover_day_count(args.year, session)
    print(f"{args.year} is published")
    print(f"day_count={day_count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

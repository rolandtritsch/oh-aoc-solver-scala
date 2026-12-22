#!/usr/bin/env python3
"""Check whether a given AoC year is published yet, via a bare existence
check against its day-1 puzzle page (no parsing, no caching -- that's
aoc-gather's job for years actually being worked).

Used by the year-probe-claim phase (see aoc-workflow SKILL.md) once every
known year is fully accepted, to decide whether to bootstrap year+1 or
record that nothing is there yet and pause the automation.

Usage: python3 probe_next_year.py --year 2026
Requires AOC_SESSION in the environment.
Exit codes: 0 = year exists; 1 = HTTP 404, doesn't exist yet; 2 = AOC_SESSION
not set; 3 = other fetch error.
"""
import argparse
import os
import sys
import urllib.error
import urllib.request

USER_AGENT = "rolandtritsch/oh-aoc-solver-scala (personal solver)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    args = ap.parse_args()

    session = os.environ.get("AOC_SESSION")
    if not session:
        print("error: AOC_SESSION is not set", file=sys.stderr)
        return 2

    url = f"https://adventofcode.com/{args.year}/day/1"
    req = urllib.request.Request(
        url, headers={"Cookie": f"session={session}", "User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(req, timeout=30):
            pass
    except urllib.error.HTTPError as e:
        if e.code == 404:
            print(f"{args.year} not published yet (HTTP 404)")
            return 1
        print(f"error probing {args.year}: HTTP {e.code}", file=sys.stderr)
        return 3

    print(f"{args.year} is published")
    return 0


if __name__ == "__main__":
    sys.exit(main())

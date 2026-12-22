#!/usr/bin/env python3
"""Claim the year's last day's Part 2 star once Part 1 is accepted.

Day 25 (the last day for a normal 25-day year) has no real second puzzle --
the site's own day page shows a form (`<form method="post"
action="25/answer">` with hidden `level=2`/`answer=0`, labeled e.g. "[Turn
It Off and On Again]") inviting you to submit it once you hold the other 49
stars. Confirmed required, not just offered: the 49th star does not
auto-grant the 50th on its own -- this POST is what actually claims it.

CAUTION -- unverified for short years: this script's success-pattern
heuristics and the whole "there's a free-claim form" premise were
reverse-engineered specifically against day 25's known behavior across
several normal-length years. Whether a shortened year's actual last day
(e.g. 2025's day 12) exposes an equivalent form at all has not been
confirmed against the live site. The first time this runs against a short
year, treat any failure as a hard stop to investigate, not something to
silently work around.

Usage: python3 claim_last_day.py --year 2018 --day 25
Run from the root of the scala3-aoc checkout. Requires AOC_SESSION exported.
Exit codes: 0 = confirmed complete (banner seen); 1 = not complete yet
(you don't actually hold every other star for this year); 2 = AOC_SESSION
not set.
"""
import argparse
import html
import os
import re
import sys
import urllib.parse
import urllib.request

USER_AGENT = "rolandtritsch/oh-aoc-solver-scala (personal solver)"
# Confirmed by live testing against 2015 (already complete): the POST
# response is a year-completion message ("Congratulations! You've finished
# every puzzle..."), not the day page's static "Both parts..." banner --
# that guess was wrong on the first attempt. Keep both patterns: the
# year-completion message for a fresh claim, the day banner as a fallback
# in case AoC's wording differs by year.
SUCCESS_PATTERNS = ("Congratulations", "Both parts of this puzzle are complete")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--day", type=int, required=True,
                     help="the year's last day (normally 25, shorter for some years)")
    args = ap.parse_args()

    session = os.environ.get("AOC_SESSION")
    if not session:
        print("error: AOC_SESSION is not set", file=sys.stderr)
        return 2

    url = f"https://adventofcode.com/{args.year}/day/{args.day}/answer"
    data = urllib.parse.urlencode({"level": "2", "answer": "0"}).encode()
    req = urllib.request.Request(
        url, data=data,
        headers={"Cookie": f"session={session}", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")

    text = html.unescape(re.sub(r"<[^>]+>", " ", body)).strip()

    if any(p in text for p in SUCCESS_PATTERNS):
        print(f"{args.year} day {args.day}: claimed/confirmed complete.")
        print(text[:500])
        return 0

    print(f"{args.year} day {args.day} not yet complete -- "
          f"you may be missing a star elsewhere this year.")
    print(text[:500])
    return 1


if __name__ == "__main__":
    sys.exit(main())

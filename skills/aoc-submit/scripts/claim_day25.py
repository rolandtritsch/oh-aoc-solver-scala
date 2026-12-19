#!/usr/bin/env python3
"""Claim the Day 25 Part 2 star once Part 1 is accepted for a year.

Day 25 has no real second puzzle -- the site's own day page shows a form
(`<form method="post" action="25/answer">` with hidden `level=2`/`answer=0`,
labeled e.g. "[Turn It Off and On Again]") inviting you to submit it once
you hold the other 49 stars. Whether this is strictly required or the star
is auto-granted is genuinely unverified (git history can't prove it either
way -- a browser click leaves no code trace), so this submits the exact
same POST the site's own form sends, rather than assuming either way.

Usage: python3 claim_day25.py --year 2018
Run from the root of the scala3-aoc checkout. Requires AOC_SESSION exported.
Exit codes: 0 = confirmed complete (banner seen); 1 = not complete yet
(you don't actually hold 49 other stars for this year); 2 = AOC_SESSION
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
    args = ap.parse_args()

    session = os.environ.get("AOC_SESSION")
    if not session:
        print("error: AOC_SESSION is not set", file=sys.stderr)
        return 2

    url = f"https://adventofcode.com/{args.year}/day/25/answer"
    data = urllib.parse.urlencode({"level": "2", "answer": "0"}).encode()
    req = urllib.request.Request(
        url, data=data,
        headers={"Cookie": f"session={session}", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")

    text = html.unescape(re.sub(r"<[^>]+>", " ", body)).strip()

    if any(p in text for p in SUCCESS_PATTERNS):
        print(f"{args.year} day 25: claimed/confirmed complete.")
        print(text[:500])
        return 0

    print(f"{args.year} day 25 not yet complete -- you may be missing a star elsewhere this year.")
    print(text[:500])
    return 1


if __name__ == "__main__":
    sys.exit(main())

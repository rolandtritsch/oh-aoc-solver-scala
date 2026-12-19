#!/usr/bin/env python3
"""Submit an AoC answer, or compare against an already-confirmed one.

Usage:
  python3 submit.py --year 2018 --day 22 --part 1 --answer 42
  python3 submit.py --year 2018 --day 22 --part 1 --answer 42 --compare-only

--compare-only never POSTs. It reads <year>/problems/Day<NN>Answer.txt (run
aoc-gather first if that's missing) and exits 0 if --answer matches, 1 if it
doesn't.

Without --compare-only, it still checks that cached file first and refuses to
submit if a confirmed answer is already on record for this part -- this is
what makes re-running the workflow against an already-accepted day safe.

Run from the root of the scala3-aoc checkout. Requires AOC_SESSION.
"""
import argparse
import html
import os
import re
import sys
import time
import urllib.parse
import urllib.request

USER_AGENT = "rolandtritsch/oh-aoc-solver-scala (personal solver)"


def _read_confirmed(year, day, part):
    path = f"{year}/problems/Day{day:02d}Answer.txt"
    if not os.path.exists(path):
        return None
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line.startswith(f"part{part}="):
                return line.split("=", 1)[1]
    return None


def _write_confirmed(year, day, part, answer):
    path = f"{year}/problems/Day{day:02d}Answer.txt"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = []
    if os.path.exists(path):
        with open(path) as f:
            lines = [l for l in f.read().splitlines() if not l.startswith(f"part{part}=")]
    lines.append(f"part{part}={answer}")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--day", type=int, required=True)
    ap.add_argument("--part", type=int, required=True, choices=[1, 2])
    ap.add_argument("--answer", required=True)
    ap.add_argument("--compare-only", action="store_true")
    args = ap.parse_args()

    confirmed = _read_confirmed(args.year, args.day, args.part)

    if confirmed is not None:
        match = str(confirmed) == str(args.answer)
        print(f"already confirmed: part{args.part}={confirmed}; your answer={args.answer}; match={match}")
        return 0 if match else 1

    if args.compare_only:
        print("error: --compare-only given but no confirmed answer is cached yet; run aoc-gather first", file=sys.stderr)
        return 1

    session = os.environ.get("AOC_SESSION")
    if not session:
        print("error: AOC_SESSION is not set", file=sys.stderr)
        return 1

    url = f"https://adventofcode.com/{args.year}/day/{args.day}/answer"
    data = urllib.parse.urlencode({"level": args.part, "answer": args.answer}).encode()
    req = urllib.request.Request(
        url, data=data,
        headers={"Cookie": f"session={session}", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")

    article = re.search(r"<article[^>]*>(.*?)</article>", body, re.DOTALL)
    message = html.unescape(re.sub(r"<[^>]+>", "", article.group(1))).strip() if article else body[:500]
    print(message)

    if "That's the right answer" in message:
        _write_confirmed(args.year, args.day, args.part, args.answer)
        return 0
    if "You gave an answer too recently" in message:
        print("rate limited -- wait before retrying; do not loop-retry automatically", file=sys.stderr)
        return 2
    if "already complete" in message.lower():
        print("site says already complete but no local cache existed -- run aoc-gather to pull the confirmed answer, then retry with --compare-only", file=sys.stderr)
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())

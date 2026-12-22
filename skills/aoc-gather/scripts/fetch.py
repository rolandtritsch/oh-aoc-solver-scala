#!/usr/bin/env python3
"""Fetch an AoC puzzle statement + personal input, and cache a confirmed
answer into problems/DayNNAnswer.txt if the site already shows one accepted.

Usage: python3 fetch.py --year 2018 --day 22
Run from the root of the scala3-aoc checkout. Requires AOC_SESSION in the
environment.

Exit codes: 0 = ok; 1 = other fetch error; 2 = AOC_SESSION not set;
3 = HTTP 404 on the statement page -- this day doesn't exist for this year
(some years are shorter than the usual 25 days, e.g. 2025 only has 12;
callers should record the year's day-count rather than treat this as a
transient failure).
"""
import argparse
import html
import os
import re
import sys
import urllib.error
import urllib.request

USER_AGENT = "rolandtritsch/oh-aoc-solver-scala (personal solver)"


def _get(url, session):
    req = urllib.request.Request(
        url, headers={"Cookie": f"session={session}", "User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def _confirmed_answers(html_body):
    """Extract 'Your puzzle answer was <code>...</code>' values, in order (part1, part2)."""
    return re.findall(
        r"Your puzzle answer was <code>([^<]+)</code>", html_body
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--day", type=int, required=True)
    args = ap.parse_args()

    session = os.environ.get("AOC_SESSION")
    if not session:
        print("error: AOC_SESSION is not set", file=sys.stderr)
        return 2

    year, day = args.year, args.day
    day_str = f"{day:02d}"
    problems_dir = f"{year}/problems"
    inputs_dir = f"{year}/src/main/resources/inputs"
    problem_path = f"{problems_dir}/Day{day_str}Problem.txt"
    input_path = f"{inputs_dir}/Day{day_str}.txt"
    answer_path = f"{problems_dir}/Day{day_str}Answer.txt"

    os.makedirs(problems_dir, exist_ok=True)
    os.makedirs(inputs_dir, exist_ok=True)

    try:
        page_html = _get(f"https://adventofcode.com/{year}/day/{day}", session)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            print(f"DAY_NOT_FOUND year={year} day={day}", file=sys.stderr)
            return 3
        print(f"error fetching statement: HTTP {e.code}", file=sys.stderr)
        return 1

    # Part 2's <article> only appears on the page after part 1 is accepted, so
    # this re-fetches and appends rather than skipping once the file exists.
    existing = ""
    if os.path.exists(problem_path):
        with open(problem_path) as f:
            existing = f.read()
    new_articles = [
        a for a in re.findall(r"<article[^>]*>(.*?)</article>", page_html, re.DOTALL)
        if html.unescape(re.sub(r"<[^>]+>", "", a)).strip() not in existing
    ]
    if new_articles:
        addition = "\n\n".join(
            html.unescape(re.sub(r"<[^>]+>", "", a)).strip() for a in new_articles
        )
        with open(problem_path, "a") as f:
            f.write(("\n\n" if existing else "") + addition + "\n")
        print(f"appended {len(new_articles)} new section(s) to {problem_path}")
    else:
        print(f"{problem_path} already up to date")

    if not os.path.exists(input_path):
        try:
            input_text = _get(f"https://adventofcode.com/{year}/day/{day}/input", session)
        except urllib.error.HTTPError as e:
            print(f"error fetching input: HTTP {e.code}", file=sys.stderr)
            return 1
        with open(input_path, "w") as f:
            f.write(input_text)
        print(f"wrote {input_path}")
    else:
        print(f"{input_path} already present, leaving as-is")

    answers = _confirmed_answers(page_html)
    if answers and not os.path.exists(answer_path):
        with open(answer_path, "w") as f:
            for i, a in enumerate(answers, start=1):
                f.write(f"part{i}={a}\n")
        print(f"wrote {answer_path} ({len(answers)} confirmed answer(s))")
    elif answers:
        print(f"{answer_path} already present, leaving as-is")
    else:
        print("no confirmed answers visible on the page yet")

    return 0


if __name__ == "__main__":
    sys.exit(main())

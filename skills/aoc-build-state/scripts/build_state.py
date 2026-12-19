#!/usr/bin/env python3
"""Rebuild scala3-aoc/.openhands.state from scratch by scanning existing
code and (lazily) the live AoC site.

Like scala3-aoc's older .aoc/progress.json, this only ever records
*accepted* parts -- anything not accepted is simply absent from the file.
aoc-workflow re-derives what's needed (gather/solve/submit) by looking at
the filesystem directly each time, rather than trusting a cached
"in-progress" label that could drift from reality.

Usage: python3 build_state.py
Run from the root of the scala3-aoc checkout. AOC_SESSION should be set if
any part needs a live site check (parts with no local code and no cached
confirmed answer are skipped without a network call).
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "aoc-gather", "scripts"))

STATE_PATH = ".openhands.state"
YEARS = range(2015, 2026)
DAYS = range(1, 26)


def _code_exists(year, day, part):
    return os.path.exists(f"{year}/src/main/scala/aoc{year}/day{day:02d}/Part{part}.scala")


def _cached_answer(year, day, part):
    path = f"{year}/problems/Day{day:02d}Answer.txt"
    if not os.path.exists(path):
        return None
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line.startswith(f"part{part}="):
                return line.split("=", 1)[1]
    return None


def main():
    now = datetime.now(timezone.utc).isoformat()
    state = {"schema": 1, "updated_at": now, "parts": {}}

    checked_live_days = set()

    for year in YEARS:
        if not os.path.isdir(str(year)):
            continue
        for day in DAYS:
            # Day 25 has no real part 2 -- claiming it is aoc-workflow's job
            # (via aoc-submit's claim_day25.py) right after part 1 is
            # accepted, not part of this reconciliation scan.
            parts = (1,) if day == 25 else (1, 2)
            for part in parts:
                key = f"{year}/{day:02d}/{part}"
                has_code = _code_exists(year, day, part)
                confirmed = _cached_answer(year, day, part)

                if confirmed is not None:
                    state["parts"][key] = {
                        "status": "accepted",
                        "answer": confirmed,
                        "source": "compared",
                        "verified_at": now,
                    }
                    continue

                if not has_code:
                    # No code and nothing cached -- genuinely not started.
                    # Don't hit the network for every untouched future day.
                    continue

                # Code exists but nothing cached locally yet -- worth one
                # live check per day (not per part) to see if a previous
                # run already got this accepted on the site before state
                # was lost.
                if (year, day) not in checked_live_days:
                    checked_live_days.add((year, day))
                    try:
                        import fetch  # from aoc-gather/scripts
                        os.makedirs(f"{year}/problems", exist_ok=True)
                        session = os.environ.get("AOC_SESSION")
                        if session:
                            page = fetch._get(
                                f"https://adventofcode.com/{year}/day/{day}", session
                            )
                            answers = fetch._confirmed_answers(page)
                            answer_path = f"{year}/problems/Day{day:02d}Answer.txt"
                            if answers and not os.path.exists(answer_path):
                                with open(answer_path, "w") as f:
                                    for i, a in enumerate(answers, start=1):
                                        f.write(f"part{i}={a}\n")
                            time.sleep(1)  # be polite to adventofcode.com
                    except Exception as e:
                        print(f"warning: live check failed for {year}/{day:02d}: {e}", file=sys.stderr)

                confirmed = _cached_answer(year, day, part)
                if confirmed is not None:
                    state["parts"][key] = {
                        "status": "accepted",
                        "answer": confirmed,
                        "source": "compared",
                        "verified_at": now,
                    }
                # else: leave it absent -- not yet accepted, status re-derived live.

    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")

    print(f"wrote {STATE_PATH}: {len(state['parts'])} accepted parts recorded")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Rebuild scala3-aoc/.openhands.state from scratch by scanning existing
code and (lazily) the live AoC site.

Like scala3-aoc's older .aoc/progress.json, this only ever records
*accepted* parts -- anything not accepted is simply absent from the file.
aoc-workflow re-derives what's needed (gather/solve/submit) by looking at
the filesystem directly each time, rather than trusting a cached
"in-progress" label that could drift from reality.

Year range and each year's day-count are both discovered, not hardcoded:
the year loop stops at the first missing YYYY/ directory (bounded by
today's year + 1 as a generous, finite ceiling so a corrupted checkout
can't spin forever), and a year's day-count defaults to 25 until exactly
one targeted live check proves it shorter (recorded in
state["years"][year]["day_count"], e.g. 12 for 2025).

Usage: python3 build_state.py
Run from the root of the scala3-aoc checkout. AOC_SESSION should be set if
any part needs a live site check (parts with no local code and no cached
confirmed answer are skipped without a network call).
"""
import json
import os
import sys
import time
import urllib.error
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "aoc-gather", "scripts"))

STATE_PATH = ".openhands.state"
FIRST_YEAR = 2015
DEFAULT_DAY_COUNT = 25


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


def _discover_day_count(year):
    """A year's day-count defaults to 25. If the highest day with any local
    code/cache is already the default (i.e. day 25 has been touched), there
    is nothing to discover -- short years are only an issue below 25. If
    AOC_SESSION isn't set, this probe is skipped entirely (defaults to 25,
    exactly like the untouched-future-day case).

    Otherwise, do exactly one targeted live check for the day right after
    the highest touched day, to see whether this year is shorter than the
    default (e.g. 2025, which only published 12 days) without hitting the
    network once per untouched future day.
    """
    highest_touched_day = 0
    for day in range(1, DEFAULT_DAY_COUNT + 1):
        if _code_exists(year, day, 1) or _cached_answer(year, day, 1) is not None:
            highest_touched_day = day

    session = os.environ.get("AOC_SESSION")
    if not session or highest_touched_day >= DEFAULT_DAY_COUNT:
        return DEFAULT_DAY_COUNT

    probe_day = highest_touched_day + 1
    try:
        import fetch  # from aoc-gather/scripts
        fetch._get(f"https://adventofcode.com/{year}/day/{probe_day}", session)
        return DEFAULT_DAY_COUNT  # 200 -- day exists, year isn't short (at least not yet)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return highest_touched_day
        print(f"warning: day-count probe failed for {year}/{probe_day:02d}: HTTP {e.code}",
              file=sys.stderr)
        return DEFAULT_DAY_COUNT
    except Exception as e:
        print(f"warning: day-count probe failed for {year}/{probe_day:02d}: {e}", file=sys.stderr)
        return DEFAULT_DAY_COUNT
    finally:
        time.sleep(1)  # be polite to adventofcode.com


def main():
    now = datetime.now(timezone.utc).isoformat()
    state = {"schema": 2, "updated_at": now, "years": {}, "next_year_probe": None, "parts": {}}

    checked_live_days = set()
    year_ceiling = datetime.now(timezone.utc).year + 1

    year = FIRST_YEAR
    while year <= year_ceiling:
        if not os.path.isdir(str(year)):
            year += 1
            continue

        day_count = _discover_day_count(year)
        if day_count < DEFAULT_DAY_COUNT:
            state["years"][str(year)] = {
                "day_count": day_count,
                "day_count_confirmed_at": now,
            }

        for day in range(1, day_count + 1):
            # The year's last day has no real part 2 -- claiming it is
            # aoc-workflow's job (via aoc-submit's claim_last_day.py) right
            # after part 1 is accepted, not part of this reconciliation scan.
            parts = (1,) if day == day_count else (1, 2)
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

        year += 1

    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")

    print(f"wrote {STATE_PATH}: {len(state['parts'])} accepted parts recorded")


if __name__ == "__main__":
    main()

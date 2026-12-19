#!/usr/bin/env python3
"""Print the first not-yet-accepted year/day/part, calendar order, plus what
material already exists for it -- so aoc-workflow knows which of
gather/solve/submit it still needs to run.

Usage: python3 next_unsolved.py
Run from the root of the scala3-aoc checkout. Exits 1 (prints "DONE") if
every part from 2015-2025 is already accepted.
"""
import json
import os

STATE_PATH = ".openhands.state"
YEARS = range(2015, 2026)
DAYS = range(1, 26)


def main():
    accepted = set()
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH) as f:
            state = json.load(f)
        accepted = {
            k for k, v in state.get("parts", {}).items() if v.get("status") == "accepted"
        }

    for year in YEARS:
        for day in DAYS:
            # Day 25 has no real part 2 -- claiming it is aoc-workflow's job
            # (via aoc-submit's claim_day25.py) right after part 1 is
            # accepted, not part of the normal gather/solve/submit loop.
            parts = (1,) if day == 25 else (1, 2)
            for part in parts:
                key = f"{year}/{day:02d}/{part}"
                if key in accepted:
                    continue
                problem_path = f"{year}/problems/Day{day:02d}Problem.txt"
                input_path = f"{year}/src/main/resources/inputs/Day{day:02d}.txt"
                code_path = f"{year}/src/main/scala/aoc{year}/day{day:02d}/Part{part}.scala"
                answer_path = f"{year}/problems/Day{day:02d}Answer.txt"
                print(f"year={year}")
                print(f"day={day:02d}")
                print(f"part={part}")
                print(f"problem_exists={os.path.exists(problem_path)}")
                print(f"input_exists={os.path.exists(input_path)}")
                print(f"code_exists={os.path.exists(code_path)}")
                print(f"confirmed_answer_cached={os.path.exists(answer_path)}")
                return 0

    print("DONE")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

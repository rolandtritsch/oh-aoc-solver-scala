"""Shared phase-detection and state helpers for the parallel claim protocol.

Imported by claim_next_part.py and integrate_part.py. Not a script itself.
"""
import json
import os
import subprocess
from datetime import datetime, timezone

STATE_PATH = ".openhands.state"
YEARS = range(2015, 2026)
STALE_AFTER_SECONDS = 45 * 60  # 1.5x the 30-minute automation run timeout


def utcnow_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def load_state():
    if not os.path.exists(STATE_PATH):
        return {"schema": 1, "updated_at": utcnow_iso(), "parts": {}}
    with open(STATE_PATH) as f:
        return json.load(f)


def accepted_set(state):
    return {k for k, v in state.get("parts", {}).items() if v.get("status") == "accepted"}


def detect_phase(state):
    """Return (year, phase, candidates) where candidates is a list of
    (day, part) ints, or (None, "DONE", []) once every year 2015-2025 is
    fully done (including its day-25 claim).

    Assumes the current year's YYYY/ project already exists: bootstrapping
    the *next* year is folded into the current year's day-25 claim (see
    aoc-workflow SKILL.md's Day 25 claim step) rather than being a phase or
    candidate of its own -- day25-claim is already a natural single-worker
    checkpoint (exactly one candidate, so only one run can ever hold it),
    so there's nothing left to race by doing the next year's bootstrap
    there instead of inventing separate claim machinery for it.
    """
    accepted = accepted_set(state)
    for year in YEARS:
        if f"{year}/25/2" in accepted:
            continue  # this year is fully done, keep looking at later years
        part1_missing = [d for d in range(1, 26) if f"{year}/{d:02d}/1" not in accepted]
        if part1_missing:
            return year, "part1-sweep", [(d, 1) for d in part1_missing]
        part2_missing = [d for d in range(1, 25) if f"{year}/{d:02d}/2" not in accepted]
        if part2_missing:
            return year, "part2-sweep", [(d, 2) for d in part2_missing]
        return year, "day25-claim", [(25, 2)]
    return None, "DONE", []


def branch_name(year, day, part):
    return f"aoc/claim/{year}/{day:02d}/{part}"


def state_key(year, day, part):
    return f"{year}/{day:02d}/{part}"


def upsert_state_key(key, value):
    """Read the current (freshly-checked-out) state file, add/overwrite one
    key, bump updated_at, write back. Caller is responsible for making sure
    the working copy reflects the latest fetched main before calling this.
    """
    state = load_state()
    state["parts"][key] = value
    state["updated_at"] = utcnow_iso()
    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")


def run(cmd, check=True, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, check=check, **kwargs)


def run_ok(cmd, **kwargs):
    result = subprocess.run(cmd, capture_output=True, text=True, **kwargs)
    return result.returncode == 0, result

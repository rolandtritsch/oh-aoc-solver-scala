"""Shared phase-detection and state helpers for the parallel claim protocol.

Imported by claim_next_part.py and integrate_part.py. Not a script itself.
"""
import json
import os
import subprocess
from datetime import datetime, timezone

STATE_PATH = ".openhands.state"
FIRST_YEAR = 2015
DEFAULT_DAY_COUNT = 25  # optimistic default until a 404 proves a year is shorter
STALE_AFTER_SECONDS = 45 * 60  # 1.5x the 30-minute automation run timeout


def utcnow_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def load_state():
    if not os.path.exists(STATE_PATH):
        return {"schema": 2, "updated_at": utcnow_iso(), "years": {}, "next_year_probe": None, "parts": {}}
    with open(STATE_PATH) as f:
        state = json.load(f)
    state.setdefault("years", {})
    state.setdefault("next_year_probe", None)
    state.setdefault("parts", {})
    return state


def accepted_set(state):
    return {k for k, v in state.get("parts", {}).items() if v.get("status") == "accepted"}


def days_in_year(year, state):
    """A year's day-count, frozen in state['years'][str(year)]['day_count']
    once a 404 proves it's shorter than the optimistic default (e.g. 2025,
    which only published 12 days) -- a normal-length year never gets an
    entry at all.
    """
    return state.get("years", {}).get(str(year), {}).get("day_count", DEFAULT_DAY_COUNT)


def known_years(state):
    """2015 onward, extended only as far as years actually recorded in
    state -- either because a part of that year has been accepted, or
    because the year was bootstrapped (which writes an empty
    years.<year> entry immediately, before any day-count or part is
    known, specifically so it shows up here). No hardcoded upper bound.
    """
    years = {FIRST_YEAR}
    for y in state.get("years", {}):
        years.add(int(y))
    for key in state.get("parts", {}):
        years.add(int(key.split("/")[0]))
    return range(FIRST_YEAR, max(years) + 1)


def detect_phase(state):
    """Return (year, phase, candidates) where candidates is a list of
    (day, part) ints for the per-day phases, or [] for the single-candidate
    phases (last-day-claim's one candidate is still expressed as a (day,
    part) tuple for branch-naming reuse; year-probe-claim has none).

    Phases, in the order a year moves through them: "part1-sweep" ->
    "part2-sweep" -> "last-day-claim" (whichever day is numerically last
    for that year -- normally 25, but shorter for some years, e.g. 2025's
    12 -- takes over day 25's traditional "free second star" role).

    Once every known year is fully done, "year-probe-claim" is the single
    candidate: it's what triggers the live check for whether year+1 is
    published yet. If that probe already came back negative for the next
    year, "DONE" -- the automation pauses itself at that point (see
    aoc-workflow SKILL.md), so there's no need to keep re-deriving DONE on
    a timer; the next detect_phase call that matters is the one after a
    human re-enables the automation.
    """
    accepted = accepted_set(state)
    for year in known_years(state):
        last_day = days_in_year(year, state)
        if f"{year}/{last_day:02d}/2" in accepted:
            continue  # this year is fully done, keep looking at later years
        part1_missing = [d for d in range(1, last_day + 1) if f"{year}/{d:02d}/1" not in accepted]
        if part1_missing:
            return year, "part1-sweep", [(d, 1) for d in part1_missing]
        part2_missing = [d for d in range(1, last_day) if f"{year}/{d:02d}/2" not in accepted]
        if part2_missing:
            return year, "part2-sweep", [(d, 2) for d in part2_missing]
        return year, "last-day-claim", [(last_day, 2)]

    next_year = max(known_years(state)) + 1
    probe = state.get("next_year_probe")
    if probe and probe.get("year") == next_year and probe.get("exists") is False:
        return None, "DONE", []
    return next_year, "year-probe-claim", []


def branch_name(year, day, part):
    return f"aoc/claim/{year}/{day:02d}/{part}"


def probe_branch_name(year):
    return f"aoc/claim/{year}/probe"


def state_key(year, day, part):
    return f"{year}/{day:02d}/{part}"


def _save_state(state):
    state["schema"] = 2
    state["updated_at"] = utcnow_iso()
    with open(STATE_PATH, "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")


def upsert_state_key(key, value):
    """Read the current (freshly-checked-out) state file, add/overwrite one
    part key, bump updated_at, write back. Caller is responsible for making
    sure the working copy reflects the latest fetched main before calling
    this.
    """
    state = load_state()
    state["parts"][key] = value
    _save_state(state)


def upsert_year_exists(year):
    """Mark a year as known (bootstrapped) without asserting a day-count --
    called when a year's project scaffold is added, so known_years() picks
    it up even before any part has been accepted or any day-count 404 has
    been observed.
    """
    state = load_state()
    state["years"].setdefault(str(year), {})
    _save_state(state)


def upsert_year_day_count(year, day_count):
    state = load_state()
    state["years"][str(year)] = {
        "day_count": day_count,
        "day_count_confirmed_at": utcnow_iso(),
    }
    _save_state(state)


def upsert_next_year_probe(year, exists):
    state = load_state()
    state["next_year_probe"] = {
        "year": year,
        "exists": exists,
        "checked_at": utcnow_iso(),
    }
    _save_state(state)


def run(cmd, check=True, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, check=check, **kwargs)


def run_ok(cmd, **kwargs):
    result = subprocess.run(cmd, capture_output=True, text=True, **kwargs)
    return result.returncode == 0, result

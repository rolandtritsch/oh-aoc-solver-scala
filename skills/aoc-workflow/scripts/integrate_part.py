#!/usr/bin/env python3
"""Merge a finished claim branch into main and record it in .openhands.state.

This is the one serialized chokepoint in the parallel protocol: the branch
itself never touches .openhands.state, so this script's upsert against the
freshest possible main is the only place that file is written. Three kinds
of marker commit are recognized, each written by a different claim kind
(see aoc-workflow SKILL.md):

  submitted: <year>/<day>/<part> accepted answer=<x> source=<y>
      -- a normal part or a last-day claim; upserts state["parts"][key].
  year_bootstrapped: <year> days=<n>
      -- a year-probe-claim that found year+1 published and scaffolded it;
         the scaffold files ride on the same branch, this script doesn't
         need to know about them -- it just marks the year "known" and,
         when <n> is below the 25-day default, records its real day-count
         (discovered once, at bootstrap time, by probe_next_year.py) so
         part1-sweep never attempts a day that doesn't exist.
  year_probe: <year> exists=<true|false>
      -- a year-probe-claim that recorded its result (bootstrap happens
         separately, only on exists=true); upserts state["next_year_probe"].

Usage: python3 integrate_part.py --branch aoc/claim/2019/07/2
Run from the root of a scala3-aoc checkout with push access configured.

Exit codes:
  0 -- merged, state updated, pushed to main, branch deleted
  1 -- real merge conflict (not a transient push race); branch left intact,
       needs a human or a future run to resolve manually
  2 -- push kept losing the race after all retries; branch left intact for
       a later run's recovery scan to pick up and finish
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from aoc_claims import (  # noqa: E402
    DEFAULT_DAY_COUNT,
    run,
    run_ok,
    state_key,
    upsert_next_year_probe,
    upsert_state_key,
    upsert_year_day_count,
    upsert_year_exists,
    utcnow_iso,
)

MAX_ATTEMPTS = 6
BACKOFF = [1, 2, 4, 8, 16, 32]

SUBMITTED_RE = re.compile(
    r"^submitted: (\d+)/(\d{2})/(\d+) accepted answer=(\S+) source=(\S+)$"
)
YEAR_BOOTSTRAPPED_RE = re.compile(r"^year_bootstrapped: (\d+) days=(\d+)$")
YEAR_PROBE_RE = re.compile(r"^year_probe: (\d+) exists=(true|false)$")


def _branch_exists_on_remote(branch):
    ok, _ = run_ok(["git", "ls-remote", "--exit-code", "--heads", "origin", branch])
    return ok


def _find_marker(branch):
    """Return (kind, groups) for the first recognized marker commit on
    branch, or None if none is found. kind is one of "submitted",
    "bootstrapped", "probe".
    """
    ok, result = run_ok(["git", "log", f"origin/{branch}", "--format=%s"])
    if not ok:
        return None
    for line in result.stdout.splitlines():
        m = SUBMITTED_RE.match(line)
        if m:
            return "submitted", m.groups()  # year, day, part, answer, source
        m = YEAR_BOOTSTRAPPED_RE.match(line)
        if m:
            return "bootstrapped", m.groups()  # year
        m = YEAR_PROBE_RE.match(line)
        if m:
            return "probe", m.groups()  # year, exists
    return None


def _abort_merge():
    run_ok(["git", "merge", "--abort"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--branch", required=True)
    args = ap.parse_args()
    branch = args.branch

    run_ok(["git", "fetch", "origin", "main",
            f"+refs/heads/{branch}:refs/remotes/origin/{branch}"])

    if not _branch_exists_on_remote(branch):
        # Another concurrent run already merged (and deleted) this branch
        # between our recovery scan and this call -- not an error, just a
        # race we lost. Nothing left to do.
        print(f"{branch} no longer exists on origin -- already integrated by "
              f"another run, nothing to do")
        return 0

    marker = _find_marker(branch)
    if marker is None:
        print(f"error: {branch} has no recognized marker commit -- not ready to integrate",
              file=sys.stderr)
        return 1
    kind, groups = marker

    if kind == "submitted":
        year, day, part, answer, source = groups
        key = state_key(int(year), int(day), int(part))
        merge_label = f"{key}: accepted answer={answer}"
        commit_label = f"mark {key} accepted"

        def upsert():
            upsert_state_key(key, {
                "status": "accepted",
                "answer": answer,
                "source": source,
                "verified_at": utcnow_iso(),
            })
    elif kind == "bootstrapped":
        year, day_count = groups
        merge_label = f"{year}: bootstrap scaffold (days={day_count})"
        commit_label = f"mark {year} known (days={day_count})"

        def upsert():
            upsert_year_exists(int(year))
            if int(day_count) < DEFAULT_DAY_COUNT:
                upsert_year_day_count(int(year), int(day_count))
    else:  # "probe"
        year, exists = groups
        merge_label = f"{year}: next-year probe exists={exists}"
        commit_label = f"record {year} probe result"

        def upsert():
            upsert_next_year_probe(int(year), exists == "true")

    for attempt in range(MAX_ATTEMPTS):
        run(["git", "fetch", "origin", "main"])
        run(["git", "checkout", "main"])
        run(["git", "reset", "--hard", "origin/main"])

        fetched, _ = run_ok(["git", "fetch", "origin", f"{branch}:refs/remotes/origin/{branch}"])
        if not fetched:
            # Vanished mid-loop -- someone else finished it while we were
            # retrying a push. Confirm and bail out cleanly rather than
            # merging whatever stale ref happens to be lying around locally.
            print(f"{branch} disappeared mid-retry -- already integrated by "
                  f"another run, nothing to do")
            return 0

        ok, _ = run_ok(["git", "merge", "--no-ff", f"origin/{branch}",
                         "-m", f"Merge {merge_label}"])
        if not ok:
            _abort_merge()
            print(f"error: real merge conflict integrating {branch} -- needs manual "
                  f"resolution, branch left intact", file=sys.stderr)
            return 1

        upsert()
        run(["git", "add", ".openhands.state"])
        run(["git", "commit", "-m", f"state: {commit_label}"])

        pushed, _ = run_ok(["git", "push", "origin", "main"])
        if pushed:
            run_ok(["git", "push", "origin", "--delete", branch])
            run_ok(["git", "branch", "-D", branch])
            print(f"integrated {merge_label}")
            return 0

        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(BACKOFF[attempt])

    print(f"error: push to main kept losing the race after {MAX_ATTEMPTS} attempts "
          f"integrating {branch} -- branch left intact for a later run to finish",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

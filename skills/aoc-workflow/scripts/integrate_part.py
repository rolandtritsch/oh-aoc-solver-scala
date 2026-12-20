#!/usr/bin/env python3
"""Merge a finished claim branch into main.

For a part branch, also records it in .openhands.state -- this is the one
serialized chokepoint in the parallel protocol: the branch itself never
touches .openhands.state, so this script's single-key upsert against the
freshest possible main is the only place that file is written. A
year-bootstrap branch has no state key; it's just merged.

Usage: python3 integrate_part.py --branch aoc/claim/2019/07/2
       python3 integrate_part.py --branch aoc/claim/2020/bootstrap
Run from the root of a scala3-aoc checkout with push access configured.

Exit codes:
  0 -- merged (state updated, for a part), pushed to main, branch deleted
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
from aoc_claims import run, run_ok, state_key, upsert_state_key, utcnow_iso  # noqa: E402

MAX_ATTEMPTS = 6
BACKOFF = [1, 2, 4, 8, 16, 32]

SUBMITTED_RE = re.compile(
    r"^submitted: (\d+)/(\d{2})/(\d+) accepted answer=(\S+) source=(\S+)$"
)
BOOTSTRAP_RE = re.compile(r"^bootstrap: (\d+) complete$")


def _find_finished_marker(branch):
    """Return ("part", (year, day, part, answer, source)) or
    ("bootstrap", (year,)), or None if this branch isn't finished yet.
    """
    ok, result = run_ok(["git", "log", f"origin/{branch}", "--format=%s"])
    if not ok:
        return None
    for line in result.stdout.splitlines():
        m = SUBMITTED_RE.match(line)
        if m:
            return "part", m.groups()
        m = BOOTSTRAP_RE.match(line)
        if m:
            return "bootstrap", m.groups()
    return None


def _abort_merge():
    run_ok(["git", "merge", "--abort"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--branch", required=True)
    args = ap.parse_args()
    branch = args.branch

    marker = _find_finished_marker(branch)
    if marker is None:
        print(f"error: {branch} has no 'submitted:'/'bootstrap:' marker commit "
              f"-- not ready to integrate", file=sys.stderr)
        return 1
    kind, fields = marker

    if kind == "part":
        year, day, part, answer, source = fields
        key = state_key(int(year), int(day), int(part))
        merge_message = f"Merge {key}: accepted answer={answer}"
    else:
        year = fields[0]
        key = None
        merge_message = f"Merge {year} bootstrap"

    for attempt in range(MAX_ATTEMPTS):
        run(["git", "fetch", "origin", "main"])
        run(["git", "checkout", "main"])
        run(["git", "reset", "--hard", "origin/main"])
        run(["git", "fetch", "origin", f"{branch}:refs/remotes/origin/{branch}"])

        ok, _ = run_ok(["git", "merge", "--no-ff", f"origin/{branch}",
                         "-m", merge_message])
        if not ok:
            _abort_merge()
            print(f"error: real merge conflict integrating {branch} -- needs manual "
                  f"resolution, branch left intact", file=sys.stderr)
            return 1

        if kind == "part":
            upsert_state_key(key, {
                "status": "accepted",
                "answer": answer,
                "source": source,
                "verified_at": utcnow_iso(),
            })
            run(["git", "add", ".openhands.state"])
            run(["git", "commit", "-m", f"state: mark {key} accepted"])

        pushed, _ = run_ok(["git", "push", "origin", "main"])
        if pushed:
            run_ok(["git", "push", "origin", "--delete", branch])
            run_ok(["git", "branch", "-D", branch])
            if kind == "part":
                print(f"integrated {key}: answer={answer}")
            else:
                print(f"integrated {year} bootstrap")
            return 0

        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(BACKOFF[attempt])

    print(f"error: push to main kept losing the race after {MAX_ATTEMPTS} attempts "
          f"integrating {branch} -- branch left intact for a later run to finish",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

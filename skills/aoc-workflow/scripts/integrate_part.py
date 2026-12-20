#!/usr/bin/env python3
"""Merge a finished claim branch into main and record it in .openhands.state.

This is the one serialized chokepoint in the parallel protocol: the branch
itself never touches .openhands.state, so this script's single-key upsert
against the freshest possible main is the only place that file is written.
(A day-25-claim branch may also carry next year's bootstrap scaffolding --
see aoc-workflow SKILL.md's Day 25 claim step -- but that's just more files
in the same merge; this script doesn't need to know about it.)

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
from aoc_claims import run, run_ok, state_key, upsert_state_key, utcnow_iso  # noqa: E402

MAX_ATTEMPTS = 6
BACKOFF = [1, 2, 4, 8, 16, 32]

SUBMITTED_RE = re.compile(
    r"^submitted: (\d+)/(\d{2})/(\d+) accepted answer=(\S+) source=(\S+)$"
)


def _branch_exists_on_remote(branch):
    ok, _ = run_ok(["git", "ls-remote", "--exit-code", "--heads", "origin", branch])
    return ok


def _find_submitted_marker(branch):
    ok, result = run_ok(["git", "log", f"origin/{branch}", "--format=%s"])
    if not ok:
        return None
    for line in result.stdout.splitlines():
        m = SUBMITTED_RE.match(line)
        if m:
            return m.groups()  # year, day, part, answer, source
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

    marker = _find_submitted_marker(branch)
    if marker is None:
        print(f"error: {branch} has no 'submitted:' marker commit -- not ready to integrate",
              file=sys.stderr)
        return 1
    year, day, part, answer, source = marker
    key = state_key(int(year), int(day), int(part))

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
                         "-m", f"Merge {key}: accepted answer={answer}"])
        if not ok:
            _abort_merge()
            print(f"error: real merge conflict integrating {branch} -- needs manual "
                  f"resolution, branch left intact", file=sys.stderr)
            return 1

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
            print(f"integrated {key}: answer={answer}")
            return 0

        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(BACKOFF[attempt])

    print(f"error: push to main kept losing the race after {MAX_ATTEMPTS} attempts "
          f"integrating {branch} -- branch left intact for a later run to finish",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

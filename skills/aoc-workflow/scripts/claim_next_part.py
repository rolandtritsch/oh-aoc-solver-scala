#!/usr/bin/env python3
"""Claim exactly one unit of work under parallel execution, using git branch
creation as a lock-free compare-and-swap.

Run from the root of a scala3-aoc checkout that is already reset to
origin/main (aoc-workflow's step 0 does this). Requires push access (the
credential helper configured in that same step).

Prints one of:
  DONE                          -- every known year is fully accepted and
                                    the next-year probe already confirmed
                                    there's nothing after it yet
  NOTHING_AVAILABLE             -- current phase has candidates, but every
                                    one is already claimed by another
                                    in-flight worker; not an error
  RECOVER_BRANCH=<branch>       -- a previous worker finished solving+
                                    submitting this part but crashed before
                                    merging it; run integrate_part.py on it
                                    now instead of claiming new work
  year=... day=... part=... branch=... kind=normal_part|last_day_claim
  problem_exists=... input_exists=... code_exists=... confirmed_answer_cached=...
                                    -- a part was freshly claimed; proceed
                                    with gather/solve/submit (or
                                    claim_last_day.py for kind=last_day_claim)
                                    on the printed branch
  year=... branch=... kind=year_probe_claim
                                    -- every known year is done; probe
                                    whether year+1 exists (see aoc-workflow
                                    SKILL.md's year-probe-claim step) and
                                    either bootstrap it or record the
                                    negative result and pause the automation

Exit code 1 only for DONE (matches the old next_unsolved.py contract);
0 otherwise, including NOTHING_AVAILABLE and RECOVER_BRANCH.
"""
import os
import random
import sys
import uuid
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(__file__))
from aoc_claims import (  # noqa: E402
    STALE_AFTER_SECONDS,
    branch_name,
    detect_phase,
    load_state,
    parse_iso,
    probe_branch_name,
    run,
    run_ok,
    utcnow_iso,
)

WORKER_ID = os.environ.get("AUTOMATION_RUN_ID") or str(uuid.uuid4())


def _fetch_claim_branches():
    run_ok(["git", "fetch", "origin",
            "+refs/heads/aoc/claim/*:refs/remotes/origin/aoc/claim/*", "--prune"])


def _remote_claim_branches():
    ok, result = run_ok(["git", "branch", "-r", "--list", "origin/aoc/claim/*"])
    if not ok:
        return []
    return [line.strip()[len("origin/"):] for line in result.stdout.splitlines() if line.strip()]


def _is_merged(branch):
    ok, _ = run_ok(["git", "merge-base", "--is-ancestor", f"origin/{branch}", "origin/main"])
    return ok


def _has_submitted_marker(branch):
    ok, result = run_ok(["git", "log", f"origin/{branch}", "--format=%s"])
    if not ok:
        return False
    return any(line.startswith("submitted: ") for line in result.stdout.splitlines())


def _check_recovery():
    """A branch that's finished solving (has a 'submitted:' marker) but not
    yet merged into main is this run's top priority -- finish integrating it
    before claiming anything new. A merged-but-not-yet-deleted branch is just
    cleanup debris from a prior partial failure; delete it quietly.
    """
    for branch in _remote_claim_branches():
        if _is_merged(branch):
            run_ok(["git", "push", "origin", "--delete", branch])
            continue
        if _has_submitted_marker(branch):
            return branch
    return None


def _claim_commit_timestamp(remote_ref):
    """The claim marker is the oldest commit unique to this branch (the
    empty --allow-empty commit made at claim time), not necessarily the
    branch tip (which may now have solving commits on top).
    """
    ok, result = run_ok(["git", "rev-list", f"origin/main..{remote_ref}"])
    if not ok or not result.stdout.strip():
        return None
    oldest_sha = result.stdout.strip().splitlines()[-1]
    ok, result = run_ok(["git", "log", "-1", "--format=%B", oldest_sha])
    if not ok:
        return None
    for line in result.stdout.splitlines():
        if line.startswith("claimed_at: "):
            try:
                return parse_iso(line[len("claimed_at: "):].strip())
            except ValueError:
                return None
    return None


def _claim_commit_message(unit_label, reclaim_of=None):
    header = f"claim: {unit_label}"
    if reclaim_of:
        header += f" (reclaim of stale {reclaim_of[:7]})"
    return f"{header}\n\nclaimed_at: {utcnow_iso()}\nworker: {WORKER_ID}\n"


def _attempt_fresh_claim(branch, unit_label):
    run(["git", "checkout", "-B", branch, "origin/main"])
    run(["git", "commit", "--allow-empty", "-m", _claim_commit_message(unit_label)])
    pushed, _ = run_ok(["git", "push", "origin", f"{branch}:refs/heads/{branch}"])
    if not pushed:
        run_ok(["git", "checkout", "main"])
        run_ok(["git", "branch", "-D", branch])
    return pushed


def _attempt_reclaim(branch, unit_label):
    ok, result = run_ok(["git", "rev-parse", f"origin/{branch}"])
    if not ok:
        return False
    old_sha = result.stdout.strip()
    run(["git", "checkout", "-B", branch, "origin/main"])
    run(["git", "commit", "--allow-empty", "-m",
         _claim_commit_message(unit_label, reclaim_of=old_sha)])
    pushed, _ = run_ok(["git", "push", "origin",
                         f"{branch}:refs/heads/{branch}",
                         f"--force-with-lease={branch}:{old_sha}"])
    if not pushed:
        run_ok(["git", "checkout", "main"])
        run_ok(["git", "branch", "-D", branch])
    return pushed


def _print_claimed(year, day, part, branch, kind):
    print(f"year={year}")
    print(f"day={day:02d}")
    print(f"part={part}")
    print(f"branch={branch}")
    print(f"kind={kind}")
    if kind == "normal_part":
        problem_path = f"{year}/problems/Day{day:02d}Problem.txt"
        input_path = f"{year}/src/main/resources/inputs/Day{day:02d}.txt"
        code_path = f"{year}/src/main/scala/aoc{year}/day{day:02d}/Part{part}.scala"
        answer_path = f"{year}/problems/Day{day:02d}Answer.txt"
        print(f"problem_exists={os.path.exists(problem_path)}")
        print(f"input_exists={os.path.exists(input_path)}")
        print(f"code_exists={os.path.exists(code_path)}")
        print(f"confirmed_answer_cached={os.path.exists(answer_path)}")


def main():
    _fetch_claim_branches()

    recover_branch = _check_recovery()
    if recover_branch:
        print(f"RECOVER_BRANCH={recover_branch}")
        return 0

    state = load_state()
    year, phase, candidates = detect_phase(state)
    if phase == "DONE":
        print("DONE")
        return 1

    now = datetime.now(timezone.utc)

    if phase == "year-probe-claim":
        branch = probe_branch_name(year)
        unit_label = f"{year}/probe"
        exists, _ = run_ok(["git", "rev-parse", "--verify", "--quiet", f"origin/{branch}"])
        if not exists:
            if _attempt_fresh_claim(branch, unit_label):
                print(f"year={year}")
                print(f"branch={branch}")
                print("kind=year_probe_claim")
                return 0
        else:
            claimed_at = _claim_commit_timestamp(f"origin/{branch}")
            if claimed_at is not None:
                age = (now - claimed_at).total_seconds()
                if age > STALE_AFTER_SECONDS and _attempt_reclaim(branch, unit_label):
                    print(f"year={year}")
                    print(f"branch={branch}")
                    print("kind=year_probe_claim")
                    return 0
        print(f"NOTHING_AVAILABLE year={year} phase={phase}")
        return 0

    random.shuffle(candidates)

    for day, part in candidates:
        branch = branch_name(year, day, part)
        unit_label = f"{year}/{day:02d}/{part}"
        exists, _ = run_ok(["git", "rev-parse", "--verify", "--quiet", f"origin/{branch}"])
        kind = "last_day_claim" if phase == "last-day-claim" else "normal_part"

        if not exists:
            if _attempt_fresh_claim(branch, unit_label):
                _print_claimed(year, day, part, branch, kind)
                return 0
            continue

        claimed_at = _claim_commit_timestamp(f"origin/{branch}")
        if claimed_at is None:
            # Can't determine age -- treat conservatively as still live.
            continue
        age = (now - claimed_at).total_seconds()
        if age <= STALE_AFTER_SECONDS:
            continue  # still legitimately in flight
        if _attempt_reclaim(branch, unit_label):
            _print_claimed(year, day, part, branch, kind)
            return 0
        # lease rejected -- the original worker is still alive after all

    print(f"NOTHING_AVAILABLE year={year} phase={phase}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

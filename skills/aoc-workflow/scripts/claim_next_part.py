#!/usr/bin/env python3
"""Claim exactly one unit of work under parallel execution, using git branch
creation as a lock-free compare-and-swap.

Run from the root of a scala3-aoc checkout that is already reset to
origin/main (aoc-workflow's step 0 does this). Requires push access (the
credential helper configured in that same step).

Prints one of:
  DONE                          -- every year 2015-2025 is fully accepted
  NOTHING_AVAILABLE             -- current phase has candidates, but every
                                    one is already claimed by another
                                    in-flight worker; not an error
  RECOVER_BRANCH=<branch>       -- a previous worker finished its unit of
                                    work (a part, a bootstrap) but crashed
                                    before merging it; run integrate_part.py
                                    on it now instead of claiming new work
  year=... kind=year_bootstrap branch=...
                                    -- this year's YYYY/ project doesn't
                                    exist yet; bootstrap it from 0000/ on
                                    the printed branch (and add it to
                                    .github/workflows/ci.yml's matrix)
  year=... day=... part=... branch=... kind=normal_part|day25_claim
  problem_exists=... input_exists=... code_exists=... confirmed_answer_cached=...
                                    -- a part was freshly claimed; proceed
                                    with gather/solve/submit (or
                                    claim_day25.py) on the printed branch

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
    bootstrap_branch_name,
    branch_name,
    detect_phase,
    load_state,
    parse_iso,
    run,
    run_ok,
    utcnow_iso,
)

WORKER_ID = os.environ.get("AUTOMATION_RUN_ID") or str(uuid.uuid4())
FINISHED_MARKER_PREFIXES = ("submitted: ", "bootstrap: ")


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


def _has_finished_marker(branch):
    """A 'submitted: ...' (part) or 'bootstrap: ... complete' (year
    bootstrap) commit subject means this branch's work is done and only
    needs integrating.
    """
    ok, result = run_ok(["git", "log", f"origin/{branch}", "--format=%s"])
    if not ok:
        return False
    return any(line.startswith(FINISHED_MARKER_PREFIXES) for line in result.stdout.splitlines())


def _check_recovery():
    """A branch whose work is finished but not yet merged into main is this
    run's top priority -- finish integrating it before claiming anything
    new. A merged-but-not-yet-deleted branch is just cleanup debris from a
    prior partial failure; delete it quietly.
    """
    for branch in _remote_claim_branches():
        if _is_merged(branch):
            run_ok(["git", "push", "origin", "--delete", branch])
            continue
        if _has_finished_marker(branch):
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


def _claim_commit_message(label, reclaim_of=None):
    header = f"claim: {label}"
    if reclaim_of:
        header += f" (reclaim of stale {reclaim_of[:7]})"
    return f"{header}\n\nclaimed_at: {utcnow_iso()}\nworker: {WORKER_ID}\n"


def _attempt_fresh_claim(branch, label):
    run(["git", "checkout", "-B", branch, "origin/main"])
    run(["git", "commit", "--allow-empty", "-m", _claim_commit_message(label)])
    pushed, _ = run_ok(["git", "push", "origin", f"{branch}:refs/heads/{branch}"])
    if not pushed:
        run_ok(["git", "checkout", "main"])
        run_ok(["git", "branch", "-D", branch])
    return pushed


def _attempt_reclaim(branch, label):
    ok, result = run_ok(["git", "rev-parse", f"origin/{branch}"])
    if not ok:
        return False
    old_sha = result.stdout.strip()
    run(["git", "checkout", "-B", branch, "origin/main"])
    run(["git", "commit", "--allow-empty", "-m",
         _claim_commit_message(label, reclaim_of=old_sha)])
    pushed, _ = run_ok(["git", "push", "origin",
                         f"{branch}:refs/heads/{branch}",
                         f"--force-with-lease={branch}:{old_sha}"])
    if not pushed:
        run_ok(["git", "checkout", "main"])
        run_ok(["git", "branch", "-D", branch])
    return pushed


def _try_claim_or_reclaim(branch, label, now):
    """Shared by the year-bootstrap single-candidate case and the normal
    per-day/part candidate loop: attempt a fresh claim, or (if already
    claimed) a stale reclaim. Returns True on success.
    """
    exists, _ = run_ok(["git", "rev-parse", "--verify", "--quiet", f"origin/{branch}"])
    if not exists:
        return _attempt_fresh_claim(branch, label)

    claimed_at = _claim_commit_timestamp(f"origin/{branch}")
    if claimed_at is None:
        return False  # can't determine age -- treat conservatively as still live
    age = (now - claimed_at).total_seconds()
    if age <= STALE_AFTER_SECONDS:
        return False  # still legitimately in flight
    return _attempt_reclaim(branch, label)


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

    if phase == "year-bootstrap":
        branch = bootstrap_branch_name(year)
        if _try_claim_or_reclaim(branch, f"{year} bootstrap", now):
            print(f"year={year}")
            print("kind=year_bootstrap")
            print(f"branch={branch}")
            return 0
        print(f"NOTHING_AVAILABLE year={year} phase={phase}")
        return 0

    random.shuffle(candidates)
    for day, part in candidates:
        branch = branch_name(year, day, part)
        kind = "day25_claim" if (day == 25 and part == 2) else "normal_part"
        if _try_claim_or_reclaim(branch, f"{year}/{day:02d}/{part}", now):
            _print_claimed(year, day, part, branch, kind)
            return 0

    print(f"NOTHING_AVAILABLE year={year} phase={phase}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

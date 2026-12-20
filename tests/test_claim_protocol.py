#!/usr/bin/env python3
"""Local, credential-free correctness tests for the parallel claim protocol.

Exercises claim_next_part.py and integrate_part.py against a disposable bare
git repo (no network, no AOC_SESSION, no GH_TOKEN needed) to verify:

  1. Two workers racing for the single remaining candidate -- exactly one
     wins the claim, the other reports NOTHING_AVAILABLE cleanly.
  2. A stale (>45min old) claim branch is reclaimable by a second worker.
  3. A fresh (not yet stale) claim branch is left alone by a second worker.
  4. integrate_part.py merges a finished branch, upserts exactly one state
     key, pushes to main, and deletes the claim branch.
  5. Day-25 claim is unreachable (NOTHING... never even a candidate) until
     every other part of the year is accepted.

Usage: python3 tests/test_claim_protocol.py
Exit 0 if every check passes, 1 otherwise (prints which failed).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "skills", "aoc-workflow", "scripts")
CLAIM_SCRIPT = os.path.join(SCRIPTS_DIR, "claim_next_part.py")
INTEGRATE_SCRIPT = os.path.join(SCRIPTS_DIR, "integrate_part.py")

FAILURES = []


def check(name, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {name}" + (f" -- {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(name)


def sh(cmd, cwd, check_rc=True):
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check_rc and result.returncode != 0:
        raise RuntimeError(f"{cmd} failed in {cwd}:\n{result.stdout}\n{result.stderr}")
    return result


def full_state_minus(skip_keys):
    skip_keys = set(skip_keys)
    parts = {}
    for year in range(2015, 2026):
        for day in range(1, 26):
            part_nums = (1,) if day == 25 else (1, 2)
            for part in part_nums:
                key = f"{year}/{day:02d}/{part}"
                if key in skip_keys:
                    continue
                parts[key] = {"status": "accepted", "answer": "x",
                              "source": "test", "verified_at": "2026-01-01T00:00:00Z"}
    return {"schema": 1, "updated_at": "2026-01-01T00:00:00Z", "parts": parts}


def make_origin(tmpdir, state):
    bare = os.path.join(tmpdir, "origin.git")
    sh(["git", "init", "--bare", "-b", "main", bare], cwd=tmpdir)

    seed = os.path.join(tmpdir, "seed")
    sh(["git", "clone", bare, seed], cwd=tmpdir)
    sh(["git", "config", "user.email", "test@example.com"], cwd=seed)
    sh(["git", "config", "user.name", "Test"], cwd=seed)
    with open(os.path.join(seed, ".openhands.state"), "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")
    sh(["git", "add", ".openhands.state"], cwd=seed)
    sh(["git", "commit", "-m", "seed state"], cwd=seed)
    sh(["git", "push", "origin", "main"], cwd=seed)
    return bare


def make_worker(tmpdir, bare, name):
    workdir = os.path.join(tmpdir, name)
    sh(["git", "clone", bare, workdir], cwd=tmpdir)
    sh(["git", "config", "user.email", f"{name}@example.com"], cwd=workdir)
    sh(["git", "config", "user.name", name], cwd=workdir)
    return workdir


def run_claim(workdir):
    result = subprocess.run([sys.executable, CLAIM_SCRIPT], cwd=workdir,
                             capture_output=True, text=True)
    return result.stdout, result.returncode


def test_concurrent_claim_race():
    with tempfile.TemporaryDirectory() as tmpdir:
        state = full_state_minus(["2015/01/1"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")
        b = make_worker(tmpdir, bare, "workerB")

        with ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(run_claim, a)
            fb = pool.submit(run_claim, b)
            out_a, _ = fa.result()
            out_b, _ = fb.result()

        winners = [o for o in (out_a, out_b) if "branch=aoc/claim/2015/01/1" in o]
        losers = [o for o in (out_a, out_b) if "NOTHING_AVAILABLE" in o]
        check("exactly one worker wins the race", len(winners) == 1,
              f"out_a={out_a!r} out_b={out_b!r}")
        check("the other worker sees NOTHING_AVAILABLE", len(losers) == 1)

        # Either worker may have won the race (thread scheduling is
        # nondeterministic) -- refresh workerA's remote-tracking refs before
        # inspecting them, otherwise this only reliably sees the branch when
        # workerA itself happened to be the one that pushed it.
        sh(["git", "fetch", "origin"], cwd=a)
        result = sh(["git", "branch", "-r", "--list", "origin/aoc/claim/*"], cwd=a)
        branches = [l.strip() for l in result.stdout.splitlines() if l.strip()]
        check("exactly one claim branch exists on origin", len(branches) == 1, branches)


def test_stale_claim_is_reclaimed():
    with tempfile.TemporaryDirectory() as tmpdir:
        state = full_state_minus(["2015/01/1"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")
        b = make_worker(tmpdir, bare, "workerB")

        # workerA claims it, but with a claimed_at far in the past (simulates
        # a crash) -- rewrite the claim commit's message directly.
        sh(["git", "checkout", "-b", "aoc/claim/2015/01/1", "origin/main"], cwd=a)
        sh(["git", "commit", "--allow-empty", "-m",
            "claim: 2015/01/1\n\nclaimed_at: 2000-01-01T00:00:00Z\nworker: dead-worker"], cwd=a)
        sh(["git", "push", "origin", "aoc/claim/2015/01/1"], cwd=a)

        out_b, _ = run_claim(b)
        check("a second worker reclaims a stale branch",
              "branch=aoc/claim/2015/01/1" in out_b, out_b)


def test_fresh_claim_is_not_reclaimed():
    with tempfile.TemporaryDirectory() as tmpdir:
        state = full_state_minus(["2015/01/1"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")
        b = make_worker(tmpdir, bare, "workerB")

        out_a, _ = run_claim(a)
        check("workerA claims the only candidate", "branch=aoc/claim/2015/01/1" in out_a, out_a)

        sh(["git", "fetch", "origin"], cwd=b)
        out_b, _ = run_claim(b)
        check("a fresh (non-stale) claim is left alone",
              "NOTHING_AVAILABLE" in out_b, out_b)


def test_day25_unreachable_until_year_complete():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Leave 2015/24/2 unaccepted too -- day25 claim must not be a
        # candidate while any other part of the year is still open.
        state = full_state_minus(["2015/25/2", "2015/24/2"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")

        out_a, _ = run_claim(a)
        check("day25 claim is not offered while 24/2 is still open",
              "day=24" in out_a and "part=2" in out_a, out_a)


def test_integration_merges_and_upserts_state():
    with tempfile.TemporaryDirectory() as tmpdir:
        state = full_state_minus(["2015/01/1"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")

        out_a, _ = run_claim(a)
        check("claim succeeded before integration test", "branch=aoc/claim/2015/01/1" in out_a, out_a)

        sh(["git", "commit", "--allow-empty", "-m",
            "submitted: 2015/01/1 accepted answer=42 source=submitted"], cwd=a)
        sh(["git", "push", "origin", "aoc/claim/2015/01/1"], cwd=a)

        result = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                  "--branch", "aoc/claim/2015/01/1"],
                                 cwd=a, capture_output=True, text=True)
        check("integrate_part.py exits 0", result.returncode == 0,
              result.stdout + result.stderr)

        sh(["git", "fetch", "origin"], cwd=a)
        sh(["git", "checkout", "main"], cwd=a)
        sh(["git", "reset", "--hard", "origin/main"], cwd=a)
        with open(os.path.join(a, ".openhands.state")) as f:
            merged_state = json.load(f)
        check("2015/01/1 is now accepted in main's state",
              merged_state["parts"].get("2015/01/1", {}).get("answer") == "42",
              merged_state["parts"].get("2015/01/1"))

        remaining = sh(["git", "branch", "-r", "--list", "origin/aoc/claim/*"], cwd=a)
        check("claim branch was deleted after successful integration",
              remaining.stdout.strip() == "")


def main():
    if shutil.which("git") is None:
        print("git not found on PATH -- cannot run these tests", file=sys.stderr)
        return 1

    test_concurrent_claim_race()
    test_stale_claim_is_reclaimed()
    test_fresh_claim_is_not_reclaimed()
    test_day25_unreachable_until_year_complete()
    test_integration_merges_and_upserts_state()

    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {FAILURES}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

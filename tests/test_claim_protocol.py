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
  6. Four workers racing over five open candidates all land on distinct
     parts, with no duplicate claims -- the realistic shape of
     AUTOMATION_MAX_CONCURRENT_RUNS=4.
  7. A real merge conflict during integration exits 1, leaves main
     untouched and the claim branch intact (not silently force-resolved).
  8. A lease-protected reclaim attempt against a branch that's still
     genuinely moving (not dead, just slow) is correctly rejected.
  9. A brand-new year (no YYYY/ directory yet) is its own claimable
     "year-bootstrap" unit of work: racing workers don't duplicate it,
     an unmerged-but-finished bootstrap is recoverable, integrating it
     never touches .openhands.state, and the next claim moves on to that
     year's part1-sweep.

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


def make_origin(tmpdir, state, year_dirs=("2015",)):
    """year_dirs: years whose YYYY/ project directory should already exist
    (detect_phase's year-bootstrap check looks for this) -- defaults to just
    2015, the "current" year in every test that doesn't care about
    bootstrapping itself.
    """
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
    for year in year_dirs:
        year_dir = os.path.join(seed, year)
        os.makedirs(year_dir, exist_ok=True)
        with open(os.path.join(year_dir, ".gitkeep"), "w") as f:
            f.write("")
        sh(["git", "add", os.path.join(year, ".gitkeep")], cwd=seed)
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


def test_four_workers_five_candidates_no_duplicates():
    with tempfile.TemporaryDirectory() as tmpdir:
        skip = [f"2015/{d:02d}/1" for d in (1, 2, 3, 4, 5)]
        state = full_state_minus(skip)
        bare = make_origin(tmpdir, state)
        workers = [make_worker(tmpdir, bare, f"worker{i}") for i in range(4)]

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(run_claim, w) for w in workers]
            outputs = [f.result()[0] for f in futures]

        claimed = set()
        for out in outputs:
            for line in out.splitlines():
                if line.startswith("branch=aoc/claim/"):
                    claimed.add(line.split("=", 1)[1])
        check("4 workers over 5 candidates claim 4 distinct parts",
              len(claimed) == 4, f"claimed={claimed} outputs={outputs}")

        sh(["git", "fetch", "origin"], cwd=workers[0])
        result = sh(["git", "branch", "-r", "--list", "origin/aoc/claim/*"], cwd=workers[0])
        branches = [l.strip() for l in result.stdout.splitlines() if l.strip()]
        check("exactly 4 claim branches exist on origin (no duplicates)",
              len(branches) == 4, branches)


def test_merge_conflict_leaves_main_and_branch_intact():
    with tempfile.TemporaryDirectory() as tmpdir:
        state = full_state_minus(["2015/01/1", "2015/02/1"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")
        b = make_worker(tmpdir, bare, "workerB")

        # Both branches edit the same line of a shared file differently --
        # a stand-in for two days' conflicting Main.scala edits.
        with open(os.path.join(a, "Main.scala"), "w") as f:
            f.write("line one\n")
        sh(["git", "add", "Main.scala"], cwd=a)
        sh(["git", "commit", "-m", "seed Main.scala"], cwd=a)
        sh(["git", "push", "origin", "main"], cwd=a)

        for worker, key, text in ((a, "2015/01/1", "claimed by A\n"),
                                   (b, "2015/02/1", "claimed by B\n")):
            sh(["git", "fetch", "origin"], cwd=worker)
            sh(["git", "checkout", "main"], cwd=worker)
            sh(["git", "reset", "--hard", "origin/main"], cwd=worker)
            year, day, part = key.split("/")
            branch = f"aoc/claim/{year}/{day}/{part}"
            sh(["git", "checkout", "-b", branch], cwd=worker)
            sh(["git", "commit", "--allow-empty", "-m",
                f"claim: {key}\n\nclaimed_at: 2026-01-01T00:00:00Z\nworker: {worker}"], cwd=worker)
            with open(os.path.join(worker, "Main.scala"), "w") as f:
                f.write(text)
            sh(["git", "add", "Main.scala"], cwd=worker)
            sh(["git", "commit", "-m", f"solve {key}"], cwd=worker)
            sh(["git", "commit", "--allow-empty", "-m",
                f"submitted: {key} accepted answer=x source=submitted"], cwd=worker)
            sh(["git", "push", "origin", branch], cwd=worker)

        result_1 = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                    "--branch", "aoc/claim/2015/01/1"],
                                   cwd=a, capture_output=True, text=True)
        check("first integration succeeds", result_1.returncode == 0,
              result_1.stdout + result_1.stderr)

        result_2 = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                    "--branch", "aoc/claim/2015/02/1"],
                                   cwd=b, capture_output=True, text=True)
        check("second (conflicting) integration exits 1",
              result_2.returncode == 1, result_2.stdout + result_2.stderr)

        sh(["git", "fetch", "origin"], cwd=b)
        result = sh(["git", "show", "origin/main:Main.scala"], cwd=b)
        check("main still has only the first (successful) integration's content",
              result.stdout == "claimed by A\n", result.stdout)

        remaining = sh(["git", "branch", "-r", "--list", "origin/aoc/claim/2015/02/1"], cwd=b)
        check("the conflicting branch was left intact, not deleted",
              remaining.stdout.strip() != "")


def test_reclaim_rejected_when_branch_still_moving():
    with tempfile.TemporaryDirectory() as tmpdir:
        state = full_state_minus(["2015/01/1"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")
        b = make_worker(tmpdir, bare, "workerB")

        branch = "aoc/claim/2015/01/1"
        sh(["git", "checkout", "-b", branch, "origin/main"], cwd=a)
        sh(["git", "commit", "--allow-empty", "-m",
            "claim: 2015/01/1\n\nclaimed_at: 2000-01-01T00:00:00Z\nworker: slow-worker"], cwd=a)
        sh(["git", "push", "origin", branch], cwd=a)

        # workerB fetches and observes the branch is old enough to look
        # stale, but before it pushes its reclaim, workerA (still actually
        # alive) advances the branch -- the lease must then reject workerB.
        sh(["git", "fetch", "origin"], cwd=b)
        old_sha = sh(["git", "rev-parse", f"origin/{branch}"], cwd=b).stdout.strip()

        sh(["git", "commit", "--allow-empty", "-m", "still working"], cwd=a)
        sh(["git", "push", "origin", branch], cwd=a)

        pushed = subprocess.run(
            ["git", "push", "origin", f"HEAD:refs/heads/{branch}",
             f"--force-with-lease={branch}:{old_sha}"],
            cwd=b, capture_output=True, text=True)
        check("a lease-based reclaim against a since-moved branch is rejected",
              pushed.returncode != 0, pushed.stdout + pushed.stderr)

        sh(["git", "fetch", "origin"], cwd=a)
        tip = sh(["git", "rev-parse", f"origin/{branch}"], cwd=a).stdout.strip()
        check("the genuinely-alive worker's branch is untouched",
              tip != old_sha)


def all_keys_for_year(year):
    keys = []
    for day in range(1, 26):
        for part in ((1,) if day == 25 else (1, 2)):
            keys.append(f"{year}/{day:02d}/{part}")
    return keys


def test_year_bootstrap_claim_race_and_integration():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Every other year fully accepted; 2015 hasn't even been
        # bootstrapped yet (no 2015/ directory at all).
        state = full_state_minus(all_keys_for_year(2015))
        bare = make_origin(tmpdir, state, year_dirs=())
        a = make_worker(tmpdir, bare, "workerA")
        b = make_worker(tmpdir, bare, "workerB")

        with ThreadPoolExecutor(max_workers=2) as pool:
            fa = pool.submit(run_claim, a)
            fb = pool.submit(run_claim, b)
            out_a, _ = fa.result()
            out_b, _ = fb.result()

        winners = [o for o in (out_a, out_b) if "kind=year_bootstrap" in o]
        losers = [o for o in (out_a, out_b) if "NOTHING_AVAILABLE" in o]
        check("exactly one worker wins the year-bootstrap race", len(winners) == 1,
              f"out_a={out_a!r} out_b={out_b!r}")
        check("the other sees NOTHING_AVAILABLE", len(losers) == 1)

        winner_out = winners[0]
        winner_dir = a if "branch=aoc/claim/2015/bootstrap" in out_a else b
        branch = [l.split("=", 1)[1] for l in winner_out.splitlines()
                  if l.startswith("branch=")][0]
        check("winning branch is aoc/claim/2015/bootstrap",
              branch == "aoc/claim/2015/bootstrap", branch)

        # Simulate the actual bootstrap work: scaffold the year directory
        # and commit the finished marker.
        year_dir = os.path.join(winner_dir, "2015")
        os.makedirs(year_dir, exist_ok=True)
        with open(os.path.join(year_dir, "build.sbt"), "w") as f:
            f.write("// scaffolded from 0000/\n")
        sh(["git", "add", "2015/build.sbt"], cwd=winner_dir)
        sh(["git", "commit", "-m", "2015: bootstrap from 0000/ template"], cwd=winner_dir)
        sh(["git", "commit", "--allow-empty", "-m", "bootstrap: 2015 complete"], cwd=winner_dir)
        sh(["git", "push", "origin", branch], cwd=winner_dir)

        # A different worker's recovery scan should now find this finished,
        # unmerged bootstrap branch before claiming anything new.
        other_dir = b if winner_dir is a else a
        sh(["git", "fetch", "origin"], cwd=other_dir)
        sh(["git", "checkout", "main"], cwd=other_dir)
        sh(["git", "reset", "--hard", "origin/main"], cwd=other_dir)
        out_recover, _ = run_claim(other_dir)
        check("recovery scan finds the finished bootstrap branch",
              out_recover.strip() == f"RECOVER_BRANCH={branch}", out_recover)

        before_state = json.loads(open(os.path.join(other_dir, ".openhands.state")).read())

        result = subprocess.run([sys.executable, INTEGRATE_SCRIPT, "--branch", branch],
                                 cwd=other_dir, capture_output=True, text=True)
        check("integrating the bootstrap branch exits 0", result.returncode == 0,
              result.stdout + result.stderr)

        sh(["git", "fetch", "origin"], cwd=other_dir)
        sh(["git", "checkout", "main"], cwd=other_dir)
        sh(["git", "reset", "--hard", "origin/main"], cwd=other_dir)
        check("2015/build.sbt now exists on main",
              os.path.exists(os.path.join(other_dir, "2015", "build.sbt")))

        after_state = json.loads(open(os.path.join(other_dir, ".openhands.state")).read())
        check(".openhands.state is untouched by the bootstrap integration",
              before_state == after_state, (before_state, after_state))

        remaining = sh(["git", "branch", "-r", "--list", f"origin/{branch}"], cwd=other_dir)
        check("the bootstrap claim branch was deleted after integration",
              remaining.stdout.strip() == "")

        out_next, _ = run_claim(other_dir)
        check("the next claim moves on to 2015's part1-sweep",
              "kind=normal_part" in out_next and "year=2015" in out_next, out_next)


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
    test_four_workers_five_candidates_no_duplicates()
    test_merge_conflict_leaves_main_and_branch_intact()
    test_reclaim_rejected_when_branch_still_moving()
    test_year_bootstrap_claim_race_and_integration()
    test_integration_merges_and_upserts_state()

    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {FAILURES}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

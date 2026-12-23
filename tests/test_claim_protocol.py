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
  5. The last-day claim is unreachable (NOTHING... never even a candidate)
     until every other part of the year is accepted.
  5a. A short year's (e.g. 2025, 12 days) last-day claim is offered at its
      own last day, not a hardcoded 25.
  6. Four workers racing over five open candidates all land on distinct
     parts, with no duplicate claims -- the realistic shape of
     AUTOMATION_MAX_CONCURRENT_RUNS=4.
  7. A real merge conflict during integration exits 1, leaves main
     untouched and the claim branch intact (not silently force-resolved).
  8. A lease-protected reclaim attempt against a branch that's still
     genuinely moving (not dead, just slow) is correctly rejected.
  9. A last-day claim's own integration does *not* bootstrap next year --
     that's the separate year-probe-claim phase's job now. Once it lands,
     the following claim moves to year-probe-claim, not straight into the
     new year's part1-sweep.
  9a. A year-probe-claim that finds the next year published bootstraps it
      (the scaffold files land in the same merge as the `year_bootstrapped:`
      marker), and the following claim correctly moves on to the new year's
      part1-sweep.
  9a'. Same as 9a, but the discovered year is short (`days=12` in the
       marker): day_count is recorded from the marker alone, and the very
       first part1-sweep claim for that year is already bounded to days
       1-12 -- no 404-and-retry discovery needed mid-sweep.
  9b. A year-probe-claim that finds the next year not published (404)
      records that in `.openhands.state` without bootstrapping, and the
      following claim reports DONE.
  10. Two concurrent integrate_part.py calls racing on the same
      already-finished branch: the loser detects the branch is gone and
      exits 0 as a clean no-op, instead of merging a stale local ref for
      some unrelated branch (observed live: a wrong-but-empty claim
      commit got merged in as a cosmetic duplicate parent).

Deliberately NOT covered here (needs live network/credentials, kept out per
this file's own "no network" promise): the `gh issue create`/`gh issue
list` notification idempotency and the `PATCH /api/automation/v1/<id>`
pause call that `aoc-workflow`'s year-probe-claim step performs on a 404 --
those need manual/live verification, same as `claim_last_day.py`'s own
success-pattern heuristics always have.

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


def full_state_minus(skip_keys, year_day_counts=None):
    """year_day_counts: {year: day_count} for every year that should be
    marked fully accepted (minus skip_keys) -- defaults to {2015: 25},
    matching every existing test's assumption.
    """
    year_day_counts = year_day_counts or {2015: 25}
    skip_keys = set(skip_keys)
    parts = {}
    years = {}
    for year, day_count in year_day_counts.items():
        if day_count != 25:
            years[str(year)] = {"day_count": day_count,
                                 "day_count_confirmed_at": "2026-01-01T00:00:00Z"}
        for day in range(1, day_count + 1):
            part_nums = (1,) if day == day_count else (1, 2)
            for part in part_nums:
                key = f"{year}/{day:02d}/{part}"
                if key in skip_keys:
                    continue
                parts[key] = {"status": "accepted", "answer": "x",
                              "source": "test", "verified_at": "2026-01-01T00:00:00Z"}
    return {"schema": 2, "updated_at": "2026-01-01T00:00:00Z",
            "years": years, "next_year_probe": None, "parts": parts}


def make_origin(tmpdir, state, year_dirs=("2015",)):
    """year_dirs: years whose YYYY/ project directory should already exist
    in the fixture repo -- defaults to just 2015, the "current" year in
    every test. detect_phase itself doesn't check the filesystem (it's
    purely state-derived -- see known_years()/days_in_year() in
    aoc_claims.py; year transitions are driven by the year-probe-claim
    phase, not by a filesystem check), but having a real directory keeps
    the fixture realistic for tests that write files into it.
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


def test_last_day_unreachable_until_year_complete():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Leave 2015/24/2 unaccepted too -- the last-day claim must not be a
        # candidate while any other part of the year is still open.
        state = full_state_minus(["2015/25/2", "2015/24/2"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")

        out_a, _ = run_claim(a)
        check("last-day claim is not offered while 24/2 is still open",
              "day=24" in out_a and "part=2" in out_a, out_a)


def test_short_year_last_day_is_12_not_25():
    with tempfile.TemporaryDirectory() as tmpdir:
        # known_years() always starts counting at 2015, so every prior year
        # needs to be fully accepted too for 2025 to be the current year --
        # mirrors how the real sweep always reaches 2025 in order, never in
        # isolation. 2025 itself is a 12-day year, every part accepted
        # except its last-day claim (2025/12/2).
        year_day_counts = {y: 25 for y in range(2015, 2025)}
        year_day_counts[2025] = 12
        state = full_state_minus(["2025/12/2"], year_day_counts=year_day_counts)
        for y in range(2015, 2025):
            _mark_year_fully_done(state, y)
        bare = make_origin(tmpdir, state, year_dirs=("2025",))
        a = make_worker(tmpdir, bare, "workerA")

        out_a, _ = run_claim(a)
        check("a 12-day year's last-day claim is offered at day 12, not 25",
              "kind=last_day_claim" in out_a and "day=12" in out_a
              and "branch=aoc/claim/2025/12/2" in out_a, out_a)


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


def test_last_day_claim_does_not_bootstrap_next_year():
    with tempfile.TemporaryDirectory() as tmpdir:
        # 2015 fully accepted except its last-day claim. Bootstrapping 2016
        # is a *separate* phase (year-probe-claim) now, not folded into this
        # claim -- confirm the last-day claim's own integration alone moves
        # the system straight to year-probe-claim, not into 2016's
        # part1-sweep.
        state = full_state_minus(["2015/25/2"])
        bare = make_origin(tmpdir, state)  # year_dirs defaults to ("2015",)
        a = make_worker(tmpdir, bare, "workerA")

        out_a, _ = run_claim(a)
        check("the only claimable candidate is 2015's last-day claim",
              "kind=last_day_claim" in out_a and "branch=aoc/claim/2015/25/2" in out_a, out_a)

        sh(["git", "commit", "--allow-empty", "-m",
            "submitted: 2015/25/2 accepted answer=auto source=claimed"], cwd=a)
        sh(["git", "push", "origin", "aoc/claim/2015/25/2"], cwd=a)

        result = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                  "--branch", "aoc/claim/2015/25/2"],
                                 cwd=a, capture_output=True, text=True)
        check("integrating the last-day claim branch exits 0",
              result.returncode == 0, result.stdout + result.stderr)

        merged_state = json.loads(open(os.path.join(a, ".openhands.state")).read())
        check("2015/25/2 is accepted in main's state",
              merged_state["parts"].get("2015/25/2", {}).get("answer") == "auto",
              merged_state["parts"].get("2015/25/2"))
        check("no 2016 entry was created by the last-day claim alone",
              "2016" not in merged_state.get("years", {}))

        out_next, _ = run_claim(a)
        check("the next claim moves to the year-probe-claim phase, not 2016's part1-sweep",
              "kind=year_probe_claim" in out_next and "year=2016" in out_next, out_next)


def _mark_year_fully_done(state, year, day_count=25):
    """full_state_minus() never generates the last day's part-2 key (it's
    only ever added via the last-day-claim flow, not pre-populated like a
    normal part) -- add it explicitly for tests that need a year to already
    be completely finished, including its last-day claim.
    """
    state["parts"][f"{year}/{day_count:02d}/2"] = {
        "status": "accepted", "answer": "auto",
        "source": "claimed", "verified_at": "2026-01-01T00:00:00Z",
    }
    return state


def test_year_probe_claim_bootstraps_next_year():
    with tempfile.TemporaryDirectory() as tmpdir:
        state = _mark_year_fully_done(full_state_minus([]), 2015)  # 2015 fully done, nothing known beyond it
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")

        out_a, _ = run_claim(a)
        check("the only claimable candidate is the year-probe-claim for 2016",
              "kind=year_probe_claim" in out_a and "year=2016" in out_a
              and "branch=aoc/claim/2016/probe" in out_a, out_a)

        # Simulate probe_next_year.py exit 0 (published) + the bootstrap it
        # triggers, all on this branch.
        year_dir = os.path.join(a, "2016")
        os.makedirs(year_dir, exist_ok=True)
        with open(os.path.join(year_dir, "build.sbt"), "w") as f:
            f.write("// scaffolded from 0000/\n")
        sh(["git", "add", "2016/build.sbt"], cwd=a)
        sh(["git", "commit", "-m", "2016: bootstrap from 0000/ template"], cwd=a)
        sh(["git", "commit", "--allow-empty", "-m", "year_bootstrapped: 2016 days=25"], cwd=a)
        sh(["git", "push", "origin", "aoc/claim/2016/probe"], cwd=a)

        result = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                  "--branch", "aoc/claim/2016/probe"],
                                 cwd=a, capture_output=True, text=True)
        check("integrating the bootstrap branch exits 0",
              result.returncode == 0, result.stdout + result.stderr)

        sh(["git", "fetch", "origin"], cwd=a)
        sh(["git", "checkout", "main"], cwd=a)
        sh(["git", "reset", "--hard", "origin/main"], cwd=a)
        check("2016/build.sbt landed on main in the same merge",
              os.path.exists(os.path.join(a, "2016", "build.sbt")))

        merged_state = json.loads(open(os.path.join(a, ".openhands.state")).read())
        check("2016 is now a known year in state",
              "2016" in merged_state.get("years", {}), merged_state.get("years"))

        out_next, _ = run_claim(a)
        check("the next claim moves on to 2016's part1-sweep",
              "kind=normal_part" in out_next and "year=2016" in out_next, out_next)


def test_year_probe_claim_bootstraps_a_short_year():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Same shape as test_year_probe_claim_bootstraps_next_year, but the
        # discovered year is short (12 days, like 2025) -- the marker now
        # carries days=<n>, and the fix under test is that this alone must
        # be enough to bound the very first part1-sweep claim to days 1-12,
        # with no 404-and-retry convergence window needed.
        state = _mark_year_fully_done(full_state_minus([]), 2015)
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")

        out_a, _ = run_claim(a)
        check("the only claimable candidate is the year-probe-claim for 2016",
              "kind=year_probe_claim" in out_a and "year=2016" in out_a, out_a)

        # Simulate probe_next_year.py exit 0 (published, day_count=12) + the
        # bootstrap it triggers, all on this branch.
        year_dir = os.path.join(a, "2016")
        os.makedirs(year_dir, exist_ok=True)
        with open(os.path.join(year_dir, "build.sbt"), "w") as f:
            f.write("// scaffolded from 0000/\n")
        sh(["git", "add", "2016/build.sbt"], cwd=a)
        sh(["git", "commit", "-m", "2016: bootstrap from 0000/ template"], cwd=a)
        sh(["git", "commit", "--allow-empty", "-m", "year_bootstrapped: 2016 days=12"], cwd=a)
        sh(["git", "push", "origin", "aoc/claim/2016/probe"], cwd=a)

        result = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                  "--branch", "aoc/claim/2016/probe"],
                                 cwd=a, capture_output=True, text=True)
        check("integrating the short-year bootstrap branch exits 0",
              result.returncode == 0, result.stdout + result.stderr)

        merged_state = json.loads(open(os.path.join(a, ".openhands.state")).read())
        check("2016's day_count is recorded as 12",
              merged_state.get("years", {}).get("2016", {}).get("day_count") == 12,
              merged_state.get("years"))

        out_next, _ = run_claim(a)
        candidate_days = {
            int(line.split("=", 1)[1]) for line in out_next.splitlines()
            if line.startswith("day=")
        }
        check("the next claim moves on to 2016's part1-sweep",
              "kind=normal_part" in out_next and "year=2016" in out_next, out_next)
        check("the first part1-sweep claim for 2016 is within days 1-12",
              candidate_days and candidate_days.issubset(set(range(1, 13))), out_next)


def test_year_probe_claim_records_no_next_year_and_reaches_done():
    with tempfile.TemporaryDirectory() as tmpdir:
        state = _mark_year_fully_done(full_state_minus([]), 2015)  # 2015 fully done, nothing known beyond it
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")

        out_a, _ = run_claim(a)
        check("the only claimable candidate is the year-probe-claim for 2016",
              "kind=year_probe_claim" in out_a and "year=2016" in out_a, out_a)

        # Simulate probe_next_year.py exit 1 (404, not published yet) --
        # no bootstrap, just the probe-result marker.
        sh(["git", "commit", "--allow-empty", "-m", "year_probe: 2016 exists=false"], cwd=a)
        sh(["git", "push", "origin", "aoc/claim/2016/probe"], cwd=a)

        result = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                  "--branch", "aoc/claim/2016/probe"],
                                 cwd=a, capture_output=True, text=True)
        check("integrating the probe-result branch exits 0",
              result.returncode == 0, result.stdout + result.stderr)

        merged_state = json.loads(open(os.path.join(a, ".openhands.state")).read())
        probe = merged_state.get("next_year_probe") or {}
        check("next_year_probe recorded exists=false for 2016",
              probe.get("year") == 2016 and probe.get("exists") is False, probe)

        out_next, rc_next = run_claim(a)
        check("the next claim reports DONE", out_next.strip() == "DONE", out_next)
        check("DONE exits 1", rc_next == 1)


def test_duplicate_integration_of_same_branch_is_a_clean_noop():
    with tempfile.TemporaryDirectory() as tmpdir:
        # Reproduces a race actually observed live: two concurrent runs'
        # recovery scans both see the same finished-but-unmerged branch
        # before either deletes it, and both call integrate_part.py on it.
        state = full_state_minus(["2015/01/1"])
        bare = make_origin(tmpdir, state)
        a = make_worker(tmpdir, bare, "workerA")
        b = make_worker(tmpdir, bare, "workerB")

        out_a, _ = run_claim(a)
        check("claim succeeded before integration race test",
              "branch=aoc/claim/2015/01/1" in out_a, out_a)
        sh(["git", "commit", "--allow-empty", "-m",
            "submitted: 2015/01/1 accepted answer=42 source=submitted"], cwd=a)
        sh(["git", "push", "origin", "aoc/claim/2015/01/1"], cwd=a)
        sh(["git", "fetch", "origin"], cwd=b)

        result_1 = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                    "--branch", "aoc/claim/2015/01/1"],
                                   cwd=a, capture_output=True, text=True)
        check("first integrate_part.py call exits 0", result_1.returncode == 0,
              result_1.stdout + result_1.stderr)

        # workerB's view of the branch is now stale (it fetched before A
        # deleted it) -- this is exactly the race: B still believes the
        # branch exists and tries to integrate it too.
        result_2 = subprocess.run([sys.executable, INTEGRATE_SCRIPT,
                                    "--branch", "aoc/claim/2015/01/1"],
                                   cwd=b, capture_output=True, text=True)
        check("second (racing) integrate_part.py call also exits 0 cleanly",
              result_2.returncode == 0, result_2.stdout + result_2.stderr)
        check("the second call reports a no-op, not a merge",
              "nothing to do" in result_2.stdout, result_2.stdout)

        sh(["git", "fetch", "origin"], cwd=b)
        log = sh(["git", "log", "origin/main", "--oneline"], cwd=b).stdout
        merge_count = sum(1 for line in log.splitlines() if "Merge 2015/01/1" in line)
        check("exactly one merge commit for 2015/01/1 exists on main",
              merge_count == 1, log)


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
    test_last_day_unreachable_until_year_complete()
    test_short_year_last_day_is_12_not_25()
    test_four_workers_five_candidates_no_duplicates()
    test_merge_conflict_leaves_main_and_branch_intact()
    test_reclaim_rejected_when_branch_still_moving()
    test_last_day_claim_does_not_bootstrap_next_year()
    test_year_probe_claim_bootstraps_next_year()
    test_year_probe_claim_bootstraps_a_short_year()
    test_year_probe_claim_records_no_next_year_and_reaches_done()
    test_duplicate_integration_of_same_branch_is_a_clean_noop()
    test_integration_merges_and_upserts_state()

    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed: {FAILURES}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

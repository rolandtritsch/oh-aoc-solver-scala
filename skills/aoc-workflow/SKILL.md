---
name: aoc-workflow
description: Top-level entry point for the AoC solver. Do exactly one unit of work (a claim, an integration, or a part), then stop. Invoked by the aoc-solver-daily automation and by manual runs. Safe to run several concurrently.
triggers:
  - aoc-workflow
  - solve next day
  - work on aoc
---

This is the only skill the automation prompt names directly; it coordinates
`aoc-build-state`, `claim_next_part.py`, `aoc-gather`, `aoc-solve`,
`aoc-submit`, and `integrate_part.py`. **Several runs of this skill now
execute concurrently** (up to `AUTOMATION_MAX_CONCURRENT_RUNS`, currently 4,
on a `*/15 * * * *` cadence) — there is no external lock service; git branch
creation is the coordination primitive. **Do exactly one unit of work this
run, then stop** — never loop across multiple parts in the same invocation.

## 0. Set up the workspace (every run)

Same as before — fresh clone, reset to `origin/main`, bot git identity,
credential helper, export the injected secrets:

```bash
cd "$AUTOMATION_WORKSPACE_BASE"   # falls back to the current working dir if unset
if [ ! -d scala3-aoc ]; then
  git clone https://github.com/rolandtritsch/scala3-aoc.git
fi
cd scala3-aoc
git fetch origin && git reset --hard origin/main
git config user.name "OpenHands AoC Solver"
git config user.email "openhands-aoc-solver@users.noreply.github.com"
git config credential.https://github.com.helper '!gh auth git-credential'
export GH_TOKEN AOC_SESSION
```

## 1. Build state if missing

```bash
test -f .openhands.state || echo "need aoc-build-state"
```

If missing, invoke `aoc-build-state`, commit the result, then continue to
step 2 in the **same** run (not "the one unit of work" by itself).

## 2. Claim a unit of work

```bash
python3 <aoc-workflow skill directory>/scripts/claim_next_part.py
```

This does three things in order, entirely via git (no new infrastructure):
recovers a previously-finished-but-unmerged part if one exists, otherwise
detects the current phase (`part1-sweep` → `part2-sweep` → `day25-claim`,
one year at a time — the next year never starts until this year's
`<year>/25/2` is accepted) and attempts to claim one part from it by pushing
an empty-commit marker to a never-before-seen branch name
(`aoc/claim/<year>/<day>/<part>`) — git's atomic ref-creation means only one
concurrent run can ever win that push for a given part. A claim branch
untouched for more than 45 minutes is treated as abandoned (a crashed or
timed-out run) and safely reclaimed via `--force-with-lease`.

Read its output:

- `DONE` — every part 2015-2025 is accepted. Say so and stop.
- `NOTHING_AVAILABLE year=... phase=...` — the current phase has work left,
  but every remaining part is already claimed by another in-flight run.
  **This is a normal, successful outcome, not a failure** — say so and stop;
  don't retry within this run.
- `RECOVER_BRANCH=<branch>` — a previous run finished gathering/solving/
  submitting this part but crashed or lost its connection before merging it
  into `main`. Skip straight to step 4.5 (verification) for that branch,
  then step 5 (integration); don't claim anything new this run.
- `year=... day=... part=... branch=... kind=normal_part|day25_claim` plus
  (for `normal_part`) `problem_exists=...`/`input_exists=...`/
  `code_exists=...`/`confirmed_answer_cached=...` — you've claimed this part.
  `git checkout <branch>` and continue to step 3 (`normal_part`) or step 4
  (`day25_claim`).

## 3. Normal part: gather, solve, submit

On the checked-out claim branch (never `main` directly):

- If `problem_exists` or `input_exists` is `False`: invoke `aoc-gather` for
  that year/day first.
- If `code_exists` is `False`: invoke `aoc-solve` for that year/day/part.
  Follow `scala3-aoc/AGENTS.md`'s Main.scala ordered-insertion convention —
  insert this day's wiring block immediately after the nearest
  lower-numbered day already present, never at a contended "end of file."
  Commit the solution to this branch (not `main`).
- Invoke `aoc-submit` with the answer your solution actually computed this
  run (don't hand-type a cached number).
- `aoc-submit` exit `2` (rate-limited): stop immediately, don't push
  anything, report the rate limit. Leave the claim branch in place — a
  later run will either retry it once it's stale, or you'll pick it back up
  if you run again soon.
- `aoc-submit` exit `1` (wrong answer): this part failed. Delete the claim
  branch (don't merge) so it's clean for a future retry:
  ```bash
  git checkout main
  git push origin --delete <branch>
  git branch -D <branch>
  ```
  Report the failure clearly — it's a real bug in the solution, not
  something to paper over.
- `aoc-submit` exit `0` (accepted or matched): commit a marker — this is
  the durable breadcrumb that lets a *later* run recognize "done solving,
  just needs merging" if this run dies before step 5:
  ```bash
  git commit --allow-empty -m "submitted: <year>/<day2digit>/<part> accepted answer=<value> source=submitted"
  git push origin <branch>
  ```
  (`source=compared` instead of `submitted` if `aoc-submit` matched an
  already-cached confirmed answer rather than POSTing.) Continue to
  step 4.5.

## 4. Day 25 claim

If `claim_next_part.py` reported `kind=day25_claim`, this phase is only ever
reached once every other part of the year is already accepted in `main`.
This is the year's one and only checkpoint — the only point in the whole
protocol where exactly one concurrent run is ever doing anything (every
other run sees the same phase, loses the single-candidate race, and finds
`NOTHING_AVAILABLE`) — so it's also where three things that need "nothing
else is running right now" all happen together: verify the year is
actually healthy, claim the star, and bootstrap next year's project if it
doesn't exist yet.

### 4a. Full-year verification

On the claimed branch, from the repository root, run exactly what this
repo's own CI matrix runs for `<year>` (see `scala3-aoc/.github/workflows/
ci.yml` and `AGENTS.md`'s Verification section):

```bash
cd <year>
sbt --server --batch 'scalafmtCheckAll; scalafmtSbtCheck'
sbt --server --batch 'clean; compile; testOnly *'
sbt --server --batch 'scalafixAll --check'
cd ..
python3 scripts/test_function_end_markers.py <year>
git diff --check
```

If everything passes cleanly, continue to step 4b with no extra commit.

If anything fails, fix it and commit the fix on this same branch before
proceeding — never claim the star over a year that wouldn't pass its own
CI:

- Formatting check fails: run
  `sbt --server --batch 'scalafmtAll; scalafmtSbt'` in `<year>` and commit
  the reformatted files.
- `scalafixAll --check` fails: run `sbt --server --batch 'scalafixAll'`
  (no `--check`) in `<year>` and commit the result.
- A test fails or the build doesn't compile: this means some earlier day's
  solution regressed (e.g. a shared `util` change broke another day, or a
  past commit was never actually verified). Fix the solution code for
  whichever day/part is actually broken — don't weaken or delete its test
  to make this pass.
- `test_function_end_markers.py` fails: add or remove `end functionName`
  markers per `AGENTS.md`'s rule.

Re-run the full sequence above after any fix until it is completely clean,
then commit everything as one `cleanup: <year> full-year verification`
commit on this branch. Only then continue to step 4b.

### 4b. Claim the star

Run `aoc-submit`'s `claim_day25.py --year <year>` directly on the claimed
branch (no gather/solve needed):

- exit `0`: commit the submitted marker with a synthetic answer, matching
  step 3's format: `submitted: <year>/25/2 accepted answer=auto source=claimed`
  — but **don't push yet**; continue to step 4c first, since it may add
  more commits to this same branch before it's ready to integrate.
- exit `1`: don't commit a marker. Re-fetch `origin/main` and re-check
  whether every `<year>/*` part really is accepted — if something is
  genuinely still missing, report it clearly (another run's integration may
  simply not have landed yet; in that case just delete this claim branch
  and let a later run retry once the real gap is closed). If everything
  *does* now show accepted, retry `claim_day25.py` once immediately rather
  than treating it as a bug. (Skip step 4c entirely on this path — only a
  confirmed claim bootstraps next year.)

### 4c. Bootstrap next year, if needed

Only after `claim_day25.py` exits `0` above, and only if `<year> + 1` is
within 2015-2025 and `<year + 1>/` doesn't already exist: bootstrap it on
this same branch, right now, while nothing else is running.

1. Copy `0000/`'s structure into `<year + 1>/`: `build.sbt`, `project/`,
   `.scalafmt.conf`, `.scalafix.conf`, the `.scalafix/` rule sources, and
   an empty `aoc<year + 1>.util` package — adapting package names from
   `aoc0000` to `aoc<year + 1>`. Do **not** copy `0000`'s actual Day00
   logic or its `day00` package; `<year + 1>/Main.scala` starts with no
   days wired in yet.
2. **Add `'<year + 1>'` to `.github/workflows/ci.yml`'s `matrix.year`
   list**, in ascending year order, in the same commit. A year with code
   but no CI coverage is a silent gap — this happened once already for
   2019, see `scala3-aoc/AGENTS.md`'s bootstrap note.
3. Verify the fresh scaffold, from inside `<year + 1>/`:
   ```bash
   sbt --server --batch 'scalafmtCheckAll; scalafmtSbtCheck'
   sbt --server --batch 'clean; compile; testOnly *'
   sbt --server --batch 'scalafixAll --check'
   ```
   All must pass (an empty project with no days should trivially compile
   and format clean).
4. Commit the scaffold plus the `ci.yml` change with the bot identity —
   same commit, or a separate one, either is fine; it's riding along on
   the day-25 claim's branch, not a unit of work of its own.

Then push the branch (the `submitted:` marker from 4b plus whatever this
step added) and continue to step 5:

```bash
git push origin <branch>
```

## 4.5. Verify before integrating

Every branch reaching this point — a freshly solved part (step 3) or a
recovered branch (step 2's `RECOVER_BRANCH`) — must pass the same check CI
runs before it's allowed anywhere near `main`. This is what actually
prevents a skipped or interrupted `aoc-solve` verification (its own step 5)
from landing unformatted/unlinted/broken code on `main` and flooding every
subsequent push with failing CI runs — `aoc-solve`'s self-check alone isn't
a sufficient guarantee, since it runs as part of a separate conversation
that can be cut short before committing its fix.

Skip this step entirely for a `day25_claim` branch — step 4a already runs
the identical sequence for that branch.

For every other branch (`normal_part` and `RECOVER_BRANCH`), from the
repository root:

```bash
cd <year>
sbt --server --batch 'scalafmtCheckAll; scalafmtSbtCheck'
sbt --server --batch 'clean; compile; testOnly *'
sbt --server --batch 'scalafixAll --check'
cd ..
python3 scripts/test_function_end_markers.py <year>
git diff --check
```

If everything passes cleanly, continue to step 5 with no extra commit.

If anything fails, fix it on this same branch and commit before
continuing — same remedies as step 4a:

- Formatting check fails: run
  `sbt --server --batch 'scalafmtAll; scalafmtSbt'` in `<year>` and commit
  the reformatted files.
- `scalafixAll --check` fails: run `sbt --server --batch 'scalafixAll'`
  (no `--check`) in `<year>` and commit the result.
- A test fails or the build doesn't compile: fix the actual solution code
  — never weaken or delete a test to make this pass.
- `test_function_end_markers.py` fails: add or remove `end functionName`
  markers per `AGENTS.md`'s rule.

Re-run the full sequence after any fix until it is completely clean, then
commit as `cleanup: <year>/<day2digit>/<part> pre-integration verification`
on this branch. Only then continue to step 5.

## 5. Integrate

```bash
python3 <aoc-workflow skill directory>/scripts/integrate_part.py --branch <branch>
```

Fetches the latest `main`, merges the branch in (`--no-ff`), upserts
exactly one key into `.openhands.state` from the branch's submitted marker,
and pushes — retrying with backoff if another run's integration landed
first. `.openhands.state` is **never** edited on a claim branch, only here,
against the freshest possible `main` — this is what keeps concurrent
integrations from ever corrupting each other's entries. Next year's
bootstrap files (step 4c), if present, just ride along in the same merge —
this script doesn't need to know about them.

- exit `0`: done, branch deleted. Stop.
- exit `1`: a real merge conflict (not a push race) — most likely two days'
  `Main.scala` edits landed in a way the ordered-insertion convention didn't
  fully prevent. Report it clearly; the branch is left intact for manual or
  future-run resolution. Stop.
- exit `2`: push kept losing the race after all retries. Branch is left
  intact — a later run's step 2 recovery scan will find and finish it. Stop.

## 6. Stop

Whether this run claimed new work, recovered a stranded integration, or
found nothing available: end after handling exactly one unit of work. The
next invocation re-reads `origin/main` and any live claim branches from
scratch — nothing here depends on this conversation's memory.

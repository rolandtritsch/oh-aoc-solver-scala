---
name: aoc-workflow
description: Top-level entry point for the AoC solver. Do exactly one unit of work (a claim, an integration, a year bootstrap, or a part), then stop. Invoked by the aoc-solver-daily automation and by manual runs. Safe to run several concurrently.
triggers:
  - aoc-workflow
  - solve next day
  - work on aoc
---

This is the only skill the automation prompt names directly; it coordinates
`aoc-build-state`, `claim_next_part.py`, `aoc-gather`, `aoc-solve`,
`aoc-submit`, and `integrate_part.py`. **Several runs of this skill now
execute concurrently** (up to `AUTOMATION_MAX_CONCURRENT_RUNS`, currently 4,
on a `*/5 * * * *` cadence) — there is no external lock service; git branch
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
recovers a previously-finished-but-unmerged unit of work if one exists,
otherwise detects the current phase for the current year —
`year-bootstrap` (only if `<year>/` doesn't exist yet) → `part1-sweep` →
`part2-sweep` → `day25-claim` — and claims one candidate from it by pushing
an empty-commit marker to a never-before-seen branch name
(`aoc/claim/<year>/<day>/<part>`, or `aoc/claim/<year>/bootstrap` for a
year bootstrap) — git's atomic ref-creation means only one concurrent run
can ever win that push for a given candidate. The next year never starts
until this one's `<year>/25/2` is accepted, so there's no separate
"advance to next year" bookkeeping to get out of sync. A claim branch
untouched for more than 45 minutes is treated as abandoned (a crashed or
timed-out run) and safely reclaimed via `--force-with-lease`.

Read its output:

- `DONE` — every part 2015-2025 is accepted. Say so and stop.
- `NOTHING_AVAILABLE year=... phase=...` — the current phase has work left,
  but every remaining candidate is already claimed by another in-flight
  run. **This is a normal, successful outcome, not a failure** — say so and
  stop; don't retry within this run.
- `RECOVER_BRANCH=<branch>` — a previous run finished its unit of work (a
  part's gather/solve/submit, or a year's bootstrap) but crashed or lost
  its connection before merging it into `main`. Skip straight to step 6
  (integration) for that branch; don't claim anything new this run.
- `year=... kind=year_bootstrap branch=...` — this year's `YYYY/` project
  doesn't exist yet. `git checkout <branch>` and continue to step 3.
- `year=... day=... part=... branch=... kind=normal_part|day25_claim` plus
  (for `normal_part`) `problem_exists=...`/`input_exists=...`/
  `code_exists=...`/`confirmed_answer_cached=...` — you've claimed this
  part. `git checkout <branch>` and continue to step 4 (`normal_part`) or
  step 5 (`day25_claim`).

## 3. Year bootstrap

If `claim_next_part.py` reported `kind=year_bootstrap`, `<year>/` doesn't
exist yet — this is only ever the very first claimable unit of work for a
year, before any day's part1 can be claimed. On the checked-out
`aoc/claim/<year>/bootstrap` branch:

1. Copy `0000/`'s structure into `<year>/`: `build.sbt`, `project/`,
   `.scalafmt.conf`, `.scalafix.conf`, the `.scalafix/` rule sources, and
   an empty `aoc<year>.util` package — adapting package names from
   `aoc0000` to `aoc<year>`. Do **not** copy `0000`'s actual Day00 logic or
   its `day00` package; `<year>/Main.scala` starts with no days wired in
   yet (see `AGENTS.md`'s ZIO entrypoint convention for its shape once days
   exist).
2. **Add `'<year>'` to `.github/workflows/ci.yml`'s `matrix.year` list**, in
   ascending year order, in the same commit. A year with code but no CI
   coverage is a silent gap — this happened once already for 2019, see
   `scala3-aoc/AGENTS.md`'s bootstrap note.
3. Verify the fresh scaffold, from inside `<year>/`:
   ```bash
   sbt --server --batch 'scalafmtCheckAll; scalafmtSbtCheck'
   sbt --server --batch 'clean; compile; testOnly *'
   sbt --server --batch 'scalafixAll --check'
   ```
   All must pass (an empty project with no days should trivially compile
   and format clean) before continuing.
4. Commit everything (the scaffold plus the `ci.yml` change) with the bot
   identity, then commit the finished marker — this is what lets a later
   run recognize "bootstrap done, just needs merging" if this run dies
   before step 6:
   ```bash
   git commit --allow-empty -m "bootstrap: <year> complete"
   git push origin <branch>
   ```
   Continue to step 6.

## 4. Normal part: gather, solve, submit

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
  just needs merging" if this run dies before step 6:
  ```bash
  git commit --allow-empty -m "submitted: <year>/<day2digit>/<part> accepted answer=<value> source=submitted"
  git push origin <branch>
  ```
  (`source=compared` instead of `submitted` if `aoc-submit` matched an
  already-cached confirmed answer rather than POSTing.) Continue to step 6.

## 5. Day 25 claim

If `claim_next_part.py` reported `kind=day25_claim`, this phase is only ever
reached once every other part of the year is already accepted in `main`.
This is the year's one and only checkpoint, so before claiming the star,
verify the whole year is actually healthy — not just that every part is
individually `accepted` in `.openhands.state`.

### 5a. Full-year verification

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

If everything passes cleanly, continue to step 5b with no extra commit.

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
commit on this branch. Only then continue to step 5b.

### 5b. Claim the star

Run `aoc-submit`'s `claim_day25.py --year <year>` directly on the claimed
branch (no gather/solve needed):

- exit `0`: commit the submitted marker with a synthetic answer, matching
  step 4's format: `submitted: <year>/25/2 accepted answer=auto source=claimed`.
  Push the branch, continue to step 6.
- exit `1`: don't commit a marker. Re-fetch `origin/main` and re-check
  whether every `<year>/*` part really is accepted — if something is
  genuinely still missing, report it clearly (another run's integration may
  simply not have landed yet; in that case just delete this claim branch
  and let a later run retry once the real gap is closed). If everything
  *does* now show accepted, retry `claim_day25.py` once immediately rather
  than treating it as a bug.

## 6. Integrate

```bash
python3 <aoc-workflow skill directory>/scripts/integrate_part.py --branch <branch>
```

Fetches the latest `main`, merges the branch in (`--no-ff`), and — for a
part branch — upserts exactly one key into `.openhands.state` from the
branch's submitted marker, pushing and retrying with backoff if another
run's integration landed first. `.openhands.state` is **never** edited on a
claim branch, only here, against the freshest possible `main` — this is
what keeps concurrent integrations from ever corrupting each other's
entries. A year-bootstrap branch has no state key; it's just merged.

- exit `0`: done, branch deleted. Stop.
- exit `1`: a real merge conflict (not a push race) — most likely two days'
  `Main.scala` edits landed in a way the ordered-insertion convention didn't
  fully prevent. Report it clearly; the branch is left intact for manual or
  future-run resolution. Stop.
- exit `2`: push kept losing the race after all retries. Branch is left
  intact — a later run's step 2 recovery scan will find and finish it. Stop.

## 7. Stop

Whether this run claimed new work, recovered a stranded integration, or
found nothing available: end after handling exactly one unit of work. The
next invocation re-reads `origin/main` and any live claim branches from
scratch — nothing here depends on this conversation's memory.

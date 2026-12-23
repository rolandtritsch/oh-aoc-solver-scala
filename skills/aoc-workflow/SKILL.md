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
detects the current phase (`part1-sweep` → `part2-sweep` → `last-day-claim`,
one year at a time — the next year never starts until this year's last day
(normally 25, shorter for some years — see `aoc_claims.py`'s `days_in_year`)
is accepted — and, once every known year is done, `year-probe-claim`) and
attempts to claim one unit of work from it by pushing an empty-commit
marker to a never-before-seen branch name (`aoc/claim/<year>/<day>/<part>`,
or `aoc/claim/<year>/probe` for a year-probe-claim) — git's atomic
ref-creation means only one concurrent run can ever win that push. A claim
branch untouched for more than 45 minutes is treated as abandoned (a
crashed or timed-out run) and safely reclaimed via `--force-with-lease`.

Read its output:

- `DONE` — every known year is accepted and a previous run's next-year
  probe already confirmed there's nothing published after it yet. The
  automation should already be paused at this point (see step 4d) — say so
  and stop.
- `NOTHING_AVAILABLE year=... phase=...` — the current phase has work left,
  but every remaining part is already claimed by another in-flight run.
  **This is a normal, successful outcome, not a failure** — say so and stop;
  don't retry within this run.
- `RECOVER_BRANCH=<branch>` — a previous run finished gathering/solving/
  submitting this part but crashed or lost its connection before merging it
  into `main`. Skip straight to step 4.5 (verification) for that branch,
  then step 5 (integration); don't claim anything new this run.
- `year=... day=... part=... branch=... kind=normal_part|last_day_claim`
  plus (for `normal_part`) `problem_exists=...`/`input_exists=...`/
  `code_exists=...`/`confirmed_answer_cached=...` — you've claimed this part.
  `git checkout <branch>` and continue to step 3 (`normal_part`) or step 4
  (`last_day_claim`).
- `year=... branch=... kind=year_probe_claim` — every known year is done;
  `git checkout <branch>` and continue to step 4d.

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
- `aoc-gather` exits `3` (`DAY_NOT_FOUND`): this should never happen during
  normal sweeping — a year's real day-count is discovered once, up front, at
  bootstrap time (step 4d), specifically so `part1-sweep`/`part2-sweep`
  never generate a candidate for a day that doesn't exist. Seeing it anyway
  means that bootstrap-time discovery was wrong for this year. Delete the
  claim branch (same remedy as a wrong answer, above) and report it clearly
  as a bug in the day-count discovery, not something to retry — a later run
  will just hit the same 404 again until the year's recorded `day_count` is
  corrected.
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

## 4. Last-day claim

If `claim_next_part.py` reported `kind=last_day_claim`, this phase is only
ever reached once every other part of the year is already accepted in
`main`. This is the year's one and only checkpoint — the only point in the
whole protocol where exactly one concurrent run is ever doing anything
(every other run sees the same phase, loses the single-candidate race, and
finds `NOTHING_AVAILABLE`) — so it's also where "nothing else is running
right now" matters: verify the year is actually healthy, then claim the
star. (Bootstrapping *next* year is a separate phase, `year-probe-claim` —
step 4d below — since it needs to run even when the system is otherwise
idle, not only right after a year finishes.)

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

Run `aoc-submit`'s `claim_last_day.py --year <year> --day <day>` directly on
the claimed branch (no gather/solve needed; `<day>` is the year's last day,
from `claim_next_part.py`'s `day=...` output):

**If this is a short year (the day is not 25)**, treat any unexpected
response here as a hard stop, not something to work around — see
`claim_last_day.py`'s own docstring for why this is unverified territory.

- exit `0`: commit the submitted marker with a synthetic answer, matching
  step 3's format: `submitted: <year>/<day2digit>/2 accepted answer=auto source=claimed`.
  Push the branch and continue to step 5:
  ```bash
  git push origin <branch>
  ```
- exit `1`: don't commit a marker. Re-fetch `origin/main` and re-check
  whether every `<year>/*` part really is accepted — if something is
  genuinely still missing, report it clearly (another run's integration may
  simply not have landed yet; in that case just delete this claim branch
  and let a later run retry once the real gap is closed). If everything
  *does* now show accepted, retry `claim_last_day.py` once immediately
  rather than treating it as a bug.

## 4d. Year-probe claim

If `claim_next_part.py` reported `kind=year_probe_claim`, every known year
is fully accepted and this is the single candidate that checks whether
`<year + 1>` (`claim_next_part.py`'s printed `year=...`) is published yet.
On the claimed branch:

```bash
python3 <aoc-workflow skill directory>/scripts/probe_next_year.py --year <year>
```

- **exit `0` (published)**: `probe_next_year.py` also printed a
  `day_count=<n>` line — this is the one and only time this year's real
  day-count is ever discovered (binary-searched against the live site, not
  guessed). Bootstrap `<year>/` from `0000/`'s template, right now, on this
  branch:
  1. Copy `0000/`'s structure into `<year>/`: `build.sbt`, `project/`,
     `.scalafmt.conf`, `.scalafix.conf`, the `.scalafix/` rule sources, and
     an empty `aoc<year>.util` package — adapting package names from
     `aoc0000` to `aoc<year>`. Do **not** copy `0000`'s actual Day00 logic
     or its `day00` package; `<year>/Main.scala` starts with no days wired
     in yet.
  2. **Add `'<year>'` to `.github/workflows/ci.yml`'s `matrix.year` list**,
     in ascending year order, in the same commit. A year with code but no
     CI coverage is a silent gap — this happened once already for 2019, see
     `scala3-aoc/AGENTS.md`'s bootstrap note.
  3. Verify the fresh scaffold, from inside `<year>/`:
     ```bash
     sbt --server --batch 'scalafmtCheckAll; scalafmtSbtCheck'
     sbt --server --batch 'clean; compile; testOnly *'
     sbt --server --batch 'scalafixAll --check'
     ```
     All must pass (an empty project with no days should trivially compile
     and format clean).
  4. Commit the scaffold plus the `ci.yml` change, plus a marker commit
     carrying the discovered day-count:
     `git commit --allow-empty -m "year_bootstrapped: <year> days=<day_count>"`
     (`<day_count>` is exactly what `probe_next_year.py` printed — always
     include it, even when it's the normal 25, so `integrate_part.py` has a
     single format to parse).
  5. Push the branch and continue to step 5 (integration) — processing
     resumes normally once this lands, moving on to `<year>`'s
     `part1-sweep`, already bounded to the right number of days from the
     very first claim.
- **exit `1` (not published, HTTP 404)**: commit a probe-result marker
  (no bootstrap): `git commit --allow-empty -m "year_probe: <year> exists=false"`,
  push the branch, then continue to step 5 to integrate it. Once that lands:
  1. **Notify Roland.** Check for an already-open notification first (don't
     spam):
     ```bash
     gh issue list --repo rolandtritsch/oh-aoc-solver-scala \
       --label aoc-no-next-year --state open --json number --jq length
     ```
     If that prints `0`, create one:
     ```bash
     gh issue create --repo rolandtritsch/oh-aoc-solver-scala \
       --title "AoC solver idle: no year after <year - 1> is published yet" \
       --label aoc-no-next-year \
       --assignee rolandtritsch \
       --body "Every known year through <year - 1> is fully accepted. Probed adventofcode.com/<year>/day/1 and got 404. The automation has been set to INACTIVE. Re-enable it (apply.sh or the Canvas UI, state -> ACTIVE) once <year> is confirmed live."
     ```
     Treat a failure here (e.g. the token lacks Issues-write scope) as
     non-fatal — log a warning and continue; don't block the pause on it.
     (Requires the `aoc-no-next-year` label to already exist on the repo —
     a one-time `gh label create`, not part of this run.)
  2. **Pause the automation.** `PATCH /api/automation/v1/<automation_id>`
     with body `{"state": "INACTIVE"}` — this is the confirmed, supported
     field on this instance (`enabled` is deprecated, do not use it). There
     is no need to keep re-probing on a timer: once paused, no further
     scheduled runs happen at all until a human flips `state` back to
     `ACTIVE`, at which point the next run's `year-probe-claim` phase (or,
     if `<year>` now has at least one accepted part, straight into its
     `part1-sweep`) picks up exactly where this left off.

## 4.5. Verify before integrating

Every branch reaching this point — a freshly solved part (step 3) or a
recovered branch (step 2's `RECOVER_BRANCH`) — must pass the same check CI
runs before it's allowed anywhere near `main`. This is what actually
prevents a skipped or interrupted `aoc-solve` verification (its own step 5)
from landing unformatted/unlinted/broken code on `main` and flooding every
subsequent push with failing CI runs — `aoc-solve`'s self-check alone isn't
a sufficient guarantee, since it runs as part of a separate conversation
that can be cut short before committing its fix.

Skip this step entirely for a `last_day_claim` branch — step 4a already
runs the identical sequence for that branch — and for a `year_probe_claim`
branch with no bootstrap (nothing was changed under an existing year's
`<year>/`, so there's nothing new to verify). A `year_probe_claim` branch
that *did* bootstrap a new year already ran its own scaffold verification
in step 4d.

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

Fetches the latest `main`, merges the branch in (`--no-ff`), upserts the
right key(s) into `.openhands.state` based on which marker commit the
branch carries (`submitted:` for a normal or last-day part,
`year_bootstrapped:`/`year_probe:` for a year-probe-claim — see
`integrate_part.py`'s docstring), and pushes — retrying with backoff if
another run's integration landed first. `.openhands.state` is **never**
edited on a claim branch, only here, against the freshest possible `main` —
this is what keeps concurrent integrations from ever corrupting each
other's entries. A year-probe-claim's bootstrap scaffold files, if present,
just ride along in the same merge — this script doesn't need to know about
them beyond the marker commit.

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

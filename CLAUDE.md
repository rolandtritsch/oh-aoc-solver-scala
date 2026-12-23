# Developer Guide

This guide describes repository structure and how to change things. See
[README.md][] for what this repo is and how to apply it.

## Project structure

```text
oh-aoc-solver-scala/
├── agent-profiles/
│   ├── aoc-solver.json        # OpenHandsAgentProfile body, applied via POST /api/agent-profiles/{name}
│   └── aoc-solver.md          # persona prose source -- the JSON's persona field is distilled from this
├── automations/
│   └── aoc-solver-daily.json  # schedule/prompt/timeout, source of truth, applied via the automation API
├── skills/
│   ├── aoc-workflow/          # top-level orchestration: claim -> gather/solve/submit -> integrate, then stop
│   │   └── scripts/
│   │       ├── aoc_claims.py         # shared helpers: phase detection, state upsert, git wrappers
│   │       ├── claim_next_part.py    # claims one unit of work via git-branch compare-and-swap
│   │       └── integrate_part.py     # the one serialized merge+state-upsert chokepoint
│   ├── aoc-build-state/       # full 2015-onward reconciliation scan (year range and each year's day-count both discovered, not hardcoded), run once (or after state loss)
│   ├── aoc-gather/            # fetch statement + input + (if accepted) confirmed answer
│   ├── aoc-solve/             # from-first-principles Scala implementation
│   └── aoc-submit/            # submit, or compare against an already-accepted answer
├── git-sync/
│   └── config.json             # non-secret Git Sync connection config; apply.sh merges in token + encryption_key
├── secrets/
│   └── aoc-solver.md          # docs only -- GH_TOKEN / AOC_SESSION / GIT_SYNC_TOKEN / GIT_SYNC_ENCRYPTION_KEY purpose/rotation, no values
├── scripts/
│   └── apply.sh                # pushes everything above to the live instance via its REST API
└── tests/
    └── test_claim_protocol.py  # credential-free race/reclaim/integration checks against a scratch repo
```

The daily cron automation (`aoc-solver-daily`) is defined in
`automations/aoc-solver-daily.json` — the **source of truth**, plain JSON,
PR-reviewable like `agent-profiles/`. `apply.sh` pushes it via
`POST /api/automation/v1/preset/prompt` (create) or
`PATCH /api/automation/v1/{id}` (update).

Separately, `apply.sh` also configures a **Git Sync connection** pointed at
the sibling [oh-aoc-solver-scala-automation][] repo — `git-sync/config.json`
plus `GIT_SYNC_TOKEN` (falls back to `GH_TOKEN`) and
`GIT_SYNC_ENCRYPTION_KEY`, pushed via
`PUT /api/automation/v1/git-sync/config`, checked first via
`POST /api/automation/v1/git-sync/check`. That endpoint pairing (confirmed
via `GET /api/automation/openapi.json`, which — unlike the agent-server spec
— is reachable without auth) is what makes the whole Git Sync setup
scriptable instead of a one-time manual dashboard click. This is **not**
where you change the automation: every file Git Sync exports there
(`automation.yaml`, `tarball/`) is opaque Fernet ciphertext, not editable
YAML (confirmed in that repo's own CLAUDE.md) — it exists purely as an
encrypted off-host backup and a way to re-import this automation into a
rebuilt instance, not a change-management surface. Editing
`automations/aoc-solver-daily.json` here and re-running `apply.sh` is the
only way to actually change the automation; Git Sync then exports the
resulting live state out to the backup repo on its own interval afterward.

[oh-aoc-solver-scala-automation]: ../oh-aoc-solver-scala-automation

## Why this instance's schema differs from OS.OpenHands.Config's

`OS.OpenHands.Config`'s README documents an older agent-server schema
(`AgentProfileStore`, `public_skills` as an allow-list, automations
creatable only via a tarball upload through the Canvas UI). This instance's
live schema (confirmed via `GET /openapi.json` and
`GET /api/automation/openapi.json` — **two separate specs**, the agent-server
and the automation server are different services behind the same proxy) is
newer:

- The profile schema is `OpenHandsAgentProfile`. `disabled_skills` is now a
  **deny-list** over the full discovered catalog; `public_skills` only
  filters the *public* catalog and doesn't affect project/user-installed
  skills like ours. `aoc-solver.json` therefore doesn't need to enumerate
  its skills at all — they're installed skills, always included unless
  denied.
- Automations can be **created directly** via
  `POST /api/automation/v1/preset/prompt` (a `CreatePromptAutomationRequest`:
  name/prompt/trigger/agent_profile_id/timeout, no tarball needed) — the
  "create once via the Canvas UI" workaround `OS.OpenHands.Config` documents
  doesn't apply here. `apply.sh`'s `== Automation ==` section calls exactly
  this (create) or `PATCH /api/automation/v1/{id}` (update), the same
  endpoint pairing Git Sync's own export/import round-trips against under
  the hood.

Re-confirm both schemas via their respective `/openapi.json` before trusting
this doc if the instance has been upgraded since — same warning
`OS.OpenHands.Config/README.md` gives for its own, older schema.

## Making changes

- Persona/behavior: edit `agent-profiles/aoc-solver.md` first (the
  human-readable source), then hand-distill the change into
  `agent-profiles/aoc-solver.json`'s `persona` field.
- Claim/integration protocol (phase detection, claiming, staleness,
  merging): `skills/aoc-workflow/scripts/aoc_claims.py`,
  `claim_next_part.py`, `integrate_part.py`, and `skills/aoc-workflow/
  SKILL.md`'s steps 2 and 5. Run `tests/test_claim_protocol.py` after
  touching any of these — it exercises the race/reclaim/integration logic
  locally against a disposable bare repo, no AoC/GitHub credentials needed.
- State rebuild logic: `skills/aoc-build-state/scripts/build_state.py`
  (unaffected by parallelization — still a full-reconciliation scan, used
  only once or after state loss).
- AoC HTTP calls: `skills/aoc-gather/scripts/fetch.py` (statement + input +
  confirmed-answer caching) and `skills/aoc-submit/scripts/submit.py`
  (submit-or-compare). Both are stdlib-only Python (no `requests`/`bs4`
  dependency assumed in the sandbox) and share the User-Agent string
  `rolandtritsch/oh-aoc-solver-scala (personal solver)` — AoC asks automated
  clients to identify themselves.
- Scala conventions the solver must follow live in `scala3-aoc/AGENTS.md`
  itself (auto-loaded as a project skill by OpenHands) — don't duplicate
  them here; `skills/aoc-solve/SKILL.md` just points at it. This now
  includes the `Main.scala` ordered-insertion convention that keeps
  concurrent integrations from conflicting.
- Schedule/prompt/timeout: edit `automations/aoc-solver-daily.json` (cron
  currently every 15 minutes) and re-run `apply.sh` — not by editing
  [oh-aoc-solver-scala-automation][] directly, since the synced
  `automation.yaml` there is encrypted ciphertext, not editable YAML (see
  that repo's CLAUDE.md); it only ever receives a backup copy after the
  fact. Concurrency:
  `AUTOMATION_MAX_CONCURRENT_RUNS` on the shared instance
  (`pulumi-openhands/src/compute.py`, currently 4) — this is what actually
  bounds how many `aoc-workflow` runs can be in flight at once; the git
  claim protocol below is what keeps them from duplicating or corrupting
  each other's work at any concurrency level. Pausing/resuming the whole
  automation (used when there's no next year to process yet) is a separate,
  real mechanism confirmed against this instance's live schema:
  `PATCH /api/automation/v1/<automation_id>` with `{"state": "INACTIVE"}` /
  `{"state": "ACTIVE"}` — not the `enabled` field, which is deprecated.
- The `aoc-no-next-year` GitHub label (used by `aoc-workflow`'s notify step
  to avoid opening duplicate issues) must exist on this repo before that
  step can work: `gh label create aoc-no-next-year --repo
  rolandtritsch/oh-aoc-solver-scala` — a one-time manual setup, not part of
  any automated run.
- `apply.sh` hanging or timing out on every call: almost always your
  current IP isn't on the instance's security-group allowlist — see
  [README.md][]'s "Apply" section for the fix (it lives in
  `pulumi-openhands`, not here).
- Git Sync connection settings (repo/branch/path/interval/enabled):
  `git-sync/config.json`. `apply.sh` is a partial-update `PUT` — an omitted
  field leaves that setting unchanged on the instance, so you don't need to
  restate every field to tweak one. Re-run `apply.sh` after editing it;
  `GIT_SYNC_TOKEN` (or `GH_TOKEN`) and `GIT_SYNC_ENCRYPTION_KEY` must both
  still be set in the environment for this section to run at all.

## The parallel claim protocol

There is no external lock service (no database, no Redis) — git's atomic
ref creation is the coordination primitive, reusing the branch-per-unit-of-
work pattern already visible in this repo's git history from an earlier
parallel effort.

- **Claiming**: a part's lock is a branch `aoc/claim/<year>/<day2digit>/
  <part>`. To claim it, push an empty, timestamped marker commit to that
  branch name with no existing remote ref — the push is atomic; losing the
  race means the ref already exists, so try the next candidate.
- **Phases, one year at a time**: `part1-sweep` (all of the year's days) →
  `part2-sweep` (all but the last day) → `last-day-claim` (the free-star
  POST for whichever day is numerically last — normally 25, but shorter for
  some years, e.g. 2025's 12; see `aoc_claims.py`'s `days_in_year`) → next
  year. A year's phase is derived purely from what's `accepted` in
  `origin/main` — the next year never starts until this one's last-day `2`
  key is present, so there is no separate "advance to next year" bookkeeping
  to get out of sync.
- **The last-day claim is the year's one true single-worker checkpoint, so
  it also carries the full-health-check**: it's the only phase with exactly
  one candidate, so every concurrent run computes the same phase and only
  one can ever hold that claim — nothing else is doing anything else for
  this year at that moment. `aoc-workflow` step 4a therefore runs the exact
  same `scalafmtCheckAll`/`clean;compile;testOnly *`/`scalafixAll --check`/
  end-marker sequence `scala3-aoc`'s own CI runs for that year (committing a
  `cleanup:` fix if anything's broken — per-part `accepted` entries alone
  don't catch a later day's change regressing an earlier one).
- **Bootstrapping the next year is its own `year-probe-claim` phase**, not
  folded into the last-day claim: once every known year is fully done, this
  single-candidate phase probes whether `<year + 1>` is actually published
  on adventofcode.com (`probe_next_year.py`) before deciding what to do.
  This is a deliberate split from the earlier design (which rode the
  bootstrap on the prior year's last-day claim) — a standalone phase also
  runs while the system is otherwise idle, which the old design couldn't
  do, and that's required for the pause/notify behavior below to make sense
  at all. If the probe finds the year published, it bootstraps `<year + 1>/`
  from `0000/`'s template (and adds it to `.github/workflows/ci.yml`'s
  matrix — see `scala3-aoc/AGENTS.md`'s bootstrap note, which exists because
  2019 was once missed) on the claimed branch. Finding the year published is
  also the one and only moment its real day-count is discovered:
  `probe_next_year.py` binary-searches for the highest real day (checking
  day 25 first — the common full-length case — in a single extra request)
  and the bootstrap's marker commit carries the result
  (`year_bootstrapped: <year> days=<n>`), so `part1-sweep` never has to
  guess or react to a 404 mid-year. If not (HTTP 404), it records
  that in state, opens a GitHub issue assigned to Roland (idempotent via the
  `aoc-no-next-year` label), and pauses the automation itself
  (`PATCH /api/automation/v1/<id>` with `{"state": "INACTIVE"}` — the
  confirmed, supported field on this instance; `enabled` is deprecated, do
  not use it). See `aoc-workflow` SKILL.md's step 4d for the exact sequence.
  Since the automation is paused at that point, there's no need to keep
  re-probing on a timer — the next probe only happens after a human
  re-enables it.
- **Staleness**: a claim branch untouched for more than 45 minutes (1.5x the
  run timeout) is reclaimable via `--force-with-lease`, which only succeeds
  if the branch truly hasn't moved — a worker that's just slow, not dead,
  safely keeps its claim.
- **`.openhands.state` is only ever written by `integrate_part.py`**,
  against the freshest `origin/main`, never on a claim branch. This is what
  keeps concurrent parts from ever corrupting each other's state entries —
  there is nothing to merge-conflict on that file because nothing else ever
  touches it.
- **Crash recovery**: after a successful submission, the worker commits a
  `submitted: <year>/<day>/<part> accepted answer=<value> source=<value>`
  marker on its own claim branch *before* attempting to merge. A
  year-probe-claim branch instead carries `year_bootstrapped: <year>
  days=<n>` (a fresh year was published, scaffolded, and had its real
  day-count discovered) or `year_probe: <year> exists=false` (nothing
  published yet) — `integrate_part.py` recognizes all three marker kinds and
  upserts the matching part of `.openhands.state`
  (see below). Every run's first action is scanning remote claim branches
  for an unmerged marker of any of these kinds and integrating that before
  claiming anything new — this is how a crash between "pushed" and "merged"
  gets picked up by a later run instead of silently losing the work.

## The `.openhands.state` schema

Lives at `scala3-aoc/.openhands.state` (a **new, separate** file from that
repo's older, unrelated `.aoc/progress.json` from the hibernated
`pcc-aoc-solver-scala` effort — never read or write `.aoc/`):

```json
{
  "schema": 2,
  "updated_at": "2026-12-19T00:00:00Z",
  "years": {
    "2025": {
      "day_count": 12,
      "day_count_confirmed_at": "2026-12-19T00:00:00Z"
    }
  },
  "next_year_probe": {
    "year": 2026,
    "exists": false,
    "checked_at": "2026-12-19T00:00:00Z"
  },
  "parts": {
    "2018/22/1": {
      "status": "accepted",
      "answer": "138",
      "source": "submitted",
      "verified_at": "2026-12-19T00:00:00Z"
    }
  }
}
```

Only `accepted` parts ever get an entry in `parts` — this mirrors
`.aoc/progress.json`'s own design, which the earlier company's `AGENTS.md`
retrospective singles out as the one part of that design worth keeping even
for a single sequential agent: never trust a cached "in progress" cursor,
recompute from the repository (and, lazily, the live site) every time. Key
format is `"<year>/<zero-padded day>/<part>"`.

`years.<year>.day_count` is discovered exactly once, at bootstrap time
(`probe_next_year.py`'s binary search, riding on the `year_bootstrapped:
<year> days=<n>` marker — see above), and only written when that's below
the default 25 (e.g. 2025, a 12-day year) — a normal-length year never gets
an entry; `aoc_claims.py`'s `days_in_year()` defaults a missing entry to 25.
A year also gets an (initially empty) `years.<year>` entry the moment it's
bootstrapped, before any day-count or part is known, specifically so
`known_years()` sees it immediately — `known_years()`/`detect_phase()` are
both purely state-derived (no filesystem or network access), so a
freshly-bootstrapped year would otherwise be invisible to phase detection
until its first part got accepted. `next_year_probe` is a single record
(only the next unprocessed year is ever probed) — mainly an audit trail of
the last probe result, since the automation pauses itself after a negative
probe (see above) rather than needing a reprobe-debounce window.

**The year's last day has no second puzzle** on adventofcode.com —
`build_state.py` and `aoc_claims.py`'s `detect_phase` both treat it
specially (no last-day entry in `part2-sweep`; it's its own
`last-day-claim` phase instead); keep that special case if you touch
either, and keep in mind "last day" means `days_in_year(year, state)`, not
a hardcoded `25`.

The site does **not** auto-grant the final star once you hold the others —
confirmed by the user (for normal 25-day years). This project's first guess
(zero action needed) was wrong. The day page shows a real form
(`action="<day>/answer"`, `level=2`/`answer=0`) that must actually be
submitted, so `aoc-workflow` submits exactly that via
`aoc-submit/scripts/claim_last_day.py` right after `<year>/<lastday>/1` is
accepted, and records the result as `"<year>/<lastday>/2"` in state — treat
that key's presence as the actual evidence the year is fully done, not an
assumption from the last day's part 1 alone. Under parallel execution this
claim is its own `last-day-claim` phase (see above), only offered once
every other part of the year is accepted — never assumed automatic from the
last day's part 1 finishing, since under concurrency it may finish well
before the other days' part 2s do. **Whether a short year's actual last day
exposes the same free-claim form is unverified** — see
`claim_last_day.py`'s docstring; treat a failure there as a hard stop the
first time it's tried against a short year, not a silent fallback.

## Verifying changes

- `bash -n scripts/apply.sh` and `python3 -m py_compile skills/*/scripts/*.py`
  after any edit — no CI runs these for you.
- `python3 tests/test_claim_protocol.py` after touching anything under
  `skills/aoc-workflow/scripts/` — exercises the claim race, stale reclaim,
  day-25 gating, and integration merge/state-upsert against a disposable
  local bare repo. No network, no `AOC_SESSION`/`GH_TOKEN` needed.
- Dry-run `aoc-build-state`'s script locally against a real `scala3-aoc`
  checkout before trusting it against the live instance:
  ```bash
  cd ../scala3-aoc
  AOC_SESSION=<cookie> PYTHONPATH=../oh-aoc-solver-scala/skills/aoc-gather/scripts \
    python3 ../oh-aoc-solver-scala/skills/aoc-build-state/scripts/build_state.py
  ```
  Clean up the generated `.openhands.state` and `*/problems/Day*Answer.txt`
  files afterward if this was just a dry run, not the real first build.
- After `apply.sh`, `GET /api/agent-profiles/aoc-solver` and
  `GET /api/skills/installed` confirm the profile and all 5 skills are
  present, with each skill's `resolved_ref` matching this repo's current
  commit.
- `GET /api/automation/v1/git-sync/status` confirms Git Sync is `enabled`,
  reports `last_synced_commit`/`last_synced_at` after a cycle runs, and
  surfaces `last_error` if the connection is broken (bad token, unreachable
  repo, branch conflict with another org on the same repo/branch/path).

[README.md]: README.md

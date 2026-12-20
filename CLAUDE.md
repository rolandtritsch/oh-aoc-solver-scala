# Developer Guide

This guide describes repository structure and how to change things. See
[README.md][] for what this repo is and how to apply it.

## Project structure

```text
oh-aoc-solver-scala/
├── agent-profiles/
│   ├── aoc-solver.json        # OpenHandsAgentProfile body, applied via POST /api/agent-profiles/{name}
│   └── aoc-solver.md          # persona prose source -- the JSON's persona field is distilled from this
├── skills/
│   ├── aoc-workflow/          # top-level orchestration: claim -> gather/solve/submit -> integrate, then stop
│   │   └── scripts/
│   │       ├── aoc_claims.py         # shared helpers: phase detection, state upsert, git wrappers
│   │       ├── claim_next_part.py    # claims one unit of work via git-branch compare-and-swap
│   │       └── integrate_part.py     # the one serialized merge+state-upsert chokepoint
│   ├── aoc-build-state/       # full 2015-2025 reconciliation scan, run once (or after state loss)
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

The daily cron automation (`aoc-solver-daily`) is deliberately **not** in
this repo — it lives in the sibling [oh-aoc-solver-scala-automation][] repo
and is managed via OpenHands' native Git Sync rather than `apply.sh`, since
Git Sync expects/creates its own dedicated sync repo per backend. See that
repo's CLAUDE.md for its `automation.yaml` layout.

The Git Sync *connection itself* (which repo/branch/path it points at,
enabled, interval) is configured from here, though — `git-sync/config.json`
plus `GIT_SYNC_TOKEN` (falls back to `GH_TOKEN`) and
`GIT_SYNC_ENCRYPTION_KEY`, pushed via
`PUT /api/automation/v1/git-sync/config` in `scripts/apply.sh`, checked
first via `POST /api/automation/v1/git-sync/check`. That endpoint pairing
(confirmed via `GET /api/automation/openapi.json`, which — unlike the
agent-server spec — is reachable without auth) is what makes the whole
Git Sync setup scriptable instead of a one-time manual dashboard click.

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
  doesn't apply here. `apply.sh` no longer calls this itself (the automation
  moved to Git Sync, see above) — kept as a schema note, since it's still
  what Git Sync's own export/import round-trips against under the hood.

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
- Schedule/cadence: the automation's `trigger.schedule` (cron, currently
  every 15 minutes), changed via the OpenHands Canvas UI or automation API
  — not by editing [oh-aoc-solver-scala-automation][] directly, since the
  synced `automation.yaml` there is encrypted ciphertext, not editable
  YAML (see that repo's CLAUDE.md). Concurrency:
  `AUTOMATION_MAX_CONCURRENT_RUNS` on the shared instance
  (`pulumi-openhands/src/compute.py`, currently 4) — this is what actually
  bounds how many `aoc-workflow` runs can be in flight at once; the git
  claim protocol below is what keeps them from duplicating or corrupting
  each other's work at any concurrency level.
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
- **Phases, one year at a time**: `part1-sweep` (all 25 days) → `part2-sweep`
  (days 1-24) → `day25-claim` (the 50th-star POST) → next year. A year's
  phase is derived purely from what's `accepted` in `origin/main` — the next
  year never starts until this one's `<year>/25/2` key is present, so there
  is no separate "advance to next year" bookkeeping to get out of sync.
- **Day 25's claim is the year's one true single-worker checkpoint, so it
  also carries the full-health-check and the next year's bootstrap**: it's
  the only phase with exactly one candidate, so every concurrent run
  computes the same phase and only one can ever hold that claim — nothing
  else is doing anything else for this year at that moment. `aoc-workflow`
  step 4a therefore runs the exact same `scalafmtCheckAll`/
  `clean;compile;testOnly *`/`scalafixAll --check`/end-marker sequence
  `scala3-aoc`'s own CI runs for that year (committing a `cleanup:` fix if
  anything's broken — per-part `accepted` entries alone don't catch a later
  day's change regressing an earlier one), and step 4c — only once the star
  is actually confirmed claimed — bootstraps `<year + 1>/` from `0000/`'s
  template (and adds it to `.github/workflows/ci.yml`'s matrix — see
  `scala3-aoc/AGENTS.md`'s bootstrap note, which exists because 2019 was
  once missed) on the *same* branch, if it doesn't exist yet. Riding this on
  the day-25 claim rather than inventing a separate "year bootstrap" claim
  phase costs nothing extra in coordination: the single-candidate property
  already guarantees no other worker could be scaffolding the same year
  concurrently, so there's nothing left to race.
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
  marker on its own claim branch *before* attempting to merge — for a
  day-25 claim, this happens after step 4b but before step 4c's bootstrap
  work, and the branch isn't pushed until 4c is also done, so a crash
  during 4c just leaves the claim branch unpushed (nothing to recover;
  the next run reclaims it once stale) rather than a half-integrated
  bootstrap. Every run's first action is scanning remote claim branches for
  an unmerged `submitted:` marker and integrating that before claiming
  anything new — this is how a crash between "pushed" and "merged" gets
  picked up by a later run instead of silently losing the work.

## The `.openhands.state` schema

Lives at `scala3-aoc/.openhands.state` (a **new, separate** file from that
repo's older, unrelated `.aoc/progress.json` from the hibernated
`pcc-aoc-solver-scala` effort — never read or write `.aoc/`):

```json
{
  "schema": 1,
  "updated_at": "2026-12-19T00:00:00Z",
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

Only `accepted` parts ever get an entry — this mirrors `.aoc/progress.json`'s
own design, which the earlier company's `AGENTS.md` retrospective singles
out as the one part of that design worth keeping even for a single
sequential agent: never trust a cached "in progress" cursor, recompute from
the repository (and, lazily, the live site) every time. Key format is
`"<year>/<zero-padded day>/<part>"`. **Day 25 has no second puzzle** on
adventofcode.com — `build_state.py` and `aoc_claims.py`'s `detect_phase`
both treat it specially (no day-25 entry in `part2-sweep`; it's its own
`day25-claim` phase instead); keep that special case if you touch either.

The site does **not** auto-grant the 50th star once you hold the other 49 —
confirmed by the user. This project's first guess (zero action needed) was
wrong. The day page shows a real form (`action="25/answer"`,
`level=2`/`answer=0`) that must actually be submitted, so `aoc-workflow`
submits exactly that via `aoc-submit/scripts/claim_day25.py` right after
`<year>/25/1` is accepted, and records the result as `"<year>/25/2"` in
state — treat that key's presence as the actual evidence the year is fully
done, not an assumption from day 25 part 1 alone. Under parallel execution
this claim is its own `day25-claim` phase (see above), only offered once
every other part of the year is accepted — never assumed automatic from
day 25 part 1 finishing, since under concurrency it may finish well before
the other 24 days' part 2s do.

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

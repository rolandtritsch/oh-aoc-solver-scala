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
│   ├── aoc-workflow/          # top-level orchestration: "do exactly one part, then stop"
│   ├── aoc-build-state/       # full 2015-2025 reconciliation scan, run once (or after state loss)
│   ├── aoc-gather/            # fetch statement + input + (if accepted) confirmed answer
│   ├── aoc-solve/             # from-first-principles Scala implementation
│   └── aoc-submit/            # submit, or compare against an already-accepted answer
├── automations/
│   └── aoc-solver-daily.json  # cron trigger; apply.sh creates it if missing, else updates
├── secrets/
│   └── aoc-solver.md          # docs only -- GH_TOKEN / AOC_SESSION purpose/rotation, no values
└── scripts/
    └── apply.sh                # pushes everything above to the live instance via its REST API
```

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
  doesn't apply here. `apply.sh` creates if the name isn't found via
  `GET /api/automation/v1?limit=100` (response key is `automations`, not
  `items`), otherwise `PATCH`es `/api/automation/v1/{id}`.

Re-confirm both schemas via their respective `/openapi.json` before trusting
this doc if the instance has been upgraded since — same warning
`OS.OpenHands.Config/README.md` gives for its own, older schema.

## Making changes

- Persona/behavior: edit `agent-profiles/aoc-solver.md` first (the
  human-readable source), then hand-distill the change into
  `agent-profiles/aoc-solver.json`'s `persona` field.
- Orchestration logic (what counts as "one unit of work", error handling,
  commit/push timing): `skills/aoc-workflow/SKILL.md` and its
  `scripts/next_unsolved.py`.
- State rebuild logic: `skills/aoc-build-state/scripts/build_state.py`.
- AoC HTTP calls: `skills/aoc-gather/scripts/fetch.py` (statement + input +
  confirmed-answer caching) and `skills/aoc-submit/scripts/submit.py`
  (submit-or-compare). Both are stdlib-only Python (no `requests`/`bs4`
  dependency assumed in the sandbox) and share the User-Agent string
  `rolandtritsch/oh-aoc-solver-scala (personal solver)` — AoC asks automated
  clients to identify themselves.
- Scala conventions the solver must follow live in `scala3-aoc/AGENTS.md`
  itself (auto-loaded as a project skill by OpenHands) — don't duplicate
  them here; `skills/aoc-solve/SKILL.md` just points at it.
- Schedule/cadence: `automations/aoc-solver-daily.json`'s `trigger.schedule`
  (cron) — `AUTOMATION_MAX_CONCURRENT_RUNS=1` is set on the shared instance
  (`pulumi-openhands/src/compute.py`), which is what prevents overlapping
  runs regardless of cadence.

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
adventofcode.com — `build_state.py` and `next_unsolved.py` both skip it from
the normal solve iteration (`parts = (1,) if day == 25 else (1, 2)`); keep
that special case if you touch either script.

Don't assume the site auto-grants the 50th star with zero action required,
though — that was this project's first guess and it turned out to be
unverified (manually confirmed by the user intervening before we could
observe it happening on its own). The day page shows a real form
(`action="25/answer"`, `level=2`/`answer=0`) inviting an explicit POST, so
`aoc-workflow` submits exactly that via `aoc-submit/scripts/claim_day25.py`
right after `<year>/25/1` is accepted, and records the result as
`"<year>/25/2"` in state — treat that key's presence as the actual evidence
the year is fully done, not an assumption from day 25 part 1 alone.

## Verifying changes

- `bash -n scripts/apply.sh` and `python3 -m py_compile skills/*/scripts/*.py`
  after any edit — no CI runs these for you.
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

[README.md]: README.md

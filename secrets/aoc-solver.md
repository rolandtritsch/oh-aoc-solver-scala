# Secrets

Docs only — never commit an actual token/cookie value anywhere in this repo.
`GH_TOKEN` and `AOC_SESSION` are pushed to the live OpenHands instance via
`scripts/apply.sh`, which reads them from the environment and stores them as
instance secrets via `PUT /api/settings/secrets`. `GIT_SYNC_TOKEN` and
`GIT_SYNC_ENCRYPTION_KEY` are different — neither is ever stored as an
instance secret; both are sent directly in the
`PUT /api/automation/v1/git-sync/config` body each run (see
`GitSyncConfigUpdateRequest`, confirmed via
`GET /api/automation/openapi.json`).

## `GH_TOKEN`

Purpose: push access to `scala3-aoc`, read access to `oh-aoc-solver-scala`
(so the instance can `git clone` this repo to install the skills).
Deliberately **not** required to also cover
[oh-aoc-solver-scala-automation][] — see `GIT_SYNC_TOKEN` below for that,
kept separate so this token (exposed to every `aoc-solver` conversation as
an instance secret) stays narrowly scoped.

Scope: a fine-grained PAT (or classic OAuth token) limited to those two
repositories if possible. Commits made with it use the bot identity
(`git config user.name "OpenHands AoC Solver"`, set by `aoc-workflow` at the
start of every run) — the token's own account identity doesn't have to match
the commit author.

**Open item**: `aoc-workflow`'s year-probe-claim step (SKILL.md step 4d)
also needs Issues-write scope on `oh-aoc-solver-scala` to open the
`aoc-no-next-year` notification issue via `gh issue create`. This hasn't
been confirmed against the live token yet — if it's missing, that step
should fail soft (log a warning, don't block the automation pause on it),
but widening the token's scope (or confirming it's already broad enough) is
worth doing before relying on the notification in practice. Separately,
pausing the automation itself (`PATCH /api/automation/v1/<id>`) is an
OpenHands instance API call, not a GitHub one — whatever credential
`scripts/apply.sh` already uses for that API (see its `api()` helper) is
what the running conversation needs access to; this doc doesn't yet cover
how that credential reaches an `aoc-solver` conversation itself, since
`apply.sh` runs from outside the instance, not from within a conversation.

Rotation: generate a new token, re-run `GH_TOKEN=<new> ./scripts/apply.sh`
(it overwrites the existing `GH_TOKEN` secret), then revoke the old one.

## `GIT_SYNC_TOKEN`

Purpose: push access to [oh-aoc-solver-scala-automation][] specifically, so
OpenHands' Git Sync can commit exported automation changes back to it.
Falls back to `GH_TOKEN` if unset, but set it separately whenever that would
widen `GH_TOKEN`'s own (instance-secret, conversation-exposed) scope — e.g.
when using a personal account token here rather than extending the bot's
own narrowly-scoped PAT.

Scope: needs push access to the automation repo only — a fine-grained PAT
limited to it, or a broader personal token if that's simpler and you're
comfortable with its blast radius for this one API call (it's never stored
as an instance secret or exposed to conversations, only sent in the
git-sync config request body). Git Sync's own commits against the
automation repo use whatever `author_name`/`author_email`
`git-sync/config.json` sets (or the instance's defaults, if unset there) —
not necessarily this token's own account identity.

Rotation: generate/obtain a new token, re-run
`GIT_SYNC_TOKEN=<new> GIT_SYNC_ENCRYPTION_KEY=<existing> ./scripts/apply.sh`.

[oh-aoc-solver-scala-automation]: ../../oh-aoc-solver-scala-automation

## `GIT_SYNC_ENCRYPTION_KEY`

Purpose: encrypts the Git Sync token/config at rest on the instance side —
not an application secret conversations ever see, purely plumbing for the
`git-sync/config` API.

Scope: generate once (e.g. `openssl rand -hex 32`), keep it stable across
`apply.sh` runs, and store it wherever `GH_TOKEN`/`AOC_SESSION` are kept.
Changing it on a later run re-encrypts the stored config going forward, but
isn't known to require any extra cleanup step on the instance side (there's
nothing else referencing the old value) — re-confirm against
`GET /api/automation/openapi.json` if this doc predates a schema change.

## `AOC_SESSION`

Purpose: the `session` cookie from an authenticated adventofcode.com login —
needed to fetch personalized puzzle input and submit answers as that
account.

Scope: tied to one AoC account. Expires periodically (AoC session cookies
are long-lived but not permanent) — if `aoc-gather`/`aoc-submit` start
failing with an auth-looking error, get a fresh cookie value (log into
adventofcode.com, DevTools → Application/Storage → Cookies →
adventofcode.com → `session`) and re-run
`AOC_SESSION=<new> ./scripts/apply.sh`.

`GH_TOKEN` and `AOC_SESSION` — not `GIT_SYNC_TOKEN`/`GIT_SYNC_ENCRYPTION_KEY`,
neither of which is ever stored as an instance secret — are exposed to the
`aoc-solver` profile's conversations as environment variables of the same
name (`secret_refs: null` in `agent-profiles/aoc-solver.json` means "all
saved secrets").

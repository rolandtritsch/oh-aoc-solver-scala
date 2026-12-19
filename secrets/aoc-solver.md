# Secrets

Docs only — never commit an actual token/cookie value anywhere in this repo.
Both are pushed to the live OpenHands instance via `scripts/apply.sh`, which
reads them from the environment (`GH_TOKEN`, `AOC_SESSION`) and stores them
as instance secrets via `PUT /api/settings/secrets`.

## `GH_TOKEN`

Purpose: push access to `scala3-aoc`, read access to `oh-aoc-solver-scala`
itself (so the instance can `git clone` this repo to install the skills).

Scope: a fine-grained PAT (or classic OAuth token) limited to those two
repositories if possible. Commits made with it use the bot identity
(`git config user.name "OpenHands AoC Solver"`, set by `aoc-workflow` at the
start of every run) — the token's own account identity doesn't have to match
the commit author.

Rotation: generate a new token, re-run `GH_TOKEN=<new> ./scripts/apply.sh`
(it overwrites the existing `GH_TOKEN` secret), then revoke the old one.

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

Both secrets are exposed to the `aoc-solver` profile's conversations as
environment variables of the same name (`secret_refs: null` in
`agent-profiles/aoc-solver.json` means "all saved secrets").

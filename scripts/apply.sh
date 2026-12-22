#!/usr/bin/env bash
# "terraform apply" equivalent for this repo: pushes agent-profiles/, skills/,
# automations/, and secrets/ to a live OpenHands instance via its REST API.
# Idempotent, safe to re-run. Never diffs against live state -- a file
# deleted here is NOT removed from the instance; delete it there by hand too.
#
# automations/*.json is the source of truth for the automation definition
# (schedule, prompt, timeout, agent profile), pushed here the same way as
# agent-profiles/ -- diffable, PR-reviewable, plain JSON. This script also
# configures the Git Sync *connection* itself (git-sync/config.json + the
# two vars below) via the instance's git-sync REST API, but Git Sync is only
# an encrypted off-host backup/portability mechanism for whatever this
# script last pushed -- see oh-aoc-solver-scala-automation's README.md for
# why its synced content is ciphertext and not itself editable, and this
# repo's README.md's "Automation" section for the split.
#
# Required env vars:
#   OPENHANDS_FQDN        e.g. oh-aoc-solver-scala.openhands.tritsch.org
#   OPENHANDS_API_KEY     the instance's LOCAL_BACKEND_API_KEY
# Optional (skipped with a message if unset):
#   GH_TOKEN                 pushed as the 'GH_TOKEN' instance secret
#   GIT_SYNC_TOKEN           needs push access to
#                            oh-aoc-solver-scala-automation; used only to
#                            configure Git Sync, never pushed as an instance
#                            secret itself. Falls back to GH_TOKEN if unset
#                            -- set it separately rather than widening
#                            GH_TOKEN's own scope if you'd rather keep the
#                            bot's instance-secret token narrowly scoped.
#   GIT_SYNC_ENCRYPTION_KEY  required alongside GIT_SYNC_TOKEN/GH_TOKEN to
#                            configure Git Sync; encrypts the git-sync
#                            token/config at rest on the instance --
#                            generate once (e.g. `openssl rand -hex 32`),
#                            keep stable, store it wherever you keep
#                            GH_TOKEN/AOC_SESSION
#   AOC_SESSION              pushed as the 'AOC_SESSION' instance secret
#
# Unlike OS.OpenHands.Config's apply.sh, there's no Easy Auth/Entra in front
# of this instance -- just the IP allowlist + LOCAL_BACKEND_API_KEY, so only
# one auth header is needed (no X-ZUMO-AUTH dance).
set -euo pipefail

: "${OPENHANDS_FQDN:?set OPENHANDS_FQDN, e.g. oh-aoc-solver-scala.openhands.tritsch.org}"
: "${OPENHANDS_API_KEY:?set OPENHANDS_API_KEY to the instance LOCAL_BACKEND_API_KEY}"

command -v curl >/dev/null || { echo "curl is required" >&2; exit 1; }
command -v jq >/dev/null || { echo "jq is required" >&2; exit 1; }

BASE_URL="https://${OPENHANDS_FQDN}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

api() {
  local method="$1" path="$2" body="${3:-}"
  local args=(-sS -X "$method" -H "X-Session-API-Key: ${OPENHANDS_API_KEY}" -H "Content-Type: application/json")
  [ -n "$body" ] && args+=(-d "$body")
  local resp status
  resp="$(curl "${args[@]}" -w $'\n%{http_code}' "${BASE_URL}${path}")"
  status="${resp##*$'\n'}"
  body_out="${resp%$'\n'*}"
  if [ "$status" -ge 300 ]; then
    echo "error: $method $path -> HTTP $status" >&2
    echo "$body_out" >&2
    exit 1
  fi
  echo "$body_out"
}

echo "== Agent profiles =="
for f in "$REPO_ROOT"/agent-profiles/*.json; do
  [ -e "$f" ] || { echo "(none)"; break; }
  name="$(basename "$f" .json)"
  api POST "/api/agent-profiles/${name}" "$(cat "$f")" >/dev/null
  echo "applied agent profile: $name"
done

echo "== Skills =="
if [ -z "${GH_TOKEN:-}" ]; then
  echo "(skipped -- set GH_TOKEN to install/update skills from this repo)"
else
  REMOTE_URL="https://$(git -C "$REPO_ROOT" config --get remote.origin.url | sed -E 's#^https://##; s#^git@github.com:#github.com/#')"
  SOURCE_URL="https://${GH_TOKEN}@$(echo "$REMOTE_URL" | sed -E 's#^https://##')"
  CURRENT_SHA="$(git -C "$REPO_ROOT" rev-parse HEAD)"
  INSTALLED="$(api GET /api/skills/installed)"
  for dir in "$REPO_ROOT"/skills/*/; do
    name="$(basename "$dir")"
    resolved="$(echo "$INSTALLED" | jq -r --arg n "$name" '.skills[]? | select(.name == $n) | .resolved_ref // empty')"
    if [ "$resolved" = "$CURRENT_SHA" ]; then
      echo "up to date: $name"
      continue
    fi
    payload="$(jq -n --arg source "$SOURCE_URL" --arg repo_path "skills/${name}" --arg ref "$(git -C "$REPO_ROOT" branch --show-current)" \
      '{source: $source, repo_path: $repo_path, ref: $ref, force: true}')"
    api POST "/api/skills/install" "$payload" >/dev/null
    echo "installed/updated skill: $name"
  done
fi

echo "== Automation =="
for f in "$REPO_ROOT"/automations/*.json; do
  [ -e "$f" ] || { echo "(none)"; break; }
  name="$(jq -r '.name' "$f")"
  profile_name="$(jq -r '.agent_profile' "$f")"
  profile_id="$(api GET "/api/agent-profiles/${profile_name}" | jq -r '.profile.id')"
  payload="$(jq --arg pid "$profile_id" 'del(.agent_profile) + {agent_profile_id: $pid}' "$f")"
  existing_id="$(api GET "/api/automation/v1?limit=100" | jq -r --arg n "$name" '.automations[]? | select(.name == $n) | .id // empty')"
  if [ -z "$existing_id" ]; then
    # CreatePromptAutomationRequest doesn't accept 'tags' (UpdateAutomationRequest does).
    create_payload="$(echo "$payload" | jq 'del(.tags)')"
    api POST "/api/automation/v1/preset/prompt" "$create_payload" >/dev/null
    echo "created automation: $name"
  else
    api PATCH "/api/automation/v1/${existing_id}" "$payload" >/dev/null
    echo "updated automation: $name"
  fi
done

echo "== Git Sync =="
GIT_SYNC_TOKEN="${GIT_SYNC_TOKEN:-${GH_TOKEN:-}}"
if [ -z "$GIT_SYNC_TOKEN" ] || [ -z "${GIT_SYNC_ENCRYPTION_KEY:-}" ]; then
  echo "(skipped -- set GIT_SYNC_TOKEN (or GH_TOKEN) with push access to oh-aoc-solver-scala-automation, and GIT_SYNC_ENCRYPTION_KEY, to configure Git Sync)"
else
  payload="$(jq --arg token "$GIT_SYNC_TOKEN" --arg key "$GIT_SYNC_ENCRYPTION_KEY" \
    '. + {token: $token, encryption_key: $key}' "$REPO_ROOT/git-sync/config.json")"
  check="$(api POST /api/automation/v1/git-sync/check "$payload")"
  if [ "$(echo "$check" | jq -r '.ok')" != "true" ]; then
    echo "git-sync check failed: $check" >&2
    exit 1
  fi
  api PUT /api/automation/v1/git-sync/config "$payload" >/dev/null
  echo "git sync configured"
  api POST /api/automation/v1/git-sync/sync "" >/dev/null
  echo "git sync cycle triggered"
fi

echo "== Secrets =="
push_secret() {
  local name="$1" value="$2" description="$3"
  if [ -z "$value" ]; then
    echo "(skipped $name -- set its source env var to (re)connect/rotate)"
    return
  fi
  payload="$(jq -n --arg name "$name" --arg value "$value" --arg description "$description" \
    '{name: $name, value: $value, description: $description}')"
  api PUT "/api/settings/secrets" "$payload" >/dev/null
  echo "pushed secret: $name"
}
push_secret "GH_TOKEN" "${GH_TOKEN:-}" "Push access to scala3-aoc + read access to oh-aoc-solver-scala, bot identity"
push_secret "AOC_SESSION" "${AOC_SESSION:-}" "adventofcode.com session cookie for gather/submit"

echo "Done."

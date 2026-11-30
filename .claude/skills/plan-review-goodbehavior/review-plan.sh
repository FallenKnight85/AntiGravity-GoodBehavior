#!/usr/bin/env bash
# Ask Antigravity (agy) to review a plan document, read-only.
# Usage: bash .claude/skills/plan-review-goodbehavior/review-plan.sh <plan-dir> <round-number>
#   <plan-dir> contains plan.md and, from round 2 on, response-<N-1>.md
# Writes <plan-dir>/review-<round>.md and <plan-dir>/review-<round>.json
# Prints the verdict ("solid" or "needs_changes") as the last line.
#        <script> --check <plan-dir>  → exit 0 only if the latest review is solid and plan.md is unchanged since.
# Env: AGY_MODEL (optional, see `agy models`), AGY_TIMEOUT (default 20m)
set -euo pipefail

# --check <plan-dir>: is the latest review still valid for the current plan.md?
# Exit 0 + "current: review-N solid" only when the newest review is solid AND plan.md is unchanged since
# that review read it (sha256 recorded as plan_sha256). Otherwise exit 1 with the reason.
if [[ ${1:-} == --check ]]; then
  plan_dir=${2:?plan dir required}
  last=$(ls "$plan_dir"/review-*.json 2>/dev/null | sed -E 's/.*review-([0-9]+)\.json$/\1/' | sort -n | tail -1)
  [[ -n $last ]] || { echo "unreviewed: no review-N.json in $plan_dir"; exit 1; }
  review="$plan_dir/review-$last.json"
  verdict=$(jq -r .verdict "$review")
  reviewed_sha=$(jq -r '.plan_sha256 // empty' "$review")
  current_sha=$(sha256sum "$plan_dir/plan.md" | cut -d' ' -f1)
  [[ $verdict == solid ]] || { echo "not solid: review-$last is $verdict"; exit 1; }
  [[ -n $reviewed_sha ]] || { echo "unknown: review-$last has no plan_sha256 (older script); re-run a round"; exit 1; }
  [[ $reviewed_sha == "$current_sha" ]] || { echo "stale: plan.md changed since review-$last; run round $((last + 1))"; exit 1; }
  echo "current: review-$last solid"
  exit 0
fi

plan_dir=${1:?plan dir required}
round=${2:?round number required}
plan="$plan_dir/plan.md"
[[ -f $plan ]] || { echo "missing $plan" >&2; exit 2; }

repo_root=$(git -C "$plan_dir" rev-parse --show-toplevel 2>/dev/null || pwd)
schema_file=$(dirname "$(readlink -f "$0")")/review-schema.json
# Hash of the exact plan.md the reviewer reads; a later edit makes this review stale (see --check).
plan_sha=$(sha256sum "$plan" | cut -d' ' -f1)

history=""
for ((i = 1; i < round; i++)); do
  [[ -f $plan_dir/review-$i.md ]] && history+=$'\n'"- Your earlier review: $plan_dir/review-$i.md"
  [[ -f $plan_dir/response-$i.md ]] && history+=$'\n'"- Planner's response to it: $plan_dir/response-$i.md"
done

read -r -d '' prompt <<EOF || true
You are a senior reviewer. Review the implementation plan at $plan (review round $round).
Do NOT edit any files. Read only. Use your file-viewing and search tools to read code; do not use
the shell/terminal (it is unavailable in this headless run), except simple single commands such as
\`git log\` or \`ls\` with no pipes, redirects, or chaining.

Before judging, read the repository's rules so the plan is checked against them:
CLAUDE.md (root and nested), .claude/rules/, AGENTS.md, GEMINI.md, CONTRIBUTING.md, and any
docs the plan cites. Inspect the code the plan touches to verify its assumptions.
${history:+
Earlier rounds (do not repeat points the planner already resolved; if the planner rejected a
point with reasoning, either accept the reasoning or explain precisely why it is still blocking):$history
}
Judge: correctness, missing requirements or edge cases, conflicts with repo rules, data/migration
safety, security, testability, rollback, scope creep, and whether phases are ordered sensibly.

Classify each finding as "blocking" (plan must change before implementation) or "suggestion"
(nice to have). Use verdict "solid" only when there are zero blocking findings.
Give each finding a stable id (B1, B2... / S1, S2...) and reuse the id if you raise it again.
EOF

# Headless mode can't prompt, so pre-allow read-only shell commands only; anything else is denied.
settings='{"permissions":{"allow":["command(cat *)","command(ls *)","command(find *)","command(grep *)","command(rg *)","command(head *)","command(tail *)","command(wc *)","command(git log *)","command(git show *)","command(git diff *)","command(git status *)","command(git ls-files *)"]}}'
args=(-p "$prompt" --sandbox --settings "$settings" --output-format json --json-schema "$schema_file")
[[ -n ${AGY_MODEL:-} ]] && args+=(--model "$AGY_MODEL")
args+=(--print-timeout "${AGY_TIMEOUT:-20m}")

raw=$(cd "$repo_root" && agy "${args[@]}" 2>"$plan_dir/review-$round.stderr") || true
printf '%s\n' "$raw" >"$plan_dir/review-$round.raw"

# agy --output-format json wraps the structured result; accept either shape.
json=$(jq -c 'if has("verdict") then . elif (.structured_output? // null) != null then .structured_output
              elif (.result? | type) == "string" then (.result | fromjson) else .result end' <<<"$raw" 2>/dev/null || true)
if ! jq -e '.verdict == "solid" or .verdict == "needs_changes"' <<<"$json" >/dev/null 2>&1; then
  echo "Reviewer produced no valid verdict. See $plan_dir/review-$round.raw and .stderr" >&2
  cat "$plan_dir/review-$round.stderr" >&2
  exit 3
fi
rm -f "$plan_dir/review-$round.raw" "$plan_dir/review-$round.stderr"
echo "$json" | jq --arg h "$plan_sha" '. + {plan_sha256: $h}' >"$plan_dir/review-$round.json"

jq -r --arg r "$round" '
  "# Plan review — round \($r)\n\n**Verdict:** \(.verdict)\n\n## Summary\n\n\(.summary)\n",
  "## Blocking\n", (if (.blocking|length)==0 then "_None._\n" else
     (.blocking[] | "### \(.id): \(.title)\n\n\(.detail)\n\n**Recommendation:** \(.recommendation)\n") end),
  "## Suggestions\n", (if (.suggestions|length)==0 then "_None._\n" else
     (.suggestions[] | "- **\(.id): \(.title)** — \(.detail)") end)
' "$plan_dir/review-$round.json" >"$plan_dir/review-$round.md"

jq -r .verdict "$plan_dir/review-$round.json"

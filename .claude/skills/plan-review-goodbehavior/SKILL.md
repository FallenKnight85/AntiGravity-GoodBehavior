---
name: plan-review-goodbehavior
description: Plan a work item with a cross-model review loop. Claude gathers requirements and writes a plan grounded in the project's rules, Antigravity (the `agy` CLI) reviews it read-only, Claude revises on the merits, and the loop repeats until the reviewer calls the plan solid. Unresolved disagreements go to the developer. Optional — needs the Antigravity CLI. Use when the user asks to plan a ticket or feature "with review" or "with Antigravity", or types /plan-review-goodbehavior.
argument-hint: "[ticket number or short description]"
---

A second model catches what the planner is blind to. This skill turns one plan into a reviewed plan **before** any
build starts: Claude plans, Antigravity critiques, Claude decides each point on its merits, and the developer settles
what the two can't agree on. It fits the loop's **Plan** step — use it for a single work item, or to pressure-test a
phase from `/roadmap-goodbehavior` before `/gate-build-goodbehavior` runs it.

Reviewer: `bash .claude/skills/plan-review-goodbehavior/review-plan.sh <plan-dir> <round>` (run from the project root).
Max rounds: **4**, unless the developer sets another limit.

## 0. Preconditions (check, don't assume)
- `command -v agy jq` — both must exist. If `agy` is missing, say so and stop; offer to write the plan without the
  review loop instead. Never substitute your own review for the reviewer's and call it cross-model.
- The reviewer runs headless with no edit permission and only simple read-only commands allowed. Never add
  `--dangerously-skip-permissions` to it.

## 1. Gather requirements
- If a ticket number is given, read the ticket (title, body, comments, labels, type/priority).
- Read the project's rules before writing anything: `CLAUDE.md` (root and nested), `.claude/rules/`, `AGENTS.md`,
  `CONTRIBUTING.md`, the project's profile and recorded learnings, and the real code/material the work touches.
- Ask the developer (`AskUserQuestion`) only about real gaps: acceptance criteria, scope edges, decisions with more
  than one reasonable answer. Don't ask what the ticket or the project already answers.

## 2. Write the initial plan
Create `docs/plans/<ticket>-<slug>/plan.md` (no ticket → `docs/plans/<yyyy-mm-dd>-<slug>/`). Use the project's own
plan template if it has one; otherwise include:
Context & goal · Requirements / acceptance criteria · Project rules that apply (cite them) · Approach · Phases with
the files or artifacts each touches · Data / migration safety · How each phase is verified live (per the profile) ·
Risks & rollback · Out of scope · Open questions · **Decision log** (round, finding id, decision, decided by).

## 3. Review loop
For round N = 1, 2, …:
1. Run the reviewer — in the background or with a 10-minute timeout; a real review takes minutes. It writes
   `review-N.md` and `review-N.json` and prints the verdict (`solid` / `needs_changes`) as its last line. A non-zero
   exit means no valid review was produced: report the error output, don't invent a verdict.
2. Verdict `solid` and `plan.md` unchanged since that review → go to step 4.
3. Otherwise read `review-N.md` and decide **every blocking finding and each worthwhile suggestion on its merits** —
   the reviewer's findings are claims to verify (⚠), not facts. Check each against the code or rules before acting.
   - **Accept** → change `plan.md`.
   - **Reject** → keep the plan and give concrete reasoning (a rule, a code reference, a requirement).
   Write `response-N.md` listing each finding id with Accepted/Rejected and the reason, add the decisions to the
   Decision log, then run round N+1. The reviewer reads earlier reviews and responses, so it stops reopening settled
   points.

### A `solid` verdict covers only the plan.md the reviewer read
Each review records the sha256 of the `plan.md` it read. If `plan.md` changes afterwards (accepted suggestions,
scope the developer adds, status or evidence edits that change scope), the verdict no longer applies. Write
`response-N.md` listing the changes, including developer-settled scope (so the reviewer reviews the content without
reopening the scope), and run round N+1. This applies at any time, including after the developer approves the plan
and before the plan docs are committed. Check with `bash .claude/skills/plan-review-goodbehavior/review-plan.sh --check docs/plans/<dir>`: exit 0
(`current: review-N solid`) means the latest review is solid and still matches; `stale`, `not solid` or `unknown`
means run another round.
Only exception: applying a final-round suggestion word for word when it touches only wording or verification
commands. Record it in the Decision log and tell the developer that it was edited after the verdict.

### Impasse → the developer decides
Stop looping and ask the developer with `AskUserQuestion` when any of these holds:
- The reviewer raises the same blocking id again after it was rejected with reasoning.
- A finding needs a product or business decision, or would change scope the developer set.
- The round limit ends without a `solid` verdict.

Ask one question per disputed finding: one sentence of the reviewer's position, one of yours, and the options
(reviewer's way / your way / something else). Apply the answer, record it in the Decision log as decided by the
developer, and say in `response-N.md` that the developer settled it. Then run one more round to confirm.

## 4. Report
Before reporting, and again before any plan-docs commit, run the `--check` above; if it isn't `current`, run another
round.
Tell the developer: the final verdict and how many rounds it took, what changed in the plan, which points the
developer decided, and the non-blocking suggestions left open. A `solid` verdict means the plan is reviewed — not that
the work is done or that the plan is right; the build still runs under the gated loop. If the reviewer kept tripping
on something about this project (a rule it couldn't find, a command it wasn't allowed), record it with
`/learn-goodbehavior`. Commits, pushes, branches and ticket moves are outside this skill and follow the project's own
approval rules.

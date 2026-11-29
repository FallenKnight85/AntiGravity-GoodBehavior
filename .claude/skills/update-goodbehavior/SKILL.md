---
name: update-goodbehavior
description: Pull the latest GoodBehavior bundle from its source repo and reconcile it into a project's local copy without losing local adaptations. Also upgrades Claude-only GoodBehavior installs to support Antigravity (.agents/skills.json, .agents/hooks.json, AGENTS.md bridge). For each tracked file, does a git 3-way merge (base = the commit recorded in the manifest, ours = local, theirs = upstream) via `git merge-file`. Human-in-the-loop on conflicts.
argument-hint: "[target-project-path] [--source /path/to/source]"
---

Update a project's local GoodBehavior copy from its source, preserving whatever the project adapted (and adding
Antigravity wiring if upgrading from a Claude-only install). The install is a copy (not a symlink) precisely so a
project can diverge; this skill is how divergence and upstream improvement are reconciled. **Never overwrite a
locally-adapted file blindly — merge it.**

## Pre-flight
Supports **two invocation modes**:
- **From inside a target project** (Claude Code or Antigravity): `<target>` is the current project (`cwd`). Read
  `<target>/.claude/goodbehavior/manifest.json`. Resolve `<source>` from `--source <path>` if provided, otherwise from
  `manifest.source`.
- **From inside the GoodBehavior source repo** (e.g. an Antigravity session opened in `AntiGravity-GoodBehavior` to
  upgrade a repo that currently only has Claude GoodBehavior): pass the target path as `/update-goodbehavior
  /path/to/target-project` — `<source>` is the current repo (`cwd`) and `<target>` is the argument path.

Check:
1. Read `<target>/.claude/goodbehavior/manifest.json`. Missing → `<target>` hasn't adopted GoodBehavior; tell the user
   to run `/adopt-goodbehavior <target>` and stop.
2. Confirm `<source>` is a committed git repo (`git -C <source> rev-parse HEAD`). If a git URL, use the cached clone or
   clone it somewhere temporary. The merge needs commit objects.
3. If `manifest.sourceCommit` is `null` (source had no commits at adopt time): there's no merge base. Offer the user
   either *overwrite-from-upstream* (back up each local file to `*.bak` first, then copy in fresh) or *abort*. Do not
   silently overwrite.
4. `git -C <source> fetch` if it has a remote. Determine the target commit `NEW` (default `git -C <source> rev-parse
   HEAD`; if tracking a remote, `origin/<branch>`). If `NEW == sourceCommit` and no Antigravity wiring is missing →
   **"already up to date"**, stop. (Note: if `--source <source>` differs from `manifest.source` or `.agents/` wiring is
   missing, still run `scripts/update.py` so it wires Antigravity and updates `manifest.source`.)
5. If `<source>` working tree has uncommitted changes, note it: base/theirs come from commits, so uncommitted source
   edits won't be included. Suggest committing `<source>` first for a complete update.

## Reconcile — run the script; keep the judgment
The merge mechanics are deterministic and live in the source repo — run them, don't re-improvise them:
```sh
python3 <source>/scripts/update.py --target <target> --source <source>     # add --dry-run first to preview
```
Per tracked file it does exactly: **theirs** = `NEW:<from>`, **base** = `<sourceCommit>:<from>`, **ours** = the local
file; sha256-match → fast-forward (**updated**); otherwise `git merge-file` 3-way → **merged** or **conflict** (markers
written, manifest sha left stale so a post-resolution re-run reconciles); upstream-removed files are **kept** locally
and reported; locally-missing tracked files are **restored**. When `<source>` supports Antigravity (`.agents/skills.json`
present, or `--antigravity` passed), it also idempotently wires `<target>/.agents/skills.json` and
`<target>/.agents/hooks.json` without clobbering existing user entries, records `"antigravity"` in `manifest.harnesses`,
updates `manifest.source` when `--source` is passed, and reports `antigravity.agents_md` (`present` / `missing` /
`not_applicable`). It refreshes the manifest (`sha256`s, `sourceCommit=NEW`, `updatedAt`) and prints a JSON report;
exit 2 means conflicts need the human. It never touches `.claude/settings.json`.

Your judgment on top of the report:
- **Missing `AGENTS.md` bridge** (`antigravity.agents_md == "missing"`): the target has `CLAUDE.md` but neither
  `AGENTS.md` nor `GEMINI.md`. Ask the user whether to create `AGENTS.md` (from `<source>/templates/AGENTS.md`) bridging
  to `CLAUDE.md` so Antigravity loads the project's operating principles automatically.
- **Conflicts** — walk the user through each marked file; don't resolve silently.
- **Upstream additions** (files in `NEW` under the bundle paths but absent from the manifest — e.g. a new skill or
  profile): the script doesn't auto-add; decide with the user, then copy + add a manifest entry (or re-run
  `install.py` with just the additions in the plan).
- **Upstream removals** — the script kept them; deleting is the user's call.
- **Script missing** (an old source): fall back to performing the same steps by hand with `git show` + `git merge-file`,
  preserving the exact statuses above.
- **Local improvements worth upstreaming** — if a locally-adapted principle, skill, template, or memory captures a
  general discipline (not merely a project fact), flag it as a `contribute-up` candidate. Ask the user whether to open
  a PR/patch against the source repo or leave a note for later; never silently fold project-specific detail upstream.

**`.claude/settings.json` and `.agents/hooks.json` are project-owned — never overwrite them.** They may carry the
user's own hooks. `update.py` only updates `done-gate.py` itself and merges the `goodbehavior-done-gate` entry into
`.agents/hooks.json` when missing. If the upstream `.claude/settings.json` `Stop`-hook wiring format changed, surface
that as a note for the user to apply by hand rather than rewriting `settings.json`.

**`CLAUDE.md` principles** are tracked only if `/adopt` recorded them in the manifest. If not (they were appended as prose
into a project-owned CLAUDE.md), don't touch CLAUDE.md — just report that upstream principles changed and let the user
reconcile the wording.

## Finalize
- For each **updated**/**merged**/**added** file, refresh its `sha256` in the manifest to the new on-disk content.
- For **conflict** files, leave the old `sha256` and the markers in place — the user resolves them; a re-run then sees a
  clean file.
- Set `manifest.sourceCommit = NEW` and update `installedAt`/add `updatedAt` to now.

## Report
A table: **unchanged / updated / merged / conflict / added / removed**, with the old→new commit. If anything is in
**conflict** or **needs manual merge**, say so plainly and point at the files — do NOT report the update as complete.
Conflicts are resolved by the user, then `/update-goodbehavior` (or removing the markers) closes them out.

> Requires `git` and a reachable, committed source repo. Touches only files under the project's `.claude/` (and never
> `settings.json`'s contents beyond the done-gate wiring). When unsure whether a divergence is intentional, prefer a
> conflict marker over a silent overwrite — same human-in-the-loop principle as the done-gate.

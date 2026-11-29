#!/usr/bin/env python3
"""update.py 3-way-merge round-trip — hermetic mini-source repo, all four reconciliation paths:

  a.md  untouched locally, changed upstream        -> fast-forwarded ("updated")
  b.md  adapted locally, compatible upstream change -> cleanly merged ("merged")
  c.md  adapted locally, overlapping upstream change-> conflict markers ("conflict", exit 2)
  d.md  removed upstream                            -> kept locally, reported ("removed_upstream")

Then: manifest advanced to the new commit, and a re-run reports "already up to date"."""
import json, os, subprocess, sys, tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INSTALL = os.path.join(ROOT, "scripts", "install.py")
UPDATE = os.path.join(ROOT, "scripts", "update.py")

BASE_BODY = "line1\nline2\nline3\nline4\nline5\n"


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t"] + list(args),
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout


def write(repo, rel, content):
    p = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(content)


def main():
    failures = []

    def check(label, cond, detail=""):
        print(f"  {'PASS' if cond else 'FAIL'}  {label}")
        if not cond:
            failures.append(f"{label} {detail}")

    with tempfile.TemporaryDirectory() as tmp:
        source = os.path.join(tmp, "source")
        target = os.path.join(tmp, "target")
        os.makedirs(source)
        os.makedirs(target)

        # commit A — the install-time state
        git(source, "init", "-q")
        for name in "abcd":
            write(source, f"templates/{name}.md", BASE_BODY)
        git(source, "add", "-A")
        git(source, "commit", "-qm", "A")

        plan = {"source": source, "target": target, "skills": [], "profiles": [], "hook": False,
                "templates": {f"docs/{n}.md": f"templates/{n}.md" for n in "abcd"}}
        plan_path = os.path.join(tmp, "plan.json")
        with open(plan_path, "w") as f:
            json.dump(plan, f)
        r = subprocess.run([sys.executable, INSTALL, "--plan", plan_path], capture_output=True, text=True)
        check("install into target succeeded", r.returncode == 0, r.stderr)

        # local adaptations: b compatible (edit line5), c overlapping (edit line1 — upstream edits line1 too)
        write(target, "docs/b.md", BASE_BODY.replace("line5", "line5-LOCAL"))
        write(target, "docs/c.md", BASE_BODY.replace("line1", "line1-LOCAL"))

        # commit B — upstream evolves: a line3, b line1, c line1 (collides with local), d removed
        write(source, "templates/a.md", BASE_BODY.replace("line3", "line3-UPSTREAM"))
        write(source, "templates/b.md", BASE_BODY.replace("line1", "line1-UPSTREAM"))
        write(source, "templates/c.md", BASE_BODY.replace("line1", "line1-UPSTREAM"))
        git(source, "rm", "-q", "templates/d.md")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "B")

        r = subprocess.run([sys.executable, UPDATE, "--target", target], capture_output=True, text=True)
        check("update exits 2 (completed WITH conflicts)", r.returncode == 2, r.stderr)
        report = json.loads(r.stdout)

        check("untouched file fast-forwarded", "docs/a.md" in report["updated"])
        with open(os.path.join(target, "docs/a.md")) as f:
            check("fast-forward took upstream content", "line3-UPSTREAM" in f.read())

        check("adapted file cleanly merged", "docs/b.md" in report["merged"])
        with open(os.path.join(target, "docs/b.md")) as f:
            b = f.read()
        check("merge kept BOTH local and upstream changes",
              "line5-LOCAL" in b and "line1-UPSTREAM" in b)

        check("overlapping edit conflicts", "docs/c.md" in report["conflict"])
        with open(os.path.join(target, "docs/c.md")) as f:
            c = f.read()
        check("conflict markers written for the human", "<<<<<<<" in c and ">>>>>>>" in c)

        check("upstream removal kept locally + reported",
              "docs/d.md" in report["removed_upstream"]
              and os.path.isfile(os.path.join(target, "docs/d.md")))

        with open(os.path.join(target, ".claude/goodbehavior/manifest.json")) as f:
            manifest = json.load(f)
        new_commit = git(source, "rev-parse", "HEAD").strip()
        check("manifest advanced to new commit", manifest["sourceCommit"] == new_commit)
        check("manifest updatedAt stamped", bool(manifest.get("updatedAt")))

        r2 = subprocess.run([sys.executable, UPDATE, "--target", target], capture_output=True, text=True)
        report2 = json.loads(r2.stdout)
        check("re-run reports already up to date",
              r2.returncode == 0 and report2["status"] == "already up to date")

        # a cleanly merged file keeps its local edits on the NEXT update too, even when upstream didn't change it
        # (regression: a recorded merged sha256 made the next run fast-forward the template over local edits)
        write(source, "templates/z.md", "unrelated\n")
        git(source, "add", "-A")
        git(source, "commit", "-qm", "unrelated")
        r_next = subprocess.run([sys.executable, UPDATE, "--target", target], capture_output=True, text=True)
        with open(os.path.join(target, "docs/b.md")) as f:
            b2 = f.read()
        check("merged file kept its local edits on the next update", "line5-LOCAL" in b2 and "line1-UPSTREAM" in b2,
              r_next.stdout[:200])
        check("merged file not reported as fast-forwarded", "docs/b.md" not in json.loads(r_next.stdout).get("updated", []))

        # a manifest that names the source as ~/... (portable, no machine-local path) still resolves
        mpath = os.path.join(target, ".claude/goodbehavior/manifest.json")
        with open(mpath) as f:
            m = json.load(f)
        stamped = m["updatedAt"]
        m["source"] = "~/source"
        with open(mpath, "w") as f:
            json.dump(m, f)
        write(source, "templates/a.md", BASE_BODY.replace("line4", "line4-C"))
        git(source, "commit", "-qam", "C")
        home = dict(os.environ, HOME=tmp)
        r3 = subprocess.run([sys.executable, UPDATE, "--target", target], capture_output=True, text=True, env=home)
        check("~ in manifest source is expanded", r3.returncode in (0, 2) and "not a git repo" not in r3.stdout,
              r3.stdout[:200])

        # re-running install (to add files) keeps the update stamp
        plan["templates"].pop("docs/d.md")  # removed upstream in commit B
        with open(plan_path, "w") as f:
            json.dump(plan, f)
        r4 = subprocess.run([sys.executable, INSTALL, "--plan", plan_path], capture_output=True, text=True)
        with open(mpath) as f:
            after = json.load(f)
        check("install keeps manifest updatedAt", r4.returncode == 0 and bool(after.get("updatedAt")),
              f"rc={r4.returncode} updatedAt={after.get('updatedAt')} r3={r3.stdout[:120]} err={r4.stderr[:200]}")

    # Claude-only -> Antigravity migration path via update.py --target ... --source ...
    with tempfile.TemporaryDirectory() as tmp:
        old_source = os.path.join(tmp, "claude-goodbehavior")
        agy_source = os.path.join(tmp, "antigravity-goodbehavior")
        target = os.path.join(tmp, "claude-target")
        os.makedirs(old_source)
        os.makedirs(agy_source)
        os.makedirs(target)

        # Commit 1 in shared git history (old Claude-only GoodBehavior)
        git(old_source, "init", "-q")
        write(old_source, ".claude/skills/verify-goodbehavior/SKILL.md", "verify v1\nline2\n")
        write(old_source, ".claude/hooks/done-gate.py", "#!/usr/bin/env python3\n# v1\n")
        git(old_source, "add", "-A")
        git(old_source, "commit", "-qm", "claude v1")

        plan_path = os.path.join(tmp, "claude-plan.json")
        with open(plan_path, "w") as f:
            json.dump({"source": old_source, "target": target, "skills": ["verify-goodbehavior"],
                       "profiles": [], "hook": True, "harnesses": ["claude"], "templates": {}}, f)
        r_old = subprocess.run([sys.executable, INSTALL, "--plan", plan_path], capture_output=True, text=True)
        check("migration: old Claude-only install succeeded", r_old.returncode == 0, r_old.stderr)
        write(target, "CLAUDE.md", "# Project principles\n")
        # Simulate old Claude manifest (no harnesses field) and a local adaptation in verify-goodbehavior
        mpath = os.path.join(target, ".claude/goodbehavior/manifest.json")
        with open(mpath) as f:
            m_old = json.load(f)
        m_old.pop("harnesses", None)
        with open(mpath, "w") as f:
            json.dump(m_old, f)
        write(target, ".claude/skills/verify-goodbehavior/SKILL.md", "verify v1\nline2\nlocal-note\n")
        with open(os.path.join(target, ".claude/settings.json")) as f:
            settings_before = f.read()

        # Clone old_source to agy_source and add Antigravity support commit
        subprocess.run(["git", "clone", "-q", old_source, agy_source], check=True)
        write(agy_source, ".agents/skills.json", '{\n  "entries": [{"path": ".claude/skills"}]\n}\n')
        write(agy_source, ".agents/hooks.json", '{"goodbehavior-done-gate": {"Stop": []}}\n')
        write(agy_source, ".claude/hooks/done-gate.py", "#!/usr/bin/env python3\n# v2 agy\n")
        write(agy_source, ".claude/skills/verify-goodbehavior/SKILL.md", "verify v2\nline2\n")
        git(agy_source, "add", "-A")
        git(agy_source, "commit", "-qm", "antigravity v2")

        r_up = subprocess.run([sys.executable, UPDATE, "--target", target, "--source", agy_source],
                              capture_output=True, text=True)
        check("migration: update exits 0", r_up.returncode == 0, r_up.stderr or r_up.stdout)
        rep = json.loads(r_up.stdout)
        check("migration: local skill adaptation merged", ".claude/skills/verify-goodbehavior/SKILL.md" in rep["merged"])
        with open(os.path.join(target, ".claude/skills/verify-goodbehavior/SKILL.md")) as f:
            merged_skill = f.read()
        check("migration: merged skill kept upstream + local", "verify v2" in merged_skill and "local-note" in merged_skill)
        check("migration: untouched hook fast-forwarded", ".claude/hooks/done-gate.py" in rep["updated"])
        check("migration: created .agents/skills.json + .agents/hooks.json",
              os.path.isfile(os.path.join(target, ".agents/skills.json"))
              and os.path.isfile(os.path.join(target, ".agents/hooks.json")))
        check("migration: reports missing AGENTS.md bridge",
              rep.get("antigravity", {}).get("agents_md") == "missing")
        with open(os.path.join(target, ".claude/settings.json")) as f:
            check("migration: .claude/settings.json left untouched", f.read() == settings_before)
        with open(mpath) as f:
            m_new = json.load(f)
        check("migration: manifest source updated and antigravity added to harnesses",
              m_new["source"] == os.path.abspath(agy_source) and "antigravity" in m_new.get("harnesses", []))

        # Re-run is idempotent and does not duplicate entries
        r_up2 = subprocess.run([sys.executable, UPDATE, "--target", target], capture_output=True, text=True)
        rep2 = json.loads(r_up2.stdout)
        check("migration: re-run is already up to date", r_up2.returncode == 0 and rep2["status"] == "already up to date")
        with open(os.path.join(target, ".agents/hooks.json")) as f:
            hooks_cfg = json.load(f)
        check("migration: re-run did not duplicate Stop hook",
              len(hooks_cfg["goodbehavior-done-gate"]["Stop"]) == 1)

    print(f"test_update: {'FAILED: ' + '; '.join(failures) if failures else 'all passed'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

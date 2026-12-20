#!/usr/bin/env python3
"""bench-mentor in a pull request: find the changed Harbor tasks, check them, and write a short comment.

    python3 bench_mentor_ci.py changed --base <sha>                       > changed.json
    python3 bench_mentor_ci.py check   --changed changed.json --stage 1 --out bm-out
    python3 bench_mentor_ci.py comment --out bm-out --pr <number> --stage 1

It uses only the Python standard library, and runs `bench-mentor` from PATH. Copy it into the repository, for
example to `.github/bench-mentor/`, next to the workflows in `workflows/`.

`check` exits 1 when a group of tasks is BLOCKED and 2 when bench-mentor could not run, like `bench-mentor` itself.
The text of the comment comes from task files in the pull request, so `comment` escapes it: no HTML, no mentions.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

MARKER = "<!-- bench-mentor -->"
STAGE_2_LABEL = "bench-mentor:stage-2"
MAX_COMMENT = 60_000  # GitHub allows 65,536 characters in a comment
MAX_FINDINGS = 30  # in each group; the full report is in the run's artifact
VERDICT_ORDER = ("BLOCKED", "NEEDS_WORK", "READY")
# Folders of the runner that must not appear in a comment: the checkout, and the runner's home. Set by `comment`.
HIDE: list[str] = []


def changed_files(base: str, root: Path) -> list[str]:
    """Files that the pull request adds, changes or deletes, relative to the repository root."""
    out = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "--no-renames", base, "HEAD"],
                         check=True, capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if line]


def task_dir(path: str, root: Path) -> Path | None:
    """The nearest folder of `path` that has a task.toml, or None. A deleted file still has its folder's task.toml
    when only that file was deleted; a deleted task has none, and is not checked."""
    p = (root / path).parent
    while p != root and root in p.parents:
        if (p / "task.toml").is_file():
            return p
        p = p.parent
    return None


def group(files: list[str], root: Path) -> list[dict]:
    """The changed tasks, grouped by the folder that holds them: bench-mentor checks each group as one suite, with
    --task, so the suite-wide checks (for example SPLIT-002 and ENV-003) see the other tasks of that folder."""
    by_suite: dict[Path, set[str]] = {}
    for f in files:
        t = task_dir(f, root)
        if t is not None:
            by_suite.setdefault(t.parent, set()).add(t.name)
    return [{"suite": str(s.relative_to(root)), "tasks": sorted(ts)} for s, ts in sorted(by_suite.items())]


def cmd_changed(args) -> int:
    root = Path(args.root).resolve()
    json.dump(group(changed_files(args.base, root), root), sys.stdout, indent=2)
    print()
    return 0


def _safe_name(suite: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", suite).strip("_") or "suite"


def cmd_check(args) -> int:
    groups = json.loads(Path(args.changed).read_text())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    worst = 0
    for g in groups:
        report = out / f"{_safe_name(g['suite'])}.json"
        cmd = ["bench-mentor", "check" if args.stage == 1 else "run", g["suite"], "--task", ",".join(g["tasks"]),
               "--format", "json", "--out", str(report)]
        if args.stage == 2:
            cmd += ["--env", args.env, "--concurrency", str(args.concurrency)]
        print("+", " ".join(cmd), flush=True)
        code = subprocess.run(cmd, check=False).returncode
        if code not in (0, 1) or not report.is_file():
            (out / f"{_safe_name(g['suite'])}.error").write_text(f"bench-mentor exited with {code}\n")
            code = 2
        worst = max(worst, code)
    return worst


def _text(s: object, limit: int = 300) -> str:
    """Text from the pull request's files, safe in a comment: no HTML, no mentions, no line breaks, no table cells."""
    s = re.sub(r"\s+", " ", str(s)).strip()
    for folder in HIDE:
        s = s.replace(folder.rstrip("/") + "/", "").replace(folder.rstrip("/"), ".")
    s = s.replace("<", "&lt;").replace(">", "&gt;").replace("|", "\\|").replace("@", "@\u200b")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _code(s: object) -> str:
    return "`" + _text(s, 120).replace("`", "'") + "`"


# What each quality-bar check found, in words for a contributor who does not know bench-mentor. The report gives the
# reason ("why") and the fix for each check; a check that is not here uses its rule.
PLAIN = {
    "STRUCT-001": "A file that every task needs is missing.",
    "STRUCT-002": "The task has no reference solution (solution/solve.sh).",
    "STRUCT-003": "A script does not start with a line such as #!/bin/bash.",
    "ENV-001": "task.toml uses a variable that is not set and has no default.",
    "ENV-002": "The task uses an image that cannot be found.",
    "ENV-003": "Two runs of the task cannot run at the same time: they would use the same network, name or port.",
    "CONFIG-001": "Harbor cannot read task.toml.",
    "CONFIG-002": "task.toml sets no time limit for the agent.",
    "CONFIG-003": "task.toml sets no time limit for the grader.",
    "CONFIG-004": "task.toml does not set the CPUs and memory of the task.",
    "CONFIG-005": "Two tasks have the same name.",
    "NET-001": "The grader can use the internet.",
    "NET-002": "The agent can use the internet while it works.",
    "ISOLATE-001": "The grader runs code from the agent's work folder.",
    "NET-003": "The grader installs or downloads something each time it runs.",
    "NET-004": "task.toml uses the old allow_internet field.",
    "PIN-001": "A base image can change, because it is not pinned to an exact version.",
    "PIN-002": "A Python package can change, because it has no exact version.",
    "LEAK-001": "The Dockerfile copies the tests or the solution into the agent's image.",
    "LEAK-003": "A file that the agent can read is a copy of a test or solution file.",
    "DATA-001": "A data file is a Git LFS pointer, not the data.",
    "DATA-002": "The Dockerfile copies a file that is not in environment/.",
    "DATA-004": "A hidden test table holds the same rows as a table that the agent gets, with new IDs.",
    "DATA-005": "Some classes in the hidden labels have too few rows to grade well.",
    "PROMPT-001": "The instruction has a template placeholder that is not filled in.",
    "SPLIT-001": "The task does not say whether it is public or private.",
    "SPLIT-002": "A private task has a file that is also in a public release.",
    "TIME-001": "The instruction uses a relative date, such as \"last week\", with no reference date.",
    "TIME-002": "The task's code reads the clock, so its result can change from day to day.",
    "SCHEMA-001": "A tool definition uses a name or keyword that some model APIs refuse.",
    "SCHEMA-002": "One request offers more tools than the limit.",
    "TOK-001": "The instruction is longer than recommended.",
    "TOK-002": "The instruction is longer than the limit.",
    "BUILD-001": "The task's environment does not build or start.",
    "ORACLE-001": "The reference solution stops with an error.",
    "ORACLE-002": "The reference solution does not get full marks.",
    "NOP-001": "The grader gives marks to an agent that does nothing.",
    "NOP-002": "The grader stops with an error when the agent does nothing.",
    "REWARD-001": "The grader gives a score that is not between 0 and 1.",
    "VERIFY-001": "Grading the reference solution takes longer than the grader's time limit.",
    "VERIFY-002": "Grading the reference solution uses most of the grader's time limit.",
    "AGENT-001": "The reference solution uses most of the agent's time limit.",
    "LEAK-002": "The agent can find test files, solution files or the answer in its environment.",
    "DATA-003": "A data file in the running task is a Git LFS pointer, not the data.",
    "GRADE-001": "The grader accepts a wrong answer from grader_cases/fail/.",
    "GRADE-002": "The grader refuses a correct answer from grader_cases/pass/.",
    "GRADER-001": "The grader still gives full marks when the numbers in the answer are changed.",
    "GRADER-002": "The grader gives full marks when each series of numbers is replaced by its average.",
    "STABLE-001": "The reference solution does not get full marks on every repeat.",
    "STABLE-002": "An agent that does nothing gets marks on some repeats.",
    "STABLE-003": "Some runs failed because of the machine when several ran at the same time.",
    "STABLE-004": "The reference solution's run time changes a lot between repeats.",
}


def _problems(reports: list[tuple[str, dict]], blocking: bool) -> list[dict]:
    """The failed checks of all groups, one item per check, with the tasks that fail it."""
    items: dict[str, dict] = {}
    for _, r in reports:
        catalog = r.get("checks", {})
        for f in r.get("findings", []):
            if f.get("status") not in ("fail", "error") or (f.get("severity") == "block") != blocking:
                continue
            cid = f.get("check_id", "")
            spec = catalog.get(cid, {})
            it = items.setdefault(cid, {"check": cid, "headline": PLAIN.get(cid) or f"Not true: {spec.get('rule', cid)}",
                                        "why": spec.get("why", ""), "fix": f.get("fix") or spec.get("fix", ""),
                                        "tasks": [], "example": f.get("message", "")})
            it["tasks"].append(f.get("task") or "(all tasks)")
    return sorted(items.values(), key=lambda i: (-len(i["tasks"]), i["check"]))


def _on(tasks: list[str]) -> str:
    shown = ", ".join(_code(t) for t in sorted(set(tasks))[:8])
    return shown + (f" and {len(set(tasks)) - 8} more" if len(set(tasks)) > 8 else "")


def render(reports: list[tuple[str, dict]], errors: list[str], stage: int) -> str:
    lines = [MARKER, "## bench-mentor checked the tasks in this pull request", ""]
    if not reports and not errors:
        lines += ["This pull request changes no Harbor task (no folder with a `task.toml`), so there is nothing to check."]
        return "\n".join(lines) + "\n"
    tasks = {t: v for _, r in reports for t, v in r.get("tasks", {}).items() if t != "(suite)"}
    blocked = sorted(t for t, v in tasks.items() if v.get("status") == "blocked")
    blocks, others = _problems(reports, True), _problems(reports, False)
    not_run = sum(r.get("summary", {}).get("not_evaluated_block", 0) for _, r in reports)

    if errors:
        lines.append("**bench-mentor could not check some of the tasks.** A maintainer can read the job log to see why.")
    elif blocked:
        lines.append(f"**{len(blocked)} of {_n(len(tasks), 'changed task')} {'has' if len(blocked) == 1 else 'have'} "
                     "a problem that must be fixed before this pull request can merge.**")
    elif stage == 1 and not_run:
        lines.append("**No problem that blocks the merge was found in the task files.** Some checks still need the "
                     "tasks to be built and run (see below).")
    else:
        lines.append("**No problem that blocks the merge was found.**")
    lines.append("")
    what = ("It read the task files." if stage == 1 else
            "It read the task files, then built each task and ran its reference solution, an agent that does nothing, "
            "and the wrong answers in grader_cases/.")
    lines += [("bench-mentor looks for tasks that cannot run, graders that give wrong marks, and answers that the agent "
               f"can see. {what}"), ""]

    if blocks:
        lines += ["### Must fix", ""]
        for i, it in enumerate(blocks[:MAX_FINDINGS], 1):
            lines.append(f"{i}. **{_text(it['headline'])}** On {_on(it['tasks'])}.")
            if it["why"]:
                lines.append(f"   - Why it matters: {_text(it['why'], 400)}")
            if it["fix"]:
                lines.append(f"   - How to fix it: {_text(it['fix'], 400)}")
            lines.append(f"   - <sub>{_text(it['check'])}: {_text(it['example'], 200)}</sub>")
        lines.append("")
    if others:
        lines += ["### Suggestions", "", (f"<details><summary>{_n(len(others), 'suggestion')}. They do not block the "
                                          "merge, but they make the task more reliable.</summary>"), ""]
        for it in others[:MAX_FINDINGS]:
            lines.append(f"- **{_text(it['headline'])}** On {_on(it['tasks'])}. How to fix it: {_text(it['fix'], 300)} "
                         f"<sub>{_text(it['check'])}</sub>")
        lines += ["", "</details>", ""]
    if len(blocks) > MAX_FINDINGS or len(others) > MAX_FINDINGS:
        lines += ["Some problems are not shown here. The full report is in this run's artifact.", ""]

    lines += ["### What happens next", ""]
    if blocks:
        lines.append("- Fix the problems under **Must fix**, then push. The checks run again on each push.")
    if stage == 1 and not errors:
        lines.append(f"- The deeper checks build each task and run it. A maintainer starts them by adding the label "
                     f"`{STAGE_2_LABEL}`.")
    lines += ["- A maintainer reviews the pull request. This comment is not an approval.", ""]

    lines += ["<details><summary>Details for maintainers</summary>", "",
              "| Task | Status | Failed checks |", "|:--|:--|:--|"]
    for t, v in sorted(tasks.items()):
        lines.append(f"| {_code(t)} | {_text(v.get('status'))} | {', '.join(_code(c) for c in v.get('fail', [])) or '—'} |")
    lines.append("")
    for suite, r in reports:
        s = r.get("summary", {})
        lines.append(f"- {_code(suite)}: verdict `{_text(r.get('verdict'))}`, {_n(s.get('block_fail', 0), 'blocking failure')}, "
                     f"{_n(s.get('warn_fail', 0), 'warning')}, {_n(s.get('not_evaluated_block', 0), 'blocking check')} not run.")
    for name in errors:
        lines.append(f"- {_code(name)}: bench-mentor could not run. See the job log.")
    lines += ["", "</details>"]
    body = "\n".join(lines) + "\n"
    if len(body) > MAX_COMMENT:
        body = body[: MAX_COMMENT - 200] + "\n\n…The comment is cut short. The full reports are in the run's artifact.\n"
    return body


def cmd_comment(args) -> int:
    out = Path(args.out)
    reports = [(json.loads(p.read_text()).get("suite", {}).get("path", p.stem), json.loads(p.read_text()))
               for p in sorted(out.glob("*.json"))]
    root = Path.cwd().resolve()
    HIDE[:] = sorted({str(root), os.environ.get("GITHUB_WORKSPACE", ""), str(Path.home())} - {""}, key=len, reverse=True)
    reports = [(_relative(path, root), r) for path, r in reports]
    errors = [p.stem for p in sorted(out.glob("*.error"))]
    (out / "comment.md").write_text(render(reports, errors, args.stage))
    (out / "pr.txt").write_text(f"{int(args.pr)}\n")
    return 0


def _relative(path: str, root: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(root))
    except ValueError:
        return Path(path).name


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("changed", help="List the changed tasks as JSON, grouped by folder")
    c.add_argument("--base", required=True, help="The base commit of the pull request")
    c.add_argument("--root", default=".", help="The repository root (default: the current folder)")
    k = sub.add_parser("check", help="Run bench-mentor on each group of changed tasks")
    k.add_argument("--changed", required=True)
    k.add_argument("--stage", type=int, choices=(1, 2), default=1)
    k.add_argument("--out", required=True)
    k.add_argument("--env", default="podman")
    k.add_argument("--concurrency", type=int, default=8)
    m = sub.add_parser("comment", help="Write comment.md and pr.txt from the reports")
    m.add_argument("--out", required=True)
    m.add_argument("--pr", required=True, type=int)
    m.add_argument("--stage", type=int, choices=(1, 2), default=1)
    args = ap.parse_args(argv)
    return {"changed": cmd_changed, "check": cmd_check, "comment": cmd_comment}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

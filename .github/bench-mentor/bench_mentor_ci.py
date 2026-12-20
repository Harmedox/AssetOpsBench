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


def render(reports: list[tuple[str, dict]], errors: list[str], stage: int) -> str:
    verdicts = [r.get("verdict", "BLOCKED") for _, r in reports] + ["BLOCKED"] * len(errors)
    lines = [MARKER, "## bench-mentor", ""]
    if not reports and not errors:
        lines += ["This pull request changes no Harbor task (no folder with a `task.toml`). Nothing to check."]
        return "\n".join(lines) + "\n"
    verdict = min(verdicts, key=VERDICT_ORDER.index)
    ran = "stage 1 (static checks)" if stage == 1 else "stages 1 and 2 (static checks, then the oracle and no-op agents)"
    lines += [f"**Quality: `{verdict}`**, from {ran} on the tasks that this pull request changes.", ""]
    for name in errors:
        lines += [f"- {_code(name)}: bench-mentor could not check these tasks. See the job log.", ""]
    for suite, r in reports:
        s = r.get("summary", {})
        tasks = {t: v for t, v in r.get("tasks", {}).items() if t != "(suite)"}
        lines += [f"### {_code(suite)}: `{r.get('verdict')}`", "",
                  (f"{_n(s.get('block_fail', 0), 'blocking failure')}, {_n(s.get('warn_fail', 0), 'warning')}, "
                  f"{_n(s.get('not_evaluated_block', 0), 'blocking check')} not run."), "",
                  "| Task | Status | Failed checks |", "|:--|:--|:--|"]
        for t, v in sorted(tasks.items()):
            failed = ", ".join(_code(c) for c in v.get("fail", [])) or "—"
            lines.append(f"| {_code(t)} | {_text(v.get('status'))} | {failed} |")
        lines.append("")
        fails = [f for f in r.get("findings", []) if f.get("status") in ("fail", "error")]
        fails.sort(key=lambda f: (f.get("severity") != "block", f.get("check_id", ""), f.get("task", "")))
        blocks = [f for f in fails if f.get("severity") == "block"]
        others = [f for f in fails if f.get("severity") != "block"]
        for f in blocks[:MAX_FINDINGS]:
            lines += [f"- **{_code(f.get('check_id'))} blocks {_code(f.get('task', '(suite)'))}**: {_text(f.get('message'))}"]
            if f.get("fix"):
                lines.append(f"  Fix: {_text(f.get('fix'))}")
        if others:
            lines += ["", f"<details><summary>{_n(len(others), 'warning')} and other findings</summary>", ""]
            for f in others[:MAX_FINDINGS]:
                lines.append(f"- {_code(f.get('check_id'))} ({_text(f.get('severity'))}) on "
                             f"{_code(f.get('task', '(suite)'))}: {_text(f.get('message'))}")
            lines += ["", "</details>"]
        if len(fails) > MAX_FINDINGS:
            more = len(fails) - MAX_FINDINGS
            lines.append(f"\n{_n(more, 'more finding')} {'is' if more == 1 else 'are'} in the report in this run's artifact.")
        lines.append("")
    if stage == 1:
        lines += [(f"A maintainer can add the label `{STAGE_2_LABEL}` to run stage 2: it builds each task and runs "
                  "its solution and a no-op agent. A warning is a recommendation; only blocking failures stop a task."), ""]
    lines += [("<sub>bench-mentor checks the tasks against one quality bar. Its result is not an approval: a "
              "maintainer reviews the pull request.</sub>")]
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

#!/usr/bin/env python3
"""Copy the agent harness into another project.

    python3 install.py ../my-project
    python3 install.py ../my-project --with data-engineer,ml-engineer
    python3 install.py ../my-project --dry-run

Why a script and not "copy the folder": a project should get only the roles it
uses (every agent and skill file is listed in every Claude Code session there),
none of this repo's run-time files, and never lose a file of its own. So it
checks for conflicts first. If any file it would write already exists, it lists
them and changes nothing.

It does not touch .claude/settings.json: registering the hooks is the person's
step when arming (harness/README.md, "Arming"). It only adds lines to
.gitignore. Standard library only; works with Python 3.8+, although the harness
itself needs 3.11+.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional

SOURCE = Path(__file__).resolve().parent

#: Each role's own skill; None when its agent file is the whole guide.
CORE_ROLES: Dict[str, Optional[str]] = {
    "harness-manager": "harness-manager",
    "planner": "planning",
    "builder": None,
    "tester": "harness-testing",
    "critic": None,
    "governance": "governance",
}
OPTIONAL_ROLES: Dict[str, Optional[str]] = {
    "ops-engineer": "operations",
    "data-engineer": "data-engineering",
    "data-scientist": "data-analysis",
    "ml-engineer": "ml-engineering",
    "dataviz-engineer": "dataviz-reporting",
}
SHARED_SKILLS = ["harness-job"]
HOOKS = ["harness_guard.py", "commit_gate.py"]

#: What a run leaves behind in harness/: never part of a new project.
RUNTIME = [
    "harness/logs/", "harness/board/changes/", "harness/board/dispatch",
    "harness/board/last-run.txt", "harness/board/notifications.md",
    "harness/board/manager-log.md", "harness/board/HUMAN.md", "harness/ledger.jsonl",
]

IGNORE_MARK = "# agent harness: run-time files"
IGNORE_BLOCK = f"""{IGNORE_MARK}
harness/logs/
harness/board/dispatch
harness/board/last-run.txt
.claude/state/
"""


def is_runtime(rel: str) -> bool:
    return "__pycache__" in rel or any(rel == r or (r.endswith("/") and rel.startswith(r)) for r in RUNTIME)


def files_to_copy(roles: List[str]) -> List[str]:
    """Repo-relative paths, in a stable order."""
    skills = SHARED_SKILLS + [s for s in ({**CORE_ROLES, **OPTIONAL_ROLES}[r] for r in roles) if s]
    folders = ["harness"] + [f".claude/skills/{s}" for s in skills]
    paths = [f".claude/hooks/{h}" for h in HOOKS] + [f".claude/agents/{r}.md" for r in roles]
    for folder in folders:
        paths += [p.relative_to(SOURCE).as_posix() for p in (SOURCE / folder).rglob("*") if p.is_file()]
    return sorted(p for p in set(paths) if not is_runtime(p))


def configure(text: str, name: str, roles: List[str]) -> str:
    """Fill in the project's name and team; everything else stays for the person."""
    quoted = json.dumps(name, ensure_ascii=False)
    team = "roles = [" + ", ".join(json.dumps(r) for r in roles) + "]"
    text, named = re.subn(r"^name = .*$", lambda _: f"name = {quoted}", text, count=1, flags=re.M)
    text, teamed = re.subn(r"^roles = \[[^\]]*\]", lambda _: team, text, count=1, flags=re.M)
    if not (named and teamed):
        raise ValueError("harness/project.toml has no `name` or no `roles` line to fill in")
    return text


def parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Copy the agent harness into another project.")
    parser.add_argument("target", type=Path, help="the project's folder (it must exist)")
    parser.add_argument("--name", help="the project's name (default: the folder's name)")
    parser.add_argument("--with", dest="extra", default="", metavar="ROLE[,ROLE]",
                        help="optional roles to add: " + ", ".join(OPTIONAL_ROLES))
    parser.add_argument("--dry-run", action="store_true", help="show what would be copied; change nothing")
    args = parser.parse_args(argv)
    args.extra = [r.strip() for r in args.extra.split(",") if r.strip()]
    unknown = sorted(set(args.extra) - set(OPTIONAL_ROLES))
    if unknown:
        parser.error(f"unknown optional role: {', '.join(unknown)} (choose from {', '.join(OPTIONAL_ROLES)})")
    return args


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    target = args.target.expanduser().resolve()
    if not target.is_dir():
        print(f"not a folder: {target}", file=sys.stderr)
        return 1
    if target == SOURCE or SOURCE in target.parents:
        print("choose a project outside the harness's own repo", file=sys.stderr)
        return 1

    # In this file's order, without repeats, whatever order --with used.
    roles = list(CORE_ROLES) + [r for r in OPTIONAL_ROLES if r in args.extra]
    paths = files_to_copy(roles)
    conflicts = [p for p in paths if (target / p).exists() or (target / p).is_symlink()]
    if conflicts:
        print("these files already exist there, so nothing was changed:", file=sys.stderr)
        for p in conflicts:
            print(f"  {p}", file=sys.stderr)
        return 1
    if args.dry_run:
        print("\n".join(paths))
        print(f"\n{len(paths)} files would be copied to {target}; team: {', '.join(roles)}")
        return 0

    name = args.name or target.name
    project = configure((SOURCE / "harness/project.toml").read_text(encoding="utf-8"), name, roles)
    for p in paths:
        dest = target / p
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / p, dest)   # copy2 keeps run_harness.sh executable
    (target / "harness/project.toml").write_text(project, encoding="utf-8")

    ignore = target / ".gitignore"
    current = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    if IGNORE_MARK not in current:
        gap = "" if not current else ("\n" if current.endswith("\n") else "\n\n")
        with ignore.open("a", encoding="utf-8") as f:
            f.write(gap + IGNORE_BLOCK)

    print(f"copied {len(paths)} files to {target}; team: {', '.join(roles)}")
    print("next:")
    print("  1. fill in harness/project.toml (commands) and harness/objective.yaml")
    print("  2. set your folders in harness/governance/permissions.toml")
    print("  3. python3 harness/tools/harness_ctl.py validate")
    print('  4. follow "Arming" in harness/README.md')
    if (target / ".claude/settings.json").exists():
        print("note: .claude/settings.json was not changed; merge in harness/settings.example.json when arming")
    return 0


if __name__ == "__main__":
    sys.exit(main())

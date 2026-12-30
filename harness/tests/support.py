"""Shared set-up for the harness's own tests.

Each test works on a temporary copy of harness/ and .claude/, so nothing here
can change the real board, logs or commit-gate record. The copy keeps this
project's real policy files, and the tests take their cases from them. A
passing run therefore says something about this project's configuration, not
only about the code. If the project is not configured yet, the copy gets a
stand-in test command and no placeholders.

Standard library only, like the code under test: the tests must run in a
project that has no Python environment. Needs Python 3.11+ (tomllib).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]


class HarnessCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        skip = shutil.ignore_patterns("logs", "state", "worktrees", "__pycache__", "settings*.json")
        for folder in ("harness", ".claude"):
            shutil.copytree(REPO / folder, self.root / folder, ignore=skip)
        for name in ("project.toml", "objective.yaml"):
            path = self.root / "harness" / name
            path.write_text(path.read_text(encoding="utf-8").replace("CHANGE-ME", "example"), encoding="utf-8")
        if not self.toml("harness/project.toml")["commands"]["test"]:
            self.set_command("test", "git --version")
        self.project = self.toml("harness/project.toml")
        self.policy = self.toml("harness/governance/permissions.toml")
        self.team: list[str] = self.project["team"]["roles"]

    # ---------------------------------------------------------------- files

    def toml(self, rel: str) -> dict[str, Any]:
        with open(self.root / rel, "rb") as f:
            return tomllib.load(f)

    def sub(self, rel: str, pattern: str, new: str) -> None:
        """Replace exactly one regex match in a file, or fail the test."""
        path = self.root / rel
        text, n = re.subn(pattern, lambda _: new, path.read_text(encoding="utf-8"), count=1, flags=re.M)
        self.assertEqual(n, 1, f"{pattern!r} not found in {rel}")
        path.write_text(text, encoding="utf-8")

    def set_command(self, name: str, command: str) -> None:
        # The value may hold escaped quotes, and a comment may follow it.
        self.sub("harness/project.toml", rf'^{name} = "(?:[^"\\]|\\.)*"', f"{name} = {json.dumps(command)}")

    def set_team(self, roles: list[str]) -> None:
        self.sub("harness/project.toml", r"^roles = \[[^\]]*\]", f"roles = {json.dumps(roles)}")

    def events(self) -> list[dict[str, Any]]:
        path = self.root / "harness/logs/events.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    # ------------------------------------------------------------- programs

    def env(self, **extra: str) -> dict[str, str]:
        # Drop any harness variables: the driver itself may be running these tests.
        base = {k: v for k, v in os.environ.items() if not k.startswith("HARNESS_")}
        base.update(CLAUDE_PROJECT_DIR=str(self.root), PYTHONDONTWRITEBYTECODE="1", **extra)
        return base

    def ctl(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(self.root / "harness/tools/harness_ctl.py"), *args],
                              capture_output=True, text=True, cwd=self.root, env=self.env(), check=False)

    def hook(self, name: str, call: dict[str, Any], **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(self.root / ".claude/hooks" / name)],
                              input=json.dumps(call), capture_output=True, text=True,
                              cwd=self.root, env=self.env(**env), check=False)

    def guard(self, tool: str, role: str, job: str = "J-0001", **args: str) -> subprocess.CompletedProcess[str]:
        return self.hook("harness_guard.py", {"tool_name": tool, "tool_input": args},
                         HARNESS_ACTIVE="1", HARNESS_ROLE=role, HARNESS_JOB=job)

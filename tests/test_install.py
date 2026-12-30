"""install.py: an installed harness is complete, and installing never costs a file.

Run from the repo root: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(REPO))
import install  # noqa: E402


class InstallTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name).resolve() / "my-project"
        self.target.mkdir()

    def install(self, *args: str) -> int:
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.out):
            return install.main([str(self.target), *args])

    def files(self) -> set[str]:
        return {p.relative_to(self.target).as_posix() for p in self.target.rglob("*") if p.is_file()}

    def project(self) -> dict:
        with open(self.target / "harness/project.toml", "rb") as f:
            return tomllib.load(f)

    def python(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("HARNESS_")}
        return subprocess.run([sys.executable, *args], cwd=self.target, capture_output=True, text=True,
                              env={**env, "PYTHONDONTWRITEBYTECODE": "1"}, check=False)

    def test_core_install_has_only_the_core_team(self) -> None:
        self.assertEqual(self.install(), 0)
        agents = {p.stem for p in (self.target / ".claude/agents").glob("*.md")}
        self.assertEqual(agents, set(install.CORE_ROLES))
        skills = {p.name for p in (self.target / ".claude/skills").iterdir()}
        self.assertEqual(skills, {"harness-job", "harness-manager", "planning", "harness-testing", "governance"})
        self.assertEqual(self.project()["project"]["name"], "my-project")
        self.assertEqual(self.project()["team"]["roles"], list(install.CORE_ROLES))
        self.assertTrue(os.access(self.target / "harness/run_harness.sh", os.X_OK))
        self.assertFalse({"install.py", "README.md", "LICENSE", ".claude/settings.json"} & self.files())

    def test_only_the_persons_own_settings_are_left_to_fill_in(self) -> None:
        self.install()
        problems = self.python("harness/tools/harness_ctl.py", "validate").stdout.splitlines()
        self.assertEqual(problems, ["harness/objective.yaml: still has CHANGE-ME placeholders",
                                    "project.toml: commands.test is empty; the driver runs it after every job"])

    def test_every_team_is_complete_and_passes_the_harness_tests(self) -> None:
        self.assertEqual(self.install("--with", ",".join(reversed(install.OPTIONAL_ROLES)), "--name", 'Ñandú "x"'), 0)
        self.assertEqual(self.project()["project"]["name"], 'Ñandú "x"')
        self.assertEqual(self.project()["team"]["roles"], [*install.CORE_ROLES, *install.OPTIONAL_ROLES])
        result = self.python("-m", "unittest", "discover", "-s", "harness/tests")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_each_agent_names_the_skills_that_are_installed_with_it(self) -> None:
        for role, skill in {**install.CORE_ROLES, **install.OPTIONAL_ROLES}.items():
            with self.subTest(role=role):
                text = (REPO / f".claude/agents/{role}.md").read_text(encoding="utf-8")
                self.assertRegex(text, rf"(?m)^name: {role}$")
                loads = re.search(r"Load the .*?\.", text, re.S).group()
                self.assertIn(f"`{skill or 'harness-job'}`", loads)
                if skill:
                    body = (REPO / f".claude/skills/{skill}/SKILL.md").read_text(encoding="utf-8")
                    self.assertRegex(body, rf"(?m)^name: {skill}$")

    def test_a_conflict_changes_nothing(self) -> None:
        mine = self.target / ".claude/agents/planner.md"
        mine.parent.mkdir(parents=True)
        mine.write_text("mine", encoding="utf-8")
        self.assertEqual(self.install(), 1)
        self.assertIn(".claude/agents/planner.md", self.out.getvalue())
        self.assertEqual(self.files(), {".claude/agents/planner.md"})
        self.assertEqual(mine.read_text(encoding="utf-8"), "mine")

    def test_existing_settings_and_gitignore_are_kept(self) -> None:
        (self.target / ".claude").mkdir()
        (self.target / ".claude/settings.json").write_text('{"a": 1}', encoding="utf-8")
        (self.target / ".gitignore").write_text("node_modules", encoding="utf-8")   # no final newline
        self.assertEqual(self.install(), 0)
        self.assertEqual(json.loads((self.target / ".claude/settings.json").read_text()), {"a": 1})
        lines = (self.target / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "node_modules")
        self.assertIn("harness/logs/", lines)

    def test_a_dry_run_changes_nothing(self) -> None:
        self.assertEqual(self.install("--dry-run"), 0)
        self.assertEqual(self.files(), set())

    def test_bad_targets_and_roles(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(install.main([str(self.target / "missing")]), 1)
            self.assertEqual(install.main([str(REPO)]), 1)
            self.assertEqual(install.main([str(REPO / "harness")]), 1)
        with self.assertRaises(SystemExit):
            self.install("--with", "wizard")
        self.assertEqual(self.files(), set())

    def test_run_time_files_are_left_out(self) -> None:
        for path in ("harness/logs/x.json", "harness/board/changes/J-0001.diff", "harness/board/HUMAN.md",
                     "harness/ledger.jsonl", "harness/tests/__pycache__/x.pyc"):
            with self.subTest(path=path):
                self.assertTrue(install.is_runtime(path))
        self.assertFalse(install.is_runtime("harness/board/jobs.yaml"))


if __name__ == "__main__":
    unittest.main()

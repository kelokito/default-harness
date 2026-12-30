"""run_harness.sh end to end, in a throwaway git repo, with no model involved.

`claude`, the sandbox programs and systemd-run are small stand-ins placed first
on PATH. The stand-in for `claude` does what a manager or a worker would do to
the files. Everything else is real: the driver, harness_ctl.py and git. This
shows that a cycle is wired together correctly. It cannot show that real
sessions behave or that the real sandbox holds; the smoke test does that (the
harness-testing skill).
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import REPO, HarnessCase  # noqa: E402

CLAUDE = r'''
import json, os, pathlib, sys
role, job = os.environ["HARNESS_ROLE"], os.environ["HARNESS_JOB"]
board = pathlib.Path("harness/board")
with open(os.environ["STUB_CALLS"], "a") as f:
    f.write(json.dumps({"role": role, "armed": os.environ.get("HARNESS_ACTIVE"), "argv": sys.argv[1:]}) + "\n")
if role == "harness-manager":
    dispatch = os.environ["STUB_DISPATCH"]
    if dispatch:
        job = dispatch.split()[0]
        if os.environ.get("STUB_BRIEF", "1") == "1":
            (board / "briefs").mkdir(exist_ok=True)
            (board / "briefs" / (job + ".md")).write_text("# the manager's brief\n")
        (board / "dispatch").write_text(dispatch + "\n")
else:
    (board / "handoffs" / (job + ".md")).write_text(job + " " + role + " done\n")
print(json.dumps({"subtype": "success", "total_cost_usd": 0.01, "num_turns": 1}))
'''


@unittest.skipUnless(os.name == "posix" and shutil.which("bash") and shutil.which("git")
                     and shutil.which("timeout"), "needs bash, git and timeout")
class DriverTest(HarnessCase):
    def setUp(self) -> None:
        super().setUp()
        self.bin = self.root / ".stubs"
        self.bin.mkdir()
        (self.bin / "claude.py").write_text(CLAUDE, encoding="utf-8")
        python = shlex.quote(sys.executable)
        self.stub("python3", f'exec {python} "$@"')
        self.stub("claude", f'exec {python} {shlex.quote(str(self.bin / "claude.py"))} "$@"')
        self.stub("bwrap", "exit 0")
        self.stub("socat", "exit 0")
        # Skip systemd-run's own options, then run the command it would wrap.
        self.stub("systemd-run", 'while [ "$1" != timeout ]; do shift; done; exec "$@"')
        shutil.copy(REPO / "harness/settings.example.json", self.root / ".claude/settings.json")
        (self.root / ".gitignore").write_text(
            ".stubs/\nharness/logs/\nharness/board/dispatch\nharness/board/last-run.txt\n", encoding="utf-8")
        self.set_command("test", "git --version")
        self.set_command("status", "")
        self.sub("harness/project.toml", r"^requires = \[[^\]]*\]", "requires = []")
        (self.root / "harness/governance/notify.toml").write_text(
            '[channels.file]\nenabled = true\npath = "harness/board/notifications.md"\n'
            '[events]\ndefault = ["file"]\n', encoding="utf-8")
        self.git("init", "-q")
        self.git("checkout", "-q", "-b", self.project["driver"]["branch_prefix"] + "test")
        self.commit()

    def stub(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                              cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "setup")

    def drive(self, *args: str, dispatch: str = "", **env: str) -> subprocess.CompletedProcess[str]:
        full = self.env(STUB_DISPATCH=dispatch, STUB_CALLS=str(self.bin / "calls.jsonl"), **env)
        full["PATH"] = f"{self.bin}{os.pathsep}{full['PATH']}"
        return subprocess.run(["bash", "harness/run_harness.sh", *args], cwd=self.root, env=full,
                              capture_output=True, text=True, timeout=120, check=False)

    def calls(self) -> list[dict]:
        path = self.bin / "calls.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def assert_exit(self, result: subprocess.CompletedProcess[str], code: int) -> None:
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)

    def test_check(self) -> None:
        result = self.drive("--check")
        self.assert_exit(result, 0)
        self.assertIn("harness setup OK", result.stdout)
        (self.root / ".claude/settings.json").write_text("{}", encoding="utf-8")
        result = self.drive("--check")
        self.assert_exit(result, 30)
        self.assertIn("harness_guard.py is not registered", result.stderr)

    def test_check_names_a_missing_required_program(self) -> None:
        self.sub("harness/project.toml", r"^requires = \[\]", 'requires = ["no-such-program-here"]')
        result = self.drive("--check")
        self.assert_exit(result, 30)
        self.assertIn("no-such-program-here", result.stderr)

    def test_one_cycle_records_the_job_and_commits_nothing(self) -> None:
        head, index = self.git("rev-parse", "HEAD"), self.git("ls-files", "-s")
        self.assert_exit(self.drive("1", dispatch="J-0004 verify tester w-001-example"), 0)
        self.assertEqual([(c["role"], c["armed"]) for c in self.calls()],
                         [("harness-manager", "1"), ("tester", "1")])
        worker = self.calls()[1]["argv"]
        for flag in ("--model", "--max-turns", "--max-budget-usd", "--settings", "--strict-mcp-config"):
            self.assertIn(flag, worker)
        prompt = worker[worker.index("-p") + 1]
        self.assertIn("the manager's brief", prompt)
        self.assertNotIn("{{", prompt)
        diff = (self.root / "harness/board/changes/J-0004.diff").read_text(encoding="utf-8")
        self.assertIn("+J-0004 tester done", diff)
        self.assertNotIn("the manager's brief", diff)   # only the worker's changes
        last = (self.root / "harness/board/last-run.txt").read_text(encoding="utf-8")
        self.assertTrue(last.startswith("J-0004 verify tester w-001-example exit=0"), last)
        usage = (self.root / "harness/logs/usage.jsonl").read_text(encoding="utf-8")
        self.assertEqual(len(usage.splitlines()), 2)
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("ls-files", "-s")), (head, index))

    def test_failing_tests_open_a_gate_that_stops_the_next_run(self) -> None:
        self.set_command("test", "git no-such-subcommand")
        self.commit()
        self.assert_exit(self.drive("2", dispatch="J-0004 verify tester -"), 20)
        self.assertIn("tests failed", (self.root / "harness/board/HUMAN.md").read_text(encoding="utf-8"))
        before = len(self.calls())
        self.assert_exit(self.drive("1", dispatch="J-0005 verify tester -"), 20)
        self.assertEqual(len(self.calls()), before, "no session may start while a gate is open")

    def test_the_referee_runs_without_a_session(self) -> None:
        self.sub("harness/project.toml", r"^\[referee\.commands\]$",
                 '[referee.commands]\nexample = "git check-ref-format --branch {item}"')
        self.commit()
        self.assert_exit(self.drive("1", dispatch="J-0004 example referee w-001-example"), 0)
        self.assertEqual([c["role"] for c in self.calls()], ["harness-manager"])
        log = next((self.root / "harness/logs").glob("J-0004-*Z.txt"))
        self.assertEqual(log.read_text(encoding="utf-8").strip(), "w-001-example")
        result = self.drive("1", dispatch="J-0005 unknown referee w-001-example")
        self.assert_exit(result, 1)
        self.assertIn("no referee command", result.stderr)

    def test_a_bad_dispatch_starts_no_worker(self) -> None:
        for dispatch in ("J-4 verify tester -", "J-0004 verify;id tester -", "J-0004 verify wizard -",
                         "J-0004 verify tester ../x", "J-0004 verify harness-manager -"):
            with self.subTest(dispatch=dispatch):
                self.assert_exit(self.drive("1", dispatch=dispatch), 1)
        self.assertEqual({c["role"] for c in self.calls()}, {"harness-manager"})

    def test_no_brief_means_no_worker(self) -> None:
        self.assert_exit(self.drive("2", dispatch="J-0004 verify tester -", STUB_BRIEF="0"), 1)
        self.assertEqual({c["role"] for c in self.calls()}, {"harness-manager"})
        self.assertIn("refused=no-brief", (self.root / "harness/board/last-run.txt").read_text(encoding="utf-8"))

    def test_stops(self) -> None:
        self.assert_exit(self.drive("1"), 23)   # the manager dispatched nothing
        (self.root / "exit.py").write_text("raise SystemExit(21)\n", encoding="utf-8")
        self.set_command("status", "python3 exit.py")
        self.commit()
        started = len(self.calls())
        self.assert_exit(self.drive("1", dispatch="J-0004 verify tester -"), 21)
        self.assertEqual(len(self.calls()), started)
        self.git("checkout", "-q", "-b", "somewhere-else")
        result = self.drive("1")
        self.assert_exit(result, 1)
        self.assertIn("run the harness on a branch named", result.stderr)


if __name__ == "__main__":
    unittest.main()

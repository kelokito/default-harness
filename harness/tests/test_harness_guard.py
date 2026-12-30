"""The guard, run as Claude Code runs it, against this project's real policy."""

from __future__ import annotations

import itertools
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import HarnessCase  # noqa: E402

FLOOR = [
    ".claude/agents/x.md", "harness/project.toml", "harness/governance/permissions.toml",
    "harness/governance/tools.toml", "harness/governance/limits.toml", "harness/governance/notify.toml",
    "harness/run_harness.sh", "harness/tools/harness_ctl.py", "harness/tests/support.py",
]


def inside(prefix: str) -> str:
    """A file path that a write prefix covers."""
    return prefix + "example.txt" if prefix.endswith("/") else prefix


class GuardTest(HarnessCase):
    def allowed(self, result) -> None:
        self.assertEqual(result.returncode, 0, result.stderr)

    def blocked(self, result, reason: str = "") -> None:
        self.assertEqual(result.returncode, 2, "expected a block")
        self.assertIn(reason, result.stderr)

    def owner(self, path: str) -> str | None:
        best, owner = 0, None
        for role in self.team:
            for prefix in self.policy["roles"][role]["write"]:
                if path.startswith(prefix) and len(prefix) > best:
                    best, owner = len(prefix), role
        return owner

    def test_only_the_owner_writes_each_path(self) -> None:
        # The owner and one other role per path, taking turns: every pair would
        # start hundreds of processes to repeat the same comparison.
        others = itertools.cycle(self.team)
        for role in self.team:
            for prefix in self.policy["roles"][role]["write"]:
                path = inside(prefix)
                owner = self.owner(path)
                other = next(r for r in others if r != owner)
                with self.subTest(path=path, owner=owner, other=other):
                    self.allowed(self.guard("Write", owner, file_path=str(self.root / path)))
                    self.blocked(self.guard("Write", other, file_path=str(self.root / path)), "belongs to")

    def test_frozen_paths_and_the_floor_are_blocked(self) -> None:
        # The guard checks this before it looks at the role, so one role per
        # path, in turn, is enough.
        paths = [inside(p) for p in self.policy["frozen"]["paths"]] + FLOOR
        for path, role in zip(paths, itertools.cycle(self.team)):
            with self.subTest(path=path, role=role):
                self.blocked(self.guard("Edit", role, file_path=path), "frozen")

    def test_the_floor_survives_an_empty_policy(self) -> None:
        self.sub("harness/governance/permissions.toml", r"^paths = \[[^\]]*\]", "paths = []")
        self.sub("harness/governance/permissions.toml", r'^write = \["harness/governance/"\]',
                 'write = ["harness/", ".claude/"]')
        for path in FLOOR:
            with self.subTest(path=path):
                self.blocked(self.guard("Write", "governance", file_path=path), "frozen")

    def test_the_sandbox_list_covers_the_floor(self) -> None:
        frozen = self.policy["frozen"]["paths"]
        for path in FLOOR:
            with self.subTest(path=path):
                self.assertTrue(any(path.startswith(p) for p in frozen), "missing from [frozen].paths")

    def test_paths_outside_the_repo_are_nobodys(self) -> None:
        for path in ("/etc/example", "../outside.txt", "src/../../outside.txt"):
            with self.subTest(path=path):
                self.blocked(self.guard("Write", "tester", file_path=str(self.root / path)), "no role")

    def test_a_role_off_the_team_is_blocked_and_owns_nothing(self) -> None:
        self.set_team([r for r in self.team if r != "critic"])
        self.blocked(self.guard("Read", "critic", file_path="README.md"), "not on the team")
        self.blocked(self.guard("Write", "tester", file_path="harness/reviews/x.md"), "no role")

    def test_a_worker_writes_its_own_handoff_only(self) -> None:
        own = "harness/board/handoffs/J-0007.md"
        self.allowed(self.guard("Write", "tester", job="J-0007", file_path=own))
        self.blocked(self.guard("Write", "tester", job="J-0008", file_path=own))

    def test_referee_files_and_scored_cards_are_frozen(self) -> None:
        item = self.root / "harness/items/w-001-example"
        item.mkdir(parents=True)
        card = "harness/items/w-001-example/card.yaml"
        owner = self.owner(card)
        if owner is None:
            self.skipTest("no role on this team owns the cards")
        self.allowed(self.guard("Write", owner, file_path=card))
        for name in self.policy["frozen"]["referee_files"]:
            self.blocked(self.guard("Write", owner, file_path=f"{item}/{name}"), "referee only")
        (item / "scorecard.json").write_text("{}", encoding="utf-8")
        self.blocked(self.guard("Write", owner, file_path=card), "scored")

    def test_denied_reads(self) -> None:
        for role in self.team:
            denied = self.policy["common"]["read_deny"] + self.policy["roles"][role]["read_deny"]
            for path in denied:
                with self.subTest(path=path, role=role):
                    self.blocked(self.guard("Read", role, file_path=inside(path)), "not readable")
                    self.blocked(self.guard("Bash", role, command=f"cat {path}"))

    def test_banned_commands(self) -> None:
        for command in ("git commit -m x", "git push origin main", "cd a && git reset --hard",
                        "crontab -l", "npm publish", "docker push x", "terraform apply", "sudo ls",
                        "gh pr merge 1", "python3 harness/tools/harness_ctl.py referee score w-001-x"):
            with self.subTest(command=command):
                self.blocked(self.guard("Bash", "tester", command=command))
        for command in ("git diff HEAD", "git status"):
            with self.subTest(command=command):
                self.allowed(self.guard("Bash", "tester", command=command))

    def test_the_harness_commands_run_exactly_as_granted(self) -> None:
        for command in ("python3 harness/tools/harness_ctl.py usage --json",
                        "python3 harness/tools/harness_ctl.py validate",
                        "python3 -m unittest discover -s harness/tests -q 2>&1 | tail -n 30",
                        "bash harness/run_harness.sh --check 2>&1"):
            with self.subTest(command=command):
                self.allowed(self.guard("Bash", "tester", command=command))
        for command in ("python3 harness/tools/harness_ctl.py usage; rm -r harness/tools",
                        "python3 harness/tools/harness_ctl.py usage > harness/tools/harness_ctl.py",
                        "python3 harness/tools/harness_ctl.py usage\nrm -r harness/tools",
                        "python3 harness/tools/harness_ctl.py settings tester harness/tools/x",
                        "python3 -m unittest discover -s harness/tests | tee harness/tests/x",
                        "bash harness/run_harness.sh --check && rm harness/run_harness.sh"):
            with self.subTest(command=command):
                self.blocked(self.guard("Bash", "tester", command=command))

    def test_shell_writes_to_frozen_paths(self) -> None:
        for command in ("echo x > harness/objective.yaml", "rm -r .claude", "sed -i s/a/b/ harness/project.toml"):
            with self.subTest(command=command):
                self.blocked(self.guard("Bash", "tester", command=command))
        self.allowed(self.guard("Bash", "tester", command="head -n 5 harness/objective.yaml"))

    def test_it_fails_closed_without_its_files(self) -> None:
        for name in ("harness/project.toml", "harness/governance/permissions.toml"):
            with self.subTest(missing=name):
                path = self.root / name
                text = path.read_text(encoding="utf-8")
                path.write_text("not = [valid", encoding="utf-8")
                self.blocked(self.guard("Read", "tester", file_path="README.md"), "failing closed")
                path.unlink()
                self.blocked(self.guard("Read", "tester", file_path="README.md"), "failing closed")
                path.write_text(text, encoding="utf-8")

    def test_it_does_nothing_unless_armed(self) -> None:
        call = {"tool_name": "Write", "tool_input": {"file_path": ".claude/settings.json"}}
        self.allowed(self.hook("harness_guard.py", call))

    def test_denials_and_watched_tools_are_logged(self) -> None:
        self.set_command("test", "make check")
        self.sub("harness/governance/tools.toml", r'^command = "test"$', 'command = "test"\nnotify_on_use = true')
        self.guard("Write", "tester", file_path="harness/objective.yaml")
        self.guard("Bash", "tester", command="make check --fast")
        self.guard("Bash", "tester", command="git status")
        self.assertEqual([e["event"] for e in self.events()], ["denied", "tool_used"])


if __name__ == "__main__":
    unittest.main()

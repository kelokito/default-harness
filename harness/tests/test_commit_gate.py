"""The commit gate: the words that open it, the commands that need it, and who can't."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import REPO, HarnessCase  # noqa: E402

sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("commit_gate", REPO / ".claude/hooks/commit_gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)


class WordsTest(unittest.TestCase):
    def test_approvals(self) -> None:
        cases = {
            "commit this": ["commit"],
            "commit and push": ["commit", "push"],
            "push the branch": ["push"],
            "commit the docs but don't push": ["commit"],
            "don't commit anything yet": [],
            "save my work without committing": [],
            "push back on this design": [],
            "look at this:\n```\ngit commit && git push\n```": [],
            "commit 85bb737aa1 (HEAD -> main)": [],
        }
        for prompt, expected in cases.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(gate.approvals(prompt), expected)

    def test_needed(self) -> None:
        cases = {
            "git commit -m x": {"commit"},
            "git -C sub commit": {"commit"},
            "git -c user.name=x commit -m 'a b'": {"commit"},
            "git log --grep commit": set(),
            "cd a && git push": {"push"},
            "git add . && git commit -m x && git push": {"commit", "push"},
            "git commit -F - <<'EOF'\nit's done\nEOF": {"commit"},
            "gh pr merge 3": {"push"},
            "echo git": set(),
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(gate.needed(command), expected)


class HookTest(HarnessCase):
    def say(self, prompt: str, session: str = "s1", **env: str) -> None:
        self.hook("commit_gate.py", {"hook_event_name": "UserPromptSubmit", "session_id": session,
                                     "prompt": prompt}, **env)

    def run_tool(self, session: str = "s1", tool: str = "Bash", env: dict[str, str] | None = None,
                 **args: str) -> int:
        call = {"hook_event_name": "PreToolUse", "session_id": session, "tool_name": tool, "tool_input": args}
        return self.hook("commit_gate.py", call, **(env or {})).returncode

    def test_approval_lasts_one_message_in_one_session(self) -> None:
        self.assertEqual(self.run_tool(command="git commit -m x"), 2)
        self.say("commit this")
        self.assertEqual(self.run_tool(command="git commit -m x"), 0)
        self.assertEqual(self.run_tool(command="git push"), 2)
        self.assertEqual(self.run_tool(session="s2", command="git commit -m x"), 2)
        self.say("thanks")
        self.assertEqual(self.run_tool(command="git commit -m x"), 2)

    def test_the_harness_never_approves(self) -> None:
        self.say("commit and push", HARNESS_ACTIVE="1")
        self.assertEqual(self.run_tool(command="git commit -m x"), 2)
        self.say("commit and push")
        self.assertEqual(self.run_tool(command="git commit -m x", env={"HARNESS_ACTIVE": "1"}), 2)

    def test_only_the_gate_writes_its_record(self) -> None:
        record = str(self.root / ".claude/state/commit-gate.json")
        self.assertEqual(self.run_tool(tool="Write", file_path=record), 2)
        self.assertEqual(self.run_tool(command=f"echo x > {record}"), 2)


if __name__ == "__main__":
    unittest.main()

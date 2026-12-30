"""harness_ctl.py: what each session gets, and what the driver runs."""

from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import HarnessCase  # noqa: E402

PY = json.dumps(sys.executable)   # quoted: the path may contain spaces


class ValidateTest(HarnessCase):
    def assert_problem(self, text: str) -> None:
        result = self.ctl("validate")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(text, result.stdout)

    def test_this_projects_files_are_consistent(self) -> None:
        result = self.ctl("validate")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_placeholders_count_only_outside_comments(self) -> None:
        objective = self.root / "harness/objective.yaml"
        text = objective.read_text(encoding="utf-8")
        objective.write_text("# replace every CHANGE-ME\n" + text, encoding="utf-8")
        self.assertEqual(self.ctl("validate").returncode, 0)
        objective.write_text("mission: CHANGE-ME\n" + text, encoding="utf-8")
        self.assert_problem("objective.yaml: still has CHANGE-ME")

    def test_the_test_command_is_required(self) -> None:
        self.set_command("test", "")
        self.assert_problem("commands.test is empty")

    def test_shell_syntax_is_rejected(self) -> None:
        for command in ("a && b", "a | b", "a > b", "a; b", "echo $HOME", "echo `id`", "rm *"):
            with self.subTest(command=command):
                self.set_command("test", command)
                self.assert_problem("commands.test uses shell syntax")

    def test_control_roles_cannot_be_dropped(self) -> None:
        for role in ("harness-manager", "governance", "tester", "critic"):
            with self.subTest(role=role):
                self.set_team([r for r in self.team if r != role])
                self.assert_problem(f"team.roles must include {role}")

    def test_unknown_role(self) -> None:
        self.set_team([*self.team, "wizard"])
        self.assert_problem("wizard: on the team but not in permissions.toml or limits.toml")

    def test_two_owners_and_frozen_owners(self) -> None:
        self.sub("harness/governance/permissions.toml", r'^write = \["harness/qa/"\]',
                 'write = ["harness/reviews/", "harness/tools/x"]')
        self.assert_problem("harness/reviews/: owned by both")
        self.assert_problem("write prefix harness/tools/x is frozen")

    def test_agent_model_must_match(self) -> None:
        self.sub(".claude/agents/tester.md", r"^model: .*$", "model: other")
        self.assert_problem("tester: agent file model differs")


class ToolsTest(HarnessCase):
    def lines(self, *args: str) -> list[str]:
        result = self.ctl(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_grants_follow_the_registry(self) -> None:
        tools = self.toml("harness/governance/tools.toml")["tools"]
        for role in self.team:
            rules, denied = self.lines("tools", role), self.lines("disallowed", role)
            for name, tool in tools.items():
                has = tool["enabled"] and ("*" in tool["roles"] or role in tool["roles"])
                for rule in tool.get("rules", []):
                    with self.subTest(role=role, tool=name):
                        self.assertEqual(rule in rules, has)
            self.assertFalse([r for r in denied if r.startswith("Bash")], "a Bash deny beats narrower grants")
            self.assertFalse(set(rules) & set(denied))

    def test_a_project_command_becomes_a_rule_only_when_configured(self) -> None:
        self.set_command("test", "make check")
        self.set_command("lint", "")
        rules = self.lines("tools", "tester")
        self.assertIn("Bash(make check:*)", rules)
        self.assertNotIn("Bash(:*)", rules)

    def test_a_role_off_the_team_gets_no_tools(self) -> None:
        self.set_team([r for r in self.team if r != "critic"])
        self.assertEqual("".join(self.lines("tools", "critic")), "")

    def test_sandbox_settings(self) -> None:
        out = self.root / "settings.json"
        self.assertEqual(self.ctl("settings", "tester", str(out)).returncode, 0)
        sandbox = json.loads(out.read_text(encoding="utf-8"))["sandbox"]
        self.assertTrue(sandbox["enabled"] and sandbox["failIfUnavailable"])
        self.assertFalse(sandbox["allowUnsandboxedCommands"] or sandbox["autoAllowBashIfSandboxed"])
        for path in [*self.policy["frozen"]["paths"], ".git/"]:
            self.assertIn(str(self.root / path), sandbox["filesystem"]["denyWrite"])
        for path in self.policy["common"]["read_deny"]:
            self.assertIn(str(self.root / path), sandbox["filesystem"]["denyRead"])

    def test_no_mcp_servers_unless_granted(self) -> None:
        out = self.root / "mcp.json"
        tools = self.toml("harness/governance/tools.toml")["tools"].values()
        if any(t.get("mcp_server") and t["enabled"] for t in tools):
            self.skipTest("this project enables an MCP server")
        self.ctl("mcp", "tester", str(out))
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), {"mcpServers": {}})


class CommandsTest(HarnessCase):
    def add_referee(self, line: str) -> None:
        self.sub("harness/project.toml", r"^\[referee\.commands\]$", f"[referee.commands]\n{line}")

    def test_run_returns_the_commands_exit_code(self) -> None:
        for code in (0, 1, 21):
            with self.subTest(code=code):
                script = self.root / "exit.py"
                script.write_text(f"print('ran')\nraise SystemExit({code})\n", encoding="utf-8")
                self.set_command("test", f"{PY} exit.py")
                result = self.ctl("run", "test")
                # The output shows the script ran: a crash in harness_ctl also exits 1.
                self.assertEqual((result.returncode, result.stdout.strip()), (code, "ran"))

    def test_unconfigured_and_missing_programs(self) -> None:
        self.set_command("status", "")
        self.assertEqual(self.ctl("run", "status").returncode, 6)
        self.set_command("status", "no-such-program-here")
        self.assertEqual(self.ctl("run", "status").returncode, 127)

    def test_the_referee_gets_a_valid_item_or_does_not_run(self) -> None:
        (self.root / "show.py").write_text("import sys\nprint(sys.argv[1:])\n", encoding="utf-8")
        self.add_referee(f"example = {json.dumps(PY + ' show.py {item}')}")
        result = self.ctl("referee", "example", "w-001-import")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "['w-001-import']"))
        for bad in ("-", "w-1-x", "../x", "w-001-x; id", "w-001-x\n"):
            with self.subTest(item=bad):
                result = self.ctl("referee", "example", bad)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertEqual(self.ctl("referee", "not-configured", "w-001-x").returncode, 6)

    def test_config(self) -> None:
        self.assertEqual(self.ctl("roles").stdout.split(), self.team)
        self.assertEqual(self.ctl("config", "driver.branch_prefix").stdout.strip(),
                         self.project["driver"]["branch_prefix"])
        self.assertEqual(self.ctl("config", "driver.nothing").returncode, 2)


class SessionTest(HarnessCase):
    def spend(self, role: str, sessions: int, usd: float = 0.0) -> None:
        path = self.root / "harness/logs/usage.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "role": role, "usd": usd}
        path.write_text((json.dumps(row) + "\n") * sessions, encoding="utf-8")

    def test_quotas(self) -> None:
        limits = self.toml("harness/governance/limits.toml")
        role = {**limits["defaults"], **limits["roles"]["tester"]}
        self.assertEqual(self.ctl("quota", "tester").returncode, 0)
        self.spend("tester", role["daily_sessions"])
        self.assertEqual(self.ctl("quota", "tester").returncode, 3)
        self.assertEqual(self.ctl("quota", "critic").returncode, 0)
        self.spend("tester", 1, usd=limits["global"]["daily_usd"])
        self.assertEqual(self.ctl("quota", "critic").returncode, 4)
        self.spend("tester", limits["global"]["daily_sessions"])
        self.assertEqual(self.ctl("quota", "critic").returncode, 4)

    def test_record_flags_sessions_that_did_not_finish(self) -> None:
        logs = {"ok": '{"subtype": "success", "total_cost_usd": 0.5}',
                "killed": "", "limit": '{"subtype": "error_max_turns"}'}
        for name, text in logs.items():
            (self.root / name).write_text(text, encoding="utf-8")
            self.ctl("record", "tester", "J-0001", str(self.root / name))
        self.assertEqual([e["event"] for e in self.events()], ["session_limit"] * 2)
        self.assertIn("$0.50", self.ctl("usage").stdout)

    def test_brief(self) -> None:
        self.assertEqual(self.ctl("brief", "J-0009", "tester", "verify").returncode, 5)
        self.set_command("test", "make check")
        briefs = self.root / "harness/board/briefs"
        briefs.mkdir(parents=True, exist_ok=True)
        (briefs / "J-0009.md").write_text("line\n" * 100, encoding="utf-8")
        (self.root / "harness/playbook/principles.md").write_text(
            "# Principles\n<!-- a hidden\nnote -->\n- Be kind.\n", encoding="utf-8")
        (self.root / "harness/playbook/questions.toml").write_text(
            '[[question]]\nid = "Q-001"\nroles = ["tester"]\nkinds = ["verify"]\nquestion = "Which?"\n'
            '[[question]]\nid = "Q-002"\nroles = ["critic"]\nkinds = ["*"]\nquestion = "Other?"\n',
            encoding="utf-8")
        (self.root / "harness/playbook/answers.toml").write_text(
            '[answers.Q-001]\nanswer = "this one"\n[answers.Q-002]\nanswer = "that one"\n', encoding="utf-8")
        brief = self.ctl("brief", "J-0009", "tester", "verify").stdout
        self.assertIn("(brief cut at 60 lines)", brief)
        self.assertIn("`make check`", brief)
        self.assertIn("- Be kind.", brief)
        self.assertNotIn("hidden", brief)
        self.assertIn("this one", brief)
        self.assertNotIn("that one", brief)

    def test_each_event_is_sent_once(self) -> None:
        (self.root / "harness/governance/notify.toml").write_text(
            '[channels.file]\nenabled = true\npath = "out.md"\n[events]\ndefault = ["file"]\n', encoding="utf-8")
        (self.root / "harness/playbook/questions.toml").write_text(
            '[[question]]\nid = "Q-901"\nquestion = "Which?"\n', encoding="utf-8")
        (self.root / "harness/improvements/HIP-901.md").write_text("# HIP-901\n", encoding="utf-8")
        for _ in range(2):
            self.ctl("scan")
            self.ctl("notify")
        sent = (self.root / "out.md").read_text(encoding="utf-8")
        self.assertEqual((sent.count("Q-901"), sent.count("HIP-901:")), (1, 1))


if __name__ == "__main__":
    unittest.main()

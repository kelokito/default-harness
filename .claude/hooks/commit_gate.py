"""Commit gate: nothing is committed or pushed unless the person said so.

Why a hook: "commit only when asked" is a rule every agent here is told, but a
rule in a prompt can be misread ("save my work" is not "commit"), and in the
harness a whole team runs unattended. This makes the rule mechanical. The only
thing that can open the gate is the person's own message, which no agent can
write.

How "explicitly" is decided
---------------------------
* On every message the person sends (UserPromptSubmit), this hook reads the
  text and records, for that one turn, whether it asks to commit and/or push:
  the word "commit" or "push" used affirmatively. "Don't commit", "do not
  push", "never commit", "without committing", "no commit" do not count. A
  "push" counts only next to an approved commit or a git word (git, branch,
  origin, remote, upstream, PR, GitHub), because "push back" is not a request.
  Fenced code blocks and pasted git-log lines ("commit 85bb737...") are ignored.
* On every Bash call (PreToolUse), a command that creates commits (git commit,
  commit-tree, merge, cherry-pick, revert, am, rebase, pull) needs "commit";
  one that publishes them (git push, gh pr merge) needs "push". Without the
  current turn's approval it is blocked, and the agent is told to ask.
* The record is replaced on the next message, so approval never carries over
  to a later request. It is also tied to the session id, so another session
  cannot ride on it.
* In the harness (HARNESS_ACTIVE=1) every prompt is written by the driver, not by
  a person, so nothing is ever approved there.

The record lives in .claude/state/commit-gate.json (gitignored). Any tool call
that tries to write it, or a shell command that names it, is blocked: only
this hook writes it.

Limits: it reads words, not intent, and it parses commands, not scripts. A
commit made inside a script the agent writes and then runs, or through a git
alias, is not seen. It is a seatbelt; the harness guard and the agents' own
instructions are the other layers. Your own terminal is never affected.

Registration (the person's step; see harness/README.md, "Arming", and
harness/settings.example.json): one UserPromptSubmit entry and one PreToolUse entry with matcher
"Bash|Edit|Write|MultiEdit|NotebookEdit", both running this file. It tells the
two events apart by `hook_event_name`. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import time
from pathlib import Path
from typing import Any

STATE = ".claude/state/commit-gate.json"

#: git subcommands that create commits on the current branch.
COMMIT_SUBCOMMANDS = frozenset(
    {"commit", "commit-tree", "merge", "cherry-pick", "revert", "am", "rebase", "pull"}
)
#: git subcommands that publish commits.
PUSH_SUBCOMMANDS = frozenset({"push"})
#: Global git options that take a separate value (`git -C path commit`).
_GIT_OPTS_WITH_VALUE = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
)
WRITE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")

_SEGMENT = re.compile(r"&&|\|\||[;|&\n]")
_NEGATION = re.compile(
    r"(?:\bdon['’]?t|\bdo\s+not|\bnever|\bno|\bnot|\bwithout|\bavoid|\bstop|\bsin)"
    r"\W+(?:\w+\W+){0,3}$"
)
_GIT_CONTEXT = re.compile(r"\b(git|origin|remote|branch|upstream|github|pr|pull request)\b")
_FENCE = re.compile(r"```.*?```", re.DOTALL)
_GIT_LOG_LINE = re.compile(r"^\s*commit [0-9a-f]{7,40}\b.*$", re.MULTILINE)


# ------------------------------------------------------------ the person's message


def _affirmed(text: str, verb: str) -> bool:
    for m in re.finditer(rf"\b{verb}\b", text):
        if not _NEGATION.search(text[max(0, m.start() - 40): m.start()]):
            return True
    return False


def approvals(prompt: str) -> list[str]:
    """What this message explicitly allows: a subset of ["commit", "push"]."""
    text = _GIT_LOG_LINE.sub(" ", _FENCE.sub(" ", prompt)).lower()
    allowed: list[str] = []
    if _affirmed(text, "commit"):
        allowed.append("commit")
    if _affirmed(text, "push") and ("commit" in allowed or _GIT_CONTEXT.search(text)):
        allowed.append("push")
    return allowed


# ------------------------------------------------------------------ the command


def _git_subcommand(rest: list[str]) -> str | None:
    j = 0
    while j < len(rest) and rest[j].startswith("-"):
        opt = rest[j].split("=", 1)[0]
        j += 2 if (opt in _GIT_OPTS_WITH_VALUE and "=" not in rest[j]) else 1
    return rest[j] if j < len(rest) else None


def needed(cmd: str) -> set[str]:
    """Which approvals a shell command needs: a subset of {"commit", "push"}."""
    needs: set[str] = set()
    for segment in _SEGMENT.split(cmd):
        try:
            tokens = shlex.split(segment)
        except ValueError:  # unbalanced quotes, e.g. a heredoc commit message
            tokens = segment.split()
        tokens = [t.lstrip("$(`") for t in tokens]
        for i, tok in enumerate(tokens):
            name = Path(tok).name if tok else ""
            if name == "git":
                sub = _git_subcommand(tokens[i + 1:])
                if sub in COMMIT_SUBCOMMANDS:
                    needs.add("commit")
                elif sub in PUSH_SUBCOMMANDS:
                    needs.add("push")
                break
            if name == "gh" and tokens[i + 1:i + 3] == ["pr", "merge"]:
                needs.add("push")
                break
    return needs


# ------------------------------------------------------------------- the events


def _root() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))


def _block(reason: str) -> None:
    print(f"commit gate: blocked -- {reason}", file=sys.stderr)
    sys.exit(2)


def on_prompt(call: dict[str, Any]) -> None:
    harness = os.environ.get("HARNESS_ACTIVE") == "1"
    allow = [] if harness else approvals(call.get("prompt", "") or "")
    state = {
        "session_id": call.get("session_id"),
        "allow": allow,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    try:
        path = _root() / STATE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        return  # no record means no approval: the safe failure
    if allow:
        # Printed on stdout, this becomes context for the session.
        print(f"commit gate: this message approves git {' and '.join(allow)} for this turn only.")


def on_tool(call: dict[str, Any]) -> None:
    tool = call.get("tool_name", "")
    args = call.get("tool_input", {}) or {}
    if tool in WRITE_TOOLS:
        path = args.get("file_path") or args.get("notebook_path") or ""
        if path.replace("\\", "/").endswith(STATE):
            _block("only the commit gate writes its own record")
        return
    if tool != "Bash":
        return
    cmd = args.get("command", "") or ""
    if "commit-gate.json" in cmd:
        _block("only the commit gate writes its own record")
    needs = needed(cmd)
    if not needs:
        return
    if os.environ.get("HARNESS_ACTIVE") == "1":
        _block("nothing is committed or pushed inside the harness; a person does that")
    try:
        state = json.loads((_root() / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    granted = set(state.get("allow", [])) if state.get("session_id") == call.get("session_id") else set()
    missing = sorted(needs - granted)
    if missing:
        _block(
            f"git {' and '.join(missing)} needs the person's explicit go-ahead in their latest "
            f"message (for example: \"{missing[0]} this\"). Ask them; do not try another way."
        )


def main() -> None:
    try:
        call = json.load(sys.stdin)
    except json.JSONDecodeError:
        sys.exit(0)
    event = call.get("hook_event_name", "")
    if event == "UserPromptSubmit":
        on_prompt(call)
    elif event == "PreToolUse":
        on_tool(call)
    sys.exit(0)


if __name__ == "__main__":
    main()

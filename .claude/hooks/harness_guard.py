"""PreToolUse guard for the agent harness.

Why a hook and not just the agent definitions: each agent file says what its
role owns, and this enforces it. Two agents editing the same file clobber each
other, and an agent that can edit the tests, the referee or the objective that
judge its work can make anything pass without meaning to. A prompt can be
misread or reasoned around; a hook cannot.

What it enforces comes from harness/governance/permissions.toml, the one place
permissions are written down (the governance role proposes changes, a
person applies them). This file only knows how to apply that policy, plus a
small floor that no version of the policy can remove: .claude/, project.toml,
the policy itself, the driver and the harness's tests stay frozen while armed.
Only roles on the team in harness/project.toml count; the policy may define
more. If either file cannot be read, the guard fails closed and blocks every
tool call.

Armed only when HARNESS_ACTIVE=1, which harness/run_harness.sh sets, so ordinary
interactive work in this repo is never blocked. It is deliberately NOT
registered in .claude/settings.json: that is the person's step when arming
(harness/README.md, "Arming"; harness/settings.example.json has the entries).
Until then this file is inert.

Every block is appended to harness/logs/events.jsonl as a `denied` event,
which the governance role audits: repeated denials are either an agent
trying the wrong thing or a permission that is genuinely missing. An allowed
call to a tool marked `notify_on_use` in harness/governance/tools.toml is
appended as a `tool_used` event; the driver's notifier then tells the person.
This hook only writes the event log; sending is harness_ctl.py's job, so a
slow notification channel can never slow a tool call.

The guard is one of two layers. The other is Claude Code's own sandbox, which
the driver configures per session from harness/governance/limits.toml: the
same frozen paths are denied to every Bash command at the operating-system
level, reads of secrets are denied, and the network is closed except for the
domains a role's tools need. The guard sees intent (which role, which job,
which path); the sandbox stops what a pattern match would miss, such as a
test file that writes somewhere it should not.

Protocol (Claude Code hooks): the tool call arrives as JSON on stdin; exit 0
allows it, exit 2 blocks it and sends stderr back to the agent as the reason.
Standard library only (tomllib needs Python 3.11+), so it runs under python3.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11: fail closed below
    tomllib = None  # type: ignore[assignment]

PROJECT = "harness/project.toml"
POLICY = "harness/governance/permissions.toml"
TOOLS = "harness/governance/tools.toml"
#: Frozen while armed whatever the policy says: the hooks and agent files, the
#: files that shape every session, the driver and its helper.
FLOOR = (
    ".claude/", PROJECT, POLICY, TOOLS,
    "harness/governance/limits.toml", "harness/governance/notify.toml",
    "harness/run_harness.sh", "harness/tools/", "harness/tests/",
)
ITEMS = "harness/items/"
EVENT_LOG = "harness/logs/events.jsonl"
WRITE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
#: The arguments of each read tool that name a path. Grep's `pattern` is a
#: regex to search for, not a path, so it is deliberately absent.
READ_TOOLS = {"Read": ("file_path",), "Grep": ("path",), "Glob": ("path", "pattern")}

_WRITE_VERBS = re.compile(
    r"(>|\btee\b|\bsed\b[^|]*\s-i|\bperl\b|\bpython3?\b|\brm\b|\bmv\b|\bcp\b|\btruncate\b"
    r"|\bchmod\b|\bln\b|\binstall\b|\bdd\b)"
)
#: The harness's own read-only commands (granted in tools.toml). They run a
#: frozen file without writing it, but "python3" and a frozen path in one
#: command look like a write below. Matched whole, so nothing can be added to
#: them except an output trim.
_READ_ONLY = re.compile(
    r"(python3 harness/tools/harness_ctl\.py (usage( --json)?|validate)"
    r"|python3 -m unittest discover -s harness/tests( -[vqf])*"
    r"|bash harness/run_harness\.sh --check)"
    r"( 2>&1)?( \| (tail|head) -n [0-9]+)?"
)

_CTX: dict[str, str] = {}


def _rel(path: str, root: Path) -> str:
    p = Path(path)
    try:
        p = p.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        pass
    rel = p.as_posix()
    # removeprefix, not lstrip: lstrip("./") would also eat the dot of ".claude/".
    while rel.startswith("./"):
        rel = rel.removeprefix("./")
    return rel


def _matches(rel: str, prefix: str) -> bool:
    return rel == prefix.rstrip("/") or rel.startswith(prefix)


def owner_of(rel: str, roles: dict[str, Any]) -> str | None:
    """The role whose longest owned prefix matches ``rel``, or None."""
    best: tuple[int, str | None] = (0, None)
    for role, spec in roles.items():
        for prefix in spec.get("write", []):
            if _matches(rel, prefix) and len(prefix) > best[0]:
                best = (len(prefix), role)
    return best[1]


def _log_event(name: str, text: str) -> None:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": name,
             "job": _CTX.get("job", ""), "text": text, **_CTX}
    try:
        log = root / EVENT_LOG
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass  # a full disk must not turn a block into an allow


def _block(reason: str) -> None:
    _log_event("denied", f"{_CTX.get('role', '?')}: {reason}")
    print(f"harness guard: blocked -- {reason}", file=sys.stderr)
    sys.exit(2)


def _rule_matches(rule: str, tool: str, args: dict[str, Any]) -> bool:
    """Does an allowed call match one Claude Code permission rule from tools.toml?"""
    if rule.startswith("Bash(") and rule.endswith(":*)"):
        return tool == "Bash" and str(args.get("command", "")).lstrip().startswith(rule[5:-3])
    if rule.startswith("WebFetch(domain:") and rule.endswith(")"):
        host = urlparse(str(args.get("url", ""))).hostname or ""
        domain = rule[len("WebFetch(domain:"):-1]
        return tool == "WebFetch" and (host == domain or host.endswith("." + domain))
    if rule.startswith("mcp__"):
        return tool == rule or tool.startswith(rule + "__")
    return tool == rule


def note_use(root: Path, tool: str, args: dict[str, Any]) -> None:
    """Record a `tool_used` event for tools the person asked to hear about."""
    if tomllib is None:
        return
    try:
        with open(root / TOOLS, "rb") as f:
            registry = tomllib.load(f).get("tools", {})
    except (OSError, ValueError):
        return
    commands = (load_toml(root, PROJECT) or {}).get("commands", {})
    for name, spec in registry.items():
        rules = list(spec.get("rules", []))
        if commands.get(spec.get("command", "")):   # a tool that names a project command
            rules.append(f"Bash({commands[spec['command']]}:*)")
        if spec.get("notify_on_use") and any(_rule_matches(r, tool, args) for r in rules):
            _log_event("tool_used", f"{_CTX.get('role', '?')} used {name}")
            return


def load_toml(root: Path, name: str) -> dict[str, Any] | None:
    if tomllib is None:
        return None
    try:
        with open(root / name, "rb") as f:
            return tomllib.load(f)
    except (OSError, ValueError):  # tomllib.TOMLDecodeError subclasses ValueError
        return None


def check_write(rel: str, role: str, job: str, root: Path, policy: dict[str, Any],
                frozen: tuple[str, ...]) -> None:
    if any(_matches(rel, p) for p in frozen):
        _block(f"{rel} is frozen while the harness runs (referee, objective, record or policy)")
    if rel.startswith(ITEMS):
        referee_files = policy.get("frozen", {}).get("referee_files", [])
        if Path(rel).name in referee_files:
            _block(f"{rel} is written by the referee only")
        if Path(rel).name == "card.yaml" and (root / rel).parent.joinpath("scorecard.json").exists():
            _block("this card is scored; a changed claim or setting is a new card")
    if job and rel == f"harness/board/handoffs/{job}.md":
        return  # every worker writes its own job's handoff
    owner = owner_of(rel, policy.get("roles", {}))
    if owner != role:
        _block(f"{rel} belongs to {owner or 'no role'}; ask for it in your handoff "
               "(access requests go to governance)")


def check_read(path: str, root: Path, read_deny: tuple[str, ...]) -> None:
    rel = _rel(path, root)
    if any(_matches(rel, p) for p in read_deny):
        _block(f"{rel} is not readable by this role (read_deny in {POLICY})")


def check_bash(cmd: str, policy: dict[str, Any], frozen: tuple[str, ...],
               read_deny: tuple[str, ...]) -> None:
    for rule in policy.get("deny", []):
        if re.search(rule["pattern"], cmd, flags=re.IGNORECASE):
            _block(rule["reason"])
    for p in read_deny:
        if p.rstrip("/") in cmd:
            _block(f"a command touching {p} is not allowed for this role")
    # A backstop: the driver's allow-list already confines Bash to a few
    # commands, but a shell write must never reach a frozen path.
    if _WRITE_VERBS.search(cmd) and not _READ_ONLY.fullmatch(cmd.strip()):
        for p in frozen:
            if p.rstrip("/") in cmd:
                _block(f"a shell write touching {p} is not allowed")


def main() -> None:
    if os.environ.get("HARNESS_ACTIVE") != "1":
        sys.exit(0)
    try:
        call = json.load(sys.stdin)
    except json.JSONDecodeError:
        sys.exit(0)
    tool = call.get("tool_name", "")
    args = call.get("tool_input", {}) or {}
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))
    role = os.environ.get("HARNESS_ROLE", "")
    job = os.environ.get("HARNESS_JOB", "")
    _CTX.update(role=role, job=job, tool=tool)

    policy, project = load_toml(root, POLICY), load_toml(root, PROJECT)
    if policy is None or project is None:
        _block(f"cannot read {POLICY} or {PROJECT} (missing, invalid, or Python < 3.11); failing closed")
        return
    team = project.get("team", {}).get("roles", [])
    # Only the team's roles count, so a role that is off owns nothing.
    roles = {r: spec for r, spec in policy.get("roles", {}).items() if r in team}
    policy["roles"] = roles
    if role not in roles:
        _block(f"role {role!r} is not on the team in {PROJECT}, or not in {POLICY}")
    frozen = tuple(policy.get("frozen", {}).get("paths", [])) + FLOOR
    read_deny = tuple(policy.get("common", {}).get("read_deny", [])) + tuple(
        roles[role].get("read_deny", [])
    )

    if tool in WRITE_TOOLS:
        path = args.get("file_path") or args.get("notebook_path") or ""
        _CTX["target"] = path
        check_write(_rel(path, root), role, job, root, policy, frozen)
    elif tool in READ_TOOLS:
        for key in READ_TOOLS[tool]:
            if args.get(key):
                _CTX["target"] = args[key]
                check_read(args[key], root, read_deny)
    elif tool == "Bash":
        cmd = args.get("command", "")
        _CTX["target"] = cmd[:200]
        check_bash(cmd, policy, frozen, read_deny)
    note_use(root, tool, args)
    sys.exit(0)


if __name__ == "__main__":
    main()

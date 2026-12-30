"""Control helper for the harness driver: project, policy, limits, briefs, usage, notifications.

Why this exists
---------------
The driver (harness/run_harness.sh) has to turn project.toml and the four
governance files into the exact shape of each session -- its tools, model,
effort, sandbox, MCP servers, time, memory and money -- and then account for
what the session cost and tell the person what happened. Doing that in bash
meant parsing TOML in heredocs. Doing it here keeps the driver a readable list
of steps, gives the tests one module to cover, and keeps every project-specific
name out of both programs.

Standard library only (tomllib needs Python 3.11+): it runs under the system
python3, outside any project environment, so it still works when that
environment is broken or the project is not written in Python.
Frozen while the harness is armed, like the guard and the driver.

Commands
--------
  validate                     check project.toml, the objective and the policy; exit 1 on a problem
  roles                        the project's active roles, one per line
  config <section.key>         a value from project.toml; a list prints one item per line
  run <command>                run a [commands] entry, exit with its code; 6 if it is not configured
  referee <kind> [item]        run a [referee.commands] entry, exit with its code; 6 if not configured
  tools <role>                 allowed tool rules, one per line          -> --allowedTools
  disallowed <role>            whole tools the role must not have        -> --disallowedTools
  get <role> <key>             a value from the role's limits (model, effort, max_turns, ...)
  flags                        session-wide flags from [session], one per line
  settings <role> <out.json>   the session's settings file: sandbox and env   -> --settings
  mcp <role> <out.json>        the session's MCP servers (usually none)       -> --mcp-config
  quota <role>                 exit 0 if there is room; 3 the role is at quota; 4 the day is
  record <role> <job> <log>    append the session's cost, tokens and turns to logs/usage.jsonl
  usage [--json]               today's sessions and spend per role, against quota
  brief <job> <role> <kind>    the manager's brief + permissions + limits + the person's rulings
  event <name> <text> [job]    append an event to logs/events.jsonl
  scan                         new questions, improvement proposals and access decisions -> events
  notify                       send events not yet sent, through the channels notify.toml names
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "harness" / "project.toml"
OBJECTIVE = ROOT / "harness" / "objective.yaml"
GOV = ROOT / "harness" / "governance"
LOGS = ROOT / "harness" / "logs"
USAGE = LOGS / "usage.jsonl"
EVENTS = LOGS / "events.jsonl"
STATE = LOGS / "ctl-state.json"
PLAYBOOK = ROOT / "harness" / "playbook"
BRIEFS = ROOT / "harness" / "board" / "briefs"
IMPROVEMENTS = ROOT / "harness" / "improvements"
DECISIONS = GOV / "decisions.md"

MODELS = {"opus", "sonnet", "haiku"}
EFFORTS = {"low", "medium", "high"}
#: Roles no team may drop. Builders must not plan, permit, check or review
#: their own work, so each of those needs someone else on the team.
CONTROL_ROLES = ("harness-manager", "governance", "tester", "critic")
#: A command is split into words and run without a shell, and it doubles as a
#: Bash permission prefix, so shell syntax would either do nothing or widen it.
SHELL_SYNTAX = re.compile(r"[|&;<>`$()\n*]")
ITEM_ID = re.compile(r"w-[0-9]{3}-[a-z0-9-]+")
PLACEHOLDER = "CHANGE-ME"
BRIEF_MAX_LINES = 60   # the manager's part; a longer brief costs every turn of the session


# ------------------------------------------------------------------ helpers


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def load(name: str) -> dict[str, Any]:
    with open(GOV / f"{name}.toml", "rb") as f:
        return tomllib.load(f)


def load_project() -> dict[str, Any]:
    with open(PROJECT, "rb") as f:
        return tomllib.load(f)


def load_optional(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def append(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def read_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def read_state() -> dict[str, Any]:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(state: dict[str, Any]) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")


def die(msg: str, code: int = 2) -> None:
    print(f"harness_ctl: {msg}", file=sys.stderr)
    sys.exit(code)


# ----------------------------------------------------------------- project


def active_roles() -> list[str]:
    return list(load_project().get("team", {}).get("roles", []))


def project_command(name: str) -> str:
    return str(load_project().get("commands", {}).get(name, "")).strip()


def config(key: str) -> None:
    value: Any = load_project()
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            die(f"no {key!r} in project.toml")
        value = value[part]
    if isinstance(value, list):
        for item in value:
            print(item)
    else:
        print(value)


def execute(argv: list[str]) -> int:
    """Run one configured command from the repo root, never through a shell."""
    try:
        rc = subprocess.run(argv, cwd=ROOT, check=False).returncode
    except OSError as exc:
        print(f"harness_ctl: cannot run {argv[0]}: {exc}", file=sys.stderr)
        return 127
    return rc if rc >= 0 else 128 - rc   # killed by a signal: the shell's convention


def run_command(name: str) -> int:
    cmd = project_command(name)
    return execute(shlex.split(cmd)) if cmd else 6


def run_referee(kind: str, item: str) -> int:
    cmd = str(load_project().get("referee", {}).get("commands", {}).get(kind, "")).strip()
    if not cmd:
        return 6
    argv = shlex.split(cmd)
    if any("{item}" in a for a in argv):
        if not ITEM_ID.fullmatch(item):
            die(f"referee {kind} needs a work item id, got {item!r}")
        argv = [a.replace("{item}", item) for a in argv]
    return execute(argv)


# ------------------------------------------------------------- policy view


def role_limits(role: str) -> dict[str, Any]:
    lim = load("limits")
    if role not in lim.get("roles", {}):
        die(f"no role {role!r} in limits.toml")
    spec = dict(lim.get("defaults", {}))
    spec.update(lim["roles"][role])
    return spec


def tool_rules(tool: dict[str, Any]) -> list[str]:
    """A tool's permission rules: those it lists, plus the project command it names."""
    rules = list(tool.get("rules", []))
    cmd = project_command(tool["command"]) if tool.get("command") else ""
    if cmd:
        rules.append(f"Bash({cmd}:*)")
    return rules


def granted(tool: dict[str, Any], role: str) -> bool:
    roles = tool.get("roles", [])
    return (bool(tool.get("enabled", False)) and role in active_roles()
            and ("*" in roles or role in roles)
            and bool(tool_rules(tool)))   # its project command may not be configured


def granted_tools(role: str) -> dict[str, dict[str, Any]]:
    return {n: t for n, t in load("tools").get("tools", {}).items() if granted(t, role)}


def allowed_rules(role: str) -> list[str]:
    rules: list[str] = []
    for tool in granted_tools(role).values():
        rules.extend(r for r in tool_rules(tool) if r not in rules)
    return rules


def disallowed_rules(role: str) -> list[str]:
    """Whole tools (no parentheses) the role is not granted. Bash prefixes are
    left out on purpose: a deny beats an allow, so denying `Bash(npm test:*)`
    would also kill a narrower grant like `Bash(npm test -- unit:*)`;
    in -p mode an unlisted Bash command is refused anyway."""
    allowed = set(allowed_rules(role))
    out: list[str] = []
    for name, tool in load("tools").get("tools", {}).items():
        if granted(tool, role):
            continue
        for rule in tool_rules(tool):
            if "(" not in rule and rule not in allowed and rule not in out:
                out.append(rule)
    return out


def session_settings(role: str) -> dict[str, Any]:
    lim, perm = load("limits"), load("permissions")
    sb, spec = lim["sandbox"], role_limits(role)
    domains = set(spec.get("network", []))
    for tool in granted_tools(role).values():
        domains.update(tool.get("network", []))
    deny_read = perm.get("common", {}).get("read_deny", []) + perm["roles"][role].get("read_deny", [])
    deny_write = perm.get("frozen", {}).get("paths", []) + sb.get("deny_write", [])

    def absolute(p: str) -> str:
        return os.path.expanduser(p) if p.startswith("~") else str(ROOT / p)

    return {
        "sandbox": {
            "enabled": bool(sb.get("enabled", True)),
            "failIfUnavailable": bool(sb.get("fail_if_unavailable", True)),
            "allowUnsandboxedCommands": bool(sb.get("allow_unsandboxed", False)),
            "autoAllowBashIfSandboxed": bool(sb.get("auto_allow_bash", False)),
            "filesystem": {
                "allowWrite": [absolute(p) for p in sb.get("extra_write", [])],
                "denyWrite": [absolute(p) for p in deny_write],
                "denyRead": [absolute(p) for p in deny_read],
            },
            "network": {"allowedDomains": sorted(domains)},
        },
        "env": dict(lim.get("session", {}).get("env", {})),
    }


def session_flags() -> list[str]:
    s = load("limits").get("session", {})
    flags = []
    if s.get("exclude_dynamic_prompt"):
        flags.append("--exclude-dynamic-system-prompt-sections")
    if s.get("no_session_persistence"):
        flags.append("--no-session-persistence")
    return flags


def mcp_config(role: str) -> dict[str, Any]:
    servers: dict[str, Any] = {}
    for tool in granted_tools(role).values():
        server = tool.get("mcp_server")
        if server:
            servers[server["name"]] = {k: v for k, v in server.items() if k != "name"}
    return {"mcpServers": servers}


# ------------------------------------------------------------ usage, quota


def today_rows() -> list[dict[str, Any]]:
    day = time.strftime("%Y-%m-%d", time.gmtime())
    return [r for r in read_rows(USAGE) if str(r.get("ts", "")).startswith(day)]


def quota(role: str) -> int:
    g = load("limits")["global"]
    rows = today_rows()
    if len(rows) >= g["daily_sessions"] or sum(r.get("usd", 0.0) for r in rows) >= g["daily_usd"]:
        return 4
    if sum(1 for r in rows if r.get("role") == role) >= role_limits(role)["daily_sessions"]:
        return 3
    return 0


def record(role: str, job: str, log: str) -> None:
    try:
        out = json.loads(Path(log).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        out = {}  # killed by timeout or memory: an empty log is itself the finding
    u = out.get("usage", {}) or {}
    row = {
        "ts": now(), "role": role, "job": job,
        "usd": float(out.get("total_cost_usd") or 0.0),
        "input_tokens": int(u.get("input_tokens", 0) or 0),
        "output_tokens": int(u.get("output_tokens", 0) or 0),
        "cache_read_tokens": int(u.get("cache_read_input_tokens", 0) or 0),
        "cache_write_tokens": int(u.get("cache_creation_input_tokens", 0) or 0),
        "turns": out.get("num_turns"),
        "seconds": round((out.get("duration_ms") or 0) / 1000),
        "result": out.get("subtype") or "no-result",
    }
    append(USAGE, row)
    if row["result"] != "success":
        event("session_limit", f"{role} session for {job} ended with {row['result']}", job)


def usage(as_json: bool) -> None:
    rows, lim = today_rows(), load("limits")
    table = {}
    for role in active_roles():
        mine = [r for r in rows if r.get("role") == role]
        table[role] = {
            "sessions": len(mine), "quota": role_limits(role)["daily_sessions"],
            "usd": round(sum(r.get("usd", 0.0) for r in mine), 2),
            "tokens": sum(r.get("input_tokens", 0) + r.get("output_tokens", 0) for r in mine),
        }
    total = {"sessions": len(rows), "quota": lim["global"]["daily_sessions"],
             "usd": round(sum(r.get("usd", 0.0) for r in rows), 2), "usd_cap": lim["global"]["daily_usd"]}
    if as_json:
        print(json.dumps({"roles": table, "total": total}))
        return
    for role, r in table.items():
        print(f"{role:18} {r['sessions']}/{r['quota']} sessions  ${r['usd']:.2f}  {r['tokens']} tokens")
    print(f"{'today':18} {total['sessions']}/{total['quota']} sessions  ${total['usd']:.2f} of ${total['usd_cap']:.2f}")


# ------------------------------------------------------------------- brief


def rulings(role: str, kind: str) -> list[str]:
    """The person's answers that bind this role and job kind, as short lines."""
    questions = load_optional(PLAYBOOK / "questions.toml").get("question", [])
    answers = load_optional(PLAYBOOK / "answers.toml").get("answers", {})
    lines = []
    for q in questions:
        a = answers.get(q.get("id", ""))
        if not a:
            continue
        roles, kinds = q.get("roles", ["*"]), q.get("kinds", ["*"])
        if ("*" in roles or role in roles) and ("*" in kinds or kind in kinds):
            lines.append(f"- {q['id']}: {q.get('question', '').strip()}\n  ANSWER: {str(a.get('answer', '')).strip()}")
    return lines


def brief(job: str, role: str, kind: str) -> None:
    path = BRIEFS / f"{job}.md"
    if not path.exists():
        die(f"no brief for {job}: the manager writes harness/board/briefs/{job}.md before dispatching", 5)
    own = path.read_text(encoding="utf-8").splitlines()
    if len(own) > BRIEF_MAX_LINES:
        own = own[:BRIEF_MAX_LINES] + [f"(brief cut at {BRIEF_MAX_LINES} lines)"]
    perm, spec = load("permissions"), role_limits(role)
    tools = granted_tools(role)
    out = ["\n".join(own), "## Your permissions (from harness/governance/; do not read those files)"]
    for name, tool in tools.items():
        cmd = project_command(tool["command"]) if tool.get("command") else ""
        out.append(f"- {tool.get('summary', name)}" + (f": `{cmd}`" if cmd else ""))
    out.append("- You may write: " + ", ".join(perm["roles"][role].get("write", [])) +
               f", and harness/board/handoffs/{job}.md")
    deny = perm.get("common", {}).get("read_deny", []) + perm["roles"][role].get("read_deny", [])
    out.append("- You may not read: " + ", ".join(deny))
    out.append("- Anything else is refused. Need more? Ask in your handoff; never work around a block.")
    out.append("## Your limits")
    out.append(f"- {spec['max_turns']} turns, {spec['timeout_minutes']} minutes, "
               f"${spec['max_usd_per_session']:.2f}; Bash network: "
               f"{', '.join(session_settings(role)['sandbox']['network']['allowedDomains']) or 'none'}")
    out.append("- When about 80% is spent, stop and write the handoff with what you have.")
    principles = PLAYBOOK / "principles.md"
    if principles.exists():
        text = re.sub(r"<!--.*?-->", "", principles.read_text(encoding="utf-8"), flags=re.DOTALL)
        body = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
        out.append("## The person's principles -- follow them as written")
        out.extend(body)
    own_rulings = rulings(role, kind)
    if own_rulings:
        out.append("## The person's answers that apply to you -- follow them as written")
        out.extend(own_rulings)
    print("\n".join(out))


# ------------------------------------------------------- events and notify


def event(name: str, text: str, job: str = "") -> None:
    append(EVENTS, {"ts": now(), "event": name, "job": job, "text": text})


def scan() -> None:
    state = read_state()
    seen_q = set(state.get("questions", []))
    for q in load_optional(PLAYBOOK / "questions.toml").get("question", []):
        qid = q.get("id")
        if qid and qid not in seen_q:
            event("question", f"{qid}: {str(q.get('question', '')).strip()[:160]}", q.get("job", ""))
            seen_q.add(qid)
    seen_h = set(state.get("improvements", []))
    for p in sorted(IMPROVEMENTS.glob("HIP-*.md")) if IMPROVEMENTS.exists() else []:
        if p.stem not in seen_h:
            event("improvement", f"{p.stem}: see harness/improvements/{p.name}")
            seen_h.add(p.stem)
    size = DECISIONS.stat().st_size if DECISIONS.exists() else 0
    if size > state.get("decisions_size", 0):
        event("access_decision", "new entry in harness/governance/decisions.md")
    state.update(questions=sorted(seen_q), improvements=sorted(seen_h), decisions_size=size)
    write_state(state)


def _send(channel: str, cfg: dict[str, Any], e: dict[str, Any]) -> None:
    title = f"harness: {e['event']}" + (f" ({e['job']})" if e.get("job") else "")
    try:
        if channel == "file":
            path = ROOT / cfg["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(f"- {e['ts']} **{e['event']}** {e.get('job', '')} {e.get('text', '')}\n")
        elif channel == "desktop":
            cmd = shutil.which(cfg.get("command", "notify-send"))
            if cmd:
                subprocess.run([cmd, title, e.get("text", "")[:200]], timeout=5, check=False)
        elif channel == "ntfy":
            body = (e.get("text", "") if cfg.get("include_text") else title).encode("utf-8")
            req = urllib.request.Request(cfg["url"], data=body, headers={"Title": title}, method="POST")
            urllib.request.urlopen(req, timeout=5).close()
    except (OSError, subprocess.SubprocessError, KeyError):
        pass  # a failed notification never stops the harness; the file channel is the record


def notify() -> None:
    cfg = load("notify")
    channels, routes = cfg.get("channels", {}), cfg.get("events", {})
    state = read_state()
    rows = read_rows(EVENTS)
    for e in rows[state.get("notified", 0):]:
        for ch in routes.get(e.get("event", ""), routes.get("default", ["file"])):
            if channels.get(ch, {}).get("enabled"):
                _send(ch, channels[ch], e)
    state["notified"] = len(rows)
    write_state(state)


# ---------------------------------------------------------------- validate


def project_problems(project: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for path in (PROJECT, OBJECTIVE):
        if not path.exists():
            problems.append(f"missing {path.relative_to(ROOT)}")
        elif any(PLACEHOLDER in line for line in path.read_text(encoding="utf-8").splitlines()
                 if not line.lstrip().startswith("#")):   # comments may explain the marker
            problems.append(f"{path.relative_to(ROOT)}: still has {PLACEHOLDER} placeholders")
    team = project.get("team", {}).get("roles", [])
    for role in CONTROL_ROLES:
        if role not in team:
            problems.append(f"project.toml: team.roles must include {role}")
    if len(set(team)) != len(team):
        problems.append("project.toml: team.roles lists a role twice")
    if not project.get("commands", {}).get("test"):
        problems.append("project.toml: commands.test is empty; the driver runs it after every job")
    if not project.get("driver", {}).get("branch_prefix"):
        problems.append("project.toml: driver.branch_prefix is empty")
    for table, cmds in (("commands", project.get("commands", {})),
                        ("referee.commands", project.get("referee", {}).get("commands", {}))):
        for name, cmd in cmds.items():
            if not isinstance(cmd, str):
                problems.append(f"project.toml: {table}.{name} must be a string")
            elif SHELL_SYNTAX.search(cmd):
                problems.append(f"project.toml: {table}.{name} uses shell syntax; put it in a script")
            else:
                try:
                    shlex.split(cmd)
                except ValueError as exc:
                    problems.append(f"project.toml: {table}.{name}: {exc}")
    return problems


def ownership_problems(perm: dict[str, Any], team: list[str]) -> list[str]:
    """Two owners of one prefix, or an owner of a frozen path, are both mistakes:
    the guard would quietly pick one, or quietly block every write."""
    problems: list[str] = []
    frozen = perm.get("frozen", {}).get("paths", [])
    owners: dict[str, str] = {}
    for role in team:
        for prefix in perm.get("roles", {}).get(role, {}).get("write", []):
            if prefix in owners:
                problems.append(f"{prefix}: owned by both {owners[prefix]} and {role}")
            owners.setdefault(prefix, role)
            if any(prefix == f or prefix.startswith(f) for f in frozen):
                problems.append(f"{role}: write prefix {prefix} is frozen")
    return problems


def validate() -> int:
    problems: list[str] = []
    try:
        project = load_project()
        perm, tools, lim, notif = (load(n) for n in ("permissions", "tools", "limits", "notify"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        print(f"cannot read project.toml or a governance file: {exc}")
        return 1
    problems += project_problems(project)
    team = project.get("team", {}).get("roles", [])
    problems += ownership_problems(perm, team)
    for role in team:
        missing = [n for n, f in (("permissions.toml", perm), ("limits.toml", lim))
                   if role not in f.get("roles", {})]
        if missing:
            problems.append(f"{role}: on the team but not in {' or '.join(missing)}")
            continue
        spec = role_limits(role)
        if spec.get("model") not in MODELS:
            problems.append(f"{role}: model {spec.get('model')!r} not in {sorted(MODELS)}")
        if spec.get("effort") not in EFFORTS:
            problems.append(f"{role}: effort {spec.get('effort')!r} not in {sorted(EFFORTS)}")
        for key in ("max_turns", "timeout_minutes", "memory_mb", "daily_sessions"):
            if not isinstance(spec.get(key), int) or spec[key] <= 0:
                problems.append(f"{role}: {key} must be a positive integer")
        agent = ROOT / ".claude" / "agents" / f"{role}.md"
        if not agent.exists():
            problems.append(f"{role}: no agent file {agent.relative_to(ROOT)}")
        elif f"model: {spec.get('model')}" not in agent.read_text(encoding="utf-8"):
            problems.append(f"{role}: agent file model differs from limits.toml ({spec.get('model')})")
        if not allowed_rules(role):
            problems.append(f"{role}: no tools granted")
    for name, tool in tools.get("tools", {}).items():
        for r in tool.get("roles", []):
            if r != "*" and r not in perm.get("roles", {}):
                problems.append(f"tool {name}: unknown role {r!r}")
        if tool.get("command"):
            if tool["command"] not in project.get("commands", {}):
                problems.append(f"tool {name}: no command {tool['command']!r} in project.toml")
        elif not tool.get("rules"):
            problems.append(f"tool {name}: no rules")
    for ev, chans in notif.get("events", {}).items():
        for ch in chans:
            if ch not in notif.get("channels", {}):
                problems.append(f"notify event {ev}: unknown channel {ch!r}")
    ntfy = notif.get("channels", {}).get("ntfy", {})
    if ntfy.get("enabled") and PLACEHOLDER in ntfy.get("url", ""):
        problems.append("notify.toml: ntfy is enabled but its url is still the placeholder")
    for p in problems:
        print(p)
    return 1 if problems else 0


# -------------------------------------------------------------------- main


def main(argv: list[str]) -> None:
    if not argv:
        die("no command; see the module docstring")
    cmd, args = argv[0], argv[1:]
    if cmd == "validate":
        sys.exit(validate())
    elif cmd == "roles":
        print("\n".join(active_roles()))
    elif cmd == "config":
        config(args[0])
    elif cmd == "run":
        sys.exit(run_command(args[0]))
    elif cmd == "referee":
        sys.exit(run_referee(args[0], args[1] if len(args) > 1 else "-"))
    elif cmd == "tools":
        print("\n".join(allowed_rules(args[0])))
    elif cmd == "disallowed":
        print("\n".join(disallowed_rules(args[0])))
    elif cmd == "get":
        print(role_limits(args[0])[args[1]])
    elif cmd == "flags":
        print("\n".join(session_flags()))
    elif cmd == "settings":
        Path(args[1]).write_text(json.dumps(session_settings(args[0]), indent=1), encoding="utf-8")
    elif cmd == "mcp":
        Path(args[1]).write_text(json.dumps(mcp_config(args[0]), indent=1), encoding="utf-8")
    elif cmd == "quota":
        sys.exit(quota(args[0]))
    elif cmd == "record":
        record(args[0], args[1], args[2])
    elif cmd == "usage":
        usage("--json" in args)
    elif cmd == "brief":
        brief(args[0], args[1], args[2])
    elif cmd == "event":
        event(args[0], args[1], args[2] if len(args) > 2 else "")
    elif cmd == "scan":
        scan()
    elif cmd == "notify":
        notify()
    else:
        die(f"unknown command {cmd!r}")


if __name__ == "__main__":
    main(sys.argv[1:])

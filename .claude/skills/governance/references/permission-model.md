# The permission model

How `harness/project.toml` and the four policy files in `harness/governance/`
are laid out, and exactly how the programs that read them apply each part. When a permission question
comes up, answer it from this file and the policy, not from memory.

## Who reads what

| File | Reader | When | What it becomes |
|---|---|---|---|
| `project.toml` | the guard, and all of `harness_ctl.py` | every tool call and every session | the team, the `command` tools, and what the driver runs |
| `permissions.toml` | `.claude/hooks/harness_guard.py` | every tool call while `HARNESS_ACTIVE=1` | allow or block, and a `denied` event |
| `permissions.toml` | `harness_ctl.py settings` | starting each session | the sandbox's `denyWrite` (`[frozen].paths`) and `denyRead` |
| `tools.toml` | `harness_ctl.py tools / disallowed / mcp` | starting each session | `--allowedTools`, `--disallowedTools`, `--mcp-config` + `--strict-mcp-config` |
| `tools.toml` | the guard | every allowed call | a `tool_used` event for tools marked `notify_on_use` |
| `limits.toml` | `harness_ctl.py get / settings / quota / flags` | starting each session | `--model`, `--effort`, `--max-turns`, `--max-budget-usd`, the `--settings` sandbox, `timeout`, `systemd-run` memory cap, the quota check |
| `notify.toml` | `harness_ctl.py notify` | after each session | file, desktop and (if enabled) phone notifications |
| all five | `harness_ctl.py validate`, via `run_harness.sh --check` | when the tester or a person validates the setup | a list of problems, or nothing |

## project.toml

| Section | Meaning |
|---|---|
| `[team].roles` | The only roles that exist. Any other role in the policy owns no paths, has no tools and cannot be dispatched. |
| `[commands]` | One plain command each, run without a shell. The driver runs `test` and `status`, **outside** the sandbox. A tool's `command` field grants agents the same command, inside it. |
| `[driver]` | The branch prefix, and the programs that must be installed. |
| `[referee.commands]` | What the driver runs for a referee job of that kind, outside the sandbox. `{item}` becomes the work item's id. |

## permissions.toml

| Section | Meaning |
|---|---|
| `[frozen].paths` | Nobody writes these while armed. The sandbox also denies them to Bash, at the operating-system level. |
| `[frozen].referee_files` | Only the referee writes these. A card with a `scorecard.json` is frozen. |
| `[common].read_deny` | Nobody reads these (Read/Grep/Glob, Bash commands naming them, and the sandbox's `denyRead`). |
| `[[deny]]` | Commands nobody runs: `pattern` (a Python regex, case-insensitive) and `reason` (shown to the agent). |
| `[roles.<r>].write` | The path prefixes the role owns. |
| `[roles.<r>].read_deny` | Extra paths this role may not read. |

**How a write is decided.** The first rule that applies wins:
1. **Frozen** (in the policy, or in the guard's hardcoded floor)? Blocked.
2. **A referee file, or a scored card?** Blocked.
3. **The session's own handoff?** Allowed.
4. **Owner.** The owner is the role with the **longest** matching `write`
   prefix among the roles on the team, and only the owner may write. A path no role owns
   is nobody's.

## tools.toml

One entry per tool, with these fields:
- `summary`: shown in each agent's brief;
- `rules`: Claude Code permission rules;
- `command`: or, instead of `rules`, the name of a `[commands]` entry in
  `project.toml`. It grants `Bash(<that command>:*)`, so arguments may be
  added. While the entry is empty, nobody has the tool;
- `roles`: who has it (`"*"` for everyone);
- `enabled`: the global switch;
- `risk`;
- `network`: domains, merged into the role's sandbox allow-list;
- `notify_on_use`;
- `mcp_server`: for MCP tools, the server's config.

A tool a role does not get is also passed as `--disallowedTools` when it is a
whole tool (WebSearch, Edit, an MCP server). Bash prefixes are not passed that
way, because a deny would also kill a narrower grant. In `-p` mode an
unlisted Bash command is refused anyway.

## limits.toml

- `[global]`: the daily session and money caps for the whole harness.
- `[sandbox]`: on for every session.
  - It fails closed (`fail_if_unavailable`).
  - There is no escape hatch: `allow_unsandboxed = false`, and
    `auto_allow_bash = false`, so a sandboxed command still needs its rule.
  - Writes are allowed inside the repo, plus `extra_write`, minus the frozen
    paths and `deny_write` (`.git/`: no commits even by a script).
- `[session]`: token-saving flags and environment.
- `[defaults]`, then `[roles.<r>]` with only what differs from the defaults.
  `demand` records why that role's quota is what it is.

## What the model cannot see

- **The guard checks Bash by text.** The sandbox is what stops a script an
  agent writes and then runs: it still cannot write a frozen path, read a
  secret, or reach the network.
- **The guard cannot see what WebFetch returns.** Contamination through the web
  (reading a published answer, say) is for the critic to judge.
- **What the driver runs.** The tests, the status command and the referee run
  outside the sandbox, as you. Tests are code that agents wrote, so keep real
  credentials out of the environment that starts the driver, or run the whole
  harness in a container or virtual machine.
- **Interactive sessions.** Without `HARNESS_ACTIVE=1` the guard allows
  everything, and no per-session sandbox is set. The commit gate is the only
  hook active then.

## Changing the policy

Copy the file to `<name>.next.toml`, change it, and comment every change with
its `decisions.md` entry. Then ask for `change_permissions`. A person diffs the
two files and copies the proposal over.

A new role needs all of these together:
- an agent file with a `model:` line;
- `[roles.<name>]` in both `permissions.toml` and `limits.toml`;
- its name in the `roles` of the tools it gets (or it has only the `"*"` ones);
- its job kinds in the `harness-manager` skill and agent file;
- its name in `[team].roles` in `project.toml`, last, which switches it on.

`harness_ctl.py validate` fails if its agent file, permissions or limits are
missing. It cannot check the tools you meant to give it, or the manager's files.

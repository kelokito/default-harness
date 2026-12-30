# The agent harness

A guide for the person who runs the harness. Agents never need this file; they
work from their briefs.

> **Status:** the tests cover the guard, the commit gate, the helper and the
> driver, using a stand-in for Claude. Before you rely on the harness in a
> project, run the sandbox smoke test and watch one real cycle ([Arming](#arming)).
> Nothing runs until you arm it.

- [How a cycle works](#how-a-cycle-works)
- [How work moves](#how-work-moves)
- [Set up a project](#set-up-a-project)
- [Arming](#arming)
- [Day to day](#day-to-day)
- [What keeps it safe](#what-keeps-it-safe)
- [Change the team or tools](#change-the-team-or-tools)
- [Files](#files)
- [Known limits](#known-limits)

## How a cycle works

```
                  you: objective, answers, approvals, commits
                     ^ notifications            | answers.toml, principles.md
                     |                          v
 run_harness.sh, one cycle at a time
   0. status       the project's own status command, if it has one
   1. MANAGER      reads the board and the last handoff; writes one brief
                   and one dispatch line
   2. checks       the dispatch line, the role's daily quota, the brief
   3. WORKER       a new session with only its own tools, folders and limits
      or REFEREE   a fixed command from project.toml; no model involved
   4. record       the job's diff, its cost and what happened; nothing is committed
   5. tests        your test command; if it fails, a human gate opens
```

Every session starts with no memory. What the team knows is in files: the
board, briefs, handoffs, QA reports, reviews and work items. Jobs run one at a
time, so the record is easy to follow.

**Exit codes:** 0 cycles done, 1 error, 20 human gate open, 21 objective met,
22 budget spent, 23 nothing ready, 24 daily quota spent, 30 setup not ready.

## How work moves

```
idea -> card -> build -> verify -> [score] -> review -> [confirm] -> verdict -> [release gate]
planner planner builder  tester    referee    critic    referee      planner    you
```

- **The card comes first.** The planner writes down the problem, the outcome
  and checks that can fail, before anyone builds
  ([template](items/_template/card.yaml)).
- **Someone else checks.** The tester runs the work and gives a `PASS` or
  `FAIL`. The critic looks for reasons the result shouldn't count, and gives an
  `APPROVE` or `REJECT`.
- **A failure is a result.** It's recorded and closed. Trying again takes a new
  card.
- **The steps in brackets are optional.** `score` and `confirm` need a
  [referee](referee-spec.md), which is code that scores work and that agents
  can't edit. It helps when "is it good?" has a number. Cards that need data
  also go through data steps, and an approval from governance.

The manager's full rules are in the
[`harness-manager` skill](../.claude/skills/harness-manager/SKILL.md).

## Set up a project

| File | What to set |
|---|---|
| [`project.toml`](project.toml) | The name, team and commands, and the referee if there is one. `test` is required; keep it fast and offline |
| [`objective.yaml`](objective.yaml) | The mission, baseline, success checks, limits on scope, budget and human gates |
| [`governance/permissions.toml`](governance/permissions.toml) | The folders each role may change, what nobody may read, and banned commands |
| [`governance/limits.toml`](governance/limits.toml) | Time, memory and money. List any caches outside the repo that your commands need, such as `~/.cache/uv` or `~/.npm` |
| [`governance/notify.toml`](governance/notify.toml) | How you're told about things. Phone notifications are off by default, because they use an outside service |
| [`playbook/principles.md`](playbook/principles.md) | Your standing instructions. Every worker session reads them, so keep them short |
| [`board/ideas.yaml`](board/ideas.yaml) | Optional: ideas to start from |

Then check the setup:

```bash
python3 harness/tools/harness_ctl.py validate            # no output means no problems
python3 -m unittest discover -s harness/tests            # uses your real policy
```

**If `python3` is older than 3.11**, put a newer one first on `PATH` in any
terminal where you start Claude Code or the harness. The hooks and the helper
use the same `python3`. With uv:

```bash
export PATH="$(dirname "$(uv python find 3.12)"):$PATH"
```

## Arming

Arming is always your step. These steps match jobs J-0001 to J-0003 on the
[board](board/jobs.yaml); mark each job `done` there when you finish it.

1. **Set up the project** (J-0001), as above. If you need a referee, build it
   now in an interactive session, and review it yourself.
2. **Review the policy** (J-0002). In Claude Code, ask for the `governance`
   agent to run `permissions-review`. Apply the proposals you agree with.
3. **Register the hooks.** Copy
   [`settings.example.json`](settings.example.json) to `.claude/settings.json`,
   or merge its entries into yours. The commit gate starts working in all your
   Claude Code sessions in this project. The guard stays off until the driver
   turns it on (`HARNESS_ACTIVE=1`). Both need Python 3.11+: with an older
   `python3`, the armed guard blocks every call.
4. **Verify** (J-0003). Ask for the `tester` agent to run `verify-harness`,
   including the sandbox smoke test with you. Continue only on a `PASS`.
5. **Commit the setup and create a branch:** `git switch -c harness/run-1`.
   The driver refuses to run on a branch without that prefix.
6. **Run one cycle:** `harness/run_harness.sh 1`. Read the brief, the handoff,
   `board/changes/<job>.diff`, `board/notifications.md` and
   `python3 harness/tools/harness_ctl.py usage`.
7. **Then run more:** `harness/run_harness.sh` runs up to 10 cycles.

## Day to day

| When | What you do |
|---|---|
| `board/HUMAN.md` exists | The harness has stopped. Make the decision it asks for, then delete the file |
| There's a new question in `playbook/questions.toml` | Answer it in `playbook/answers.toml`. Agents it applies to must follow your answer from then on |
| Governance proposes a policy change (`governance/*.next.toml`) | Compare it with the current file, and copy it over if you agree |
| The manager proposes a harness change (`improvements/HIP-NNN.md`) | Apply or reject it, and update its `status`. The manager later checks whether it helped |
| Work is ready to keep | Review the diffs, then commit it yourself or ask Claude to |

**The commit gate** reads your latest message. "Commit this" allows a commit,
and "commit and push" allows both, for that message only. A push needs either
an approved commit or a git word, such as "push the branch"; "push the code"
alone isn't enough. While the harness runs, nothing can be committed.

## What keeps it safe

| Protection | What it prevents |
|---|---|
| **One owner per path**, and frozen files nobody can change | Agents overwriting each other, or changing the rules that judge them |
| **Separate roles** for building, testing, reviewing and granting access | Agents approving their own work or access |
| **The sandbox** for agents' shell commands: no network unless a tool needs it, no writes to frozen files or `.git/` | A script doing what the guard can't see |
| **Tool lists** for each role; no MCP servers unless you enable them | Tools nobody decided to allow |
| **Limits** on time, memory, turns and money, plus daily quotas | Runaway sessions and bills |
| **Cards and referees** that can't change after scoring | Deciding what success means after seeing the result |
| **Human gates** and the commit gate | Releases, schedules, new access or commits you didn't approve |

The guard blocks everything if it can't read its policy. Even if the policy is
wrong, it always protects `.claude/`, `project.toml`, the four policy files,
the driver, `harness/tools/` and `harness/tests/`. The
[permission model](../.claude/skills/governance/references/permission-model.md)
has the exact rules.

Every project command runs without a shell. The limits in `limits.toml` are
starting guesses. Real costs go to `harness/logs/usage.jsonl`, and the weekly
audit uses them to suggest better limits.

## Change the team or tools

Make these changes while the harness isn't running, then run `validate` and the
harness tests.

**Turn a role on or off:** edit `[team].roles` in `project.toml`. A role needs
its agent file and skill in `.claude/`; if they weren't installed, copy them
from the default-harness repo. `harness-manager`, `governance`, `tester` and
`critic` are always required. If you replace `planner` or `builder`, give
another role their paths and job kinds.

### Add a role

1. Add `.claude/agents/<role>.md`, with a `model:` line, and a skill if it
   needs one.
2. Add `[roles.<role>]` to `permissions.toml` and `limits.toml`, and add the
   role to its tools in `tools.toml`.
3. Add its job kinds to the `harness-manager` agent and skill.
4. Add it to `[team].roles`.

### Add a tool

Add an entry to [`governance/tools.toml`](governance/tools.toml), as narrow as
possible. Use `command` for something in `[commands]`, or `rules` for anything
else. List any domains it needs under `network`. Set `notify_on_use = true` for
anything high-risk. Avoid broad rules such as `Bash(python3:*)`, which can run
anything.

## Files

```
harness/
  project.toml            this project's team and commands
  objective.yaml          what success means
  run_harness.sh          the driver; --check validates and starts nothing
  tools/harness_ctl.py    turns the settings into each session's tools and limits
  tests/                  the harness's own tests
  settings.example.json   the hooks to register when arming
  referee-spec.md         when to build a referee, and what it must do
  data-catalog.yaml       what each dataset is (data-engineer)
  governance/             the four policy files, plus data-register.yaml;
                          later, proposals, decisions.md and audits/
  playbook/               your principles and answers; the agents' questions
  prompts/                the manager and worker prompts
  board/                  jobs, ideas, briefs/ and handoffs/; at run time also
                          changes/, HUMAN.md, the manager's log and notifications
  items/                  one folder per work item, plus the card template
  improvements/           proposed changes to the harness
  qa/  reviews/  reports/  ops/    what the tester, critic, dataviz and ops roles write
  logs/                   session logs, costs and events (not in git)

.claude/
  agents/  skills/        one agent file per role, and the skills they load
  hooks/                  harness_guard.py and commit_gate.py
```

Anyone who can see your repo can read its committed cards, briefs, handoffs and
reports, so check what they contain before you push to a public repo.

## Known limits

- **The tests don't use real Claude sessions or the real sandbox.** The smoke
  test and your first cycle do. Check there that your commands work offline in
  the sandbox.
- **The driver runs your test, status and referee commands outside the
  sandbox, as you.** Tests include code that agents wrote. Keep real
  credentials out of the terminal that starts the driver. For more isolation,
  run the whole harness in a container or virtual machine.
- **The sandbox only covers shell commands.** The guard checks the file tools,
  but `read_deny` only covers paths inside the project. Nothing here stops the
  Read tool from opening a file elsewhere on your computer.
- **The guard checks the text of commands, not what they mean.** It can block a
  harmless command that mentions a frozen path, and the sandbox has to catch
  what the guard misses. In interactive sessions, only the commit gate is on.
- **Memory limits need a working `systemd-run --user`.** If the program isn't
  installed, the driver warns you and sets no limit.
- **The driver needs Bash 4 or later** and the `timeout` command. macOS
  includes neither, so install both first.
- **An agent's commands can match more than you expect.** A tool with `command`
  also allows extra arguments, so choose commands whose options are safe.

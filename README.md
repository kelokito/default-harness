# default-harness

A team of Claude Code agents you can add to any project. They work toward an
objective you define, one small job at a time, and nothing is released,
committed or given more access without your say.

- A **manager** picks one job per cycle and writes a short brief for it.
- **Workers** plan, build, test and review. Each has its own folders, tools
  and limits, and nobody checks their own work.
- A **guard** and a **sandbox** enforce those rules, so they don't depend on
  an agent following its prompt.
- **You** set the objective, answer questions, and decide at every human gate.

## Use it in a project

The harness needs Python 3.11+, git, Claude Code and, on Linux, `bubblewrap`
and `socat`.

```bash
python3 install.py ../my-project                                   # the core team
python3 install.py ../my-project --with data-engineer,ml-engineer  # plus specialists
python3 install.py ../my-project --dry-run                         # only list the files
```

The installer never overwrites a file. If one already exists, it lists the
conflicts and changes nothing. It doesn't register the hooks or start anything.

Then, in your project:

1. **`harness/project.toml`**: set your commands. Only `test` is required.
2. **`harness/objective.yaml`**: say what success means and what to compare
   results with.
3. **`harness/governance/permissions.toml`**: set which folders each role may
   change. The defaults assume `src/`, `tests/` and `docs/`.
4. Run `python3 harness/tools/harness_ctl.py validate`. It lists missing
   settings and mistakes it finds.
5. Follow "Arming" in [`harness/README.md`](harness/README.md#arming).

## The team

| | Roles |
|---|---|
| **Core** (always installed) | `harness-manager`, `planner`, `builder`, `tester`, `critic`, `governance` |
| **Optional** (`--with`) | `ops-engineer`, `data-engineer`, `data-scientist`, `ml-engineer`, `dataviz-engineer` |

## What's here

| Path | What it is |
|---|---|
| `install.py` | Copies the harness into a project |
| `harness/` | The driver, policy, board and templates ([guide](harness/README.md)) |
| `.claude/` | The agents, their skills, and the hooks |
| `harness/tests/` | Tests that are installed with the harness and use each project's own policy |
| `tests/` | Tests for the installer |

## Change the harness itself

```bash
python3 -m unittest discover -s harness/tests   # the guard, commit gate, helper and driver
python3 -m unittest discover -s tests           # the installer; also tests a full installed copy
```

They need Python 3.11+ and nothing else, and they never start a real Claude
session. If your `python3` is older and you use uv, replace it with
`"$(uv python find 3.12)"`.

To add an optional role to this repo, follow "Add a role" in the
[guide](harness/README.md#add-a-role), but leave `project.toml` alone and add
the role and its skill to `OPTIONAL_ROLES` in `install.py`.

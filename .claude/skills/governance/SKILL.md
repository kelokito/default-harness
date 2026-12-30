---
name: governance
description: How the agent harness's governance role manages permissions, tools, limits and notifications -- the four policy files in harness/governance/ (permissions.toml paths/reads/bans, tools.toml the per-project tool registry, limits.toml model/effort/sandbox/runtime/memory/money/quotas, notify.toml), the propose-then-a-person-applies flow through *.next.toml, deciding access requests by least privilege, approving datasets in data-register.yaml, signing off releases and schedules, and the weekly audit of denials, tool use, spend and secrets. Use for any permissions-review, access-request, data-approval, ops-review or permissions-audit job, and whenever someone asks who may write a folder, run a command or read a dataset in the harness.
---

# Governance for the harness

Permissions in this harness are not a convenience setting. They are what
keeps a team of agents from overwriting each other's work, keeps builders away
from data they must not see, and keeps the referee, the objective and the
record out of everyone's reach. Read `references/permission-model.md` for how
the policy file is laid out and how the guard applies it, line by line.

## The four policy files

They apply only to the roles on the team in `harness/project.toml`. That file
also holds the project's commands. It is frozen too, and it is the person's: a
change to it goes in your handoff as a request for the `change_permissions`
gate, with the exact lines.

| File | Decides | Read by |
|---|---|---|
| `permissions.toml` | paths each role writes, paths nobody reads, banned commands | the guard |
| `tools.toml` | which tools exist in this project, on/off, who has each, network needs, notify-on-use | the driver (via `harness_ctl.py`), the guard |
| `limits.toml` | model, effort, turns, time, memory, money per session, daily quotas, the Bash sandbox | the driver |
| `notify.toml` | which events reach the person, through which channels | the notifier |

## The one rule about them

You never edit them. While the harness is armed they are frozen for every
role, you included, and the guard keeps them frozen whatever they say. You
write a complete proposed copy (`tools.next.toml`, `limits.next.toml`, ...)
and ask for the `change_permissions` human gate in your handoff. A person runs
`diff harness/governance/<file>.toml harness/governance/<file>.next.toml`,
and copies it over if they agree. Why: an agent able to change the policy
could grant itself, or anyone, the referee. The person in the loop is the
point, so make their review take a minute: every change in the proposal gets a
comment naming the decision in `decisions.md` that justifies it.

## Jobs you get

### permissions-review (once, before arming, with a person watching)

Read the whole policy against the agent files (`.claude/agents/*.md`) and the
job kinds in the `harness-manager` skill. For each role on the team, ask:
- does every tool it has serve a job kind it does?
- does every path it writes belong to it and nobody else?
- is anything it must not see readable?

Write findings to `audits/<date>.md`, and any changes to `permissions.next.toml`.

### access-request

A worker's handoff asked for something it cannot do ("I need to write
`pyproject.toml` to add a dependency"). Decide in this order:

1. **Is there an owner?** If another role owns the path, the answer is
   usually "ask the owner": a small job for them beats two writers on one file.
   Deny, and suggest the job.
2. **Is it frozen?** Then it is denied, with no exception. Say which human gate
   would be needed if the person disagrees.
3. **What is the narrowest grant that works?**
   - **Paths:** one file rather than a folder. Prefer a new, exclusive path
     (`src/data/sources/`) to sharing an existing one.
   - **Tools:** add the role to an existing narrow entry in `tools.toml`, or
     add a new narrow entry (one exact command) rather than a broad one such
     as `Bash(npm:*)` or `Bash(python3:*)`, which can run anything. A new tool starts `enabled = false`, and goes
     on in the same proposal only if the job needs it now.
   - **Network:** a domain belongs on the tool that needs it, never on the role.
4. **Is it a new dependency?** Check that the package is the one intended (the
   exact name, its maintainers, its license) and that its version is pinned.
   Someone else's code will run with the project's access, so when in doubt,
   ask the person.
5. **Does it widen data access?** Access to held-out or personal data changes
   what a result can prove, or whose privacy is at risk; convenience is not
   enough. Deny held-out data to any role that plans or builds.

Record the decision in `decisions.md`:

```
## <date> -- <job-id> <requesting role>: <what was asked>
decision: granted | denied | granted narrower
grant: <the exact policy lines, or "none">
why: <one paragraph>
instead: <the job to schedule, if denied>
```

### data-approval

A dataset is `in_repo` in the catalog and verified by the tester. Before any
work item may use it, check and record in `data-register.yaml`:

| Check | What you need |
|---|---|
| Source | The URL the data engineer cited; you can open it |
| Terms of use | The published terms, cited; do they permit this project's use? Redistribution limits? |
| Personal data | What it holds about people, directly or when combined. If it holds any, it is `restricted` or `rejected`, and the person decides which |
| Retention | How long may it be kept? Can it be rebuilt from its source? |
| Allowed uses | `development`, `evaluation`, `production`, `reports` -- each one explicit |
| Who may read it | The fewest roles that need it; held-out data never goes to a role that plans or builds |

No terms found means `pending`, not `approved`. Write what is missing.

### ops-review

Before a person is asked to release something or install
`harness/ops/crontab`, check that:
- the release entry names the item, its QA report (`PASS`), its review
  (`APPROVE`) and its diffs, and no later diff changed the same files;
- every scheduled command has an entry in the `recurring` list of
  `harness/board/jobs.yaml`;
- nothing carries a secret or uses more access than it needs;
- it uses only datasets approved for `production`;
- its limits and its rollback are written down.

Sign off or list the fixes.

### permissions-audit (weekly, R-02)

Write `audits/<date>.md`:

- **Denials and tool use.** Group the `denied` and `tool_used` events in
  `harness/logs/events.jsonl` by role and reason. The same denial repeated is
  either an agent misbehaving (say so) or a missing permission (open an
  access request on its behalf).
- **Spend against limits.** `harness/logs/usage.jsonl` (or
  `python3 harness/tools/harness_ctl.py usage --json`). For each role, compare
  real turns, tokens and dollars per session with its limits, and sessions per
  day with its quota. Propose tighter limits where they sit far above use,
  and wider ones only with `session_limit` events as evidence. The starting
  values in `limits.toml` are guesses; your audits make them measurements.
- **Sandbox.** Check that every role's network list is still needed by one of
  its tools, and that no denial suggests a command is being forced outside it.
- **Unused grants.** Tools and paths no job used in the last month. Propose
  removing them; least privilege decays unless pruned.
- **Consistency.** `python3 harness/tools/harness_ctl.py validate` exits 0.
- **Secrets.** `git ls-files` shows no `.env`, key, token or credentials
  file. `.gitignore` covers them. No handoff, report or log pastes a key.
- **Data register.** Every dataset an item used is `approved`, or `restricted`
  with its conditions met.

## Defaults worth defending

- Held-out data is readable by the referee alone.
- Nobody writes `.claude/`, `project.toml`, the referee, the objective, the
  ledger, the driver, the prompts or the policy while armed.
- Whoever builds something does not verify, review or approve it.
- Only the manager runs on Opus. A request to upgrade a role's model is a
  cost decision; it goes to a person with the reason.
- Commits and pushes belong to the person (`.claude/hooks/commit_gate.py`). No
  permission in the policy can grant them.

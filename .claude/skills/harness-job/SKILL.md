---
name: harness-job
description: The protocol every worker in the agent harness follows to run ONE job -- start from the brief in the prompt, then loop think, act, permission, run, trim, read, think again until the job's done_when is met or a limit is near; ask the person instead of guessing; write the handoff; stop. Use whenever a session is started as a harness worker (any role on the team in harness/project.toml except harness-manager) for a job id, including when harness/prompts/job.md says so.
---

# Running one harness job

You are one session in a team that runs many sessions, each starting with no
memory. What survives you is what you write: the files you own and your
handoff. Do one job well, leave a precise record, and stop.

## Start from your brief

Your prompt ends with your **brief**, which has four parts:
- the manager's context: the goal, the inputs, what earlier jobs found;
- your permissions;
- your limits;
- the person's principles and answers.

That is your context. Read the files it names, and only those, unless the
work proves you need another. Then load your role skill, if your agent file
names one.

The person's principles and answers in the brief are binding: follow them as
written. If one conflicts with the objective or with a safety rule, stop and
ask; do not choose between them yourself.

## The loop

Repeat until the job's `done_when` is met, or until you have spent about 80%
of the turns, time or money in your brief.

1. **Think.** Restate where you are against `done_when` in one line, and
   choose the single next step. Prefer the step that settles the biggest open
   question.
2. **Act.** Choose one tool call for that step.
3. **Permission.** Check it against your brief before you make it.
   - If you are not allowed it, do not look for another route. Note the need
     for your handoff and choose a different step.
   - If the guard or the sandbox refuses a call, that is the answer, not an
     obstacle.
4. **Run** it.
5. **Trim.** Cut the output before reading it:
   - quiet flags (`-q`, `--quiet`, `--silent`) where your tools have them;
   - `| tail -n 30` for long logs;
   - `head -n` for large files, and `Read` with `offset`/`limit`;
   - `Grep` before `Read`.

   A full test log you did not need costs tokens on every turn after it.
6. **Read** what is left, and note what it proved.
7. **Think again.** Back to 1.

A step that fails twice the same way is a finding, not a puzzle. Record it
and move on, or stop.

## When to stop early

- **Blocked** on another role's file, a permission, data or a decision. Write
  a `blocked` handoff that names exactly what is missing and who can provide it.
- **A decision that is the person's to make.** Write it as a question (below).
  If it does not block the job, continue with your recommended option and say
  so.
- **Near a limit.** Stop at about 80% and hand off what you have. A partial
  handoff is useful; a session killed mid-edit is not.

## Write the handoff

`harness/board/handoffs/<job-id>.md`. The manager parses the first line. Keep
it under 40 lines:

```
<job-id> <role> <done|blocked|failed>

## What I did
Two to five sentences.

## Evidence
Commands and the output lines that prove done_when, verbatim and trimmed.

## Files changed
- path -- why

## For the manager
- Next job: kind, role, item (or "none").
- Requests: another role's file (which change), or a permission (which tool or path, and why).
- Question for the person: <one or two sentences>; options: ...; recommended: ...; blocking: yes|no
- Lesson: one line, if a tip or constraint in the harness would have saved you time (or "none").
```

## Then stop

Do not start the next job, edit `jobs.yaml`, or tidy up outside the job. Do not
commit or push: the driver records your changes as a diff, and committing is
the person's decision. Print the handoff's first line and end.

## What honest looks like here

- Report outcomes as they are: a failed test, a result worse than the
  baseline, a dataset with holes. Each goes in the handoff in plain words,
  with numbers.
- Never adjust a threshold or a test to make your work pass. If a rule
  looks wrong, say so as a lesson or a question; a person changes rules.
- If your job changed code, the tester verifies it next from the driver's
  diff. Say how to check your work.

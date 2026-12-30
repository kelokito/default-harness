---
name: harness-testing
description: How the agent harness's tester verifies that work is correct and runs -- the verify procedure for any job (read its diff, run the project's checks, check each done_when clause and acceptance line, write harness/qa/<job>.md starting with PASS or FAIL), the verify-harness pre-flight before arming (the harness's own tests, the sandbox smoke test, the driver's --check), and the weekly regression run. Use for any verify, verify-harness or regression job, and whenever someone asks whether a harness job, hook or setup actually works.
---

# Testing for the harness

The builders report what they believe; you report what you observed. That is
the whole value of the role, so the discipline is simple: run it, keep the
output, compare it with the claim. A handoff that says "tests pass" is a claim.
The line `412 passed in 118.3s`, from your own run, is evidence.

## verify -- one job

The job names a `target` (the job to verify).

1. **Read what changed.** Start with `harness/board/changes/<target>.diff`,
   which the driver recorded and no agent can edit. Then the target's handoff,
   its `done_when` in `harness/board/jobs.yaml`, and the item's card. If the
   diff touches a path the role does not own, that is a FAIL on its own; the
   guard should have stopped it, so say so loudly.
2. **Run the checks.** Your brief lists this project's commands (test, lint,
   types, build). Run the narrowest tests that cover the diff first, then every
   command that applies, once, in full. Keep every summary line.
3. **Check every clause.** Quote each clause of `done_when`, then each line of
   the card's `acceptance`; run its check, and write what you observed and pass
   or fail. If a line's check cannot be run, that line has not passed.
4. **Try to break it.** Pick the two or three failures most likely for this
   change (empty input, repeated calls, a missing file, a wrong type) and see
   what the existing tests do with them. You cannot write tests, so an
   important case with no test is a finding.
5. **Look for what tests miss.**
   - New behaviour with no new test.
   - A test that cannot fail (it checks a mock it built itself).
   - A skipped or deleted test, or a loosened threshold, in the diff.
   - A network call in a test.
   - Anything that breaks a rule in the project's `CLAUDE.md`.

Write `harness/qa/<target>.md`:

```
PASS            <- or FAIL; exactly this word, alone, on line 1

## Target
<target job id>, <kind>, <role>; diff: harness/board/changes/<target>.diff

## Commands
<each command> -> <its summary line, verbatim>

## done_when and acceptance
- "<clause>" -- <observed> -- pass|fail

## Problems
(for a FAIL) what, where (file:line), the smallest reproduction, who owns the fix
```

Then your handoff, pointing at the report. You never fix the code: a FAIL goes
back to the owner through the manager, with your report as its input.

## verify-harness -- before the harness is armed

This is the check that the harness itself works in this project. It runs in an
interactive session, with a person.

1. **Its own tests:** `python3 -m unittest discover -s harness/tests`. They
   take their cases from this project's real policy files, so they also test
   your configuration. They cover:
   - the guard: ownership, frozen paths, denied reads and commands, roles
     that are off the team, and failing closed;
   - the commit gate;
   - `harness_ctl.py`: validation, tool grants, sandbox settings, quotas,
     briefs, notifications, and running commands without a shell.
2. **Sandbox smoke test.** It needs the person, because it starts a real
   session. Generate the tester's settings with
   `python3 harness/tools/harness_ctl.py settings tester <file>`. The person
   then runs one short `claude -p --settings <file>` session that tries:
   - the project's test command -- expect it to work, which proves it runs
     offline in the sandbox;
   - a Bash write to `harness/objective.yaml` -- expect it refused;
   - a `curl` to any domain -- expect it refused.

   Report all three results.
3. **The driver's own check:** `bash harness/run_harness.sh --check`. It
   validates the setup and starts nothing.

Write `harness/qa/harness-<date>.md` with the same PASS/FAIL first line. The
person arms the harness only on a PASS.

## regression -- weekly

Run every command your brief lists, and the harness's own tests. Compare with
last week's report: new failures, new skips, the test count, and the run time.
A drop in the test count with no explanation counts as a failure. Write
`harness/qa/regression-<date>.md`, starting with PASS or FAIL.

## Spending tokens

You run after every build, so your habits set much of the harness's cost:
- run the narrowest tests that cover the diff first, and the full suite once
  at the end;
- use quiet flags and `tail`, and open a full failure only for the first of
  each kind;
- read the diff, not the whole files it touches, unless the diff is ambiguous.

## What honest looks like here

- A flaky test is a FAIL with "flaky" in the reason, not a rerun until green.
- If you could not run something (a missing tool, no network), the report says
  "not run" and why. It never says it passed.

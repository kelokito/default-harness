# HIP-NNN: <one line: the constraint or tip to add>

<!--
A harness improvement proposal. The manager writes one when the same problem
shows up in at least two jobs and a constraint or a tip in the harness would
have prevented it. It never applies itself: the agents' definitions, skills,
prompts and governance files are frozen while the harness runs, and only a
person changes them -- by hand, or by telling an interactive Claude Code
session "apply HIP-NNN". Keep the change small enough to review in a minute.
-->

status: proposed            # proposed | approved | applied | rejected | reverted
kind: tip                   # tip | constraint | quota | tool | permission | process
proposed: YYYY-MM-DD
target: .claude/skills/<skill>/SKILL.md   # the one file it changes
routes_to: person           # person; or governance first, for tool, permission and quota kinds

## Problem
What went wrong, in two or three sentences.

## Evidence
- J-NNNN: <what happened, quoting the handoff, QA report or event line>
- J-NNNN: <the second occurrence; one is an anecdote, two is a pattern>

## Change
The exact text to add or replace in `target`, at most ten lines:

```
<the lines, ready to paste>
```

## Expected effect
What should stop happening, and the cost: every line added to a skill or brief
is read by every session that loads it.

## How we will know
The check the manager runs after the next N jobs of this kind (e.g. "no
tester FAIL citing a missing test in the next 3 build jobs"). If it does not hold, the manager proposes reverting it.

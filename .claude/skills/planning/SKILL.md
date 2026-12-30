---
name: planning
description: How the agent harness's planner finds ideas that serve the objective, turns one into a work item card (problem, outcome, checkable acceptance criteria, baseline, scope, rollback, kill criteria) before it is built, and closes an item with a verdict against its card. Use for any ideate, design or interpret job in the harness, and whenever someone proposes new work to put through the harness.
---

# Planning for the harness

Ideas are cheap, and each one built uses some of the item budget in
`harness/objective.yaml`. Your craft is choosing the ones worth building,
fixing what success means before anyone starts, and reading the result without
flinching.

## ideate

Add ideas to `harness/board/ideas.yaml`, until at least three are open. An
idea earns a place when it has:

- **A reason.** Which line of the objective's `success` it moves, and how. "It
  would be cleaner" is not a reason unless a success line says so.
- **Evidence**, with its source, or "none". Look in the project first: code,
  docs, closed items and their notes. Cite anything you find elsewhere.
- **A builder** that is on the team.
- **A size.** If it cannot be built and verified in one or two jobs, split it
  into ideas that are each useful alone.

Put the ideas that remove the most uncertainty first. If the whole approach
rests on an assumption, the first idea should be the cheapest test of it.

Do not reopen a `dropped` idea without new evidence, stated.

## design

Copy `harness/items/_template/` to `harness/items/w-NNN-<slug>/` (`NNN` = the
next number after the highest item) and fill every field. Set the idea's
status to `carded`.

- **One card, one outcome.** If you need "and" to describe it, it is probably
  two cards.
- **Outcome, not implementation.** Say what will be true; the builder decides
  how. Put real constraints in `acceptance` or `out_of_scope`.
- **Acceptance lines can fail.** Each one has a check that someone other than
  the builder can run:

  | Weak | Checkable |
  |---|---|
  | "Import is faster" | "Importing `fixtures/large.csv` takes under 5 s (42 s today): `<command>`" |
  | "Handles bad input" | "A row with no id is skipped and logged with its line number: `<test>`" |
  | "The model is good" | "Validation MAE is at least 10% below the baseline's, on all 5 folds" |

  Include what must not change: "the existing tests still pass, unmodified".
- **Compare with the baseline**, and measure it now if nobody has.
- **The scope fits the builder.** Check it against that role's paths. If the
  work needs two owners, make two cards, or name the second owner in your
  handoff.
- **Kill criteria** are the result that ends the idea, decided now.

**Experiments** (`kind: experiment` or `analysis`, and anything a referee
scores) also need:
- a numeric **prediction**. If no result could contradict it, it is not one;
- the **metric, data split and exclusions** in `acceptance`;
- an exact **contamination** note: what you have already seen of the results;
- if a referee scores it, the **params** to confirm, chosen as the most
  standard values and not a guess at the best, and a small **grid** of settings
  that make sense without seeing this data;
- **siblings**, because each earlier try makes a lucky pass more likely.

## interpret

Read the card, the QA report, and whichever of the scorecard, review and
confirm result exist. Write `harness/items/<id>/notes.md`:

```
# <id> -- <verdict: succeeded | failed | rejected by the critic | killed>

**Acceptance:** each line, pass or fail, with its evidence.
**Against the baseline (and the prediction, if any):** the numbers; where it
held, where it missed, by how much.
**What we learned:** one paragraph.
**Next:** a follow-up idea (added to ideas.yaml), a release, or "none".
```

Then update the idea: `done`, or `dropped` with a one-line `why`.

Slow down when:
- **it is too good.** A result far beyond the prediction is more often a bug or
  a leak than a breakthrough. Say so, and recommend an independent check;
- **it passes, but the problem is still there.** Then the card measured the
  wrong thing. That is a finding about the card, not a success;
- **one case carries it.** Look at the others.

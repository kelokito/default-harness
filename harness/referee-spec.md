# Referee specification (optional)

A referee is code that scores work and that no agent can run or edit. This
file says when a project needs one and what it must do. A project without one
can ignore this file and leave `[referee.commands]` in `project.toml` empty.

## When to build one

Build one when "is it good?" has a number that an agent could improve without
improving the work: a model's metric, a benchmark, a backtest, a forecast
error. An agent that can touch its own scoring, test data or thresholds can
make any result pass, without even meaning to.

Skip it when the acceptance checks are ordinary tests and observations. The
tester and the critic cover those.

## The contract

Each entry in `[referee.commands]` is a job kind that only the driver runs.
`{item}` becomes the work item's id. Exit 0 means the command ran and wrote its
output, **whatever the score**; a low score is a result, not an error.

| Kind | What it does | Writes |
|---|---|---|
| `baseline` | Scores the objective's baseline, so everyone sees the bar first | `harness/reports/baseline.json` |
| `score` | Scores the card on **development** data, every grid point, against the baseline | `harness/items/<id>/scorecard.json`, a ledger line |
| `confirm` | Scores the card's `params` on **held-out** data, once | `harness/items/<id>/confirm.json`, a ledger line |

`scorecard.json` holds at least:
- the item id, a hash of the card, and a hash of the code that was scored
  (the harness never commits, so these hashes pin what ran);
- the trial number, the metrics for the item and for the baseline, and
  `dev_pass` (true or false).

`confirm.json` holds the same hashes, the metrics and `confirm_pass`.

## Rules it must enforce itself

- **The thresholds come from the card and `objective.yaml`**, never from the
  code being scored.
- **Held-out data is absent, not masked.** Code scored on development data
  must not be able to reach it. Deny it to the builders as well (`read_deny`
  in `permissions.toml`).
- **The ledger is append-only.** `harness/ledger.jsonl` gets one line per
  score and confirm: time, kind, item, both hashes, headline numbers, pass or
  fail. If many attempts are compared, correct for how many there were, and
  count them from the ledger.
- **`score` refuses** an item already in the ledger, a card with empty fields,
  and any dataset that governance has not approved.
- **`confirm` refuses** unless `dev_pass` is true, the first line of
  `harness/reviews/<id>.md` is `APPROVE`, and the card and code hashes still
  match the scorecard. It also refuses a second run.

## Tests it must have

- A planted, real improvement passes. Random or no-change work fails.
- Work that reads held-out data, or the future, is rejected.
- Each refusal above happens.
- The same input gives the same score twice.

## Building it

Build it during job `J-0001`, in an interactive session, before the harness is
armed. A person reviews and merges it. Then:
1. list its code and its tests under `[frozen].paths` in `permissions.toml`;
2. fill in `[referee.commands]` in `project.toml`;
3. add a `[[deny]]` pattern that stops agents from running it directly.

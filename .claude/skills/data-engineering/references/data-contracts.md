# Data contracts

What each field of a `harness/data-catalog.yaml` entry means, the rules that
follow from them, and the pitfalls by type of data.

## Catalog fields

| Field | Meaning |
|---|---|
| `status` | `in_repo` (loader, validation and tests exist), `audit` (exists, not validated), `wanted` (needed, not built) |
| `what` | One line a person understands |
| `where` | Where the data is stored: a path or a table |
| `loader` | The code that reads it; nobody reads the raw files directly |
| `key` | The fields that identify one record; they must be unique |
| `timestamp` | What the time marks (event, measurement, publication, load) and its time zone |
| `available_after` | When a value first became known. Only for time-dependent data |
| `coverage` | The range covered, and which records are missing and why |
| `known_issues` | What anyone using it must know |
| `source` | The URL and terms of the origin |
| `needed_by` | The items waiting for it (for `wanted`) |

## Rules

1. **One loader.** Two ways to read a dataset become two versions of it.
2. **Only what was known.** For anything that predicts or replays the past, use
   a value only from its `available_after` onward. Join backward in time, never
   to the nearest or the next value.
3. **Limited carry-forward.** Give every carried-forward value a maximum age.
   After that it is missing. Otherwise a dead feed looks like a steady one.
4. **Split before fitting.** Anything learned from data (means, encodings,
   imputed values, selected features) comes from the training part only.
5. **Keep related records together.** Records from the same person, device or
   document go on the same side of a split.
6. **Held-out data is out of reach**, not just unused: deny it in
   `permissions.toml`.

## Pitfalls by type of data

| Data | Pitfall | Guard |
|---|---|---|
| Time series | Labels at the start of a period read as its end; local time and clock changes | State what the label means; store UTC |
| Lists of entities | Built from today's list, so the ones that disappeared are missing | Rebuild the list as it was on each date |
| Revised figures | Final values used as if they were known at first | Keep each version and when it was first seen |
| APIs | Results silently cut off at a page limit | Compare counts with an expected total |
| Files and exports | Ids lose leading zeros; wrong encoding or decimal separator | Set the types explicitly; check known records |
| Text and images | Near-copies on both sides of a split | Remove duplicates before splitting |
| Labels | Made with information from after the prediction | Record how and when each label was made |
| Personal data | Identifiable when combined, even without names | Collect the minimum; governance decides |

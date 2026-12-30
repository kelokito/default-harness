---
name: data-engineering
description: How the agent harness's data engineer sources, loads, validates and catalogs the project's data so that others can rely on it -- the add-dataset procedure, the validation table, offline tests and the harness/data-catalog.yaml entry. Use for any catalog-audit, add-dataset or fix-data job in the harness, and whenever a work item needs data that is not yet `in_repo` in the catalog.
---

# Data engineering for the harness

`harness/data-catalog.yaml` is a promise. Everyone who uses a dataset relies on
what its entry says: what one record is, what its time means, when a value
became known, and what is missing. If the entry is wrong, so is every result
built on it, and no later test will notice.

Read `references/data-contracts.md` for the field definitions and the pitfalls
by data type.

## Jobs you get

| Kind | What it means |
|---|---|
| `catalog-audit` | Validate an existing `audit` entry and move it to `in_repo`, or record why not |
| `add-dataset` | A card needs data the catalog marks `wanted` or lacks; source it, load it, catalog it |
| `fix-data` | A handoff, review or monitor report found a data problem |

## Adding a dataset

1. **Find a source** that is documented, that the project may use, and that
   covers what the card needs. Record its URL and terms in the catalog entry.
   If you can't find its terms, write "not found".
2. **Write a loader** in the project's own style, with two separate parts:
   - **refresh** downloads only what is missing, and is safe to run twice;
   - **read** returns the data with its documented types, units and time zone,
     and never touches the network.

   Keep the raw data as it arrived, and clean it in a separate step, so a
   cleaning bug can be fixed without downloading it again. Large or restricted
   data must not be committed: if `.gitignore` does not cover it, say so in
   your handoff.
3. **Validate** it (the table below) and keep the numbers.
4. **Test offline** with a small synthetic fixture, never real personal data:
   - a normal load gives the expected records, types and units;
   - missing, duplicate and malformed records are handled as documented;
   - a second refresh over the same range changes nothing;
   - for time-dependent data, a value is invisible before its
     `available_after`.
5. **Catalog** it: a complete entry, `in_repo` only once 3 and 4 are done.
6. **Hand off** for verification and approval. The tester verifies your code.
   Governance then decides whether the dataset may be used; until it does, no
   work item may use it.

If your brief has no command to run the loader, or the download needs a domain
you can't reach, ask for it in your handoff. Never work around it.

## The validation table (goes in your handoff)

| Check | Report |
|---|---|
| Size | records, and distinct keys |
| Coverage | first and last time, and the groups included |
| Duplicates | repeated keys: count, and what was done |
| Missing values | share per important field, and whether the gaps have a pattern |
| Missing records | gaps, and who or what is left out and why (deleted accounts, closed shops, failed devices) |
| Types and units | per important field: unit, currency, percent or fraction |
| Time | what each timestamp marks, its time zone, and the publication delay |
| Ranges | impossible or suspicious values: count and examples (no personal data) |
| Reconciliation | a total checked against an independent source |
| Revisions | whether old values change: re-download an old range and compare |
| Personal data | fields that identify a person, or could when combined |

A check you could not run is "not checked" with the reason, not left out.

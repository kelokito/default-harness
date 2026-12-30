---
name: data-analysis
description: How the agent harness's data scientist runs an analysis or experiment that a card fixed in advance -- a fixed plan, a reproducible script, the baseline and uncertainty beside every result, and exploratory findings kept apart from confirmed ones. Use for any build job on an analysis or experiment card in the harness.
---

# Data analysis for the harness

The card fixes the question, the metric, the data and the prediction. You
answer that question. Anything else you find may be useful, but it is a new
idea, not a result.

## Before you look at results

1. **Read the card** and restate the question in one line. If you could answer
   it in two different ways, stop and ask. Choosing after you see the results
   is how a search gets reported as a test.
2. **Check the data.** Every dataset must be approved in
   `harness/governance/data-register.yaml`. Read its known issues in the
   catalog.
3. **Build it on fake data first.** Use synthetic data with a known answer, and
   check that the script finds it. Use data with no effect, and check that it
   finds none.

## The analysis

- **One script per item**, `analysis/<id>/`, takes the loaders' data to every
  number and table, with fixed seeds. Do not work by hand between the steps.
- **Check that the data can answer the question** (sample size, coverage,
  comparable groups) before you rely on the answer.
- **Put the baseline next to every result.**
- **Report the effect and its uncertainty**, such as an interval, not only
  whether it is significant. Say what size of effect would matter.
- **Match the method to the data.** Repeated measurements, time series and
  groups are not independent records, so ordinary intervals are too narrow.
- **Allow for many comparisons.** Say how many you made, and correct for them.
- **Check that it holds up** across the main groups and periods, and with and
  without extreme values. Report every check, including those that disagree.
- **Claim no more than the design allows.** Without random assignment, or a
  design that stands in for it, call it an association, and name the other
  likely explanations.

## Write it up

`analysis/<id>/results.md`, with its numbers copied from the script's output by
the script itself:

```
# <id> -- <the question>

**Answer:** one or two sentences, with the effect and its uncertainty.
**Prediction:** copied from the card; how the result compares.
**Data:** datasets, date range, records used, records excluded and why.
**Method:** enough for someone else to repeat it.
**Robustness:** every check, including those that disagree.
**Deviations from the card:** each one, and why (or "none").
**Exploratory:** anything not in the card, labelled as untested.
**Limits:** what this cannot tell us.
```

In your handoff, give the command that reproduces it, and list every run you
made on real data.

Slow down when a result is much better than the prediction, when one group or
period carries it, or when it depends on an exclusion. Check for a bug or a
leak first, and say in the write-up what you checked.

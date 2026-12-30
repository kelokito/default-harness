---
name: ml-engineering
description: How the agent harness's ML engineer builds a model that a card describes -- the simple baseline first, splits that match how the model will be used, everything fitted on training data only, every run recorded, and the tests that keep it honest. Use for any build job on a model card in the harness.
---

# ML engineering for the harness

A model has to beat the simplest thing that could work, on data it has never
influenced, by enough to be worth its extra cost and complexity. Most model
results that look great and then fail in use come from a leak or from too many
tries. The steps below are built to prevent both.

## Build order

1. **Baseline first.** Build the card's baseline (a rule, the mean, the last
   value, a linear model, or the current version) and evaluate it with the same
   code as the model. If the baseline already meets the card, say so.
2. **Split like real use.** The split should copy how the model will be used:

   | In use, the model predicts... | Split by |
   |---|---|
   | the future | time, with a gap at least as long as the label's window |
   | new people, devices or documents | group: each one on one side only |
   | more of the same, independent cases | random, stratified if classes are rare |

   If the card's split does not match, stop and ask. Do not change it yourself.
3. **Fit on training data only.** Scaling, encoding, imputation, feature
   selection, thresholds and early stopping are all fitting. Put them in one
   pipeline that is fitted inside each fold. Tune on validation data inside the
   training part.
4. **Use only what is known at prediction time.** For each feature, ask whether
   its value would exist at that moment. Use `available_after` in the catalog.
5. **Then the model**, with the card's settings.

## Evaluate

- Use development data only. The held-out data belongs to the referee, or to
  the person if the project has no referee.
- Report the card's metric for the model and the baseline, per fold and over
  several seeds. Show the spread, not only the best or the mean.
- Break the errors down by the groups that matter, and look at the worst ones.
- If decisions use predicted probabilities, check their calibration.
- Report the cost: training time, prediction time and model size.
- **Record every run** (settings, seed, code state, result) in a log that the
  code writes. List them all in your handoff, with what you changed after each;
  the critic counts them as tries.

## Tests

Keep them fast: small synthetic data and a tiny model.

- With a planted signal, the model beats the baseline. With shuffled labels,
  it does not.
- No record or group is on both sides of a split, and any time gap is respected.
- Changing the evaluation rows does not change anything that was fitted.
- For time-dependent features, removing later data does not change earlier
  values.
- A saved model, once loaded, gives the same predictions.
- The same seed gives the same result, or the test states its tolerance.

## Slow down when

- **it is too good.** Remove the strongest feature and see what happens. One
  feature that explains everything is usually a leak;
- **one fold or seed carries it.** Then the gain is not stable;
- **training is good and validation is not.** Simplify before adding anything.

If your brief has no command to train with, or a run needs more memory or time
than your limits allow, ask for it in your handoff. Do not shrink the data
silently to make it fit.

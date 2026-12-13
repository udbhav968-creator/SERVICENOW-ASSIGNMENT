# ECHO evaluation

Generated from `backend/` with `python -m nexus.evaluate --md ../docs/EVALUATION.md`. Do not edit by hand.

**960 synthetic journeys** from 16 scenario types (8 truly failed, 8 fine, including tricky fine cases).
These numbers measure ECHO against our own definition of a failed journey. They catch regressions and show
which detectors are noisy. They are not evidence from real students; case managers' verdicts replace them.

## Headline

| Cut-off | Precision | Recall | F1 | False-positive rate |
|---|---|---|---|---|
| Alert (level = failing) | 100% | 80% | 89% | 0% |
| Watchlist (failing or at risk) | 86% | 99% | 92% | 16% |

## By scenario

| Scenario | Truly failed | Alerted | Alerted or watched | Median days to alert |
|---|---|---|---|---|
| ping pong | yes | 98% | 100% | 3.0 |
| long chain | yes | 48% | 95% | 5.0 |
| false close | yes | 100% | 100% | 5.0 |
| ghosted by department | yes | 40% | 100% | 14 |
| silent after handoff | yes | 100% | 100% | 2.0 |
| fix failed | yes | 100% | 100% | 0.0 |
| drifting | yes | 100% | 100% | 7.5 |
| retell and stuck | yes | 55% | 100% | 3.0 |
| quick help | no | 0% | 0% |  |
| in progress | no | 0% | 0% |  |
| legit handoff | no | 0% | 12% |  |
| approval round trip | no | 0% | 100% |  |
| sorted and quiet | no | 0% | 20% |  |
| low urgency slow | no | 0% | 0% |  |
| verifying recent | no | 0% | 0% |  |
| owned recovery | no | 0% | 0% |  |

For fine journeys, the *alerted* column is the false-alarm rate for that scenario.

## By detector

| Detector | Fired on | Precision (share that were truly failed) |
|---|---|---|
| Circular referral | 164 | 63% |
| Long referral chain | 76 | 100% |
| False completion | 60 | 100% |
| Stalled case | 392 | 95% |
| Student went quiet | 237 | 92% |
| Quiet, possibly sorted | 48 | 0% |
| Repeated explanation | 180 | 100% |
| Help didn't work | 60 | 100% |
| Unverified help | 0 | n/a |
| Journey drifting | 241 | 100% |

## Fairness by cohort

Students in the `low_access` cohort are simulated as replying 2-4 days later (limited phone or internet).
Detectors never see cohort tags; this table shows whether outcomes differ anyway.

| Cohort | Journeys | Recall (alert) | False alarms: alert | False alarms: watchlist | Watchlist gap vs. no tag | 'Went quiet' on fine journeys |
|---|---|---|---|---|---|---|
| none | 697 | 80% | 0% | 17% | +0 pts | 12 |
| international | 59 | 81% | 0% | 14% | -3 pts | 0 |
| disability | 97 | 82% | 0% | 19% | +2 pts | 4 |
| low_access | 107 | 80% | 0% | 12% | -5 pts | 2 |

No cohort's false-alarm rate is more than 5 points above students with no tag.

## Learning weights from verdicts

Logistic regression on 672 journeys, scored on the other 288. In production the same function takes case managers' verdicts.

| Rule | Precision | Recall | F1 |
|---|---|---|---|
| Current hand-set weights (ECHO's real verdicts) | 100% | 79% | 88% |
| Learned weights | 99% | 94% | 96% |

| Detector | Suggested weight on the 0-100 scale |
|---|---|
| loop | 6 |
| chain | 34 |
| close | 13 |
| stall | 76 |
| silent | 36 |
| quiet | 0 |
| retell | 52 |
| vno | 35 |
| unver | 0 |
| drift | 48 |

Suggested weights are a starting point for review, not an automatic change: a detector that rarely fires in this
data (or never fires on failed journeys) gets a weight near zero, which says more about the data than the detector.

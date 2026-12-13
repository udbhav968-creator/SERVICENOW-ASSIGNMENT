# Demo script (about 4 minutes)

Open `demo/index.html` on the **Command center**. Keep "Reset demo" ready.

## 1. The problem in one sentence (20 s)
> "A student asks for help, gets referred, and never receives it. The referral system says it was completed. We built the layer that checks whether the student was actually helped."

## 2. The number that sells it (30 s)
Point at the headline and the left card.
> "Five journeys are failing right now. The old process says 22 cases are closed. Only 8 are confirmed by the student. Fourteen cases look done but nobody knows if anyone was helped."

## 3. One failed journey (60 s)
Click **Open this journey** (Ananya Rao).
> "Advising, Counselling, Financial Aid, and back to Advising. She has told the same story three times and has stopped replying. Every department closed its own ticket."

Point at the loop arc, then at **What ECHO found**: circular referral, no progress for 8 days, student went quiet, marked complete but nobody helped, told the same story 3 times.
> "Each flag has a plain-English reason. Nothing here is a black box."

Show the **Context passport**: counselling note withheld, no consent.
> "The next department starts informed. The student decides what is shared."

## 4. Fix it (45 s)
Click **Do it now** on *Stop the loop*. Risk drops from 100 to 24.
> "One owner, one joint meeting. Now watch the Verify layer."

Click **Advance a day** four times (support lands on day 2, the check-in goes out on day 3, the student answers on day 4). Status goes to *Support given, verifying*, then *Resolved and confirmed by student*.
> "The case only closes when the student says it worked."

## 5. The student side (45 s)
**Student intake** → click *Fees and stress* → **Understand my request**.
> "Free text in. Category, urgency, who acts first, and what gets shared, out. If the message mentions self-harm, urgency goes critical and the emergency numbers appear. A model cannot override that."

Click **Create case and route it**.

## 6. ServiceNow (30 s)
Switch to a terminal: `python -m nexus.sn_demo`.
> "Same engine, running against the ServiceNow Table API. 38 cases scanned, 30 flags written back, 5 failing journeys handed to the case-manager group. Run it again and nothing changes: it is idempotent. Inside an instance the same rules run as a Script Include on a scheduled job."

## 7. Close (20 s)
> "Referral systems measure activity. NEXUS measures outcomes. No student lost, no referral forgotten."

## If something goes wrong
* The page keeps state in the browser: **Reset demo** restores day 0, **Undo** reverts one step.
* No terminal? Show the **How it works** tab: it has the architecture, detectors and safeguards.
* The AI intake falls back to built-in rules outside Claude. That is by design; say so rather than apologising.

# Demo script (about 5 minutes)

Open `demo/index.html` on the **Command center**. (Optional extra for technical judges: run the backend and open `http://localhost:8000` to show the same ideas on the real API: the case brief with each reason linked to its events, the queue and the insights.) Click **Reset demo** first. **Undo** reverts one step if you click the wrong thing.

## 1. The problem in one sentence (20 s)
> "A student asks for help, gets referred, and never receives it. The referral system says it was completed. We built the layer that checks whether the student was actually helped."

If you ran the survey (`docs/SURVEY.md`), say your real number here: *"Of 34 students we asked, 11 were sent to three or more offices for one problem."*

## 2. The number that sells it (30 s)
Point at the headline and the left card.
> "Six journeys are failing right now. The old process says 22 cases are closed. Only 8 are confirmed by the student. Fourteen cases look done, but nobody knows if anyone was helped."

## 3. One failed journey (60 s)
Click **Open this journey** (Ananya Rao).
> "Advising, Counselling, Financial Aid, and back to Advising. Sixteen days, no help. She has told the same story three times and has stopped replying. Every department closed its own ticket."

Point at the loop arc, then at **What ECHO found**: circular referral, no progress for 8 days, went quiet, no help after 16 days, marked complete but nobody helped, told the same story 3 times.
> "Each flag has a plain-English reason. Nothing here is a black box."

Show the **Context passport**: counselling note withheld, no consent.
> "The next department starts informed. The student decides what is shared."

## 3b. Replay: the day ECHO would have caught it (30 s)
Scroll to **Replay** on the same page and press **Play**. The journey map redraws day by day and stops on the first day the journey was flagged.
> "This is the day a human could have stepped in. In this demo data it is 8 days before anyone would have looked. The 9 flagged journeys have waited 36 student-days between them. That number is replayed from the recorded events, not estimated."

Hands-free backup: in the live console (`/app/live.html`) press **Guided tour (3 min)**. It walks the whole story in ten steps and only appears in open demo mode.

## 4. Fix it (45 s)
Click **Do it now** on *Stop the loop*. Risk drops from 100 to 0.
> "One owner, one joint meeting. Now watch the Verify layer."

Click **Advance a day** four times: support lands on day 2, the check-in goes out on day 3, and the student answers on day 4. The status goes to *Support given, verifying*, then *Resolved and confirmed by student*.
> "The case only closes when the student says it worked."

## 5. The student's side (45 s)
Click **See what the student sees** on any case, or **Student view** in the menu, and pick *Fatima Sheikh*.
> "This is all the student sees: who has the case and what happens next. No scores, no flags."

Click **No, I still need help**.
> "That 'no' is ECHO's strongest signal. It is in front of a case manager immediately."

## 6. Intake, including Hinglish (40 s)
**Student intake** → click *Hinglish* → **Understand my request**. (Ticking "An AI may read my message" uses Claude where available. Without it, only the built-in rules run: the student's message never goes to an AI without consent.)
> "Students write how they talk. 'Scholarship nahi aayi, last date kal hai, neend nahi aati': Financial Aid first, Counselling second, high urgency. If a message mentions self-harm, urgency goes critical and emergency numbers appear. No model can override that."

## 7. Does it actually work? (30 s)
**How it works** tab → *How well it works, measured*.
> "We built a labelled benchmark: 960 journeys, 16 scenario types, including tricky cases that look like failures but aren't. Every alert was a real failure, and 99% of failures reached the watchlist. When we let it learn from case-manager verdicts, F1 went from 88 to 96 percent. And it's honest about its weak spot: legitimate approval round trips look like loops, so that's the first threshold we'd tune."

## 8. ServiceNow (30 s)
Switch to a terminal: `python -m nexus.sn_demo` (from `backend/`).
> "Same engine, against the ServiceNow Table API: 38 cases scanned, 34 flags written back, 6 failing journeys handed to the case-manager group. Run it again and nothing changes. Inside an instance, the same rules run as a Script Include on a scheduled job, with ATF tests and a one-paste demo loader."

## 9. Close (20 s)
> "Referral systems measure activity. NEXUS measures outcomes. Process Mining tells you your process loops; ECHO tells you Ananya is in that loop today. No student lost, no referral forgotten."

## If something goes wrong
* The page keeps its state in the browser. **Reset demo** restores day 0.
* No terminal? Show the **How it works** tab and `docs/EVALUATION.md`.
* The AI intake uses built-in rules when Claude isn't available here. That is by design: say so rather than apologising.

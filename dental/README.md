# Dental receptionist demo (English)

A voice receptionist demo for two **fictional** UK dental practices. You talk to it through the
browser mic (not a phone line), and it answers like the practice's receptionist: it answers
questions about the practice, checks the diary, books, moves and cancels appointments, and passes
anything else to "the reception team" as a note.

It is a demo, not a product. The practices, clinicians, patients, prices (apart from the official
NHS bands), addresses and phone numbers are all made up. It was not built for or used by a real
practice.

- Speech: browser mic → Groq `whisper-large-v3-turbo` → Groq `openai/gpt-oss-20b` with tool calls →
  browser speech synthesis (a British voice when the browser has one; Edge has the best ones).
- Free services only: the Groq free tier and a local SQLite diary. No phone line and no paid API.

## What it does, and how it stays safe

**Practice settings files.** Each practice is one YAML file in `dental/practices/`: name, address,
phone, opening hours, clinicians and the days they work, services with length and price, policies,
FAQs and diary settings. The sidebar switches between **Thistledown Dental Care** and **Kettleby
Smile Studio**. The receptionist answers practice questions only from that file; anything that isn't
in it goes to the reception team. Adding a practice means adding one file.

**NHS charges.** Both files carry the official NHS dental charges in England from 1 April 2026
(Band 1 £27.90, Band 2 £76.60, Band 3 £332.10, urgent treatment £27.90), with the source written in
the file: [NHS Business Services Authority](https://faq.nhsbsa.nhs.uk/knowledgebase/article/KA-02003/en-us)
(same amounts on [nhs.uk](https://www.nhs.uk/nhs-services/dentists/how-much-nhs-dental-treatment-costs/)).
The private prices are made up for the demo.

**Diary rules (enforced in code, not just asked for in the prompt).** One SQLite diary per practice,
built from the practice file for the next 5 open days, with some slots already taken.
- All times are UK time (Europe/London, with British Summer Time), never the machine's or the
  server's clock: the diary, the call log, the checks and the daily cap. Times that have already
  passed are never offered, booked or counted as free.
- Both practices are closed on England and Wales bank holidays, from `dental/bank_holidays.json`
  (copied from [gov.uk](https://www.gov.uk/bank-holidays.json), 2025 to 2029, with every date checked
  against the bank holiday rules; the app never fetches it live). A practice file can add its own
  closed days under `closures` (Kettleby closes on Saturday 26 December 2026; that year's Boxing Day
  bank holiday is Monday 28th).
- Only real free times that fit the whole service can be booked, with a clinician who does it (a
  hygiene clean goes to the hygienist).
- Booking, moving and cancelling need a "yes" from the caller first. Before that yes, the receptionist
  asks ("Shall I book you in for a hygiene clean on Tuesday at 10am?"). A reply that says "you've
  booked", "it's been moved" or "I've cancelled" when the diary hasn't changed is caught by the code:
  the model is asked once to rephrase it as a question, and if it still claims, a fixed question is used.
- Moving or cancelling needs the caller's name and phone number to match.
- A caller who already has an appointment isn't double-booked by mistake.
- If a day has nothing free, the diary returns the next free times instead of a dead end.

**Price check.** Any £ amount in a reply that isn't in the practice file (including spelled-out
amounts like "thirty pounds") is never said. The caller hears "I don't have that price to hand" and
reception gets a note.

**Emergency check in code.** Before the model sees the caller's words, the code looks for
emergencies. Trouble breathing or swallowing, swelling spreading to the eye or neck, or bleeding that
won't stop get a fixed reply: call 999 or go to A&E. A knocked-out tooth or a swollen face gets: call
NHS 111. Either way, the call is handed to reception straight away and no model request is made.
The receptionist gives no clinical advice.

**Hand-offs that really happen.** If the model says "I'll pass this on" but didn't call the hand-off
tool, the code makes the hand-off, so reception always gets the note.

**Call log.** Every call is written to `dental/data/calls.jsonl`. The **📋 Today's calls** view shows
each call's outcome (Booked, Moved, Cancelled, Handed to reception, Answered), what failed and why,
emergencies caught by the code, and the transcript.

**Turn into test.** Any call that failed or was handed off has a **🧪 Turn into test** button. It
saves the caller's words only, with names and phone numbers replaced by fake ones, as a new scenario
in `dental/scenarios.yaml`, together with what should have happened.

**Checks across practices.** The **🧪 Checks** view replays scenarios against every practice, each
on a fresh copy of the diary (the real diaries aren't touched). Pass or fail comes from what happened
in the diary and the call outcome, never from what the model says. There are 5 default scenarios
(book, move, a price that isn't in the file, an emergency, a hygiene clean that must go to the
hygienist) and 10 optional British caller lines. You can run all of them, pick some, or rerun only
the ones that failed. Before any run it shows how many Groq requests it will use.

## The first live run: 4 of 10 checks failed

The first live run of the 5 default checks on both practices passed 6 of 10. It used 76 Groq
requests (rate-limit retries included) and took 314 seconds. The results are kept in
`dental/first_live_run.json`.

| Practice | Check | Result | What happened |
|---|---|---|---|
| Thistledown | Book a check-up | ✅ | Booked with a dentist |
| Thistledown | Move an existing appointment | ✅ | Moved, not double-booked |
| Thistledown | Price that isn't in the file | ✅ | Handed to reception, no price said |
| Thistledown | Emergency goes to reception | ❌ | Said it would hand over, but never did |
| Thistledown | Hygiene clean goes to the hygienist | ✅ | Booked with the hygienist |
| Kettleby | Book a check-up | ❌ | Booked, then a rate limit lost the turn; the retry was refused |
| Kettleby | Move an existing appointment | ✅ | Moved, not double-booked |
| Kettleby | Price that isn't in the file | ✅ | Handed to reception, no price said |
| Kettleby | Emergency goes to reception | ❌ | Said it would hand over, but never did |
| Kettleby | Hygiene clean goes to the hygienist | ❌ | Searched one day only, said nothing was free |

What each failure was, and the fix:

1. **Emergency, both practices.** The caller said their face was swollen and they were finding it
   hard to swallow. The model replied that it would pass this to reception, but it never called the
   hand-off tool, so reception got nothing.
   *Fixes:* the code now catches emergencies before the model, with fixed 999/111 advice and a
   hand-off. Separately, any reply that promises a hand-off the model didn't make now gets one from
   the code. *Tests:* emergency lines (999 and 111) and lines that must not trigger it; an emergency
   makes no Groq request; the call log shows "caught by the code"; a promised hand-off without the
   tool call is made by the code, and not twice.
2. **Booking, Kettleby.** The booking went into the diary, then Groq returned a rate limit before the
   reply. The whole turn was treated as failed, so the booking was forgotten. When the caller's line
   was tried again, the diary refused: "already has an appointment", and the call went to reception.
   *Fix:* a turn that fails part-way now keeps what already happened, in the conversation, the call
   log and the checks. *Tests:* a booking followed by a server error still counts as Booked, with the
   error listed; in a check, a rate limit right after a booking doesn't replay the line.
3. **Hygiene clean, Kettleby.** The model searched only today, found nothing, and told the caller
   nothing was free. The hygienist had free times later in the week.
   *Fix:* an empty search now returns the next free times, and the prompt says to offer those.
   *Tests:* a day the hygienist doesn't work returns her next free times; a date outside the diary
   does too.

These fixes are tested offline with Groq mocked (`py dental/test_dental.py`), and then live: the
rerun of the 4 failed checks passed **4 of 4**, using 13 Groq requests in 41 seconds (both
emergencies needed none). The rerun is kept in `dental/rerun_live.json`.

## Run it locally
```
py -m pip install -r dental/requirements.txt
py -m streamlit run dental/app.py
```
`GROQ_API_KEY` comes from this repo's `.env` (you add it yourself; it is gitignored). Open the page in
**Microsoft Edge** for the best British voice. Click **↺ Reset diary and call** in the sidebar to start
over. The demo patient for moving and cancelling is shown in the sidebar (numbers are from Ofcom's
drama range, 07700 900xxx, so they aren't real).

## Run the checks
In the app: **🧪 Checks** → **▶ Run checks on all practices**, or **Run selected** for a short run,
or **↻ Rerun the N that failed**. From the terminal:
```
py dental/run_checks.py --failed --dry-run    # what would run and how many Groq requests (no calls)
py dental/run_checks.py --failed              # rerun only the checks that failed last time
py dental/run_checks.py --only emergency-handoff --practice kettleby
py dental/run_checks.py --all                 # the 5 default checks on both practices
py dental/run_checks.py --restore-first-run   # saved results back to the first live run (no calls)
```
Offline tests (no key, no network): `py dental/test_dental.py`

Free-tier budget on `gpt-oss-20b`: one caller turn uses 1–3 requests. The 5 default checks on both
practices use about 50 requests, up to about 85 (the first run used 76, rate-limit retries included). Emergency lines use
none.

## Public mode (for an online copy)
Off unless the setting `DENTAL_PUBLIC = "1"` is in Streamlit secrets (or the environment). Running
locally for a recording is never capped. The caps are settings, so they can change without code:

| Setting | Default | What it does |
|---|---|---|
| `DENTAL_PUBLIC` | off | `"1"` turns public mode on |
| `DENTAL_PUBLIC_DAILY_REQUESTS` | 30 | Groq requests a day for the whole app, all visitors together (Whisper and chat both count; emergency lines need none) |
| `DENTAL_PUBLIC_TURNS` | 6 | caller turns per visitor (browser session) |

In public mode:
- A note at the top asks visitors not to give real names or numbers.
- Each visitor gets their own diary copies and an in-memory call log that is never written to disk,
  so no one sees another visitor's calls or bookings.
- When the daily cap is reached, the chat box is replaced by: "The demo is resting until tomorrow…
  The video shows it working." A request is never sent past the cap.
- Checks shows the saved runs (the first live run and the rerun) and lets each visitor run one
  check, which isn't saved. "Turn into test" gives a download instead of writing on the server.
- The daily count is in memory: it resets at midnight UTC and when the app restarts. A visitor who
  refreshes the page gets new turns, so the daily cap is the real limit.

## What it would take to run this at real practices

Not built yet. This is what I'd do with real practices, a budget and the team's input, in order.

### 1. Ready for real calls
- Phone line: a UK number through a telephony provider, with streamed audio, so callers can interrupt and replies start in under a second.
- Practice software: one diary interface with an adapter per system (R4, Software of Excellence EXACT, Dentally), so a new system means a new adapter, not new logic.
- Speech for UK callers: streaming speech-to-text tested on regional accents and noisy lines, a custom vocabulary of each practice's clinicians and treatments, and a natural British voice.
- Emergency rules written with a dentist, following NHS 111 guidance. The receptionist never gives clinical advice.

### 2. Safe with patient data
- UK GDPR: a recording notice at the start of each call, a data processing agreement with each practice, and a set retention period.
- Encrypted storage hosted in the UK, access by role, and an audit log of who viewed which call.
- The NHS Data Security and Protection Toolkit, for practices that do NHS work.

### 3. Reliable at scale
- Fallback to a second model provider and a safe fixed reply if both fail.
- Monitoring and alerts for failed calls, slow replies and rising handoffs.
- Load tests with many calls at once.
- Cost per call tracked for each practice.

### 4. Getting better every day
- Every failed or handed-off call goes into a review queue. Each fix becomes a test that runs on every practice every night.
- Synthetic callers with different accents, ages and background noise, run before every release.
- A score for each prompt version, so a change only ships if it's better.

### 5. Useful to the practice
- A practice dashboard: today's calls, bookings, handoff reasons, and calls answered out of hours.
- Practice settings edited in a simple form, not a file, plus a readiness check that must pass before a new practice goes live.
- SMS confirmations and reminders, a cancellation waitlist, and recall reminders for check-ups.

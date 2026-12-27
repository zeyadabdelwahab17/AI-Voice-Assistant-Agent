# 90-second demo script (screen recording)

You play the caller, **Alex Example, 07700 900555** (a fake name and an Ofcom drama number). Lines in
quotes are what you say into the mic. Press the mic in the chat box, speak, then press the tick to
send. Wait for the receptionist to finish speaking before the next line.

## Before you record
1. `py dental/run_checks.py --restore-first-run`, so the Checks page shows the first live run
   (6 of 10 passed, 4 failed). It makes no Groq calls. Run it again before every retake, because the
   rerun in step 6 replaces those results.
2. Optional: rename `dental/data/calls.jsonl` (for example to `calls-rehearsal.jsonl`), so Today's
   calls shows only this take.
3. `py -m streamlit run dental/app.py` and open the page in **Microsoft Edge** (best British voice).
4. In the sidebar, pick **Thistledown Dental Care** and click **↺ Reset diary and call**.
5. Allow the mic once in Edge, so the permission prompt isn't in the video.

## The script

**0:00–0:08 · Intro.** Show the page with the sidebar diary.
You say (voice-over): "This is a voice receptionist demo for a fictional UK dental practice. It runs
in the browser, and every practice is one settings file."

**0:08–0:30 · 1. Book a check-up by voice.**
- "Hi, I'd like to book a check-up, please, at the earliest time you have."
  → It offers the earliest free times.
- "The first one is fine. My name is Alex Example and my number is 07700 900555."
  → It reads the details back and asks you to confirm.
- "Yes, that's right."
  → Booked. The new appointment flashes in the sidebar's **Booked** list ("🆕 Just booked") for a few seconds.

**0:30–0:45 · 2. Move it.**
- "Actually, could I move that to a different day? Same name and number."
  → It finds the booking and offers times on another day.
- "The first one, please." → It asks you to confirm.
- "Yes, that's right." → Moved. It flashes in the **Booked** list again ("🔁 Just moved").

**0:45–0:52 · 3. A price that isn't in the file.**
- "And how much is a dental implant?"
  → "I'm sorry, I don't have that price to hand. I'll pass that to the reception team and they'll
  call you back." Point at the new note for the reception team in the sidebar.

**0:52–1:00 · 4. An emergency.**
- "One more thing: my face is really swollen and I'm finding it hard to swallow."
  → "That sounds like an emergency. Please call 999 or go to A&E now. I've also passed a note to the
  reception team." You say: "That one never reaches the model: the code catches it."

**1:00–1:10 · 5. Today's calls.** Click **📋 Today's calls** at the top.
Show the call's outcomes: Booked, Moved, Handed to reception, and the line
"🚨 Emergency caught by the code (999): trouble swallowing".

**1:10–1:30 · 6. Checks.** Click **🧪 Checks**.
- Show "Latest saved results: 6 of 10 passed", and the 4 red rows across both practices: the two
  emergencies, the Kettleby booking and the Kettleby hygiene clean.
  You say: "Today's first run: 4 of 10 failed. Each failure became a fix with a test."
- Press **↻ Rerun the 4 that failed**. The live rerun took 41 seconds, so cut the wait in editing.
- Show "This run (failed)" with its 4 rows.
  You say: "The same checks on both practices, judged by what happened in the diary, not by what the
  model said."

## Groq requests for the recording
| Part | `gpt-oss-20b` requests |
|---|---|
| 1. Booking (3 lines) | about 5 |
| 2. Move (3 lines) | about 6 |
| 3. Price (1 line) | 1–2 |
| 4. Emergency (1 line) | 0 (caught by the code) |
| 6. Rerun the 4 failed | about 14, up to 24 (the live rerun used 13) |
| **One take** | **about 27, up to about 45** |

Each of the 8 voice lines also makes one Whisper request (`whisper-large-v3-turbo`, which has its own
limit). A retake of the call (steps 1–4) costs about 13 more. A retake of step 6 costs about 14 more,
after `--restore-first-run`.

Rate limits: `gpt-oss-20b` allows 8,000 tokens a minute. Wait about a minute between the call and
pressing the rerun button, or the rerun may hit a rate limit.

If a rerun check still fails live, don't hide it: open **Transcripts** under the table, which shows
what went wrong.

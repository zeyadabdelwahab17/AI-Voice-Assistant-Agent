# Dental receptionist demo (English only)

A version of the voice assistant that acts as the phone receptionist of a **fictional** UK dental
practice. It answers questions, checks availability, and books, moves or cancels appointments in a
small SQLite diary. Anything else goes to "the reception team" as a note. This is a demo: the
practices, clinicians, patients, prices and phone numbers are all made up.

- Speech: browser mic → Groq `whisper-large-v3-turbo` (English) → Groq `openai/gpt-oss-20b` with
  tool calls → browser speech (prefers a natural en-GB voice).
- Practices: one settings file each in `dental/practices/` (see below). The sidebar switches between
  the two demo practices, **Thistledown Dental Care** and **Kettleby Smile Studio**.
- Diary: one SQLite file per practice in `dental/data/` (gitignored). It's built automatically from
  the practice file for the next 5 open days, with part of it already taken.
- Safety in code, not just the prompt:
  - only real free times that fit the whole service can be booked
  - booking, moving and cancelling need a "yes" from the caller first
  - moving or cancelling needs the caller's name and phone number to match
  - a caller who already has an appointment can't be double-booked by mistake
  - any £ amount in a reply that isn't in the practice file is withheld and handed to reception
- Each practice file has a demo patient with an existing appointment, for the move/cancel part of a
  call. Their numbers are from Ofcom's drama range (07700 900xxx), so they aren't real numbers.

## Practice files
Everything practice-specific is in one YAML file: name, address, phone, opening hours, clinicians
and the days they work, services with durations and prices, policies, FAQs, the demo patient and
diary settings. The receptionist answers practice questions only from that file. Anything that
isn't in it goes to the reception team.

## Run
```
py -m pip install -r dental/requirements.txt
py -m streamlit run dental/app.py
```
`GROQ_API_KEY` comes from this repo's `.env`. Open the page in **Microsoft Edge** for the best British
voice. Click **↺ Reset diary and call** in the sidebar before each take.

Tests (offline, no key): `py dental/test_dental.py`

Free-tier limits on `gpt-oss-20b`: about 100 requests/day and 8,000 tokens/minute. One caller turn
uses 1–3 requests, so a call is about 15–25 requests.

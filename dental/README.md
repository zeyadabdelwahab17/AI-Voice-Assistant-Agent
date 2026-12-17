# Dental receptionist demo (English only)

A version of the voice assistant that acts as the phone receptionist of a fictional UK practice,
"Riverside Dental Practice". It answers questions, checks availability, and books, moves or cancels
appointments in a small SQLite diary. Anything else goes to "the reception team" as a note.

- Speech: browser mic → Groq `whisper-large-v3-turbo` (English) → Groq `openai/gpt-oss-20b` with
  tool calls → browser speech (prefers a natural en-GB voice).
- Diary: `dental/diary.db`, auto-created for the next 5 working days. It has 3 clinicians (Dr Sarah Patel,
  Dr James Whitfield, hygienist Emma Clarke), 30-minute slots from 9am to 5pm with lunch 1pm to 2pm, and about 45 % already taken.
- Safety in code, not just the prompt: only real free slots can be booked, booking, moving and cancelling
  need a "yes" from the caller first, moves and cancels need the caller's name and phone to match,
  and a caller who already has an appointment can't be double-booked by mistake.
- Demo patient with an existing appointment: **John Smith, 07700 900123**. This is a fictional
  number from Ofcom's drama range.

## Run
```
py -m pip install -r requirements.txt truststore
py -m streamlit run dental/app.py
```
`GROQ_API_KEY` comes from this repo's `.env`. Open the page in **Microsoft Edge** for the best British
voice. Click **↺ Reset diary and call** in the sidebar before each take.

Tests (offline): `py dental/test_dental.py`

Free-tier limits on `gpt-oss-20b`: about 100 requests/day and 8,000 tokens/minute. One caller turn
uses 1–3 requests, so a call is about 15–25 requests.

# CLAUDE.md — AI Voice Assistant Agent

## Goal
A bilingual (English + Arabic) voice assistant in Streamlit, with two modes picked by env var `ASSISTANT_MODE`:
- **local** (default): fully offline. Vosk (speech-to-text) + Ollama (LLM) + pyttsx3 (voice) + SQLite memory.
- **demo**: public cloud demo on Streamlit Community Cloud. Browser mic (`st.chat_input` with `accept_audio`, pinned in an `st.bottom` dock) → Groq Whisper → Groq LLM → browser speech synthesis. Memory = last 5 turns in `st.session_state`.

## Hard rules
1. **Free only, no card.** Only free tiers and free hosting (Ollama, Vosk, Groq free tier, Streamlit Community Cloud). No paid API and no service that asks for a credit card.
2. **Never read, copy or use `.env` files or secrets from any other project folder.** Only this repo's `.env` (created by the user).
3. **Keys never in chat or repo.** `GROQ_API_KEY` lives only in `.env` (local, gitignored) or Streamlit secrets (cloud). Never print, log, echo or commit a key (terminal, reports, commits), and never paste one into a conversation. Only `.env.example` and `.streamlit/secrets.toml.example` (placeholders) are committed.
4. **Groq LLM is `openai/gpt-oss-20b`.** (`llama-3.3-70b-versatile` is not on the free tier: `model_not_found`; `allam-2-7b` answered English questions in Arabic.) It must never be `qwen/qwen3.8-27b` (shop-reply-bot) or `openai/gpt-oss-120b` (Medical-ChatBot): Groq rate limits are per model, so sharing would make the bots starve each other.
   gpt-oss runs with `reasoning_effort` low and `max_completion_tokens` 300 (secrets `GROQ_REASONING_EFFORT`, `GROQ_MAX_COMPLETION_TOKENS`).
5. **Speech-to-text:** `whisper-large-v3-turbo` detects the language and does English; Arabic uses `whisper-large-v3` (`GROQ_STT_MODEL_AR`, won the A/B on real Egyptian recordings). Whisper `prompt` is off by default (`GROQ_STT_PROMPT`: it made large-v3 invent text); if used, it must be generic Egyptian words, never test sentences.
   LLM replies: no internet → recent events/scores/news/prices = "no up-to-date info", never invented names/numbers, disputed facts = "debated"; the misheard reply is only for truly incoherent transcripts (never for clear but hard/niche/recent questions) → say what was heard and ask to repeat/type (no refusal); no test-specific topics in the prompt; Arabic → short, light Egyptian; a reply in the wrong language is re-asked once (`llm.wrong_language`).
6. **Voice reply in demo = browser `speechSynthesis`**, not Groq TTS (Orpheus is preview, Arabic is Saudi-only, the published limits are 100 requests/day, and free-tier access isn't documented).
7. **Demo limits:** max 10 voice turns per session (`MAX_TURNS`), max 30 s and 2 MB per recording, checked in Python (`MAX_RECORD_SECONDS`, `MAX_AUDIO_MB`), and a global daily cap shared by all sessions (`MAX_DAILY_TURNS`, default 150, `st.cache_resource`, in-memory). Failed API calls do not count as a turn.
   Typed and example-chip questions skip Whisper but use a session turn and a daily-cap slot; max `MAX_TEXT_CHARS` (300), cleaned by `limits.clean_text`.
   **Static HTML only:** `unsafe_allow_html` / `st.html` take only `ui_static` constants; never put user input, transcripts or replies into them (tests check this).
   **Model text is untrusted:** anything from the LLM or Whisper that goes into HTML/JS must be JSON-encoded (`speech_output._js_literal`), and chat text is Markdown-escaped (`main.plain`).
8. **Errors are friendly and fixed.** Never show raw exceptions, URLs with keys, headers or stack traces to the user (`.streamlit/config.toml` sets `showErrorDetails = "none"`; `main.run_demo_safe` catches anything uncaught, logs it server-side and shows one fixed bilingual "please refresh" message). Ollama not running → say so and how to start it.
9. `requirements.txt` is the **cloud/demo** set (no vosk, sounddevice, pyttsx3, torch, transformers). Local extras go in `requirements-local.txt`.
10. After code changes run `python tests/test_offline.py` (no network, no key needed).

## Layout
- `main.py`: Streamlit entrypoint, picks the mode; demo page layout ("Studio" design): header → conversation (welcome chips when empty) → bottom dock (pills, turns left, Try-asking expander, chat input)
- `ui_static.py`: static CSS/HTML constants (header, footer, sidebar text, example questions)
- `pipeline.py`: voice turn (Whisper + ar/en fallback → LLM) and typed turn (LLM only), with timings
- `.streamlit/config.toml`: dark theme (accent #7C5CFF) and hidden error details
- `docs/screenshots/`: desktop + mobile screenshots (Playwright with Edge)
- `config.py`: settings from Streamlit secrets → env → defaults
- `groq_http.py`: every Groq HTTP call (keep-alive session per thread, 5 s connect timeout, ≤2 connect-only retries, server-side logs without keys/content). Tests patch `groq_http._send`
- `llm.py`: message building (last 5 turns), Ollama + Groq chat, friendly errors
- `speech_input.py`: Vosk (local) and Groq Whisper (demo) transcription, WAV duration check
- `speech_output.py`: pyttsx3 (local) and browser speech-synthesis HTML (demo); voice order ar-EG → ar-*, en-US → en-*
- `limits.py`: global daily counter and server-side audio checks
- `database.py`: SQLite log + memory (local mode only)
- `tests/test_offline.py`: offline tests (HTTP mocked)
- `scripts/voice_test.py`: live end-to-end test on 4 audio files (needs `GROQ_API_KEY` in this repo's `.env`)
- `scripts/llm_check.py`: live LLM behaviour check (recent fact, disputed fact, garbled input), several runs each
- Streamlit Cloud: set Python 3.12 in Advanced settings

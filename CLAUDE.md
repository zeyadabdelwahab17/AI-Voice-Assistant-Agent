# CLAUDE.md — AI Voice Assistant Agent

## Goal
A bilingual (English + Arabic) voice assistant in Streamlit, with two modes picked by env var `ASSISTANT_MODE`:
- **local** (default): fully offline. Vosk (speech-to-text) + Ollama (LLM) + pyttsx3 (voice) + SQLite memory.
- **demo**: public cloud demo on Streamlit Community Cloud. Browser mic (`st.audio_input`) → Groq Whisper → Groq LLM → browser speech synthesis. Memory = last 5 turns in `st.session_state`.

## Hard rules
1. **Free only, no card.** Only free tiers and free hosting (Ollama, Vosk, Groq free tier, Streamlit Community Cloud). No paid API and no service that asks for a credit card.
2. **Keys never in chat or repo.** `GROQ_API_KEY` lives only in `.env` (local, gitignored) or Streamlit secrets (cloud). Never print, log, echo or commit a key, and never paste one into a conversation. Only `.env.example` and `.streamlit/secrets.toml.example` (placeholders) are committed.
3. **Groq LLM is `llama-3.3-70b-versatile`.** It must never be `qwen/qwen3.8-27b` (shop-reply-bot) or `openai/gpt-oss-120b` (Medical-ChatBot): Groq rate limits are per model, so sharing would make the bots starve each other.
4. **Speech-to-text is `whisper-large-v3-turbo`** (auto language detection: Arabic + English).
5. **Voice reply in demo = browser `speechSynthesis`**, not Groq TTS (Orpheus is preview, Arabic is Saudi-only, the published limits are 100 requests/day, and free-tier access isn't documented).
6. **Demo limits:** max 10 voice turns per session (`MAX_TURNS`), max 30 s per recording (`MAX_RECORD_SECONDS`). Failed API calls do not count as a turn.
7. **Errors are friendly and fixed.** Never show raw exceptions, URLs with keys, or stack traces to the user. Ollama not running → say so and how to start it.
8. `requirements.txt` is the **cloud/demo** set (no vosk, sounddevice, pyttsx3, torch, transformers). Local extras go in `requirements-local.txt`.
9. After code changes run `python tests/test_offline.py` (no network, no key needed).

## Layout
- `main.py`: Streamlit entrypoint, picks the mode
- `config.py`: settings from Streamlit secrets → env → defaults
- `llm.py`: message building (last 5 turns), Ollama + Groq chat, friendly errors
- `speech_input.py`: Vosk (local) and Groq Whisper (demo) transcription, WAV duration check
- `speech_output.py`: pyttsx3 (local) and browser speech-synthesis HTML (demo)
- `database.py`: SQLite log + memory (local mode only)
- `tests/test_offline.py`: offline tests (HTTP mocked)
- `scripts/voice_test.py`: live end-to-end test on audio files (needs `GROQ_API_KEY` in `.env`)

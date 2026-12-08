# AI Voice Assistant Agent

A bilingual (English + Arabic) voice assistant built with Streamlit. It runs in two modes:

| | **Local mode** (offline, private) | **Demo mode** (cloud, in the browser) |
|---|---|---|
| Voice input | Vosk + your microphone | Browser mic in Streamlit's `st.chat_input` (voice or text) |
| Speech-to-text | Vosk (offline) | Groq Whisper: `whisper-large-v3-turbo` detects the language (and does English), Arabic is transcribed with `whisper-large-v3` (clearly better on Egyptian dialect in an A/B on real recordings); selector Auto / العربية / English. In Auto, a language other than Arabic/English is re-transcribed as both and the better result is kept |
| LLM | Ollama (`mistral` by default) | Groq `openai/gpt-oss-20b` |
| Voice reply | pyttsx3 (system TTS) | Browser's built-in `speechSynthesis` |
| Memory | SQLite, last 5 turns | `st.session_state`, last 5 turns |
| Cost | Free | Free tier, no credit card |

🔗 **Live demo:** _coming soon: `https://<your-app>.streamlit.app`_

---

## Architecture

**Local mode** (`ASSISTANT_MODE=local`)
```
Mic ──► Vosk (offline STT) ──► text ─┐
                                     ├─► Ollama /api/chat ──► reply ──► pyttsx3 (speaker)
SQLite (last 5 turns) ───────────────┘                            └──► SQLite log
```

**Demo mode** (`ASSISTANT_MODE=demo`)
```
Browser mic (st.chat_input, 16 kHz WAV) ─► server checks: ≤2 MB, ≤30 s, daily cap
   ──► Groq Whisper (turbo detect; Arabic: large-v3) ──► text ─┐
                                                       ├─► Groq chat (openai/gpt-oss-20b) ──► reply
st.session_state (last 5 turns) ───────────────────────┘                                  │
                         Browser speechSynthesis (ar-EG → ar-*, en-US → en-*) ◄──────────────┘
```

Files: `main.py` (UI, picks the mode) · `groq_http.py` (keep-alive Groq calls, capped connect retries, server logs) · `ui_static.py` (static CSS/HTML of the "Studio" page) · `pipeline.py` (voice and typed turns) · `config.py` (settings) · `limits.py` (daily cap, audio and text checks) · `llm.py` (prompt, memory, Ollama/Groq) · `speech_input.py` (Vosk, Whisper) · `speech_output.py` (pyttsx3, browser TTS) · `database.py` (SQLite, local only).

---

## Run locally (offline)

1. Install Python 3.10–3.12 (Vosk wheels may lag behind newer Pythons), then:
   ```bash
   pip install -r requirements-local.txt
   ```
2. Download a Vosk model from https://alphacephei.com/vosk/models (e.g. `vosk-model-small-en-us-0.15`) and unzip it in the project root, or point `VOSK_MODEL_PATH` at it. For Arabic, use an Arabic Vosk model instead.
3. Install [Ollama](https://ollama.com), then:
   ```bash
   ollama serve          # terminal 1 (skip if Ollama already runs in the background)
   ollama pull mistral   # once
   ```
4. Copy `.env.example` to `.env` (keep `ASSISTANT_MODE=local`) and run:
   ```bash
   streamlit run main.py
   ```
If Ollama isn't running, the app tells you so and shows how to start it.

## Run demo mode on your machine

```bash
pip install -r requirements.txt
cp .env.example .env     # set ASSISTANT_MODE=demo and GROQ_API_KEY (free: https://console.groq.com/keys)
streamlit run main.py
```

## Deploy the demo (Streamlit Community Cloud, free)

1. Push this repo to GitHub.
2. On https://share.streamlit.io, create an app from the repo, branch `main`, main file `main.py`.
3. In **Advanced settings**, set **Python version = 3.12** (Streamlit Cloud picks the version here; it ignores `runtime.txt`).
4. In **Advanced settings → Secrets**, paste the contents of `.streamlit/secrets.toml.example` with your real key.
5. Deploy, then put the app URL in the "Live demo" link above.

**Secrets / env vars**

| Name | Required | Default |
|---|---|---|
| `ASSISTANT_MODE` | yes (cloud: `demo`) | `local` |
| `GROQ_API_KEY` | demo only | — |
| `GROQ_LLM_MODEL` | no | `openai/gpt-oss-20b` (never `qwen/qwen3.8-27b` or `openai/gpt-oss-120b`) |
| `GROQ_STT_MODEL` | no | `whisper-large-v3-turbo` (language detection + English) |
| `GROQ_STT_MODEL_AR` | no | `whisper-large-v3` (Arabic; set it to the turbo model to save the extra call in Auto) |
| `GROQ_STT_PROMPT` | no | `off` · `generic` (common Egyptian words) · `context` (+ previous question). Off by default: prompts made large-v3 invent text in testing |
| `MAX_TURNS` | no | `10` |
| `MAX_RECORD_SECONDS` | no | `30` |
| `MAX_DAILY_TURNS` | no | `150` (all visitors together) |
| `MAX_AUDIO_MB` | no | `2` |
| `MAX_TEXT_CHARS` | no | `300` (typed questions) |
| `GROQ_REASONING_EFFORT` | no | `low` (`low` / `medium` / `high`; gpt-oss only) |
| `GROQ_MAX_COMPLETION_TOKENS` | no | `300` (includes reasoning tokens) |
| `GROQ_CONNECT_TIMEOUT` | no | `5` seconds |
| `GROQ_CONNECT_RETRIES` | no | `1` (max 2; only when the connection was never established; logged server-side) |
| `OLLAMA_URL`, `OLLAMA_MODEL`, `VOSK_MODEL_PATH` | local only | `http://localhost:11434`, `mistral`, `vosk-model-small-en-us-0.15` |

🔑 Keys go only in Streamlit secrets or a local `.env`. Both are gitignored, so never commit them.

---

## Limitations

- **Demo limits:** 10 turns per browser session (voice, typed or example questions; "New conversation" clears the chat but not the count), 30 seconds and 2 MB per recording (checked on the server), and 150 turns per day for all visitors together. The daily counter is in memory: it resets at midnight UTC and whenever the app restarts. Failed requests don't count.
- **Speech recognition of Egyptian dialect** isn't perfect: in testing, Whisper heard "وإيه" as "وإيط", and the assistant sometimes then answered about Italy instead of the topic in memory. Arabic now goes through `whisper-large-v3`, which is better but still mishears some dialect words (e.g. "الجو" → "الجهوة"); when a transcript makes no sense, the assistant says what it heard and asks you to repeat or type it. In Auto mode an Arabic question costs two Whisper calls (detect + large-v3).
- **No internet access:** the model only knows what it learned before its training cutoff. For recent events (match results, news, prices, live scores) it says it has no up-to-date information instead of guessing, and it calls disputed facts debated. It can still get niche details wrong (in testing it gave different lengths for Cairo metro lines), so check anything important.
- **Groq free tier** is rate-limited and shared by all demo visitors; when busy, the app asks you to wait a minute.
- **Memory is short:** the last 5 turns only. In the demo, it is lost when you reload the page (SQLite isn't used on Streamlit Cloud because its disk isn't persistent).
- **Voice quality in demo** depends on the voices your browser/OS has. Some systems have no Arabic voice; the text reply is always shown. Some browsers block automatic speech, so use the **🔊 Play reply** button.
- **Local mode** uses English Vosk by default; Arabic needs an Arabic Vosk model and an Arabic system voice for pyttsx3.
- General-purpose assistant: answers can be wrong; don't rely on it for medical, legal or financial decisions.

## Tests

```bash
python tests/test_offline.py     # no network, no key (Node.js optional: runs the voice-picking JS)
python scripts/voice_test.py     # live: 4 voice questions in one conversation (Arabic, Arabic follow-up, English, English follow-up); needs GROQ_API_KEY in .env
python scripts/llm_check.py      # live: recent fact (no invented answer), disputed fact (debated), garbled input (misheard); 3 runs each
```

## 📸 Screenshots

Demo mode ("Studio" dark theme). Desktop:

<img src="docs/screenshots/desktop-conversation.png" alt="Demo page on desktop with an Arabic and an English turn" width="760">

Mobile (390 px) and its sidebar:

<img src="docs/screenshots/mobile-empty.png" alt="Empty state on a 390 px phone: welcome block with example questions" width="260"> <img src="docs/screenshots/mobile-conversation.png" alt="Conversation on a 390 px phone; newest reply above the input dock" width="260"> <img src="docs/screenshots/mobile-sidebar.png" alt="Sidebar on mobile: how it works, turns left, settings" width="260">

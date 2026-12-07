# AI Voice Assistant Agent

A bilingual (English + Arabic) voice assistant built with Streamlit. It runs in two modes:

| | **Local mode** (offline, private) | **Demo mode** (cloud, in the browser) |
|---|---|---|
| Voice input | Vosk + your microphone | Streamlit `st.audio_input` (browser mic) |
| Speech-to-text | Vosk (offline) | Groq Whisper `whisper-large-v3-turbo` (auto-detects Arabic / English) |
| LLM | Ollama (`mistral` by default) | Groq `llama-3.3-70b-versatile` |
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
Browser mic (st.audio_input, ≤30 s WAV)
   ──► Groq Whisper (whisper-large-v3-turbo) ──► text ─┐
                                                       ├─► Groq chat (llama-3.3-70b-versatile) ──► reply
st.session_state (last 5 turns) ───────────────────────┘                                     │
                                       Browser speechSynthesis (ar-SA / en-US voice) ◄────────┘
```

Files: `main.py` (UI, picks the mode) · `config.py` (settings) · `llm.py` (prompt, memory, Ollama/Groq) · `speech_input.py` (Vosk, Whisper) · `speech_output.py` (pyttsx3, browser TTS) · `database.py` (SQLite, local only).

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
3. In **Advanced settings → Secrets**, paste the contents of `.streamlit/secrets.toml.example` with your real key.
4. Deploy, then put the app URL in the "Live demo" link above.

**Secrets / env vars**

| Name | Required | Default |
|---|---|---|
| `ASSISTANT_MODE` | yes (cloud: `demo`) | `local` |
| `GROQ_API_KEY` | demo only | — |
| `GROQ_LLM_MODEL` | no | `llama-3.3-70b-versatile` |
| `GROQ_STT_MODEL` | no | `whisper-large-v3-turbo` |
| `MAX_TURNS` | no | `10` |
| `MAX_RECORD_SECONDS` | no | `30` |
| `OLLAMA_URL`, `OLLAMA_MODEL`, `VOSK_MODEL_PATH` | local only | `http://localhost:11434`, `mistral`, `vosk-model-small-en-us-0.15` |

🔑 Keys go only in Streamlit secrets or a local `.env`. Both are gitignored, so never commit them.

---

## Limitations

- **Demo limits:** 10 voice turns per browser session, 30 seconds per recording. Failed requests don't count.
- **Groq free tier** is rate-limited and shared by all demo visitors; when busy, the app asks you to wait a minute.
- **Memory is short:** the last 5 turns only. In the demo, it is lost when you reload the page (SQLite isn't used on Streamlit Cloud because its disk isn't persistent).
- **Voice quality in demo** depends on the voices your browser/OS has. Some systems have no Arabic voice; the text reply is always shown. Some browsers block automatic speech, so use the **🔊 Play reply** button.
- **Local mode** uses English Vosk by default; Arabic needs an Arabic Vosk model and an Arabic system voice for pyttsx3.
- General-purpose assistant: answers can be wrong; don't rely on it for medical, legal or financial decisions.

## Tests

```bash
python tests/test_offline.py     # no network, no key
python scripts/voice_test.py     # live: 3 voice questions (Arabic, English, memory follow-up); needs GROQ_API_KEY in .env
```

## 📸 Screenshots

<img width="1901" height="353" alt="image" src="https://github.com/user-attachments/assets/5aaaa0ad-9f8d-4ae2-b91a-7aba9d0cbeb0" />

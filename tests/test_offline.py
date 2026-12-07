"""Offline tests: no network, no API key. Run: python tests/test_offline.py"""
import io
import os
import sys
import wave
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import requests

import config
import llm
import speech_input
import speech_output

FAKE_KEY = "gsk_FAKE_TEST_KEY_123"
failures = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)


def fake_response(status, payload=None):
    r = mock.Mock()
    r.status_code = status
    r.ok = 200 <= status < 300
    r.json.return_value = payload or {}
    return r


def make_wav(seconds, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()


# --- model choice ---
check("Groq LLM is not the shop/medical model", config.GROQ_LLM_MODEL not in config.FORBIDDEN_GROQ_MODELS)
check("Groq LLM default is llama-3.3-70b-versatile", config.GROQ_LLM_MODEL == "llama-3.3-70b-versatile")
check("STT is a Whisper model", config.GROQ_STT_MODEL.startswith("whisper-large-v3"))

# --- memory: last 5 turns ---
history = [(f"q{i}", f"a{i}") for i in range(8)]
msgs = llm.build_messages(history, "now")
check("memory keeps exactly 5 turns (+system +question)", len(msgs) == 1 + 5 * 2 + 1)
check("memory keeps the most recent turns", msgs[1]["content"] == "q3" and msgs[-2]["content"] == "a7")
check("question is last", msgs[-1] == {"role": "user", "content": "now"})

# --- language ---
check("Arabic detected", llm.is_arabic("ما هي عاصمة مصر؟"))
check("English not Arabic", not llm.is_arabic("What is the capital of Egypt?"))
check("browser TTS uses ar-SA for Arabic", '"ar-SA"' in speech_output.browser_tts_html("مرحبا"))
check("browser TTS uses en-US for English", '"en-US"' in speech_output.browser_tts_html("Hello"))
check("browser TTS escapes quotes/script", "</script><b>" not in speech_output.browser_tts_html('x"</script><b>'))

# --- recording length ---
check("WAV duration 31 s measured", abs(speech_input.wav_duration(make_wav(31)) - 31) < 0.01)
check("WAV duration 3 s measured", abs(speech_input.wav_duration(make_wav(3)) - 3) < 0.01)
check("non-WAV returns None", speech_input.wav_duration(b"not a wav") is None)
check("limits are 10 turns / 30 s", config.MAX_TURNS == 10 and config.MAX_RECORD_SECONDS == 30)

# --- Ollama not running: clear message ---
with mock.patch.object(config, "OLLAMA_URL", "http://127.0.0.1:9"):
    try:
        llm.chat_ollama([{"role": "user", "content": "hi"}])
        check("Ollama down raises LLMError", False)
    except llm.LLMError as e:
        check("Ollama down -> message says 'ollama serve'", "ollama serve" in str(e) and "not running" in str(e))

with mock.patch("requests.post", return_value=fake_response(404)):
    try:
        llm.chat_ollama([])
    except llm.LLMError as e:
        check("Ollama missing model -> says 'ollama pull'", "ollama pull" in str(e))

# --- Groq chat ---
with mock.patch.object(config, "groq_key", return_value=FAKE_KEY):
    ok = fake_response(200, {"choices": [{"message": {"content": " Cairo. "}}]})
    with mock.patch("requests.post", return_value=ok) as post:
        ans, status, _ = llm.get_llm_response("Capital of Egypt?", [("hi", "hello")], mode="demo")
        sent = post.call_args.kwargs["json"]
        check("Groq answer returned", ans == "Cairo." and status == "success")
        check("Groq call uses llama-3.3-70b-versatile", sent["model"] == "llama-3.3-70b-versatile")
        check("Groq call includes memory", sent["messages"][1]["content"] == "hi")

    for code in (429, 500):
        with mock.patch("requests.post", return_value=fake_response(code)):
            try:
                llm.chat_groq([], "ما هي عاصمة مصر؟")
                check(f"Groq {code} raises", False)
            except llm.LLMError as e:
                check(f"Groq {code} -> friendly Arabic message, no key", llm.is_arabic(str(e)) and FAKE_KEY not in str(e))

    with mock.patch("requests.post", side_effect=requests.exceptions.ConnectTimeout("http://x?key=" + FAKE_KEY)):
        try:
            llm.chat_groq([], "hi")
        except llm.LLMError as e:
            check("Groq timeout -> friendly, no raw error/key", FAKE_KEY not in str(e) and "unreachable" in str(e))

    with mock.patch.object(config, "GROQ_LLM_MODEL", "qwen/qwen3.8-27b"):
        try:
            llm.chat_groq([], "hi")
            check("forbidden model refused", False)
        except llm.LLMError:
            check("forbidden model refused", True)

    # --- Groq Whisper ---
    with mock.patch("requests.post", return_value=fake_response(200, {"text": " مرحبا "})) as post:
        text = speech_input.transcribe_groq(make_wav(2))
        check("Whisper transcript returned", text == "مرحبا")
        check("Whisper uses turbo model, no forced language",
              post.call_args.kwargs["data"]["model"] == "whisper-large-v3-turbo"
              and "language" not in post.call_args.kwargs["data"])

with mock.patch.object(config, "groq_key", return_value=None):
    try:
        speech_input.transcribe_groq(b"x")
    except speech_input.STTError as e:
        check("missing key -> clear message", "GROQ_API_KEY" in str(e))

# --- Vosk path ---
with mock.patch.object(config, "VOSK_MODEL_PATH", "no/such/model"):
    speech_input._vosk_model = None
    try:
        speech_input._load_vosk()
    except speech_input.STTError as e:
        check("missing Vosk model -> clear message with VOSK_MODEL_PATH", "VOSK_MODEL_PATH" in str(e))

# --- requirements ---
reqs = open("requirements.txt", encoding="utf-8").read().lower()
check("requirements.txt has no sqlite3/torch/transformers/vosk",
      not any(p in reqs for p in ("sqlite3", "torch", "transformers", "vosk", "pyttsx3")))

# --- UI (Streamlit AppTest) ---
try:
    from streamlit.testing.v1 import AppTest

    with mock.patch.dict(os.environ, {"ASSISTANT_MODE": "demo"}):
        config.MODE = "demo"
        at = AppTest.from_file(os.path.join(ROOT, "main.py"), default_timeout=30).run()
        check("demo UI renders without exception", not at.exception)
        check("demo UI shows turns counter", any("10 of 10 voice turns left" in c.value for c in at.caption))

        at.session_state["turns_used"] = 10
        at.run()
        check("demo UI blocks after 10 turns", any("used all 10" in i.value for i in at.info))
        config.MODE = "local"
except ImportError:
    print("SKIP AppTest (streamlit not installed)")

print()
print(f"{len(failures)} failure(s)" if failures else "All offline tests passed.")
sys.exit(1 if failures else 0)

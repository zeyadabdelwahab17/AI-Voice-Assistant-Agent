"""Speech-to-text: Vosk + microphone (local) and Groq Whisper (demo).

Vosk and sounddevice are imported lazily so the demo never needs them.
"""
import io
import json
import os
import wave

import requests

import config


class STTError(Exception):
    """Raised with a message that is safe to show to the user."""


# ---------- local: Vosk ----------
_vosk_model = None


def _load_vosk():
    global _vosk_model
    if _vosk_model is None:
        path = config.VOSK_MODEL_PATH
        if not os.path.isdir(path):
            raise STTError(
                f"Vosk model folder not found: '{path}'. Download a model from "
                "https://alphacephei.com/vosk/models (e.g. vosk-model-small-en-us-0.15), unzip it "
                "in the project root, or set VOSK_MODEL_PATH in .env."
            )
        try:
            import vosk
        except ImportError:
            raise STTError("Local mode needs extra packages: pip install -r requirements-local.txt")
        vosk.SetLogLevel(-1)
        _vosk_model = vosk.Model(path)
    return _vosk_model


def recognize_speech(max_seconds=None):
    """Listen on the default microphone until one utterance is recognised (or the time limit)."""
    import queue

    try:
        import sounddevice as sd
        import vosk
    except ImportError:
        raise STTError("Local mode needs extra packages: pip install -r requirements-local.txt")

    model = _load_vosk()
    max_seconds = max_seconds or config.MAX_RECORD_SECONDS
    q = queue.Queue()

    def callback(indata, frames, time_info, status):
        q.put(bytes(indata))

    rec = vosk.KaldiRecognizer(model, 16000)
    blocks = int(max_seconds * 16000 / 8000)
    try:
        with sd.RawInputStream(samplerate=16000, blocksize=8000, dtype="int16",
                               channels=1, callback=callback):
            for _ in range(blocks):
                if rec.AcceptWaveform(q.get()):
                    text = json.loads(rec.Result()).get("text", "")
                    if text:
                        return text
    except sd.PortAudioError:
        raise STTError("No microphone found. Check that a mic is connected and allowed.")
    return json.loads(rec.FinalResult()).get("text", "")


# ---------- demo: Groq Whisper ----------
def wav_duration(audio_bytes):
    """Duration in seconds of WAV bytes (st.audio_input returns WAV). None if not WAV."""
    try:
        with wave.open(io.BytesIO(audio_bytes)) as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError, ZeroDivisionError):
        return None


def transcribe_groq(audio_bytes, filename="audio.wav"):
    """Returns the transcript. Language is auto-detected (Arabic or English)."""
    return transcribe_groq_detailed(audio_bytes, filename)[0]


def transcribe_groq_detailed(audio_bytes, filename="audio.wav"):
    """Returns (transcript, detected_language) from Groq Whisper."""
    key = config.groq_key()
    if not key:
        raise STTError("GROQ_API_KEY is not set (add it to Streamlit secrets or .env).")
    if not audio_bytes or len(audio_bytes) > config.MAX_AUDIO_BYTES:
        raise STTError("That recording is empty or too large. Please record a shorter question.")
    try:
        r = requests.post(
            f"{config.GROQ_BASE_URL}/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            files={"file": (filename, audio_bytes)},
            data={"model": config.GROQ_STT_MODEL, "response_format": "verbose_json", "temperature": "0"},
            timeout=config.REQUEST_TIMEOUT,
        )
    except requests.exceptions.RequestException:
        raise STTError("Speech recognition is unreachable right now. Please try again.")
    if r.status_code == 429:
        raise STTError("The free demo is busy (rate limit). Please wait a minute and try again.")
    if not r.ok:
        raise STTError("Speech recognition failed. Please record again.")
    try:
        body = r.json()
    except ValueError:
        raise STTError("Speech recognition failed. Please record again.")
    return (body.get("text") or "").strip(), body.get("language") or "unknown"

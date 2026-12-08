"""Speech-to-text: Vosk + microphone (local) and Groq Whisper (demo).

Vosk and sounddevice are imported lazily so the demo never needs them.
"""
import io
import json
import os
import re
import wave

import requests

import config
import groq_http


DAILY_LIMIT_MSG = "The demo has reached today's limit. Please try again tomorrow."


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


# Whisper's verbose_json reports the language as a name ("arabic") or a code ("ar").
_LANG_CODES = {"arabic": "ar", "ar": "ar", "english": "en", "en": "en"}
_ARABIC_CHARS = re.compile(r"[؀-ۿ]")
_LATIN_CHARS = re.compile(r"[A-Za-z]")


def lang_code(name):
    """'Arabic'/'ar' -> 'ar', 'English'/'en' -> 'en', anything else -> lowercased name or 'unknown'."""
    n = (name or "").strip().lower()
    return _LANG_CODES.get(n, n or "unknown")


def script_matches(text, code):
    """True when the transcript is written in the script of `code` (ar: Arabic letters; en: Latin, no Arabic)."""
    if code == "ar":
        return bool(_ARABIC_CHARS.search(text or ""))
    if code == "en":
        return bool(_LATIN_CHARS.search(text or "")) and not _ARABIC_CHARS.search(text or "")
    return False


def transcribe_groq(audio_bytes, filename="audio.wav", language=None):
    """Returns the transcript text only."""
    return transcribe_whisper(audio_bytes, filename, language)["text"]


def transcribe_groq_detailed(audio_bytes, filename="audio.wav", language=None):
    """Returns (transcript, language_code) from Groq Whisper."""
    t = transcribe_whisper(audio_bytes, filename, language)
    return t["text"], t["language"]


def transcribe_whisper(audio_bytes, filename="audio.wav", language=None, model=None, prompt=None):
    """One Groq Whisper call. language: None (auto-detect), "ar" or "en".
    model: defaults to config.GROQ_STT_MODEL. prompt: optional Whisper context text.

    Returns {"text", "language" (code), "avg_logprob" (mean over segments; higher = more confident)}.
    """
    key = config.groq_key()
    if not key:
        raise STTError("GROQ_API_KEY is not set (add it to Streamlit secrets or .env).")
    if not audio_bytes or len(audio_bytes) > config.MAX_AUDIO_BYTES:
        raise STTError("That recording is empty or too large. Please record a shorter question.")
    data = {"model": model or config.GROQ_STT_MODEL, "response_format": "verbose_json", "temperature": "0"}
    if language:
        data["language"] = language
    if prompt:
        data["prompt"] = prompt
    try:
        r = groq_http.post("/audio/transcriptions", headers={"Authorization": f"Bearer {key}"},
                           files={"file": (filename, audio_bytes)}, data=data)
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
    probs = [seg.get("avg_logprob") for seg in body.get("segments") or []
             if isinstance(seg, dict) and isinstance(seg.get("avg_logprob"), (int, float))]
    return {
        "text": (body.get("text") or "").strip(),
        # a forced language is what Whisper used; otherwise trust its detection
        "language": language or lang_code(body.get("language")),
        "avg_logprob": sum(probs) / len(probs) if probs else float("-inf"),
    }


def pick_better(candidates):
    """Choose between forced-language transcripts: script must match the language, then highest avg_logprob."""
    usable = [c for c in candidates if c["text"]]
    if not usable:
        return None
    matching = [c for c in usable if script_matches(c["text"], c["language"])]
    return max(matching or usable, key=lambda c: c["avg_logprob"])


# Generic Egyptian context for Whisper (never test sentences). Off by default: see config.GROQ_STT_PROMPT.
EGYPTIAN_HINT = "كلام مصري عامي: إيه، عايز، فين، إزاي، ليه، طب، كده، دلوقتي، هناك."
PROMPT_PREVIOUS_CHARS = 200


def arabic_prompt(previous=None, mode=None):
    """Whisper prompt for an Arabic transcription, or None. previous: the last user question."""
    mode = mode or config.GROQ_STT_PROMPT
    if mode == "off":
        return None
    if mode == "context" and previous:
        return f"{EGYPTIAN_HINT} {str(previous)[:PROMPT_PREVIOUS_CHARS]}"
    return EGYPTIAN_HINT


def transcribe_lang(audio_bytes, filename, code, previous=None):
    """Forced-language call with that language's model (Arabic: GROQ_STT_MODEL_AR + optional prompt)."""
    if code == "ar":
        return transcribe_whisper(audio_bytes, filename, language="ar", model=config.GROQ_STT_MODEL_AR,
                                  prompt=arabic_prompt(previous))
    return transcribe_whisper(audio_bytes, filename, language=code)


def transcribe_ar_en(audio_bytes, choice="auto", reserve_call=None, filename="audio.wav", previous=None):
    """Transcribe so the result is always Arabic or English.

    choice: "ar" / "en" force that language (one call; Arabic uses GROQ_STT_MODEL_AR).
    "auto": detect with GROQ_STT_MODEL (fast). English -> done. Arabic -> re-transcribe with the
    Arabic model when it differs (better on Egyptian dialect); if that extra call can't be made
    (daily cap, error, empty) the first transcript is kept. Anything else (e.g. Egyptian Arabic
    heard as Icelandic) -> re-transcribe forced to "ar" and to "en" and keep the better one.
    reserve_call: called before each EXTRA Groq call; must return False when the global daily
    cap is reached. The first call is covered by the turn the caller already reserved.
    previous: the previous user question (only used when GROQ_STT_PROMPT = "context").
    Returns {"text", "language" ("ar"|"en"), "avg_logprob", "calls": number of Groq Whisper calls}.
    """
    if choice in ("ar", "en"):
        return dict(transcribe_lang(audio_bytes, filename, choice, previous), calls=1)

    first = transcribe_whisper(audio_bytes, filename)
    if first["language"] == "en":
        return dict(first, calls=1)
    if first["language"] == "ar":
        if config.GROQ_STT_MODEL_AR == config.GROQ_STT_MODEL and config.GROQ_STT_PROMPT == "off":
            return dict(first, calls=1)
        if reserve_call is not None and not reserve_call():
            return dict(first, calls=1)
        try:
            better = transcribe_lang(audio_bytes, filename, "ar", previous)
        except STTError:
            return dict(first, calls=2)
        return dict(better if better["text"] else first, calls=2)

    candidates, calls = [], 1
    for code in ("ar", "en"):
        if reserve_call is not None and not reserve_call():
            raise STTError(DAILY_LIMIT_MSG)
        candidates.append(transcribe_lang(audio_bytes, filename, code, previous))
        calls += 1
    best = pick_better(candidates)
    if best is None:
        return {"text": "", "language": "ar", "avg_logprob": float("-inf"), "calls": calls}
    return dict(best, calls=calls)

"""Demo limits shared across sessions, and server-side audio checks."""
import datetime
import re
import threading
import unicodedata

import config
from speech_input import wav_duration


def utc_today():
    return datetime.datetime.now(datetime.timezone.utc).date()


class DailyCounter:
    """Turns used today by ALL sessions. In-memory: resets at UTC midnight and on app reboot.

    Held in st.cache_resource so every session shares one instance.
    """

    def __init__(self, today=utc_today):
        self._today = today
        self._lock = threading.Lock()
        self._day = None
        self.count = 0

    def _roll(self):
        day = self._today()
        if day != self._day:
            self._day, self.count = day, 0

    def try_acquire(self, limit):
        """Reserve one turn. False (and nothing reserved) when today's limit is reached."""
        with self._lock:
            self._roll()
            if self.count >= limit:
                return False
            self.count += 1
            return True

    def release(self):
        """Give a reserved turn back (the API call failed)."""
        with self._lock:
            self._roll()
            self.count = max(0, self.count - 1)

    def reached(self, limit):
        with self._lock:
            self._roll()
            return self.count >= limit


def validate_audio(data, max_bytes=None, max_seconds=None):
    """Server-side check of an uploaded recording. Returns an error message, or None if OK."""
    max_bytes = max_bytes or config.MAX_AUDIO_BYTES
    max_seconds = max_seconds or config.MAX_RECORD_SECONDS
    if not data:
        return "The recording is empty. Please try again."
    if len(data) > max_bytes:
        return f"That recording is too large (max {max_bytes / 1024 / 1024:.0f} MB). Please record a shorter question."
    seconds = wav_duration(data)
    if seconds is None:
        return "Unsupported audio format. Please record again with the microphone button."
    if seconds > max_seconds:
        return f"That recording is {seconds:.0f} s. Please keep it under {int(max_seconds)} s."
    if seconds < 0.5:
        return "That recording was too short. Please try again."
    return None


# Bidi overrides/isolates and zero-width characters can spoof how text is displayed.
_INVISIBLE = re.compile("[​-‏‪-‮⁦-⁩﻿]")


def clean_text(text, max_chars=None):
    """Sanitize a typed question. Returns (clean_text, None) or (None, user-safe error message)."""
    max_chars = max_chars or config.MAX_TEXT_CHARS
    text = _INVISIBLE.sub("", str(text or ""))
    text = "".join(" " if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") else ch for ch in text)
    text = " ".join(text.split())
    if not text:
        return None, "Please type a question first."
    if len(text) > max_chars:
        return None, f"That question is too long (max {max_chars} characters)."
    return text, None

"""Demo turns: voice (Whisper with ar/en fallback -> LLM) and typed text (LLM only).

Kept out of main.py so it can be tested.
"""
import time

from llm import get_llm_response, reply_language
from speech_input import transcribe_ar_en

# Selector label -> Whisper language choice
LANGUAGE_CHOICES = {"Auto": "auto", "العربية": "ar", "English": "en"}


def memory(history):
    """Chat history entries (dicts) -> (question, answer) pairs for the LLM."""
    return [(m["q"], m["a"]) for m in history]


def run_turn(audio_bytes, choice, history, counter, daily_limit, on_step=None):
    """Voice turn. The caller has already reserved one daily-cap slot (first Whisper call + LLM).

    Each extra Whisper retry reserves another slot on `counter`, but it is still ONE voice turn.
    on_step("transcribing" | "thinking") lets the UI show progress.
    Returns (transcript dict incl. "stt_ms", answer or None when nothing was heard, llm_ms).
    """
    step = on_step or (lambda name: None)
    step("transcribing")
    start = time.time()
    previous = history[-1]["q"] if history else None
    t = transcribe_ar_en(audio_bytes, choice, reserve_call=lambda: counter.try_acquire(daily_limit),
                         previous=previous)
    t["stt_ms"] = int((time.time() - start) * 1000)
    if not t["text"]:
        return t, None, None
    step("thinking")
    answer, _, llm_ms = get_llm_response(t["text"], memory(history), mode="demo", lang=t["language"])
    return t, answer, llm_ms


def run_text_turn(text, history, on_step=None):
    """Typed / example-chip turn: no Whisper. `text` must already be cleaned (limits.clean_text).

    Returns (answer, lang, llm_ms).
    """
    (on_step or (lambda name: None))("thinking")
    lang = reply_language(text)
    answer, _, llm_ms = get_llm_response(text, memory(history), mode="demo", lang=lang)
    return answer, lang, llm_ms

"""One demo voice turn: Whisper (with ar/en fallback) -> LLM. Kept out of main.py so it can be tested."""
from llm import get_llm_response
from speech_input import transcribe_ar_en

# Selector label -> Whisper language choice
LANGUAGE_CHOICES = {"Auto": "auto", "العربية": "ar", "English": "en"}


def run_turn(audio_bytes, choice, history, counter, daily_limit):
    """The caller has already reserved one daily-cap slot for this turn (first Whisper call + LLM).

    Each extra Whisper retry reserves another slot on `counter`, but it is still ONE voice turn.
    Returns (transcript dict, answer or None when nothing was heard).
    """
    t = transcribe_ar_en(audio_bytes, choice, reserve_call=lambda: counter.try_acquire(daily_limit))
    if not t["text"]:
        return t, None
    answer, _, _ = get_llm_response(t["text"], history, mode="demo", lang=t["language"])
    return t, answer

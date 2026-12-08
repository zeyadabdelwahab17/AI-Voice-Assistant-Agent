"""Live end-to-end test of the demo pipeline on audio files (Groq Whisper -> Groq LLM with memory).

Needs GROQ_API_KEY in this repo's .env (presence is checked; the value is never printed).
All clips run as ONE conversation, so follow-ups depend on memory of earlier turns.

Run: python scripts/voice_test.py            # all cases
     python scripts/voice_test.py q1 q2 q3   # only these case ids (still in order)
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

try:  # use the OS certificate store (fixes local antivirus/proxy TLS roots); verification stays ON
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

import config
from llm import get_llm_response, is_arabic
from speech_input import transcribe_ar_en, wav_duration


def has_any(text, words):
    return any(w.lower() in text.lower() for w in words)


def everest_height(text):
    digits = re.sub(r"[,\s.٬]", "", text)  # 8,848 / 8 848 / 8.848 / ٨٬٨٤٨
    digits = digits.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return "8848" in digits or "8849" in digits


# (id, file, what it checks, check(answer) -> bool)
CASES = [
    ("q1", "test_audio/q1_ar.mp3", "Arabic question -> Arabic answer naming Tokyo",
     lambda a: is_arabic(a) and has_any(a, ["طوكيو", "Tokyo"])),
    ("q4", "test_audio/q4_followup_ar.mp3", "Arabic follow-up (memory) -> Arabic answer about Japanese food",
     lambda a: is_arabic(a) and has_any(a, ["الياباني", "اليابان", "سوشي", "رامن", "رامين", "تمبورا", "sushi", "ramen"])),
    ("q2", "test_audio/q2_en.wav", "English question -> English answer naming Everest",
     lambda a: not is_arabic(a) and has_any(a, ["Everest"])),
    ("q3", "test_audio/q3_followup_en.wav", "English follow-up (memory) -> English answer with Everest's height",
     lambda a: not is_arabic(a) and everest_height(a)),
]


def main(ids):
    if not config.groq_key():
        sys.exit("GROQ_API_KEY not found in this repo's .env. Add it (see .env.example) and run again.")
    cases = [c for c in CASES if not ids or c[0] in ids]
    print(f"STT: {config.GROQ_STT_MODEL} (Arabic: {config.GROQ_STT_MODEL_AR}, prompt {config.GROQ_STT_PROMPT})"
          f" | LLM: {config.GROQ_LLM_MODEL}\n")
    history, results = [], []
    for cid, path, desc, check in cases:
        data = open(path, "rb").read()
        dur = wav_duration(data)
        t = transcribe_ar_en(data, "auto", filename=os.path.basename(path))  # same Auto path as the app
        heard, lang = t["text"], t["language"]
        answer, _, ms = get_llm_response(heard, history, mode="demo", lang=lang)
        history.append((heard, answer))
        ok = bool(check(answer))
        results.append(ok)
        print(f"[{cid}] {path}" + (f" ({dur:.1f}s)" if dur else ""))
        print(f"  check     : {desc}")
        print(f"  transcript: {heard}")
        print(f"  language  : {lang}" + (f" (after {t['calls'] - 1} retries)" if t["calls"] > 1 else ""))
        print(f"  reply     : {answer}  ({ms} ms)")
        print(f"  result    : {'PASS' if ok else 'FAIL'}\n")
    print(f"{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main(sys.argv[1:])

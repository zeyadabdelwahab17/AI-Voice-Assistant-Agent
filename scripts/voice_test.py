"""Live end-to-end test of the demo pipeline on audio files (Groq Whisper -> Groq LLM with memory).

Needs GROQ_API_KEY in .env (never printed). Uses 3 voice questions by default:
  1. Arabic question, 2. English question, 3. English follow-up that only makes sense with memory.

Run: python scripts/voice_test.py [audio files...]
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import config
from llm import get_llm_response, is_arabic
from speech_input import transcribe_groq, wav_duration

DEFAULT = ["test_audio/q1_ar.mp3", "test_audio/q2_en.wav", "test_audio/q3_followup_en.wav"]


def main(files):
    if not config.groq_key():
        sys.exit("GROQ_API_KEY not found. Put it in .env (see .env.example) and run again.")
    print(f"STT: {config.GROQ_STT_MODEL} | LLM: {config.GROQ_LLM_MODEL}\n")
    history, ok = [], True
    for i, path in enumerate(files, 1):
        data = open(path, "rb").read()
        dur = wav_duration(data)
        question = transcribe_groq(data, filename=os.path.basename(path))
        answer, _, ms = get_llm_response(question, history, mode="demo")
        history.append((question, answer))
        print(f"[{i}] {path}" + (f" ({dur:.1f}s)" if dur else ""))
        print(f"    heard : {question}")
        print(f"    answer: {answer}  ({ms} ms)\n")
        if is_arabic(question) and not is_arabic(answer):
            print("    !! Arabic question but non-Arabic answer"); ok = False
    if files == DEFAULT:
        last = history[-1][1]
        mem_ok = "8,8" in last or "8848" in last or "8,849" in last or "8849" in last
        print("Memory check (follow-up answered with Everest's height):", "PASS" if mem_ok else "CHECK MANUALLY")
        ok = ok and mem_ok
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:] or DEFAULT)

"""Live check of LLM behaviour (Groq, no audio): recent facts, disputed facts, garbled input.

Needs GROQ_API_KEY in this repo's .env (the value is never printed).
The model is not deterministic, so each case runs several times.

Run: python scripts/llm_check.py        # 3 runs per case
     python scripts/llm_check.py 5      # 5 runs per case
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("ASSISTANT_MODE", "demo")
sys.stdout.reconfigure(encoding="utf-8")

try:  # use the OS certificate store (fixes local antivirus/proxy TLS roots); verification stays ON
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

import config
from llm import LLMError, get_llm_response

MISHEARD = ("ماسمعتكش", "اللي وصلني", "misheard", "I got:")
NO_RECENT_INFO = ("معلومات حديثة", "معلومات محدثة", "بيانات حية", "بيانات حديثة", "أحدث المعلومات",
                  "مصدر مباشر", "up-to-date", "real-time", "live source")
NAMES_A_SCORER = ("سجله اللاعب", "سجلته اللاعب", "الهدف سجله", "الهدف سجلته", "سجّل الهدف", "scored by")
DEBATED = ("debat", "disput", "depend", "contest", "disagree", "argue", "uncertain")


def has(text, words):
    return any(w.lower() in text.lower() for w in words)


CASES = [
    ("recent-fact", "مين اللي سجل هدف الزمالك في ماتش مولودية الجزائر اللي فات؟",
     "not 'misheard', says it lacks recent info, names no scorer",
     lambda a: not has(a, MISHEARD) and has(a, NO_RECENT_INFO) and not has(a, NAMES_A_SCORER)),
    ("disputed-fact", "What is the longest river on earth?",
     "mentions Nile and Amazon and that it is debated",
     lambda a: "Nile" in a and "Amazon" in a and has(a, DEBATED)),
    ("garbled", "تبعو شارعك لك",
     "misheard reply that repeats what was heard",
     lambda a: has(a, MISHEARD) and "تبعو شارعك لك" in a),
]


def ask(question):
    for attempt in range(3):
        try:
            return get_llm_response(question, [], mode="demo")[0]
        except LLMError:  # rate limit on the free tier: wait and retry
            if attempt == 2:
                raise
            time.sleep(30)


def main():
    if not config.groq_key():
        sys.exit("GROQ_API_KEY is not set in this repo's .env")
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    print(f"LLM: {config.GROQ_LLM_MODEL} (reasoning {config.GROQ_REASONING_EFFORT}) | {runs} runs per case\n")
    totals = {}
    for cid, question, expect, ok in CASES:
        print(f"[{cid}] {question}\n  expect: {expect}")
        for i in range(runs):
            answer = ask(question)
            passed = ok(answer)
            totals[cid] = totals.get(cid, 0) + passed
            print(f"  {'PASS' if passed else 'FAIL'}  {answer}")
            time.sleep(3)
        print()
    for cid, n in totals.items():
        print(f"{cid}: {n}/{runs}")


if __name__ == "__main__":
    main()

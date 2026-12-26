"""Dental emergencies caught in code, before the model sees the message.

999 / A&E: trouble breathing or swallowing, swelling that affects breathing/swallowing or spreads to
the eye or neck, bleeding that won't stop. NHS 111: facial or mouth swelling, a knocked-out tooth.
The caller is told what to do in a fixed sentence and the case goes straight to reception.
This is a safety net, not triage: anything matched is escalated, nothing is ruled out.
"""
import re

_NEG = r"(?<!\bno )(?<!\bnot )(?<!\bwithout )"

RULES_999 = [
    ("trouble breathing", re.compile(
        r"\b(can'?t|cannot|can not|struggling to|hard to|difficult(y)? (to )?|trouble|problems?) ?"
        r"(breath(e|ing)?)\b", re.I)),
    ("trouble swallowing", re.compile(
        r"\b(can'?t|cannot|can not|struggling to|hard to|difficult(y)? (to )?|trouble|problems?) ?"
        r"(swallow(ing)?)\b", re.I)),
    ("swelling spreading to the eye or neck", re.compile(
        _NEG + r"\b(swell(ing|ed)?|swollen)\b[^.?!]{0,40}\b(eye|eyes|neck|throat)\b", re.I)),
    ("bleeding that won't stop", re.compile(
        r"\b(bleed(ing)?|blood)\b[^.?!]{0,40}\b(won'?t|will not|doesn'?t|does not|can'?t|isn'?t|not) "
        r"(stop|stopping|stopped)\b|\b(won'?t|will not) stop bleeding\b|\bheavy bleeding\b|"
        r"\bbleeding (heavily|badly|a lot)\b", re.I)),
]
RULES_111 = [
    ("knocked-out tooth", re.compile(
        r"\b(knock(ed)?|knocked|fell|fallen|come|came|popped) (out|my tooth out|a tooth out|out a tooth)\b"
        r"|\btooth (has )?(come|came|fallen|fell|been knocked|got knocked) out\b"
        r"|\bknocked (my|a|his|her|their)( \w+)? tooth out\b", re.I)),
    ("facial or mouth swelling", re.compile(
        _NEG + r"\b(swollen|swelling|swelled( up)?|puffed up)\b[^.?!]{0,30}\b(face|jaw|cheek|mouth|gum|gums|lip)\b"
        r"|\b(face|jaw|cheek|mouth|gum|gums|lip)\b[^.?!]{0,25}\b(swollen|swelling|swelled( up)?|puffed up)\b", re.I)),
]

REPLY_999 = ("That sounds like an emergency. Please call 999 or go to A&E now. "
             "I've also passed a note to the reception team.")
REPLY_111 = ("That needs urgent care. Please call NHS 111 now, or 999 if you have trouble breathing or "
             "swallowing or the bleeding won't stop. I've passed a note to the reception team so they can call you back.")


def detect(text):
    """None, or {"level": "999"|"111", "reason": what matched, "reply": fixed advice}."""
    t = str(text or "")
    for reason, rx in RULES_999:
        if rx.search(t):
            return {"level": "999", "reason": reason, "reply": REPLY_999}
    for reason, rx in RULES_111:
        if rx.search(t):
            return {"level": "111", "reason": reason, "reply": REPLY_111}
    return None

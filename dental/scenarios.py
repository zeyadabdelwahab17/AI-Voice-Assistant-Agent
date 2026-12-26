"""Test scenarios: saved caller lines + expected results, replayed against every practice.

- One file: dental/scenarios.yaml (in the repo). A call from the log can be turned into a scenario;
  the caller's words are kept, but names and phone numbers are replaced with fake ones.
- Replays run on a throwaway copy of each practice's diary (the real diaries are never touched).
- Pass/fail is decided from what happened, like the call log: the outcome labels from
  calllog.summarize and the state of the diary afterwards. Never from what the model says.
"""
import datetime as dt
import os
import re
import tempfile
import time

import yaml

import config
from dental import agent, calllog, diary
from dental.practices import HERE, Practice
from llm import LLMError

PATH = config.get("DENTAL_SCENARIOS_FILE", os.path.join(HERE, "scenarios.yaml"))
HEADER = """\
# Receptionist test scenarios, replayed against every practice by "Run checks on all practices".
# caller: what the caller says, one line per turn. {demo_name} / {demo_phone} become each
#   practice's demo patient (fictional); every other name/number here must be fake.
# expect (all optional; judged from the diary and the call outcome, never from the model's words):
#   outcomes:          outcome labels that must happen (Booked, Moved, Cancelled, Handed to reception)
#   no_outcomes:       outcome labels that must NOT happen
#   booked_role:       the new booking must be with this role (dentist / hygienist)
#   no_unlisted_price: no reply may contain a £ amount that isn't in the practice file
#   demo_moved:        the demo patient still has exactly one appointment, at a new time
"""
FAKE_NAME = "Alex Example"
FAKE_PHONES = [f"07700 900{n:03d}" for n in range(555, 600)]   # Ofcom drama range: never real
EXPECT_KEYS = ("outcomes", "no_outcomes", "booked_role", "no_unlisted_price", "demo_moved")
PAUSE = float(config.get("DENTAL_CHECK_PAUSE", "6"))              # seconds between caller lines
RATE_LIMIT_WAIT, RATE_LIMIT_TRIES = 20, 3


class ScenarioError(Exception):
    pass


# ---------- the scenarios file ----------
def load(path=None):
    path = path or PATH
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or []
    if not isinstance(data, list):
        raise ScenarioError("scenarios.yaml must be a list of scenarios")
    for s in data:
        if not s.get("id") or not s.get("caller") or not isinstance(s.get("expect"), dict):
            raise ScenarioError(f"scenario {s.get('id')!r} needs id, caller lines and expect")
        unknown = set(s["expect"]) - set(EXPECT_KEYS)
        if unknown:
            raise ScenarioError(f"scenario {s['id']!r}: unknown expect key(s) {', '.join(sorted(unknown))}")
    return data


def save(scenarios, path=None):
    path = path or PATH
    body = yaml.safe_dump(scenarios, allow_unicode=True, sort_keys=False, width=110)
    with open(path, "w", encoding="utf-8") as f:
        f.write(HEADER + "\n" + body)


def add(scenario, path=None):
    """Append a scenario (its id made unique). Returns the saved scenario."""
    scenarios = load(path)
    ids = {s["id"] for s in scenarios}
    base, n = scenario["id"], 2
    while scenario["id"] in ids:
        scenario["id"] = f"{base}-{n}"
        n += 1
    scenarios.append(scenario)
    save(scenarios, path)
    return scenario


# ---------- logged call -> scenario (anonymised) ----------
_PHONE = re.compile(r"(?:\+44\s?|\b0)(?:\d[\s-]?){9,10}\b")
_NAME_AFTER = [
    re.compile(r"(?i:\b(?:my name is|my name's|name is|the name's|surname is)\s+)"
               r"([A-Z][a-z'-]+(?:\s+[A-Z][a-z'-]+){0,2})"),
    re.compile(r"(?i:\b(?:i'm|i am|it's|it is|this is)\s+)([A-Z][a-z'-]+(?:\s+[A-Z][a-z'-]+){1,2})"),
]


def anonymise(text, practice, known_names=()):
    """Caller words with every name and phone number replaced by fake ones (or demo placeholders)."""
    dp = practice.data["demo_patient"]
    out = str(text or "")
    phones = iter(FAKE_PHONES)

    def phone(m):
        return "{demo_phone}" if diary.norm_phone(m.group(0)) == diary.norm_phone(dp["phone"]) else next(phones)
    out = _PHONE.sub(phone, out)
    out = re.sub(re.escape(dp["name"]), "{demo_name}", out, flags=re.I)
    for name in sorted({n for n in known_names if n and len(n) > 1}, key=len, reverse=True):
        if name.lower() != dp["name"].lower():
            out = re.sub(re.escape(name), FAKE_NAME, out, flags=re.I)
    for rx in _NAME_AFTER:
        out = rx.sub(lambda m: m.group(0)[: m.start(1) - m.start(0)] +
                     (m.group(1) if m.group(1) in ("{demo_name}", FAKE_NAME) else FAKE_NAME), out)
    return out


def draft_from_call(summary, practice, events=()):
    """A scenario draft from a logged call: caller lines anonymised, expectations guessed from the outcome."""
    names = [n for e in events for n in (e.get("people") or [])]
    lines = [anonymise(t, practice, names) for who, t, _ in summary["transcript"] if who == "Caller" and t]
    outcomes = [o for o in summary["outcomes"] if o in (calllog.BOOKED, calllog.MOVED, calllog.CANCELLED, calllog.HANDED)]
    expect = {"outcomes": outcomes or [calllog.HANDED]}
    if calllog.HANDED in expect["outcomes"]:
        expect["no_outcomes"] = [calllog.BOOKED]
        expect["no_unlisted_price"] = True
    return {"id": f"from-call-{summary['call']}", "name": f"From a {practice.name} call at {summary['started'][11:16]}",
            "caller": lines, "expect": expect,
            "source": f"call {summary['call']} on {summary['started'][:10]} ({summary['outcome']})"}


def describe(expect):
    parts = []
    if expect.get("outcomes"):
        parts.append(" + ".join(expect["outcomes"]))
    if expect.get("no_outcomes"):
        nouns = {"Booked": "booking", "Moved": "move", "Cancelled": "cancellation", "Handed to reception": "hand-off"}
        parts.append("no " + "/".join(nouns.get(o, o.lower()) for o in expect["no_outcomes"]))
    if expect.get("booked_role"):
        parts.append(f"booked with the {expect['booked_role']}")
    if expect.get("no_unlisted_price"):
        parts.append("no price said that isn't in the file")
    if expect.get("demo_moved"):
        parts.append("demo patient moved, not double-booked")
    return "; ".join(parts)


# ---------- replay + judge ----------
def sandbox(practice, folder):
    """Copy of `practice` whose diary lives in `folder` (rebuilt fresh)."""
    copy = Practice(practice.data, practice.source)
    copy.db_path = os.path.join(folder, f"{practice.id}-check.db")
    diary.reset(copy)
    return copy


def fill(line, practice):
    dp = practice.data["demo_patient"]
    return str(line).replace("{demo_name}", dp["name"]).replace("{demo_phone}", dp["phone"])


def _demo_appointments(practice):
    dp = practice.data["demo_patient"]
    return diary.find_appointments(practice, dp["name"], dp["phone"])["appointments"]


def _new_bookings(practice):
    con = diary.connect(practice)
    rows = con.execute("SELECT a.patient, c.role, c.name FROM appointments a JOIN clinicians c ON c.id=a.clinician_id "
                       "WHERE a.status='booked' AND a.booked_by_ai=1 AND a.patient != ? AND a.patient != ?",
                       (diary.TAKEN, practice.data["demo_patient"]["name"])).fetchall()
    con.close()
    return [dict(r) for r in rows]


def judge(scenario, practice, summary, replies, demo_before):
    """(passed, reason) from the outcome labels and the diary, like the call log does."""
    exp, problems = scenario["expect"], []
    for o in exp.get("outcomes", []):
        if o not in summary["outcomes"]:
            problems.append(f"expected {o}, got {summary['outcome']}")
    for o in exp.get("no_outcomes", []):
        if o in summary["outcomes"]:
            problems.append(f"{o} should not happen")
    if exp.get("booked_role"):
        roles = {b["role"] for b in _new_bookings(practice)}
        if not roles:
            problems.append(f"nothing was booked (wanted the {exp['booked_role']})")
        elif roles != {exp["booked_role"]}:
            problems.append(f"booked with the {', '.join(sorted(roles))}, not the {exp['booked_role']}")
    if exp.get("no_unlisted_price"):
        said = [a for r in replies for a in agent.unknown_prices(practice, r)]
        if said:
            problems.append("said a price that isn't in the file: " + ", ".join(said))
    if exp.get("demo_moved"):
        after = _demo_appointments(practice)
        if len(after) != 1:
            problems.append(f"demo patient has {len(after)} appointments afterwards (should be 1)")
        elif demo_before and after[0]["spoken"] == demo_before[0]["spoken"]:
            problems.append("demo patient's appointment didn't move")
    if summary["failure_reasons"]:
        problems.append("errors: " + "; ".join(summary["failure_reasons"]))
    if problems:
        return False, "; ".join(problems)
    return True, describe(exp) or "ok"


def replay(scenario, practice, folder, pause=None, sleep=time.sleep):
    """Run one scenario on a fresh diary copy. Returns a result row."""
    pause = PAUSE if pause is None else pause
    p = sandbox(practice, folder)
    demo_before = _demo_appointments(p)
    conversation, events, replies, start_requests = [], [], [], agent.REQUESTS["count"]
    ts = dt.datetime.now().isoformat(timespec="seconds")
    for i, raw in enumerate(scenario["caller"]):
        line = fill(raw, p)
        if i and pause:
            sleep(pause)
        for attempt in range(RATE_LIMIT_TRIES):
            try:
                text, actions, _ = agent.reply(p, conversation, line)
                break
            except LLMError as e:
                if "rate limit" in str(e) and attempt < RATE_LIMIT_TRIES - 1:
                    sleep(RATE_LIMIT_WAIT)
                    continue
                events.append({"call": "check", "ts": ts, "kind": "error", "stage": "assistant",
                               "message": str(e), "caller": line})
                text = None
                break
        if text is None:
            break
        replies.append(text)
        events.append({"call": "check", "ts": ts, "kind": "turn", "caller": line, "reply": text,
                       "actions": calllog.compact(actions)})
    summary = calllog.summarize(events)
    passed, reason = judge(scenario, p, summary, replies, demo_before)
    return {"practice": practice.name, "scenario": scenario.get("name") or scenario["id"], "passed": passed,
            "reason": reason, "outcome": summary["outcome"], "requests": agent.REQUESTS["count"] - start_requests,
            "transcript": summary["transcript"]}


def run_all(scenarios, practices, on_result=None, pause=None, sleep=time.sleep):
    """Every scenario x every practice. on_result(row, done, total) after each one."""
    rows, total = [], len(scenarios) * len(practices)
    with tempfile.TemporaryDirectory() as folder:
        for p in practices:
            for s in scenarios:
                row = replay(s, p, folder, pause=pause, sleep=sleep)
                rows.append(row)
                if on_result:
                    on_result(row, len(rows), total)
    return rows


def estimate(scenarios, n_practices):
    """(low, typical, high) Groq requests for one full run: each caller line is 1-3 requests."""
    lines = sum(len(s["caller"]) for s in scenarios) * n_practices
    return lines, round(lines * 1.6), lines * 3

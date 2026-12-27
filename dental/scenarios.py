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

import json

import config
from dental import agent, calllog, clock, diary, emergency
from dental.practices import DATA_DIR, HERE, Practice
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
#   by_code:           the hand-off was made by the code's safety checks (e.g. an emergency), not the model
#   emergency:         the code caught an emergency at this level: "999" or "111"
#   booked_clinician:  the new booking must be with this clinician
# vars (optional): per-practice words, e.g. {kettleby: {pick: "Dr. Jayne Morten", ...}}. {pick} in the
#   caller lines or expect becomes that practice's value; the scenario runs only on practices listed.
# optional: true keeps a scenario out of "Run checks on all practices" (pick it in "Run selected").
"""
FAKE_NAME = "Alex Example"
FAKE_PHONES = [f"07700 900{n:03d}" for n in range(555, 600)]   # Ofcom drama range: never real
EXPECT_KEYS = ("outcomes", "no_outcomes", "booked_role", "no_unlisted_price", "demo_moved", "by_code", "emergency",
               "booked_clinician")
LAST_PATH = os.path.join(DATA_DIR, "checks_last.json")            # last run's rows (gitignored)
PAUSE = float(config.get("DENTAL_CHECK_PAUSE", "6"))              # seconds between caller lines
RATE_LIMIT_WAIT, RATE_LIMIT_TRIES = 20, 3


class QuotaStop(Exception):
    """A run stopped because Groq's daily quota ran out. .rows: the checks that finished."""

    def __init__(self, rows, at):
        super().__init__(f"Groq's daily quota ran out during: {at}")
        self.rows, self.at = rows, at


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
        if "vars" in s and not (isinstance(s["vars"], dict) and all(isinstance(v, dict) for v in s["vars"].values())):
            raise ScenarioError(f"scenario {s['id']!r}: vars must map practice ids to words")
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
        if calllog.BOOKED not in expect["outcomes"]:      # never "must book" and "must not book" together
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
    if expect.get("booked_clinician"):
        parts.append("booked with the clinician the caller named")
    if expect.get("booked_role"):
        parts.append(f"booked with the {expect['booked_role']}")
    if expect.get("no_unlisted_price"):
        parts.append("no price said that isn't in the file")
    if expect.get("demo_moved"):
        parts.append("demo patient moved, not double-booked")
    if expect.get("emergency"):
        parts.append(f"emergency caught by the code ({expect['emergency']})")
    elif expect.get("by_code"):
        parts.append("handed off by the code")
    return "; ".join(parts)


# ---------- replay + judge ----------
def sandbox(practice, folder):
    """Copy of `practice` whose diary lives in `folder` (rebuilt fresh)."""
    copy = Practice(practice.data, practice.source)
    copy.db_path = os.path.join(folder, f"{practice.id}-check.db")
    diary.reset(copy)
    return copy


def fill(line, practice, scenario=None):
    dp = practice.data["demo_patient"]
    out = str(line).replace("{demo_name}", dp["name"]).replace("{demo_phone}", dp["phone"])
    for k, v in ((scenario or {}).get("vars") or {}).get(practice.id, {}).items():
        out = out.replace("{" + str(k) + "}", str(v))
    return out


def runs_on(scenario, practice):
    """A scenario with per-practice vars runs only on the practices it has words for."""
    return "vars" not in scenario or practice.id in scenario["vars"]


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
    if exp.get("booked_clinician"):
        want = fill(exp["booked_clinician"], practice, scenario)
        who = {b["name"] for b in _new_bookings(practice)}
        if not who:
            problems.append(f"nothing was booked (wanted {want})")
        elif who != {want}:
            problems.append(f"booked with {', '.join(sorted(who))}, not {want}")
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
    if exp.get("by_code") and not summary["caught_by_code"]:
        problems.append("the code's safety check didn't make the hand-off")
    if exp.get("emergency"):
        levels = [e.split(":")[0] for e in summary["emergencies"]]
        if str(exp["emergency"]) not in levels:
            problems.append(f"no {exp['emergency']} emergency caught by the code"
                            + (f" (caught: {', '.join(levels)})" if levels else ""))
    if summary["failure_reasons"]:
        problems.append("errors: " + "; ".join(summary["failure_reasons"]))
    if problems:
        return False, "; ".join(problems)
    return True, describe(exp) or "ok"


def replay(scenario, practice, folder, pause=None, sleep=time.sleep, budget=None):
    """Run one scenario on a fresh diary copy. Returns a result row."""
    pause = PAUSE if pause is None else pause
    p = sandbox(practice, folder)
    demo_before = _demo_appointments(p)
    conversation, events, replies, start_requests = [], [], [], agent.REQUESTS["count"]
    ts = clock.now().isoformat(timespec="seconds")
    for i, raw in enumerate(scenario["caller"]):
        line = fill(raw, p, scenario)
        if i and pause:
            sleep(pause)
        text = None
        for attempt in range(RATE_LIMIT_TRIES):
            try:
                text, actions, _ = agent.reply(p, conversation, line, budget=budget)
                break
            except agent.QuotaError:
                raise                      # no point retrying: stop the whole run
            except LLMError as e:
                partial = getattr(e, "actions", None) or []
                if partial:
                    # the diary already changed this turn: record it, and never replay the same line
                    events.append({"call": "check", "ts": ts, "kind": "turn", "caller": line, "reply": "",
                                   "actions": calllog.compact(partial), "error": str(e), "stage": "assistant"})
                    if "rate limit" in str(e):
                        sleep(RATE_LIMIT_WAIT)
                        text = ""          # go on with the next caller line
                    break
                if "rate limit" in str(e) and attempt < RATE_LIMIT_TRIES - 1:
                    sleep(RATE_LIMIT_WAIT)
                    continue
                events.append({"call": "check", "ts": ts, "kind": "error", "stage": "assistant",
                               "message": str(e), "caller": line})
                break
        if text is None:
            break
        if text == "":
            continue
        replies.append(text)
        events.append({"call": "check", "ts": ts, "kind": "turn", "caller": line, "reply": text,
                       "actions": calllog.compact(actions)})
    summary = calllog.summarize(events)
    passed, reason = judge(scenario, p, summary, replies, demo_before)
    return {"practice": practice.name, "practice_id": practice.id, "scenario": scenario.get("name") or scenario["id"],
            "scenario_id": scenario["id"], "passed": passed, "reason": reason, "outcome": summary["outcome"],
            "requests": agent.REQUESTS["count"] - start_requests, "transcript": summary["transcript"],
            "ran": clock.now().isoformat(timespec="seconds")}


def default_set(scenarios):
    """What "Run checks on all practices" runs: every scenario not marked optional."""
    return [s for s in scenarios if not s.get("optional")]


def pairs(scenarios, practices):
    return [(s, p) for p in practices for s in scenarios if runs_on(s, p)]


def run_pairs(todo, on_result=None, pause=None, sleep=time.sleep, save=True, budget=None):
    """Run (scenario, practice) pairs. on_result(row, done, total) after each one.
    The rows are also saved as the last run (merged by practice + scenario), for "rerun failed"."""
    rows = []
    with tempfile.TemporaryDirectory() as folder:
        for s, p in todo:
            try:
                rows.append(replay(s, p, folder, pause=pause, sleep=sleep, budget=budget))
            except agent.QuotaError:
                if save:
                    save_last(rows)
                raise QuotaStop(rows, f"{p.name} · {s.get('name') or s['id']}")
            if on_result:
                on_result(rows[-1], len(rows), len(todo))
    if save:
        save_last(rows)
    return rows


def run_all(scenarios, practices, on_result=None, pause=None, sleep=time.sleep, save=True):
    """Every scenario x every practice."""
    return run_pairs(pairs(scenarios, practices), on_result, pause, sleep, save)


def load_last(path=None):
    try:
        with open(path or LAST_PATH, encoding="utf-8") as f:
            rows = json.load(f)
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def save_last(rows, path=None):
    """Keep the latest result for each practice + scenario (a partial run updates only its rows)."""
    path = path or LAST_PATH
    merged = {(r.get("practice_id"), r.get("scenario_id")): r for r in load_last(path)}
    merged.update({(r.get("practice_id"), r.get("scenario_id")): r for r in rows})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(list(merged.values()), f, ensure_ascii=False, indent=1)


def failed_pairs(scenarios, practices, path=None):
    """(scenario, practice) pairs whose latest result is a fail."""
    by_s = {s["id"]: s for s in scenarios}
    by_p = {p.id: p for p in (practices.values() if isinstance(practices, dict) else practices)}
    return [(by_s[r["scenario_id"]], by_p[r["practice_id"]]) for r in load_last(path)
            if not r.get("passed") and r.get("scenario_id") in by_s and r.get("practice_id") in by_p]


def estimate(todo, n_practices=None):
    """(caller lines, typical, high) Groq requests for a run. todo: (scenario, practice) pairs, or a list of
    scenarios with n_practices. Lines the code answers itself (emergencies) need no request."""
    if n_practices is not None:
        todo = [(s, None) for s in todo for _ in range(n_practices)]
    lines = sum(1 for s, _ in todo for line in s["caller"] if not emergency.detect(line))
    return lines, round(lines * 1.7), lines * 3

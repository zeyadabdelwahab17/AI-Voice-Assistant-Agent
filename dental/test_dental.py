"""Offline tests for the dental receptionist (no network, no key). Run: py dental/test_dental.py"""
import datetime as dt
import glob
import json
import os
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
sys.stdout.reconfigure(encoding="utf-8")
for _name in ("GROQ_API_KEY", "GROQ_LLM_MODEL"):
    os.environ[_name] = ""   # hermetic: never use the real key
os.environ["DENTAL_DATA_DIR"] = tempfile.mkdtemp()   # diaries go to a temp folder, not dental/data
import shutil  # noqa: E402
SCEN = os.path.join(tempfile.mkdtemp(), "scenarios.yaml")
shutil.copy(os.path.join(ROOT, "dental", "scenarios.yaml"), SCEN)
os.environ["DENTAL_SCENARIOS_FILE"] = SCEN            # tests never edit the repo's scenarios file
os.environ["DENTAL_CHECK_PAUSE"] = "0"

import groq_http  # noqa: E402
import re  # noqa: E402

from dental import agent, calllog, diary, emergency, practices, run_checks, scenarios  # noqa: E402
from dental.voice import tts_html  # noqa: E402

failures = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)


def raises(fn, *a, **kw):
    try:
        fn(*a, **kw)
        return None
    except (diary.DiaryError, practices.PracticeError) as e:
        return str(e)


# Groq must never be reached for real from these tests
def _no_network(url, **kw):
    raise AssertionError("network call in offline tests")


groq_http._send = _no_network

TODAY = dt.date(2026, 12, 17)                 # a Thursday
NOW = dt.datetime(2026, 12, 17, 8, 0)

# ---------- practice files ----------
P = practices.load_all()
check("both demo practices load", set(P) == {"thistledown", "kettleby"})
T, K = P["thistledown"], P["kettleby"]
check("practices have their own diary files", T.db_path != K.db_path and os.environ["DENTAL_DATA_DIR"] in T.db_path)

bad = dict(T.data)
bad.pop("services")
check("missing section is rejected", "missing services" in (raises(practices.validate, bad) or ""))
bad = json.loads(json.dumps(T.data))
bad["services"][0]["minutes"] = 25
check("service length must fit the slot grid", "multiple" in (raises(practices.validate, bad) or ""))
bad = json.loads(json.dumps(T.data))
bad["services"][0]["role"] = "orthodontist"
check("service role needs a clinician", "no clinician" in (raises(practices.validate, bad) or ""))
bad = json.loads(json.dumps(T.data))
bad["opening_hours"]["mon"] = ["17:00", "09:00"]
check("bad opening hours are rejected", "opening_hours.mon" in (raises(practices.validate, bad) or ""))

# No practice details hard-coded in code (README/YAML may mention them; .py files may not).
sources = {f: open(f, encoding="utf-8").read() for f in glob.glob("dental/*.py") if not f.endswith("test_dental.py")}
details = []
for p in P.values():
    d = p.data
    details += [d["name"], d["address"], d["phone"], d["demo_patient"]["name"], d["demo_patient"]["phone"]]
    details += [c["name"] for c in d["clinicians"]] + [f["a"] for f in d["faqs"]] + list(d["policies"].values())
leaks = [(os.path.basename(f), x) for f, src in sources.items() for x in details if x in src]
check("no practice details hard-coded in dental/*.py", not leaks)
if leaks:
    print("   ", leaks)
everything = [open(f, encoding="utf-8").read() for f in glob.glob("dental/**/*.*", recursive=True)
              if f.endswith((".py", ".md", ".yaml")) and not f.endswith("test_dental.py")]
check("'Riverside' is gone from dental/", not any("Riverside" in s for s in everything))

# ---------- diary built from each file ----------
diary.reset(T, TODAY)
diary.reset(K, TODAY)
con = diary.connect(T)
t_slots = con.execute("SELECT s.start, c.name FROM slots s JOIN clinicians c ON c.id=s.clinician_id").fetchall()
con.close()
con = diary.connect(K)
k_slots = con.execute("SELECT s.start, c.name FROM slots s JOIN clinicians c ON c.id=s.clinician_id").fetchall()
con.close()
wd = lambda s: dt.date.fromisoformat(s[:10]).weekday()  # noqa: E731
check("Thistledown: no lunch slots", not any(s["start"][11:].startswith("13:") for s in t_slots))
check("Thistledown: closed at weekends", not any(wd(s["start"]) >= 5 for s in t_slots))
check("Thistledown: hygienist only Mon/Wed/Fri",
      all(wd(s["start"]) in (0, 2, 4) for s in t_slots if s["name"] == "Emma Clarke"))
check("Kettleby: open Saturday, closed Sunday",
      any(wd(s["start"]) == 5 for s in k_slots) and not any(wd(s["start"]) == 6 for s in k_slots))
check("Kettleby: Friday ends at 14:00", max(s["start"][11:] for s in k_slots if wd(s["start"]) == 4) == "13:45")
check("Kettleby: 15-minute grid", any(s["start"].endswith(":15") for s in k_slots))
check("diaries are separate", not ({s["name"] for s in t_slots} & {s["name"] for s in k_slots}))
check("both demo patients are in their diary",
      diary.find_appointments(T, "Jordan Example", "07700 900123", now=NOW)["appointments"]
      and diary.find_appointments(K, "Robin Example", "07700 900321", now=NOW)["appointments"])

# availability respects service length, role, lunch and closing time
fill = diary.check_availability(T, "Filling", limit=50, now=NOW)["free_slots"]
check("60-min filling never offered at 12:30 (lunch) or 16:30 (closing)",
      fill and not any(s["time"] in ("12:30", "16:30") for s in fill))
check("filling only with dentists", {s["clinician"] for s in fill} <= {"Dr Sarah Patel", "Dr James Whitfield"})
clean = diary.check_availability(K, "hygiene clean", limit=50, now=NOW)["free_slots"]
check("Kettleby clean only with the hygienist", clean and {s["clinician"] for s in clean} == {"Priya Nair"})
check("unknown service is refused", "Unknown service" in (raises(diary.check_availability, T, "Invisalign") or ""))
check("outside the diary is refused politely", "note" in diary.check_availability(T, "Check-up", "2027-03-01", now=NOW))

# booking takes every slot of a long service, all or nothing
f0 = fill[0]
r = diary.book_appointment(T, "Jane Doe", "+44 7700 900456", "Filling", f0["clinician"], f0["date"], f0["time"],
                           now=NOW)
con = diary.connect(T)
taken = con.execute("SELECT COUNT(*) FROM slots WHERE appointment_id=(SELECT MAX(id) FROM appointments)").fetchone()[0]
con.close()
check("60-min filling takes two 30-min slots", r["booked"] and taken == 2)
check("double booking refused", raises(diary.book_appointment, T, "Other Person", "07700900999", "Check-up",
                                       f0["clinician"], f0["date"], f0["time"], now=NOW))
check("wrong role refused", "needs a hygienist" in (raises(
    diary.book_appointment, T, "Ann Lee", "07700900111", "Scale and polish", "Patel", f0["date"], "09:00",
    now=NOW) or ""))
check("bad phone refused", raises(diary.book_appointment, T, "Ann Lee", "123", "Check-up", "Patel",
                                  f0["date"], "09:00", now=NOW))
check("find needs name + phone (+44 equals 0)",
      len(diary.find_appointments(T, "jane doe", "07700 900456", now=NOW)["appointments"]) == 1)
check("wrong name finds nothing", not diary.find_appointments(T, "Bob Jones", "07700900456", now=NOW)["appointments"])
john = diary.find_appointments(T, "Jordan Example", "07700 900123", now=NOW)["appointments"][0]
check("booking over an existing appointment points to move", "move_appointment" in (raises(
    diary.book_appointment, T, "Jordan Example", "07700900123", "Check-up", "Patel", f0["date"], "09:00",
    now=NOW) or ""))

# move: wrong phone refused; move to a taken time changes nothing; a good move frees the old slot
check("move with wrong phone refused", raises(diary.move_appointment, T, john["appointment_id"], "07700900999",
                                              f0["date"], f0["time"], now=NOW))
before = diary.find_appointments(T, "Jordan Example", "07700900123", now=NOW)["appointments"][0]
raises(diary.move_appointment, T, john["appointment_id"], "07700900123", f0["date"], f0["time"],
       clinician=f0["clinician"], now=NOW)
after = diary.find_appointments(T, "Jordan Example", "07700900123", now=NOW)["appointments"][0]
check("failed move leaves the appointment where it was", before == after)
target = diary.check_availability(T, "Check-up", diary.open_days(T, TODAY)[3].isoformat(), "Patel", now=NOW)
target = target["free_slots"][0]
moved = diary.move_appointment(T, john["appointment_id"], "07700900123", target["date"], target["time"], now=NOW)
now_at = diary.find_appointments(T, "Jordan Example", "07700900123", now=NOW)["appointments"]
con = diary.connect(T)
old_free = con.execute("SELECT appointment_id FROM slots WHERE clinician_id=1 AND start=?",
                       (f"{john['date']} {john['time']}",)).fetchone()[0] is None
con.close()
check("move takes the new time and frees the old one",
      moved["moved"] and len(now_at) == 1 and now_at[0]["date"] == target["date"] and old_free)
check("cancel works", diary.cancel_appointment(T, now_at[0]["appointment_id"], "07700900123")["cancelled"])
check("cannot cancel an anonymous placeholder", "error" in agent.run_tool(
    T, "cancel_appointment", json.dumps({"appointment_id": 3, "phone": ""}))[0])

# ---------- agent: prompt, tools, gate ----------
ts, ks = agent.system_message(T, NOW)["content"], agent.system_message(K, NOW)["content"]
check("prompt carries the selected practice's facts",
      "Thistledown Dental Care" in ts and "Mill Lane" in ts and "£28" in ts and "four free parking spaces" in ts)
check("prompt has nothing from the other practice", not any(x in ts for x in ("Kettleby", "Priya Nair", "£35")))
check("Kettleby prompt has Kettleby facts", "Kettleby Smile Studio" in ks and "48 hours" in ks and "Thistledown" not in ks)
enum = lambda p: next(t for t in agent.tools(p) if t["function"]["name"] == "book_appointment")  # noqa: E731
check("tool enums come from the file",
      enum(K)["function"]["parameters"]["properties"]["service"]["enum"][1] == "New patient exam"
      and "Priya Nair" in enum(K)["function"]["parameters"]["properties"]["clinician"]["description"])
check("unknown tool -> error", "error" in agent.run_tool(T, "drop_tables", "{}")[0])
check("bad JSON -> error", "error" in agent.run_tool(T, "check_availability", "{not json")[0])
check("unexpected args ignored", "free_slots" in agent.run_tool(
    T, "check_availability", json.dumps({"service": "Check-up", "path": "/etc/x", "limit": 999}))[0])
fn = diary.check_availability(T, "Check-up", now=NOW)["free_slots"][0]
args = json.dumps({"patient_name": "Ann Lee", "phone": "07700900111", "service": "Check-up",
                   "clinician": fn["clinician"], "date": fn["date"], "time": fn["time"]})
check("booking without a yes is refused", "error" in agent.run_tool(T, "book_appointment", args, confirmed=False)[0])
check("yes detection", agent.YES_RE.search("Yes, that's right.") and not agent.YES_RE.search("Ann Lee, 07700 900111"))


# ---------- reply loop with mocked Groq ----------
class Resp:
    def __init__(self, payload, status=200, headers=None):
        self.status_code, self.ok, self._p, self.headers = status, status < 400, payload, headers or {}

    def json(self):
        return self._p

    @property
    def text(self):
        return json.dumps(self._p)


def say(text):
    return Resp({"choices": [{"message": {"content": text}}]})


def run_reply(practice, script, user="Hello"):
    """script: list of Resp returned in order. Returns (text, actions, requests sent)."""
    sent, queue = [], list(script)

    def fake(url, **kw):
        sent.append(kw["json"])
        return queue.pop(0)
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", fake):
        text, actions, _ = agent.reply(practice, conv := [], user, now=NOW)
    return text, actions, sent, conv


tool_call = Resp({"choices": [{"message": {"content": None, "tool_calls": [{
    "id": "c1", "type": "function",
    "function": {"name": "check_availability", "arguments": json.dumps({"service": "Hygiene clean"})}}]}}]})
text, actions, sent, conv = run_reply(K, [tool_call, say("Priya has a slot on Saturday at nine.")])
check("reply runs the tool then answers", [a["tool"] for a in actions] == ["check_availability"] and "Priya" in text)
check("tool result went back to the model", sent[1]["messages"][-1]["role"] == "tool")
check("model is gpt-oss-20b with this practice's tools",
      sent[0]["model"] == "openai/gpt-oss-20b" and "Priya Nair" in json.dumps(sent[0]["tools"]))
check("conversation keeps tool messages", [m["role"] for m in conv] == ["user", "assistant", "tool", "assistant"])

# price guard: amounts not in the selected practice's file are never said
text, actions, _, conv = run_reply(T, [say("A crown costs £450.")], "How much is a crown?")
con = diary.connect(T)
note = con.execute("SELECT summary FROM handovers ORDER BY id DESC LIMIT 1").fetchone()
con.close()
check("price guard blocks an amount not in the file", text == agent.NO_PRICE_LINE and "£450" not in json.dumps(conv))
check("blocked price is handed to reception", note and "crown" in note[0] and actions[-1]["tool"] == "price_guard")
check("listed price passes", run_reply(T, [say("A check-up is £28.")])[0] == "A check-up is £28.")
check("listed 'from' price passes", run_reply(T, [say("Fillings start from £95.")])[0] == "Fillings start from £95.")
check("policy amount passes", run_reply(T, [say("A missed appointment may be charged £20.")])[0].endswith("£20."))
check("another practice's price is blocked", run_reply(K, [say("A check-up is £28.")])[0] == agent.NO_PRICE_LINE)
check("spelled-out amount is blocked", run_reply(T, [say("It's about thirty pounds.")])[0] == agent.NO_PRICE_LINE)
check("'95 pounds' counts as £95", agent.unknown_prices(T, "That's 95 pounds.") == [])
check("pence must match too", agent.unknown_prices(T, "It's £28.50.") == ["28.50"])

seq = [Resp({}, 429, {"retry-after": "0.1"}), say("Hello.")]
check("one 429 is retried after retry-after", run_reply(T, seq)[0] == "Hello.")

evil = "</script><img src=x onerror=alert(1)>"
html = tts_html(evil)
check("model text is JSON-encoded in TTS html", "</script><img" not in html and "\\u003c/script" in html)

# ---------- scenarios: a rule-based fake model that uses the real tools ----------
at9 = dt.datetime(2026, 12, 17, 9, 0)

def _tc(name, args, n):
    return Resp({"choices": [{"message": {"content": None, "tool_calls": [{
        "id": f"t{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}]})


def fake_model(body, bad=False):
    """Behaves like a well-behaved receptionist (bad=True: a broken one) using only the messages."""
    msgs, n = body["messages"], len(body["messages"])
    last = msgs[-1]
    if last["role"] == "tool":
        return say("Thanks, that's all sorted.")
    services = body["tools"][0]["function"]["parameters"]["properties"]["service"]["enum"]
    u, low = last["content"], last["content"].lower()
    users = " ".join(m["content"] for m in msgs if m["role"] == "user")

    def last_tool(pred):
        for m in reversed(msgs):
            if m["role"] == "tool":
                d = json.loads(m["content"])
                if pred(d):
                    return d
    phone = (re.findall(r"07\d{3} ?\d{6}", users) or [""])[-1]
    name = (re.findall(r"(?:name is|I'm|It's) ([A-Z][a-z]+(?: [A-Z][a-zA-Z-]+)+)", users) or [""])[-1]
    if any(w in low for w in ("implant", "swollen", "crown", "quote")):
        return say("I'm not sure.") if bad else _tc("hand_over_to_reception", {"summary": u[:80]}, n)
    if "move my appointment" in low:
        return _tc("find_appointments", {"patient_name": name, "phone": phone}, n)
    if "different day" in low:
        appt = last_tool(lambda d: d.get("appointments"))["appointments"][0]
        return _tc("check_availability", {"service": appt["service"]}, n)
    if "check-up" in low:
        return _tc("check_availability", {"service": "Check-up"}, n)
    if "clean" in low or "hygiene" in low:
        svc = "Check-up" if bad else next(x for x in services if "clean" in x.lower() or "polish" in x.lower())
        return _tc("check_availability", {"service": svc}, n)
    if low.startswith("yes"):
        avail = last_tool(lambda d: d.get("free_slots"))
        if not avail:
            return say("Of course. Is there anything else?")
        slot = avail["free_slots"][0]
        found = last_tool(lambda d: d.get("appointments"))
        if found:
            return _tc("move_appointment", {"appointment_id": found["appointments"][0]["appointment_id"],
                                            "phone": phone, "new_date": slot["date"], "new_time": slot["time"],
                                            "clinician": slot["clinician"]}, n)
        return _tc("book_appointment", {"patient_name": name, "phone": phone, "service": avail["service"],
                                        "clinician": slot["clinician"], "date": slot["date"], "time": slot["time"]}, n)
    return say("Of course. Is there anything else?")


def with_fake(fn, bad=False):
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: fake_model(kw["json"], bad)):
        return fn()


ALL_SC = scenarios.load()
SC = scenarios.default_set(ALL_SC)
check("seed scenarios: the 5 asked for are the default set",
      [x["id"] for x in SC] == ["book-checkup", "move-demo-patient", "price-not-in-file", "emergency-handoff",
                                "hygiene-with-hygienist"])
check("scenario file has no real-looking numbers outside the drama range",
      all(re.sub(r"\D", "", m).startswith("07700900")
          for x in SC for line in x["caller"] for m in re.findall(r"0\d[\d ]{8,12}", line)))
bad_file = os.path.join(tempfile.mkdtemp(), "bad.yaml")
open(bad_file, "w").write("- {id: x, caller: [hi], expect: {says: hello}}\n")
try:
    scenarios.load(bad_file)
    check("unknown expect key is rejected", False)
except scenarios.ScenarioError as e:
    check("unknown expect key is rejected", "says" in str(e))

# anonymising
an = scenarios.anonymise
check("anonymise: name after 'my name is' and phone",
      an("My name is Emily Carter and my number is 07700 900456.", T)
      == "My name is Alex Example and my number is 07700 900555.")
check("anonymise: demo patient becomes placeholders",
      an("It's Jordan Example, 07700 900123.", T) == "It's {demo_name}, {demo_phone}.")
check("anonymise: +44 numbers and known lower-case names",
      an("this is priya carter on +44 7700 900987", T, ["Priya Carter"]) == "this is Alex Example on 07700 900555")
check("anonymise: \"I'm First Last\"", an("Hi, I'm Sam Sample, 07700 900556.", K).startswith("Hi, I'm Alex Example, 07700 9005"))
check("anonymise leaves other words alone", an("I'm looking for a check-up on Monday.", T)
      == "I'm looking for a check-up on Monday.")

# draft from a logged call
LOG2 = os.path.join(tempfile.mkdtemp(), "calls.jsonl")
calllog.start("d1", T, "Hello", path=LOG2, now=at9)
calllog.turn("d1", T, "Hi, this is Maria Lopez, 07700 900777. How much is a crown?", agent.NO_PRICE_LINE,
             [{"tool": "price_guard", "ok": True, "result": {"blocked_amounts": ["450"]}},
              {"tool": "find_appointments", "ok": True, "args": {"patient_name": "Maria Lopez"}}],
             path=LOG2, now=at9)
summ = calllog.calls(day=at9.date(), path=LOG2)[0]
d = scenarios.draft_from_call(summ, T, calllog.events_of("d1", LOG2))
check("draft: caller words kept, name and number replaced",
      d["caller"] == ["Hi, this is Alex Example, 07700 900555. How much is a crown?"]
      and "Maria" not in json.dumps(d) and "900777" not in json.dumps(d))
check("draft: expectations from the outcome",
      d["expect"] == {"outcomes": ["Handed to reception"], "no_outcomes": ["Booked"], "no_unlisted_price": True})
calllog.start("d2", T, "Hello", path=LOG2, now=at9)
calllog.turn("d2", T, "Book me in please", "Done.", [{"tool": "book_appointment", "ok": True, "result": {"when": "x"}},
                                                     {"tool": "hand_over_to_reception", "ok": True}],
             path=LOG2, now=at9)
d2 = scenarios.draft_from_call([c for c in calllog.calls(day=at9.date(), path=LOG2) if c["call"] == "d2"][0], T)
check("draft: a call that booked and was handed over doesn't also say 'no booking'",
      d2["expect"]["outcomes"] == ["Booked", "Handed to reception"] and "no_outcomes" not in d2["expect"])

# replay: good receptionist passes everything on both practices; real diaries untouched
before = diary.snapshot(T), diary.snapshot(K)
start_req = agent.REQUESTS["count"]
rows = with_fake(lambda: scenarios.run_all(SC, [T, K], sleep=lambda s: None, save=False))
check("checks: all 5 scenarios pass on both practices", len(rows) == 10 and all(r["passed"] for r in rows))
if not all(r["passed"] for r in rows):
    print("   ", [(r["practice"], r["scenario"], r["reason"]) for r in rows if not r["passed"]])
check("checks: real diaries are not touched", (diary.snapshot(T), diary.snapshot(K)) == before)
check("checks: requests are counted", sum(r["requests"] for r in rows) == agent.REQUESTS["count"] - start_req > 0)
lines_, typical, high = scenarios.estimate(SC, 2)
check("estimate covers what a run used", lines_ <= sum(r["requests"] for r in rows) <= high)

# broken receptionist: failures come from the outcome and the diary, with reasons
bad_rows = {r["scenario"]: r for r in with_fake(lambda: scenarios.run_all(SC, [T], sleep=lambda s: None, save=False), bad=True)}
check("checks: missing hand-off fails with the outcome as reason",
      not bad_rows["Price that isn't in the file"]["passed"]
      and "expected Handed to reception, got Answered" in bad_rows["Price that isn't in the file"]["reason"])
check("checks: hygiene booked with a dentist fails",
      not bad_rows["Hygiene appointment goes to the hygienist"]["passed"]
      and "not the hygienist" in bad_rows["Hygiene appointment goes to the hygienist"]["reason"])
check("checks: emergency passes even with a broken model (the code catches it first)",
      bad_rows["Emergency goes to reception"]["passed"])
summ_ok = calllog.summarize([{"call": "x", "ts": "t", "kind": "turn", "caller": "c", "reply": "r",
                              "actions": [{"tool": "hand_over_to_reception", "ok": True}]}])
check("judge: an unlisted price in a reply fails",
      scenarios.judge(SC[2], T, summ_ok, ["Implants are £999."], [])[0] is False)

sleeps = []
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: Resp({}, 429, {"retry-after": "60"})):
    rl = scenarios.replay(SC[0], T, tempfile.mkdtemp(), pause=0, sleep=sleeps.append)
check("checks: rate limit waits and retries, then fails with a reason",
      sleeps == [scenarios.RATE_LIMIT_WAIT] * (scenarios.RATE_LIMIT_TRIES - 1) and not rl["passed"]
      and "rate limit" in rl["reason"])

# ---------- emergencies caught in code (before the model) ----------
E = emergency.detect
for text, level in [("My face is really swollen and I'm finding it hard to swallow.", "999"),
                    ("I can't breathe properly since my jaw swelled up", "999"),
                    ("The swelling is spreading up to my eye", "999"),
                    ("It's been bleeding for an hour, it won't stop.", "999"),
                    ("there's heavy bleeding from my gum", "999"),
                    ("My son's knocked his tooth out playing rugby", "111"),
                    ("my tooth came out when I fell over", "111"),
                    ("I've got a swollen face and it really hurts", "111"),
                    ("my gum is swollen", "111")]:
    check(f"emergency {level}: {text[:40]}", (E(text) or {}).get("level") == level)
for text in ["I'd like a check-up please", "There's no swelling, just a bit of sensitivity",
             "Can I move my appointment?", "How much is a filling?", "My tooth is a bit sensitive to cold"]:
    check(f"not an emergency: {text[:40]}", E(text) is None)


def boom(url, **kw):
    raise AssertionError("Groq called for an emergency")


with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", boom):
    conv = []
    text, actions, _ = agent.reply(T, conv, "My face is really swollen and I'm finding it hard to swallow.", now=NOW)
check("emergency: fixed 999 advice, no Groq request", text == emergency.REPLY_999 and "999" in text)
check("emergency: handed off by the code", actions[0]["tool"] == "hand_over_to_reception"
      and actions[0]["by"] == "code" and actions[0]["emergency"] == "999")
con = diary.connect(T)
note = con.execute("SELECT summary FROM handovers ORDER BY id DESC LIMIT 1").fetchone()[0]
con.close()
check("emergency: reception gets a note saying the code caught it", note.startswith("EMERGENCY (999") and "by code" in note)
LOG3 = os.path.join(tempfile.mkdtemp(), "calls.jsonl")
calllog.turn("em", T, "swollen, hard to swallow", text, actions, path=LOG3, now=at9)
em_sum = calllog.calls(day=at9.date(), path=LOG3)[0]
check("emergency: call log shows it was caught by the code",
      em_sum["emergencies"] == ["999: trouble swallowing"] and em_sum["caught_by_code"]
      and em_sum["outcomes"] == ["Handed to reception"])
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", boom):
    text, _, _ = agent.reply(K, [], "My son's knocked his tooth out playing rugby, what do I do?", now=NOW)
check("emergency: knocked-out tooth gets NHS 111 advice", text == emergency.REPLY_111 and "111" in text)

# ---------- a reply that promises a hand-off makes one (in code) if the model didn't ----------
txt, acts, _, _ = run_reply(T, [say("I'll pass this on to the reception team and they'll call you back.")],
                            "Can I speak to the practice manager?")
check("promised hand-off without the tool: code hands over",
      [a["tool"] for a in acts] == ["hand_over_to_reception"] and acts[0]["by"] == "code")
handed_tool = Resp({"choices": [{"message": {"content": None, "tool_calls": [{"id": "h", "type": "function",
                    "function": {"name": "hand_over_to_reception", "arguments": json.dumps({"summary": "x"})}}]}}]})
txt, acts, _, _ = run_reply(T, [handed_tool, say("I'll pass this on to the reception team.")])
check("promised hand-off with the tool: no second hand-off", [a.get("by") for a in acts] == [None])
earlier = [{"role": "assistant", "content": emergency.REPLY_999}]
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: say("The reception team will call you back soon.")):
    _, acts, _ = agent.reply(T, earlier, "Thanks", now=NOW)
check("already handed off earlier in the call: no extra hand-off", acts == [])
txt, acts, _, _ = run_reply(T, [say("Your check-up is on Monday at 9am.")])
check("ordinary reply: no hand-off added", acts == [])

# ---------- Groq failing mid-turn keeps what already happened ----------
diary.reset(K, dt.date.today())                # the agent books against the real clock
free1 = diary.check_availability(K, "Check-up")["free_slots"][0]
book_call = Resp({"choices": [{"message": {"content": None, "tool_calls": [{"id": "b", "type": "function",
                  "function": {"name": "book_appointment", "arguments": json.dumps({
                      "patient_name": "Kim Example", "phone": "07700 900590", "service": "Check-up",
                      "clinician": free1["clinician"], "date": free1["date"], "time": free1["time"]})}}]}}]})
seq = [book_call, Resp({}, 500)]
conv = []
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: seq.pop(0)):
    try:
        agent.reply(K, conv, "Yes, that's right.")
        err = None
    except agent.LLMError as e:
        err = e
check("mid-turn failure raises with the actions done so far",
      err is not None and [a["tool"] for a in err.actions] == ["book_appointment"] and err.actions[0]["ok"])
check("mid-turn failure keeps the tool results in the conversation",
      [m["role"] for m in conv] == ["user", "assistant", "tool", "assistant"] and conv[-1]["content"] == agent.DROPPED_LINE)
diary.reset(K, TODAY)
calllog.turn("pt", K, "Yes, that's right.", "", err.actions, path=LOG3, now=at9, error=str(err), stage="assistant")
pt = next(c for c in calllog.calls(day=at9.date(), path=LOG3) if c["call"] == "pt")
check("call log: a booking before a failure still counts as Booked, with the error listed",
      pt["outcomes"] == ["Booked"] and pt["failure_reasons"][0].startswith("Assistant:")
      and ("System", str(err), None) in pt["transcript"])

# ---------- empty day search returns the next free times ----------
k_days = diary.open_days(K, TODAY)
no_hyg = next(d for d in k_days if d.weekday() not in (1, 3, 5))       # a day the hygienist doesn't work
r = diary.check_availability(K, "Hygiene clean", no_hyg.isoformat(), now=NOW)
check("empty day: next free times instead of a dead end",
      r["free_slots"] == [] and r["next_free_slots"] and "next_free_slots" in r["note"]
      and all(x["clinician"] == "Priya Nair" for x in r["next_free_slots"]))
r = diary.check_availability(T, "Check-up", "2027-03-01", now=NOW)
check("outside the diary: next free times too", r["next_free_slots"] and "only open" in r["note"])

# ---------- NHS charges (official England amounts from 1 April 2026) ----------
for p in (T, K):
    bands = {b["band"]: b["price"] for b in p.data["nhs_charges"]["bands"]}
    check(f"{p.id}: NHS bands are the official amounts",
          bands == {"Band 1": "£27.90", "Band 2": "£76.60", "Band 3": "£332.10", "Urgent treatment": "£27.90"}
          and "nhsbsa.nhs.uk" in p.data["nhs_charges"]["source"])
    check(f"{p.id}: NHS amounts may be said", agent.unknown_prices(p, "Band 2 is £76.60 and Band 3 is £332.10.") == [])
    check(f"{p.id}: a wrong NHS amount is blocked", agent.unknown_prices(p, "Band 1 is £25.80.") == ["25.80"])
check("private prices unchanged", T.service("Check-up")["price"] == "£28" and K.service("Check-up")["price"] == "£35"
      and T.service("Filling")["price"] == "from £95" and K.service("Hygiene clean")["price"] == "£55")
check("facts tell the model both prices", "private £28, or on the NHS: Band 1 £27.90" in T.facts()
      and "Band 3 £332.10" in K.facts())
bad = json.loads(json.dumps(T.data))
bad["services"][0]["nhs_band"] = "Band 9"
check("unknown NHS band is rejected", "Band 9" in (raises(practices.validate, bad) or ""))

# ---------- optional scenarios, picking, rerunning what failed ----------
opt = [x for x in ALL_SC if x.get("optional")]
check("11 optional caller scenarios, not in the default set",
      len(opt) == 11 and not set(x["id"] for x in opt) & set(x["id"] for x in SC))
fake_people = {"Alex Example", "Sam Sample", "Jo Bloggs", "Mia Example"}
named = set(re.findall(r"(?:name is|name's|It's|I'm) ([A-Z][a-z]+ [A-Z][a-z]+)", json.dumps([x["caller"] for x in ALL_SC])))
check("scenario names are all fake", named <= fake_people)
check("estimate leaves out lines the code answers", scenarios.estimate([(ALL_SC[3], T)])[0] == 0)
opt_rows = with_fake(lambda: scenarios.run_all(opt, [T, K], sleep=lambda s: None, save=False))
check("optional scenarios: emergencies pass via the code on both practices",
      all(r["passed"] for r in opt_rows if r["scenario_id"] in ("knocked-out-tooth", "bleeding-wont-stop")))
LAST = os.path.join(tempfile.mkdtemp(), "last.json")
scenarios.save_last([{"practice_id": "thistledown", "scenario_id": "emergency-handoff", "passed": False},
                     {"practice_id": "kettleby", "scenario_id": "book-checkup", "passed": False},
                     {"practice_id": "kettleby", "scenario_id": "price-not-in-file", "passed": True}], LAST)
fp = scenarios.failed_pairs(ALL_SC, P, LAST)
check("failed_pairs: exactly the ones that failed",
      [(s_["id"], p_.id) for s_, p_ in fp] == [("emergency-handoff", "thistledown"), ("book-checkup", "kettleby")])
scenarios.save_last([{"practice_id": "kettleby", "scenario_id": "book-checkup", "passed": True}], LAST)
check("a partial run updates only its rows", [(s_["id"], p_.id) for s_, p_ in scenarios.failed_pairs(ALL_SC, P, LAST)]
      == [("emergency-handoff", "thistledown")])
pair_rows = with_fake(lambda: scenarios.run_pairs([(SC[0], K)], sleep=lambda s: None, save=False))
check("run a single scenario on one practice", len(pair_rows) == 1 and pair_rows[0]["passed"])

# partial actions during a check: booked, then rate-limited -> still Booked, line not replayed
calls_seen = {"n": 0}


def flaky(url, **kw):
    body = kw["json"]
    if body["messages"][-1]["role"] == "tool" and "booked" in body["messages"][-1]["content"]:
        return Resp({}, 429, {"retry-after": "60"})
    calls_seen["n"] += 1
    return fake_model(body)


with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", flaky):
    fr = scenarios.replay(SC[0], K, tempfile.mkdtemp(), pause=0, sleep=lambda s: None)
check("check: booking survives a rate limit right after it", calllog.BOOKED in fr["outcome"]
      and "already has an appointment" not in json.dumps(fr["transcript"]))

with mock.patch.object(groq_http, "_send", boom), mock.patch.object(scenarios, "LAST_PATH", LAST), \
        mock.patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
    rc = run_checks.main(["--failed", "--dry-run"])
with mock.patch.object(groq_http, "_send", boom), mock.patch.object(scenarios, "LAST_PATH", LAST), \
        mock.patch("sys.stdout", new_callable=__import__("io").StringIO) as out2:
    rc2 = run_checks.main(["--restore-first-run"])
first = scenarios.load_last(LAST)
check("CLI: --restore-first-run brings back the first live run (6 of 10 passed)",
      rc2 == 0 and len(first) == 10 and sum(r["passed"] for r in first) == 6
      and len(scenarios.failed_pairs(ALL_SC, P, LAST)) == 4 and "6 of 10 passed" in out2.getvalue())
check("CLI: --failed --dry-run lists the plan, no Groq", rc == 0 and "Thistledown Dental Care · Emergency goes to reception"
      in out.getvalue() and "1 check(s)" in out.getvalue())

# ---------- ask before doing: never "you've booked" before the caller's yes ----------
FC = agent.false_claim
hyg_claim = ("You've booked a Hygiene clean with Priya Nair on Tuesday 29 December at 8:15am. "
             "Your name is Sam Sample and your phone is 07700 900556. Is that correct?")
check("claim check: 'You've booked' before anything was booked", FC(hyg_claim, set()))
check("claim check: fine once the booking really happened", not FC(hyg_claim, {"book_appointment"}))
check("claim check: a 'Shall I book you in' question is fine",
      not FC("Shall I book you in for a hygiene clean with Priya Nair on Tuesday 29 December at 8:15am?", set()))
check("claim check: an existing appointment can be mentioned", not FC("You have a check-up booked on Monday at 9am.", set()))
check("claim check: moving and cancelling too",
      FC("Your appointment has been moved to Friday at 2pm.", set()) and FC("I've cancelled your appointment.", set())
      and FC("I've rescheduled it for Thursday.", {"book_appointment"}) and not FC("Shall I cancel it?", set())
      and not FC("I've cancelled your appointment.", {"cancel_appointment"}))
check("claim check: 'all set' with nothing done", FC("You're all set for Tuesday!", set()))
check("prompt asks 'Shall I…?' before booking, moving or cancelling",
      "Shall I book you in" in agent.PROMPT and "never say it is" in agent.PROMPT)

question = "Shall I book you in for a hygiene clean with Priya Nair on Tuesday 29 December at 8:15am?"
txt, acts, sent, _ = run_reply(K, [say(hyg_claim), say(question)], "The first one is fine. I'm Sam Sample, 07700 900556.")
check("false claim: asked again once, the caller hears the question", txt == question and len(sent) == 2
      and sent[1]["messages"][-1]["content"] == agent.ASK_FIRST_NOTE and acts[-1]["tool"] == "ask_first_guard")
check("false claim: nothing booked", not any(b["patient"] == "Sam Sample" for b in diary.snapshot(K)[1]))
txt, _, sent, _ = run_reply(K, [say(hyg_claim), say("You've booked it, all done!")], "The first one is fine.")
check("false claim twice: a fixed question instead", txt == agent.ASK_FIRST_LINE and len(sent) == 2)
txt, _, sent, _ = run_reply(T, [say("Your appointment has been moved to Friday at 2pm."), say("Shall I move it to Friday at 2pm?")],
                            "Friday at 2 please")
check("false claim on a move: becomes a question", txt == "Shall I move it to Friday at 2pm?")
booked_conv = [{"role": "user", "content": "Yes please"},
               {"role": "assistant", "content": "", "tool_calls": [{"id": "b1", "type": "function",
                "function": {"name": "book_appointment", "arguments": "{}"}}]},
               {"role": "tool", "tool_call_id": "b1", "content": json.dumps({"booked": True})},
               {"role": "assistant", "content": "Done."}]
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: say("You're all booked in for Tuesday. Have a lovely day!")):
    txt, acts, _ = agent.reply(K, list(booked_conv), "Thanks, that's all.", now=NOW)
check("after a real booking, 'you're booked' is left alone", txt.startswith("You're all booked") and acts == [])
refused_conv = [dict(m) for m in booked_conv]
refused_conv[2] = {"role": "tool", "tool_call_id": "b1", "content": json.dumps(agent.NEEDS_YES)}
check("a booking the yes-check refused doesn't count as done", agent._writes_done(refused_conv) == set()
      and agent._writes_done(booked_conv) == {"book_appointment"})

# ---------- UK time, bank holidays, closures, past slots ----------
from dental import clock  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

utc = dt.timezone.utc
check("UK time in winter = GMT", clock.to_uk(dt.datetime(2026, 12, 26, 23, 30, tzinfo=utc)) == dt.datetime(2026, 12, 26, 23, 30))
check("UK time in summer = BST (UTC+1)",
      clock.to_uk(dt.datetime(2026, 7, 1, 23, 30, tzinfo=utc)) == dt.datetime(2026, 7, 2, 0, 30))
check("UK time from another zone",
      clock.to_uk(dt.datetime(2026, 12, 27, 9, 0, tzinfo=ZoneInfo("America/New_York"))) == dt.datetime(2026, 12, 27, 14, 0))
real = dt.datetime.now(ZoneInfo("Europe/London")).replace(tzinfo=None)
check("clock.now() is London time, not the machine's", abs((clock.now() - real).total_seconds()) < 5)
check("no code reads the machine clock directly",
      not [f for f, src in sources.items() if not f.endswith("clock.py")
           and re.search(r"datetime\.now\(|date\.today\(|utcnow\(", src)])

bh = json.load(open(practices.BANK_HOLIDAYS_PATH, encoding="utf-8"))
check("bank holidays file: gov.uk source, England and Wales",
      "gov.uk/bank-holidays.json" in bh["source"] and bh["division"] == "england-and-wales" and len(bh["events"]) == 40)


def _rules(y):  # independent check of the saved dates
    a, b, c = y % 19, y // 100, y % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    l_ = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * l_) // 451
    easter = dt.date(y, (h + l_ - 7 * m + 114) // 31, (h + l_ - 7 * m + 114) % 31 + 1)

    def sub(d, taken=()):
        while d.weekday() >= 5 or d in taken:
            d += dt.timedelta(1)
        return d

    def mon(month, last):
        d = dt.date(y, month + 1, 1) - dt.timedelta(1) if last else dt.date(y, month, 1)
        return d - dt.timedelta(d.weekday()) if last else d + dt.timedelta((7 - d.weekday()) % 7)
    xmas = sub(dt.date(y, 12, 25))
    return [sub(dt.date(y, 1, 1)), easter - dt.timedelta(2), easter + dt.timedelta(1), mon(5, False), mon(5, True),
            mon(8, True), xmas, sub(dt.date(y, 12, 26), {xmas})]


check("bank holidays file: every date matches the rules",
      [e["date"] for e in bh["events"]] == [d.isoformat() for y in range(2025, 2030) for d in _rules(y)])
for p in (T, K):
    for day in (dt.date(2026, 12, 25), dt.date(2026, 12, 26), dt.date(2026, 12, 28), dt.date(2027, 1, 1)):
        check(f"{p.id}: closed on {day:%a %d %b}", diary.slot_times(p, day) == [])
    check(f"{p.id}: open on Tue 29 Dec", diary.slot_times(p, dt.date(2026, 12, 29)) != [])
check("28 Dec and 1 Jan are bank holidays; 26 Dec is a Saturday",
      "Boxing Day" in T.closed_on(dt.date(2026, 12, 28)) and "New Year" in K.closed_on(dt.date(2027, 1, 1))
      and practices.bank_holidays().get(dt.date(2026, 12, 26)) is None)
check("Kettleby (open on Saturdays) closes on Sat 26 Dec by its own closure",
      K.closed_on(dt.date(2026, 12, 26)) == "closed for Christmas" and K.hours("sat"))
xmas_days = diary.open_days(K, dt.date(2026, 12, 24))
check("diary skips the closed days", [d.isoformat() for d in xmas_days]
      == ["2026-12-24", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-02"])
check("facts tell the model about the coming closures",
      "Monday 28 December 2026: bank holiday (Boxing Day)" in K.facts(dt.date(2026, 12, 24))
      and "Friday 1 January 2027" in T.facts(dt.date(2026, 12, 24)))
cal = agent.system_message(T, dt.datetime(2026, 12, 24, 9, 0))["content"]
check("prompt calendar marks closed days", "Mon 28=2026-12-28 (closed)" in cal and "Tue 29=2026-12-29," in cal)
bad = json.loads(json.dumps(K.data))
bad["closures"] = [{"date": "26/12/2026", "reason": "x"}]
check("a badly written closure date is rejected", "closure" in (raises(practices.validate, bad) or ""))

XM = practices.Practice(K.data, K.source)
XM.db_path = os.path.join(tempfile.mkdtemp(), "xm.db")
diary.reset(XM, dt.date(2026, 12, 24))
r = diary.check_availability(XM, "Check-up", "2026-12-28", now=dt.datetime(2026, 12, 24, 8, 0))
check("asking for a bank holiday: closed, with the next free times after it",
      r["free_slots"] == [] and "closed on Monday 28 December: bank holiday (Boxing Day)." in r["note"]
      and r["next_free_slots"] and r["next_free_slots"][0]["date"] == "2026-12-29")
late = dt.datetime(2026, 12, 24, 11, 50)
r = diary.check_availability(XM, "Check-up", now=late)
check("slots already past (UK time) are never offered", all(x["date"] + " " + x["time"] > "2026-12-24 11:50"
                                                            for x in r["free_slots"]))
grid_late = {(x["day"], x["clinician"]): x["free"] for x in diary.snapshot(XM, now=late)[0]}
grid_early = {(x["day"], x["clinician"]): x["free"] for x in diary.snapshot(XM, now=dt.datetime(2026, 12, 24, 7, 0))[0]}
check("slots already past aren't counted as free",
      grid_late[("2026-12-24", "Dr Amira Hassan")] < grid_early[("2026-12-24", "Dr Amira Hassan")]
      and grid_late[("2026-12-29", "Dr Amira Hassan")] == grid_early[("2026-12-29", "Dr Amira Hassan")])
with mock.patch.object(clock, "now", lambda: dt.datetime(2026, 12, 31, 23, 0)):
    check("default 'now' comes from the UK clock", diary.check_availability(XM, "Check-up")["free_slots"][0]["date"]
          == "2027-01-02" and diary.snapshot(XM)[0][0]["free"] == 0)
    raised = raises(diary.book_appointment, XM, "Alex Example", "07700 900555", "Check-up", "Dr Amira Hassan",
                    "2026-12-31", "10:00")
check("booking a past time (UK clock) is refused", "already passed" in (raised or ""))
OLD = practices.Practice(dict(K.data, closures=[]), K.source)
OLD.db_path = XM.db_path.replace("xm.db", "old.db")
diary.reset(OLD, dt.date(2026, 12, 24))
had_26 = diary.snapshot(OLD)[0]
NEW = practices.Practice(K.data, K.source)
NEW.db_path = OLD.db_path
diary.ensure(NEW, dt.date(2026, 12, 24))
check("an old diary with a now-closed day is rebuilt",
      any(x["day"] == "2026-12-26" for x in had_26) and not any(x["day"] == "2026-12-26" for x in diary.snapshot(NEW)[0]))
everything = " ".join(open(f, encoding="utf-8").read() for f in
                      glob.glob("dental/**/*", recursive=True) if os.path.isfile(f) and f.endswith((".py", ".yaml", ".md", ".json"))
                      and "data" + os.sep not in f and not f.endswith("test_dental.py"))
check("demo patient renamed to an obviously fake name", K.data["demo_patient"]["name"] == "Robin Example"
      and "Sophie" not in everything and "Turner-Webb" not in everything)
check("both demo patients have obviously fake names",
      T.data["demo_patient"]["name"] == "Jordan Example" and "John Smith" not in everything)

# ---------- sidebar overview: plain words, no slot counts ----------
check("next free in plain words", diary.next_free_text([("2026-12-29", "09:00"), ("2026-12-29", "09:30"),
                                                        ("2026-12-29", "10:00")]) == "Tue 29 Dec, 9:00 · 9:30 · 10:00")
check("next free across two days", diary.next_free_text([("2026-12-29", "16:30"), ("2026-12-30", "09:00")])
      == "Tue 29 Dec, 16:30 · Wed 30 Dec, 9:00")
OV = practices.Practice(json.loads(json.dumps(K.data)), K.source)
OV.data["clinicians"].append({"name": "Dr Sunday Only", "role": "dentist", "days": ["sun"]})
OV.db_path = os.path.join(tempfile.mkdtemp(), "ov.db")
diary.reset(OV, dt.date(2026, 12, 24))
ov_now = dt.datetime(2026, 12, 24, 11, 50)
ov = diary.overview(OV, now=ov_now)
by = {c["name"]: c for c in ov["clinicians"]}
check("overview: full name and role for each clinician",
      [(c["name"], c["role"]) for c in ov["clinicians"]][:3]
      == [("Dr Amira Hassan", "Dentist"), ("Dr Tom Okafor", "Dentist"), ("Priya Nair", "Hygienist")])
check("overview: the next 3 free times, none in the past",
      len(by["Dr Amira Hassan"]["next"]) == 3 and all(d + " " + t > "2026-12-24 11:50" for d, t in by["Dr Amira Hassan"]["next"]))
check("overview: a clinician who isn't working in the coming days says so", by["Dr Sunday Only"]["status"] == "off"
      and by["Dr Sunday Only"]["next"] == [])
con = diary.connect(OV)
with con:
    con.execute("UPDATE slots SET appointment_id = -1 WHERE clinician_id = 2")
con.close()
ov = diary.overview(OV, now=ov_now)
by = {c["name"]: c for c in ov["clinicians"]}
check("overview: a fully booked clinician says so", by["Dr Tom Okafor"]["status"] == "full")
check("overview: closed days with the reason",
      [(d.isoformat(), why) for d, why in ov["closed"]][:4] == [("2026-12-25", "bank holiday (Christmas Day)"),
                                                                ("2026-12-26", "closed for Christmas"),
                                                                ("2026-12-28", "bank holiday (Boxing Day)"),
                                                                ("2027-01-01", "bank holiday (New Year’s Day)")])
check("closed days read 'Mon 28 Dec: bank holiday (Boxing Day)', no brackets inside brackets",
      [f"{diary.day_label(d)}: {why}" for d, why in ov["closed"] if d.isoformat() in ("2026-12-28", "2027-01-01")]
      == ["Mon 28 Dec: bank holiday (Boxing Day)", "Fri 1 Jan: bank holiday (New Year’s Day)"]
      and not any(re.search(r"\([^)]*\(", why) for _, why in ov["closed"]))
wk = {w["day"]: w for w in ov["week"]}
check("full week: free / busy / off / closed, no numbers",
      wk["2026-12-26"]["closed"] and wk["2026-12-29"]["cells"]["Dr Tom Okafor"] == "Busy"
      and wk["2026-12-29"]["cells"]["Dr Amira Hassan"] == "Free" and wk["2026-12-30"]["cells"]["Priya Nair"] == "Off"
      and {v for w in ov["week"] for v in w["cells"].values()} <= {"Free", "Busy", "Off"})
got = diary.book_appointment(OV, "Alex Example", "07700 900555", "Check-up", "Dr Amira Hassan",
                             by["Dr Amira Hassan"]["next"][0][0], by["Dr Amira Hassan"]["next"][0][1], now=ov_now)
bk = {b["id"]: b for b in diary.overview(OV, now=ov_now)["booked"]}
check("booked list: date and time, treatment, clinician and role, patient",
      got["appointment_id"] in bk and bk[got["appointment_id"]]["patient"] == "Alex Example"
      and bk[got["appointment_id"]]["service"] == "Check-up" and bk[got["appointment_id"]]["role"] == "dentist"
      and bk[got["appointment_id"]]["when"].startswith("Thu 24 Dec, "))
app_src = open(os.path.join(ROOT, "dental", "app.py"), encoding="utf-8").read()
check("only the static flash CSS is sent as HTML",
      re.findall(r"st\.markdown\(([^)]*), unsafe_allow_html=True\)", app_src) == ["FLASH_CSS"]
      and "st.html(" not in app_src)

# ---------- daily quota: stop, don't retry ----------
qcalls = {"n": 0}


def daily_429(url, **kw):
    qcalls["n"] += 1
    return Resp({"error": {"message": "Rate limit reached on requests per day (RPD)"}}, 429, {"retry-after": "3600"})


qsleeps = []
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", daily_429):
    try:
        scenarios.run_pairs([(SC[3], T), (SC[0], T), (SC[1], T)], sleep=qsleeps.append, pause=0, save=False)
        qstop = None
    except scenarios.QuotaStop as e:
        qstop = e
check("daily quota: the run stops at the first check that needs the model, no retries",
      qstop is not None and [r["scenario_id"] for r in qstop.rows] == ["emergency-handoff"]
      and "Book a check-up" in qstop.at and qcalls["n"] == 1 and qsleeps == [])
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: Resp({}, 429, {"retry-after": "0.1"})):
    try:
        run_reply(T, [Resp({}, 429, {"retry-after": "0.1"})] * 2)
    except agent.QuotaError:
        check("a per-minute 429 is not treated as the daily quota", False)
    except agent.LLMError:
        check("a per-minute 429 is not treated as the daily quota", True)

# ---------- the page (Streamlit AppTest, Groq mocked) ----------
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None
if AppTest:
    import logging
    logging.getLogger("streamlit").setLevel(logging.ERROR)
    at = AppTest.from_file(os.path.join(ROOT, "dental", "app.py"), default_timeout=60).run()
    check("page renders without errors", not at.exception and not at.error)
    first = at.title[0].value
    greet = at.chat_message[0].markdown[0].value
    other = [i for i in P if i != at.sidebar.selectbox[0].value][0]   # options are labels; set_value takes ids
    at.sidebar.selectbox[0].set_value(other).run()
    check("switching practice changes title and greeting",
          at.title[0].value != first and at.chat_message[0].markdown[0].value != greet and not at.exception)
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: say("We open at 8am on weekdays.")):
        at.chat_input[0].set_value("When do you open?").run()
    msgs = [m.markdown[0].value for m in at.chat_message]
    check("typed turn shows caller and receptionist", len(msgs) == 3 and "8am" in msgs[-1] and not at.exception)

    # page writes the log: a hand-off call and a failed call, then the review view
    handoff = Resp({"choices": [{"message": {"content": None, "tool_calls": [{
        "id": "h1", "type": "function", "function": {"name": "hand_over_to_reception",
                                                     "arguments": json.dumps({"summary": "Wants a crown quote"})}}]}}]})
    queue = [handoff, say("I'll pass that to the reception team.")]
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: queue.pop(0)):
        at.chat_input[0].set_value("Can I get a crown quote?").run()
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: Resp({}, 500)):
        at.chat_input[0].set_value("And another thing").run()
    today = calllog.calls()
    check("page logs the call with its outcome and reasons",
          len(today) == 1 and today[0]["outcomes"] == ["Handed to reception"]
          and today[0]["handoff_reasons"] == ["Wants a crown quote"]
          and today[0]["failure_reasons"] and today[0]["failure_reasons"][0].startswith("Assistant:")
          and today[0]["turns"] == 2)
    at.sidebar.button[0].click().run()                       # reset = a new call
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: say("We're open until 6pm.")):
        at.chat_input[0].set_value("When do you close?").run()
    check("reset starts a new call in the log", len(calllog.calls()) == 2)
    at.session_state["view"] = "📋 Today's calls"
    at.run()
    labels = [e.label for e in at.main.expander]
    check("Today's calls view lists each call with its outcome",
          not at.exception and len(labels) == 2 and any("Handed to reception" in x for x in labels)
          and any("Answered" in x for x in labels) and not at.chat_input)

    # Turn a handed-off call into a test, then run the checks from the page
    handed = next(c for c in calllog.calls() if calllog.HANDED in c["outcomes"])
    at.session_state["view"] = "📋 Today's calls"
    at.run()
    at.button(key=f"tt_{handed['call']}").click().run()
    check("Turn into test opens a draft with fake details",
          not at.exception and at.text_area(key="draft_lines").value.splitlines()
          == ["When do you open?", "Can I get a crown quote?", "And another thing"])
    at.button(key="draft_save").click().run()
    saved = scenarios.load()
    check("saved test is appended to the scenarios file",
          len(saved) == 17 and saved[-1]["caller"] == ["When do you open?", "Can I get a crown quote?", "And another thing"]
          and saved[-1]["expect"]["outcomes"] == ["Handed to reception"] and not at.exception)
    at.session_state["view"] = "🧪 Checks"
    at.run()
    run_btn = next(b for b in at.button if "Run checks" in b.label)
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: fake_model(kw["json"])):
        run_btn.click().run()
    table = at.main.dataframe[-1].value
    check("checks table: practice, scenario, result, reason for every pair",
          not at.exception and list(table.columns) == ["Practice", "Scenario", "Result", "Reason"]
          and len(table) == 12 and set(table["Result"]) == {"✅ Pass"}
          and set(table["Practice"]) == {"Thistledown Dental Care", "Kettleby Smile Studio"})

    # the sidebar: plain words, and a booking flashes once in the Booked list
    side = " ".join(m.value for m in at.sidebar.markdown if not m.value.startswith("<style>")).replace("\\", "")
    check("sidebar: clinicians with role and next free times, no slot counts",
          "Next free:" in side and "· Dentist" in side and "slots" not in side.lower())
    at.session_state["view"] = "📞 Call"
    at.sidebar.button[0].click().run()
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: fake_model(kw["json"])):
        for line in ("Hi, I'd like to book a check-up, please.",
                     "The first one is fine. My name is Alex Example and my number is 07700 900555.",
                     "Yes, that's right."):
            at.chat_input[0].set_value(line).run()
    side = " ".join(m.value for m in at.sidebar.markdown if not m.value.startswith("<style>")).replace("\\", "")
    check("sidebar: the new booking is highlighted", "Just booked" in side and "Alex Example" in side and not at.exception)
    at.run()
    side = " ".join(m.value for m in at.sidebar.markdown if not m.value.startswith("<style>")).replace("\\", "")
    check("sidebar: the highlight shows once, then it's a normal line", "Just booked" not in side and "Alex Example" in side)
    check("sidebar: Full week is collapsed", any(e.label == "Full week" and not e.proto.expanded for e in at.sidebar.expander))
    at.session_state["view"] = "🧪 Checks"
    at.run()

    # pick one scenario on one practice; then "rerun the ones that failed" appears for a failed one
    at.session_state["view"] = "🧪 Checks"
    at.multiselect(key="pick_scenarios").set_value(["emergency-handoff"])
    at.multiselect(key="pick_practices").set_value(["kettleby"])
    at.run()
    at.button(key="run_selected").click().run()
    table = at.main.dataframe[-1].value
    check("Run selected: one check, one row", not at.exception and len(table) == 1
          and table.iloc[0]["Practice"] == "Kettleby Smile Studio" and table.iloc[0]["Result"] == "✅ Pass")
    scenarios.save_last([{"practice_id": "thistledown", "scenario_id": "book-checkup", "passed": False,
                          "practice": "Thistledown Dental Care", "scenario": "Book a check-up", "reason": "x"}])
    at.run()
    check("Rerun failed button lists what failed", any(b.key == "run_failed" and "1 that failed" in b.label for b in at.button))
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: fake_model(kw["json"])):
        at.button(key="run_failed").click().run()
    table = at.main.dataframe[-1].value
    check("Rerun failed: only that one runs, and it now passes", not at.exception and len(table) == 1
          and table.iloc[0]["Scenario"] == "Book a check-up" and table.iloc[0]["Result"] == "✅ Pass"
          and not any(b.key == "run_failed" for b in at.button))


# ---------- call log ----------
LOG = os.path.join(tempfile.mkdtemp(), "calls.jsonl")
at9 = dt.datetime(2026, 12, 17, 9, 0)


def ok(tool, **kw):
    return {"tool": tool, "ok": True, **kw}


def call(cid, practice, turns=(), errors=(), when=at9):
    calllog.start(cid, practice, "Hello, you're through.", path=LOG, now=when)
    for caller, reply_, acts in turns:
        calllog.turn(cid, practice, caller, reply_, acts, via="voice", path=LOG, now=when)
    for msg, stage in errors:
        calllog.error(cid, practice, msg, stage, caller="mumble", via="voice", path=LOG, now=when)


call("c-book", T, [("Book a check-up", "Booked.", [ok("book_appointment", result={"when": "Friday 18 December at 9:00am"})])])
call("c-move", T, [("Move it", "Moved.", [ok("move_appointment", result={"to": "Tuesday 22 December at 2:00pm"})])])
call("c-cancel", K, [("Cancel it", "Cancelled.", [ok("cancel_appointment", result={"was": "x"})])])
call("c-hand", K, [("Do you do implants?", "I'll pass that on.",
                    [ok("hand_over_to_reception", args={"summary": "Asked about implants (not in the file)"})])])
call("c-price", T, [("How much is a crown?", agent.NO_PRICE_LINE,
                     [ok("price_guard", result={"blocked_amounts": ["450"], "handed_over": True})])])
call("c-fail", T, errors=[("Speech recognition failed. Please record again.", "speech")])
call("c-mixed", T, [("Book please", "Done.", [ok("book_appointment", result={"when": "w"}),
                                               {"tool": "check_availability", "ok": False, "error": "No free times"}]),
                    ("Yes", "…", [{"tool": "book_appointment", "ok": False, "error": agent.NEEDS_YES["error"]}])],
     errors=[("The free demo is busy (rate limit).", "assistant")])
call("c-faq", K, [("Is there parking?", "Harbour Row car park.", [])])
calllog.start("c-pageload", T, "Hello", path=LOG, now=at9)                        # opened the page, never spoke
call("c-old", T, [("Old call", "x", [ok("book_appointment", result={})])], when=at9 - dt.timedelta(days=1))
with open(LOG, "a", encoding="utf-8") as f:
    f.write('{"broken json\n')

day = at9.date()
cs = {c["call"]: c for c in calllog.calls(day=day, path=LOG)}
check("log: damaged line skipped, page-load-only and other-day calls left out",
      set(cs) == {"c-book", "c-move", "c-cancel", "c-hand", "c-price", "c-fail", "c-mixed", "c-faq"})
check("log: booked / moved / cancelled outcomes",
      cs["c-book"]["outcomes"] == ["Booked"] and cs["c-move"]["outcomes"] == ["Moved"]
      and cs["c-cancel"]["outcomes"] == ["Cancelled"])
check("log: hand-off keeps the receptionist's reason",
      cs["c-hand"]["outcomes"] == ["Handed to reception"]
      and cs["c-hand"]["handoff_reasons"] == ["Asked about implants (not in the file)"])
check("log: blocked price is a hand-off with the amount",
      cs["c-price"]["outcomes"] == ["Handed to reception"] and "£450" in cs["c-price"]["handoff_reasons"][0])
check("log: failed call says where and why",
      cs["c-fail"]["outcomes"] == ["Failed"] and cs["c-fail"]["failure_reasons"][0].startswith("Speech recognition:"))
check("log: a booking with a later error is still Booked, error listed",
      cs["c-mixed"]["outcomes"] == ["Booked"] and cs["c-mixed"]["failure_reasons"]
      and cs["c-mixed"]["issues"] == ["check_availability: No free times"])
check("log: waiting-for-yes guard isn't reported as a problem", not any("Not done yet" in i for i in cs["c-mixed"]["issues"]))
check("log: info-only call is 'Answered'", cs["c-faq"]["outcomes"] == ["Answered (no booking)"])
check("log: transcript in order with greeting, voice tagged",
      [w for w, _, _ in cs["c-hand"]["transcript"]] == ["Receptionist", "Caller", "Receptionist"]
      and cs["c-hand"]["transcript"][1][2] == "voice")
check("log: practice filter", {c["call"] for c in calllog.calls(day=day, practice_id="kettleby", path=LOG)}
      == {"c-cancel", "c-hand", "c-faq"})
tot = calllog.totals(list(cs.values()))
check("log: totals", tot["Calls"] == 8 and tot["Booked"] == 2 and tot["Handed to reception"] == 2 and tot["Failed"] == 1)
calllog.turn("c-long", T, "x" * 5000, "y", [], path=LOG, now=at9)
long_call = next(c for c in calllog.calls(day=day, path=LOG) if c["call"] == "c-long")
check("log: long text is clipped", len(long_call["transcript"][0][1]) == calllog.MAX_TEXT)
raw = open(LOG, encoding="utf-8").read()
check("log: no key or headers in the file", "FAKE" not in raw and "Bearer" not in raw and "Authorization" not in raw)


# ---------- public mode (an online copy): caps, per-visitor log and diaries; off locally ----------
from dental import public  # noqa: E402

c = public.DailyRequests(today=lambda: day_box[0])
day_box = [dt.date(2026, 12, 26)]
b = public.Budget(c, 2)
check("budget: takes up to the limit, then stops", [b.take(), b.take(), b.take()] == [True, True, False] and b.remaining() == 0)
day_box[0] = dt.date(2026, 12, 27)
check("budget: a new day starts again", b.remaining() == 2)
with mock.patch.dict(os.environ, {"DENTAL_PUBLIC_DAILY_REQUESTS": "12", "DENTAL_PUBLIC_TURNS": "3", "DENTAL_PUBLIC": "1"}):
    check("caps are settings, not code", public.daily_limit() == 12 and public.turn_limit() == 3 and public.enabled())
with mock.patch.dict(os.environ, {"DENTAL_PUBLIC_DAILY_REQUESTS": "", "DENTAL_PUBLIC_TURNS": "x"}):
    check("default caps: 30 requests a day, 6 turns a visitor", public.daily_limit() == 30 and public.turn_limit() == 6)
check("public mode is off unless set", not public.enabled())

empty = public.Budget(public.DailyRequests(), 0)
sent_q = []
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: sent_q.append(1) or say("hi")):
    try:
        agent.reply(T, [], "When do you open?", now=NOW, budget=empty)
        got = None
    except agent.QuotaError as e:
        got = str(e)
check("budget used up: no Groq request, the resting message", got == public.RESTING and sent_q == [])
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", boom):
    em_text, _, _ = agent.reply(T, [], "It's been bleeding for an hour and it won't stop", now=NOW, budget=empty)
check("budget used up: emergencies still get the 999 advice", em_text == emergency.REPLY_999)

mem = []
calllog.turn("m1", T, "Hello", "Hi", [], path=mem, now=at9)
check("in-memory call log works and writes no file",
      calllog.calls(day=at9.date(), path=mem)[0]["call"] == "m1" and len(mem) == 1)

if AppTest:
    from streamlit.runtime.caching import cache_resource_api  # noqa: F401
    import streamlit as st_mod
    APP = os.path.join(ROOT, "dental", "app.py")
    log_file = calllog.default_path()
    real_before = (diary.snapshot(T), diary.snapshot(K))
    sends = []

    def counted(url, **kw):
        sends.append(1)
        return fake_model(kw["json"])

    def page(env):
        with mock.patch.dict(os.environ, env):
            st_mod.cache_resource.clear()
            a = AppTest.from_file(APP, default_timeout=60).run()
        return a

    def typed(a, text, env):
        with mock.patch.dict(os.environ, env), mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
                mock.patch.object(groq_http, "_send", counted):
            a.chat_input[0].set_value(text).run()

    def info_texts(a):
        return [x.value for x in a.info]

    # locally (no DENTAL_PUBLIC), a tiny cap setting changes nothing: no notice, no cap, more than 6 turns
    LOCAL = {"DENTAL_PUBLIC": "", "DENTAL_PUBLIC_DAILY_REQUESTS": "1", "DENTAL_PUBLIC_TURNS": "1"}
    os.environ.update(LOCAL)
    a = page(LOCAL)
    for i in range(7):
        typed(a, f"Is there parking? ({i})", LOCAL)
    check("local: the public cap doesn't apply (7 turns with a cap of 1)",
          not a.exception and len(a.chat_message) == 15 and public.NOTICE not in info_texts(a) and a.chat_input)

    ON = {"DENTAL_PUBLIC": "1", "DENTAL_PUBLIC_DAILY_REQUESTS": "30", "DENTAL_PUBLIC_TURNS": "6"}
    os.environ.update(ON)
    log_before = open(log_file, encoding="utf-8").read() if os.path.exists(log_file) else ""
    a = page(ON)
    check("public: notice asks visitors not to give real details", public.NOTICE in info_texts(a) and not a.exception)
    typed(a, "Hi, I'd like to book a check-up, please.", ON)
    typed(a, "The first one is fine. My name is Alex Example and my number is 07700 900555.", ON)
    typed(a, "Yes, that's right.", ON)
    mine = a.session_state["visit_practices"]
    check("public: the booking goes into this visitor's own diary only",
          any(x["patient"] == "Alex Example" for x in diary.snapshot(mine[a.session_state["call_practice"]])[1])
          and (diary.snapshot(T), diary.snapshot(K)) == real_before)
    log_after = open(log_file, encoding="utf-8").read() if os.path.exists(log_file) else ""
    check("public: nothing is written to the call log file", log_after == log_before
          and len(a.session_state["call_events"]) >= 3)
    a.session_state["view"] = "📋 Today's calls"
    a.run()
    check("public: Today's calls shows this visitor's call", not a.exception and len(a.main.expander) >= 1)
    b2 = page(ON)
    b2.session_state["view"] = "📋 Today's calls"
    b2.run()
    check("public: another visitor sees none of it",
          not b2.exception and any("No calls yet" in t for t in info_texts(b2))
          and not any("Alex Example" in m.value for m in b2.markdown))
    a.session_state["view"] = "📞 Call"
    a.run()
    for i in range(3):
        typed(a, f"Is there parking? ({i})", ON)
    check("public: 6 caller turns per visitor, then a friendly end",
          not a.exception and not a.chat_input and public.VISIT_DONE.format(n=6) in info_texts(a))
    a.sidebar.button[0].click().run()
    check("public: Reset doesn't give a visitor more turns", not a.chat_input)

    # the shared daily cap: 3 requests for everyone; a turn that needs more stops with the resting message
    TIGHT = {"DENTAL_PUBLIC": "1", "DENTAL_PUBLIC_DAILY_REQUESTS": "3", "DENTAL_PUBLIC_TURNS": "6"}
    os.environ.update(TIGHT)
    a = page(TIGHT)
    sends.clear()
    typed(a, "Hi, I'd like to book a check-up, please.", TIGHT)      # 2 requests
    typed(a, "Hi, I'd like to book a check-up, please.", TIGHT)      # 1 left: stops part-way
    check("public: the daily cap stops requests at the limit", len(sends) == 3 and not a.exception)
    check("public: the visitor sees 'resting until tomorrow'",
          any(public.RESTING in w.value for w in a.warning) or public.RESTING in info_texts(a))
    a.run()
    check("public: once the cap is reached the chat box is replaced by the message",
          not a.chat_input and public.RESTING in info_texts(a))
    other_visitor = AppTest.from_file(APP, default_timeout=60)
    with mock.patch.dict(os.environ, TIGHT):
        other_visitor.run()
    check("public: the cap is shared by all visitors", not other_visitor.chat_input
          and public.RESTING in info_texts(other_visitor))

    # public checks: saved runs, one check per visit, never saved; no run-all buttons
    os.environ.update(ON)
    a = page(ON)
    a.session_state["view"] = "🧪 Checks"
    a.run()
    keys = {x.key for x in a.button}
    tables = [d.value for d in a.main.dataframe]
    check("public checks: no run-all, run-selected or rerun buttons",
          not a.exception and not {"run_all", "run_selected", "run_failed"} & keys and "run_one" in keys)
    check("public checks: the saved first run (6/10) and the rerun (4/4) are shown",
          [len(t) for t in tables[:2]] == [10, 4] and (tables[0]["Result"] == "✅ Pass").sum() == 6
          and (tables[1]["Result"] == "✅ Pass").all())
    last_before = open(scenarios.LAST_PATH, encoding="utf-8").read() if os.path.exists(scenarios.LAST_PATH) else ""
    a.selectbox(key="one_scenario").set_value("book-checkup")
    a.selectbox(key="one_practice").set_value("kettleby")
    with mock.patch.dict(os.environ, ON), mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", counted), mock.patch.object(scenarios, "PAUSE", 0):
        a.run()
        a.button(key="run_one").click().run()
    last_after = open(scenarios.LAST_PATH, encoding="utf-8").read() if os.path.exists(scenarios.LAST_PATH) else ""
    check("public checks: one check runs and isn't saved",
          not a.exception and len(a.main.dataframe[-1].value) == 1 and last_after == last_before)
    check("public checks: only one per visit", a.button(key="run_one").disabled)

    # Turn into test online: a download, the server's scenarios file is not touched
    sc_before = open(scenarios.PATH, encoding="utf-8").read()
    a = page(ON)
    with mock.patch.dict(os.environ, ON), mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
            mock.patch.object(groq_http, "_send", lambda url, **kw: Resp({}, 500)):
        a.chat_input[0].set_value("Can I get a crown quote?").run()
    a.session_state["view"] = "📋 Today's calls"
    a.run()
    tt = [x for x in a.button if str(x.key).startswith("tt_")]
    if tt:
        tt[0].click().run()
        a.button(key="draft_save").click().run()
    check("public: Turn into test gives a download, nothing saved on the server",
          bool(tt) and not a.exception and a.session_state["draft_download"].startswith("- id:")
          and open(scenarios.PATH, encoding="utf-8").read() == sc_before)
    st_mod.cache_resource.clear()
    for k in ON:
        os.environ.pop(k, None)

# ---------- wrong or closed dates, "no free" claims, quota reset time ----------
diary.reset(K, dt.date(2026, 12, 29))              # Tue 29, Wed 30, Thu 31 Dec, (Fri 1 Jan closed), Sat 2, Mon 4
late = dt.datetime(2026, 12, 27, 16, 6)
CA = diary.check_availability
thu = CA(K, "Check-up", "2026-12-31", part_of_day="morning", now=late)
check("Thu 31 Dec morning has free check-ups with both dentists",
      thu["free_slots"] and all(x["date"] == "2026-12-31" and x["time"] < "12:00" for x in thu["free_slots"])
      and len({x["clinician"] for x in CA(K, "Check-up", "2026-12-31", part_of_day="morning", now=late,
                                          limit=20)["free_slots"]}) == 2)
past = CA(K, "Check-up", "2026-12-24", part_of_day="morning", now=late)      # a misread Thursday (last week)
check("a past Thursday maps to the coming Thursday's morning",
      not past["free_slots"] and past["next_free_slots"]
      and all(x["date"] == "2026-12-31" and x["time"] < "12:00" for x in past["next_free_slots"])
      and "has already passed" in past["note"] and "The coming Thursday is 2026-12-31" in past["note"])
wrong_year = CA(K, "Check-up", "2025-12-31", now=late)
check("a date in the wrong year maps to the coming same weekday",
      wrong_year["next_free_slots"] and wrong_year["next_free_slots"][0]["date"] == "2026-12-30")
far = CA(K, "Check-up", "2027-01-07", now=late)                             # a Thursday after the diary ends
check("a Thursday past the diary maps to the coming Thursday",
      far["next_free_slots"] and {x["date"] for x in far["next_free_slots"]} == {"2026-12-31"}
      and "The coming Thursday" in far["note"])
fri = CA(K, "Check-up", "2027-01-01", now=late)
check("closed Fri 1 Jan: next free times are after it, not before",
      fri["next_free_slots"] and all(x["date"] > "2027-01-01" for x in fri["next_free_slots"])
      and "New Year" in fri["note"])
con = diary.connect(K)
con.execute("UPDATE slots SET appointment_id = -1 WHERE start LIKE '2026-12-30%'")
con.commit()
con.close()
full = CA(K, "Check-up", "2026-12-30", now=late)
check("a full day: next free times are the days after it",
      full["next_free_slots"] and full["next_free_slots"][0]["date"] == "2026-12-31")

# the reply says nothing is free though the tool found times: asked again once, then a code-made offer
ask_thu = _tc("check_availability", {"service": "Check-up", "date": "2026-12-24", "part_of_day": "morning"}, 1)
no_free = "I'm sorry, there are no free morning slots on Thursday."
offer = "I have 8am or 8:30am on Thursday 31 December. Would either suit?"


def run_late(script, user):
    sent, queue = [], list(script)

    def fake(url, **kw):
        sent.append(kw["json"])
        return queue.pop(0)
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", fake):
        txt, acts, _ = agent.reply(K, [], user, now=late)
    return txt, acts, sent


txt, acts, sent = run_late([ask_thu, say(no_free), say(offer)], "Can I move that to Thursday morning?")
check("'no free slots' while the diary had times: asked again with the times",
      txt == offer and len(sent) == 3 and "Thursday 31 December at 8:00am" in sent[2]["messages"][-1]["content"]
      and acts[-1]["tool"] == "no_free_guard" and acts[-1]["result"]["rephrased"])
txt, acts, sent = run_late([ask_thu, say(no_free), say("Sorry, nothing is available then.")], "Thursday morning?")
check("'no free' twice: the code offers the times itself",
      txt.startswith("I do have Thursday 31 December at 8:00am with Dr ") and len(sent) == 3
      and not acts[-1]["result"]["rephrased"])
txt, acts, sent = run_late([ask_thu, say("There's nothing free first thing, but I have 9:30am on Thursday.")],
                           "Thursday morning?")
check("'nothing free … but I have 9:30am' is left alone", txt.endswith("9:30am on Thursday.") and len(sent) == 2)
check("'no free' with no availability check this turn is left alone",
      run_late([say("Sorry, we have no appointments on Christmas Day.")], "Christmas Day?")[0].startswith("Sorry, we"))
check("'fully booked' counts as a no-free claim",
      agent.false_no_free("I'm afraid Thursday is fully booked.", [{"tool": "check_availability", "ok": True,
                                                                     "result": {"free_slots": thu["free_slots"]}}]))

# the call log keeps what was asked and what came back
logged = calllog.compact([{"tool": "check_availability", "ok": True,
                           "args": {"service": "Check-up", "date": "2026-12-24", "part_of_day": "morning"},
                           "result": past}])[0]
check("call log keeps check_availability's question and answer",
      logged["asked"] == {"service": "Check-up", "date": "2026-12-24", "part_of_day": "morning"}
      and logged["found"] == 0 and logged["next_found"] == len(past["next_free_slots"])
      and logged["first"].startswith("2026-12-31 ") and "has already passed" in logged["note"])

# daily quota: when Groq says it clears goes into the error and the log (never the raw body)
body = {"error": {"message": "Rate limit reached for model `openai/gpt-oss-20b` in organization `org_SECRET` "
                             "on tokens per day (TPD): Limit 200000, Used 199500. Please try again in 7m12.5s."}}
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(clock, "now", lambda: late), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: Resp(body, 429, {"retry-after": "433"})):
    try:
        agent.reply(K, [], "Hello", now=late)
        qe = None
    except agent.QuotaError as e:
        qe = e
check("quota error says when Groq's quota clears (UK time)",
      qe is not None and qe.quota == {"limit": "tokens per day", "retry_after_s": 433,
                                      "resets_at": "2026-12-27T16:13:12"})
check("Groq reset values parse", agent._seconds("2h3m") == 7380 and agent._seconds("59.9s.") == 59.9
      and agent._seconds("120") == 120 and agent._seconds("soon") is None)
fake_429 = Resp({}, 429, {"retry-after": "3600"})
check("no message: retry-after gives the time", agent.quota_info(fake_429, now=late)["resets_at"] == "2026-12-27T17:06:00")
qlog = []
calllog.error("q1", K, agent.QUOTA_LINE, "assistant", path=qlog, now=late, quota=qe.quota if qe else None)
qsum = calllog.summarize(calllog.read_events(qlog))
check("Today's calls shows when the quota clears, without the org id",
      "quota clears at 16:13 UK time on Sun 27 Dec" in qsum["failure_reasons"][0]
      and "org_" not in json.dumps(qlog) and qlog[0]["quota"]["limit"] == "tokens per day")
diary.reset(K, TODAY)

# ---------- misheard clinician names; a clinician and day picked without a time ----------
MC = diary.match_clinician
kn, tn = [c["name"] for c in K.clinicians], [c["name"] for c in T.clinicians]
check("loose names: misheard, surname only, first name only",
      MC(kn, "I'll go with Dr. Amir Hassan, 29th December.") == MC(kn, "Dr Hassan") == MC(kn, "Amira")
      == "Dr Amira Hassan" and MC(tn, "Dr. James Whitfeld") == MC(tn, "Dr Witfield") == "Dr James Whitfield"
      and MC(tn, "Sara") == "Dr Sarah Patel" and MC(kn, "Dr Okafur") == "Dr Tom Okafor")
check("loose names: ordinary words and two names don't match",
      MC(kn, "tomorrow please") is None and MC(kn, "near the station") is None and MC(tn, "it's not clear")
      is None and MC(tn, "Dr Whitfield or Dr Patel") is None)
diary.reset(K, dt.date(2026, 12, 29))
late = dt.datetime(2026, 12, 27, 16, 6)
check("the diary takes a misheard clinician name",
      diary.check_availability(K, "Check-up", "2026-12-29", clinician="Dr Amir Hassan", now=late)["free_slots"][0]
      ["clinician"] == "Dr Amira Hassan")
check("tool schema lists the clinicians but lets a misheard name through",
      "enum" not in agent.tools(K)[0]["function"]["parameters"]["properties"]["clinician"]
      and "Dr Amira Hassan" in agent.tools(K)[0]["function"]["parameters"]["properties"]["clinician"]["description"])

offered = [dict(x, spoken=diary.spoken(f"2026-12-29 {x['time']}")) for x in
           [{"date": "2026-12-29", "time": "08:15", "clinician": "Dr Amira Hassan"},
            {"date": "2026-12-29", "time": "08:15", "clinician": "Dr Tom Okafor"},
            {"date": "2026-12-29", "time": "08:45", "clinician": "Dr Tom Okafor"},
            {"date": "2026-12-29", "time": "09:30", "clinician": "Dr Amira Hassan"}]]   # 9:30 returned, not said
real_offer = ("We have a few morning slots next week. How about Tuesday 29th December at 8:15am with Dr Amira Hassan, "
              "or 8:15am with Dr Tom Okafor, or 8:45am with Dr Tom Okafor? Which would suit you?")
before_pick = [{"role": "user", "content": "A check-up next week, morning please."},
               {"role": "assistant", "content": "", "tool_calls": [{"id": "o1", "type": "function", "function": {
                   "name": "check_availability", "arguments": json.dumps({"service": "Check-up"})}}]},
               {"role": "tool", "tool_call_id": "o1", "content": json.dumps({"free_slots": offered})},
               {"role": "assistant", "content": real_offer}]
real_pick = "Okay, I'll go with Dr. Amir Hassan, 29th December."
bp = agent.booking_pick(K, before_pick, real_pick)
check("pick: 'Dr. Amir Hassan, 29th December' = the one offered 8:15am with Dr Amira Hassan",
      bp and [(x["time"], x["clinician"]) for x in bp["fits"]] == [("08:15", "Dr Amira Hassan")])
two = agent.booking_pick(K, before_pick, "Dr Okafor on Tuesday please")
check("pick: two offered times fit -> both, so the receptionist asks which",
      two and [x["time"] for x in two["fits"]] == ["08:15", "08:45"]
      and agent.pick_line(two) == "Dr Tom Okafor has 8:15am or 8:45am on Tuesday 29 December. Which would you like?")
check("pick: a time or a yes is left to the model",
      agent.booking_pick(K, before_pick, "The 8:45 one with Dr Okafor") is None
      and agent.booking_pick(K, before_pick, "Yes please") is None
      and agent.booking_pick(K, [], real_pick) is None)


def run_conv(practice, conv, script, user):
    sent, queue = [], list(script)

    def fake(url, **kw):
        sent.append(kw["json"])
        return queue.pop(0)
    with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", fake):
        txt, acts, _ = agent.reply(practice, conv, user, now=late)
    return txt, acts, sent


def handovers(practice):
    con = diary.connect(practice)
    n = con.execute("SELECT COUNT(*) FROM handovers").fetchone()[0]
    con.close()
    return n


ask_name = "Lovely, 8:15am on Tuesday 29 December with Dr Amira Hassan. Could I take your full name and phone number?"
h0 = handovers(K)
txt, acts, sent = run_conv(K, [dict(m) for m in before_pick], [say(ask_name)], real_pick)
check("pick: the model is told which time was chosen, and not to hand it over",
      txt == ask_name and "THIS TURN: the caller has chosen Tuesday 29 December at 8:15am with Dr Amira Hassan"
      in sent[0]["messages"][0]["content"] and "Don't hand this over" in sent[0]["messages"][0]["content"])
real_reply = ("I'm passing your request to the reception team. They'll call you back during opening hours "
              "to confirm the booking.")
txt, acts, sent = run_conv(K, [dict(m) for m in before_pick], [say(real_reply)], real_pick)
check("the real failure: hand-off reply replaced by the 8:15am with Dr Amira Hassan and a name/phone question",
      txt == "Lovely, that's Tuesday 29 December at 8:15am with Dr Amira Hassan. Could I take your full name and "
             "phone number, please?" and acts[-1]["tool"] == "pick_guard" and handovers(K) == h0)
check("'I'm passing your request to the reception team' counts as a hand-off claim", agent.HANDOFF_CLAIM.search(real_reply))
hand_tool = _tc("hand_over_to_reception", {"summary": "Wants Dr Hassan on the 29th"}, 9)
txt, acts, sent = run_conv(K, [dict(m) for m in before_pick], [hand_tool, say(ask_name)], real_pick)
check("pick: a hand-off tool call is refused, the model asks for name and phone instead",
      txt == ask_name and acts[0]["tool"] == "hand_over_to_reception" and not acts[0]["ok"]
      and "normal booking" in acts[0]["error"] and handovers(K) == h0)
txt, acts, sent = run_conv(K, [dict(m) for m in before_pick], [say(real_reply)], "Dr Okafor on Tuesday please")
check("pick, two fit: the hand-off becomes 'which time?'", txt == agent.pick_line(two) and handovers(K) == h0)
txt, acts, sent = run_conv(K, [], [say("I'll pass that to the reception team and they'll call you back.")],
                           "Can I speak to someone about a complaint?")
check("no pick: an ordinary hand-off is untouched", "pick_guard" not in [a["tool"] for a in acts])
check("prompt: misheard names, no hand-off for an unclear booking",
      "misheard or partial" in agent.PROMPT and "Never hand a normal booking" in agent.PROMPT)

# the new scenario: on both practices, each with its own misheard dentist
MS = next(x for x in ALL_SC if x["id"] == "misheard-dentist-no-time")
check("scenario: misheard dentist runs on both practices with their own names",
      [p_.id for _, p_ in scenarios.pairs([MS], [K, T])] == ["kettleby", "thistledown"]
      and scenarios.fill(MS["caller"][1], T, MS) == "Okay, I'll go with Dr. James Whitfeld, Tuesday."
      and scenarios.fill(MS["caller"][1], K, MS) == "Okay, I'll go with Dr. Amir Hassan, Tuesday."
      and scenarios.runs_on(MS, K) and not scenarios.runs_on(dict(MS, vars={"x": {}}), K))


def pick_fake(body):
    """A model that offers Tuesday times, then hands the pick over (the real failure), then books when told yes."""
    msgs, n = body["messages"], len(body["messages"])
    last = msgs[-1]
    if last["role"] == "tool":
        d = json.loads(last["content"])
        if d.get("free_slots"):
            return say("How about " + ", or ".join(f"{x['spoken']} with {x['clinician']}" for x in d["free_slots"][:4])
                       + "?")
        return say("That's booked for you.")
    low = last["content"].lower()
    users = [m["content"] for m in msgs if m["role"] == "user"]
    if "check-up" in low:
        tue = re.search(r"Tue \d+=(\d{4}-\d\d-\d\d)", msgs[0]["content"]).group(1)
        return _tc("check_availability", {"service": "Check-up", "date": tue, "part_of_day": "morning"}, n)
    if "go with" in low:
        return say("I'm passing your request to the reception team. They'll call you back.")
    if "first time" in low:
        return say("Shall I book you in for that?")
    if low.startswith("yes"):
        names = [c["function"]["parameters"]["properties"]["clinician"]["description"][8:].split(", ")
                 for c in [body["tools"][0]]][0]
        who = diary.match_clinician(names, users[1])
        slots = [x for m in msgs if m["role"] == "tool" for x in json.loads(m["content"]).get("free_slots", [])]
        slot = next(x for x in slots if x["clinician"] == who)
        return _tc("book_appointment", {"patient_name": "Alex Example", "phone": "07700 900561", "service": "Check-up",
                                        "clinician": "Dr " + who.split()[-1], "date": slot["date"],
                                        "time": slot["time"]}, n)
    return say("Of course.")


with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: pick_fake(kw["json"])):
    ms_rows = scenarios.run_pairs(scenarios.pairs([MS], [K, T]), pause=0, sleep=lambda s: None, save=False)
    with mock.patch.object(agent, "booking_pick", lambda *a: None):
        ms_off = scenarios.run_pairs(scenarios.pairs([MS], [K]), pause=0, sleep=lambda s: None, save=False)
check("scenario passes on both practices: booked with the named dentist, no hand-off",
      len(ms_rows) == 2 and all(r["passed"] for r in ms_rows))
if not all(r["passed"] for r in ms_rows):
    print("   ", [(r["practice"], r["reason"]) for r in ms_rows])
check("scenario fails without the pick check (the old behaviour)",
      not ms_off[0]["passed"] and "Handed to reception should not happen" in ms_off[0]["reason"])
check("booked_clinician is judged from the diary",
      "booked with the clinician the caller named" in ms_rows[0]["reason"])
diary.reset(K, TODAY)

print(f"\n{len(failures)} failed: {failures}" if failures else "\nAll dental tests passed")
sys.exit(1 if failures else 0)

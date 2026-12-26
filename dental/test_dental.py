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

import groq_http  # noqa: E402
from dental import agent, calllog, diary, practices  # noqa: E402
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
      diary.find_appointments(T, "John Smith", "07700 900123", now=NOW)["appointments"]
      and diary.find_appointments(K, "Sophie Turner-Webb", "07700 900321", now=NOW)["appointments"])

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
john = diary.find_appointments(T, "John Smith", "07700 900123", now=NOW)["appointments"][0]
check("booking over an existing appointment points to move", "move_appointment" in (raises(
    diary.book_appointment, T, "John Smith", "07700900123", "Check-up", "Patel", f0["date"], "09:00",
    now=NOW) or ""))

# move: wrong phone refused; move to a taken time changes nothing; a good move frees the old slot
check("move with wrong phone refused", raises(diary.move_appointment, T, john["appointment_id"], "07700900999",
                                              f0["date"], f0["time"], now=NOW))
before = diary.find_appointments(T, "John Smith", "07700900123", now=NOW)["appointments"][0]
raises(diary.move_appointment, T, john["appointment_id"], "07700900123", f0["date"], f0["time"],
       clinician=f0["clinician"], now=NOW)
after = diary.find_appointments(T, "John Smith", "07700900123", now=NOW)["appointments"][0]
check("failed move leaves the appointment where it was", before == after)
target = diary.check_availability(T, "Check-up", diary.open_days(T, TODAY)[3].isoformat(), "Patel", now=NOW)
target = target["free_slots"][0]
moved = diary.move_appointment(T, john["appointment_id"], "07700900123", target["date"], target["time"], now=NOW)
now_at = diary.find_appointments(T, "John Smith", "07700900123", now=NOW)["appointments"]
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
      and "Priya Nair" in enum(K)["function"]["parameters"]["properties"]["clinician"]["enum"])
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
    labels = [e.label for e in at.expander]
    check("Today's calls view lists each call with its outcome",
          not at.exception and len(labels) == 2 and any("Handed to reception" in x for x in labels)
          and any("Answered" in x for x in labels) and not at.chat_input)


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

print(f"\n{len(failures)} failed: {failures}" if failures else "\nAll dental tests passed")
sys.exit(1 if failures else 0)

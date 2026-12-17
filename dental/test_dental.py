"""Offline tests for the dental receptionist (no network, no key). Run: py dental/test_dental.py"""
import datetime as dt
import json
import os
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for _name in ("GROQ_API_KEY", "GROQ_LLM_MODEL"):
    os.environ[_name] = ""   # hermetic: never use the real key

import groq_http  # noqa: E402
from dental import agent, diary  # noqa: E402
from dental.voice import tts_html  # noqa: E402

failures = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        failures.append(name)


TODAY = dt.date(2026, 12, 17)                 # a Thursday
NOW = dt.datetime(2026, 12, 17, 8, 0)
DB = os.path.join(tempfile.mkdtemp(), "diary.db")
diary.reset(DB, TODAY)
days = diary.working_days(TODAY)
check("5 working days skip the weekend", [d.isoformat() for d in days][2] == "2026-12-21")

free = diary.check_availability(days[0].isoformat(), "Patel", "morning", path=DB, now=NOW)["free_slots"]
check("availability returns morning slots for Patel",
      free and all(s["clinician"] == "Dr Sarah Patel" and s["time"] < "13:00" for s in free))
check("no lunch slots", not any(s["time"].startswith("13:") for s in
                                 diary.check_availability(days[0].isoformat(), path=DB, now=NOW, limit=99)["free_slots"]))
check("outside the diary is refused politely",
      "note" in diary.check_availability("2027-03-01", path=DB, now=NOW))

slot = free[0]
r = diary.book_appointment("Jane Doe", "+44 7700 900456", "patel", slot["date"], slot["time"], "check-up", path=DB, now=NOW)
check("booking succeeds", r["booked"])
try:
    diary.book_appointment("Other Person", "07700900999", "patel", slot["date"], slot["time"], "x", path=DB, now=NOW)
    check("double booking refused", False)
except diary.DiaryError:
    check("double booking refused", True)
try:
    diary.book_appointment("Jane Doe", "123", "patel", slot["date"], slot["time"], "x", path=DB, now=NOW)
    check("bad phone refused", False)
except diary.DiaryError:
    check("bad phone refused", True)

mine = diary.find_appointments("jane doe", "07700 900456", path=DB, now=NOW)["appointments"]
check("find needs name + phone (and +44 equals 0)", len(mine) == 1)
check("wrong name finds nothing", not diary.find_appointments("Bob Jones", "07700900456", path=DB, now=NOW)["appointments"])
john = diary.find_appointments("John Smith", "07700 900123", path=DB, now=NOW)["appointments"]
check("demo patient has an appointment", len(john) == 1)

other = diary.check_availability(days[2].isoformat(), "Patel", path=DB, now=NOW)["free_slots"][0]
try:
    diary.book_appointment("John Smith", "07700900123", "Patel", other["date"], other["time"], "check-up", path=DB, now=NOW)
    check("booking over an existing appointment points to move", False)
except diary.DiaryError as e:
    check("booking over an existing appointment points to move", "move_appointment" in str(e))
target = diary.check_availability(days[3].isoformat(), "Patel", path=DB, now=NOW)["free_slots"][0]
try:
    diary.move_appointment(john[0]["appointment_id"], "07700900999", target["date"], target["time"], path=DB, now=NOW)
    check("move with wrong phone refused", False)
except diary.DiaryError:
    check("move with wrong phone refused", True)
moved = diary.move_appointment(john[0]["appointment_id"], "07700900123", target["date"], target["time"], path=DB, now=NOW)
after = diary.find_appointments("John Smith", "07700900123", path=DB, now=NOW)["appointments"]
check("move frees old slot and takes new one", moved["moved"] and len(after) == 1 and after[0]["date"] == target["date"])
check("cancel works", diary.cancel_appointment(after[0]["appointment_id"], "07700900123", path=DB)["cancelled"])
check("cannot cancel a placeholder booking", json.loads(agent.run_tool(
    "cancel_appointment", json.dumps({"appointment_id": 1, "phone": ""}), path=DB)).get("error"))

# run_tool: unknown tool, bad JSON, extra args are dropped
check("unknown tool -> error", "error" in json.loads(agent.run_tool("drop_tables", "{}", path=DB)))
check("bad JSON -> error", "error" in json.loads(agent.run_tool("check_availability", "{not json", path=DB)))
check("unexpected args ignored", "free_slots" in json.loads(
    agent.run_tool("check_availability", json.dumps({"path": "/etc/x", "limit": 999}), path=DB)))


# reply loop with mocked Groq: one tool round, then a spoken answer
class Resp:
    def __init__(self, payload):
        self.status_code, self.ok, self._p = 200, True, payload

    def json(self):
        return self._p


calls = []


def fake_send(url, **kw):
    calls.append(kw["json"])
    if len(calls) == 1:
        return Resp({"choices": [{"message": {"content": None, "tool_calls": [{
            "id": "c1", "type": "function",
            "function": {"name": "check_availability", "arguments": json.dumps({"clinician": "hygienist"})}}]}}]})
    return Resp({"choices": [{"message": {"content": "Emma Clarke has a slot on Thursday at nine."}}]})


with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), mock.patch.object(groq_http, "_send", fake_send):
    conv = []
    text, used, _ = agent.reply(conv, "Can I see the hygienist?", path=DB, now=NOW)
check("reply runs the tool then answers", used == ["check_availability"] and "Emma" in text)
check("tool result was sent back to the model", calls[1]["messages"][-1]["role"] == "tool")
check("model is gpt-oss-20b with tools", calls[0]["model"] == "openai/gpt-oss-20b" and calls[0]["tools"])
check("conversation keeps tool messages", [m["role"] for m in conv] == ["user", "assistant", "tool", "assistant"])

free_now = diary.check_availability(path=DB, now=NOW)["free_slots"][0]
args = json.dumps({"patient_name": "Ann Lee", "phone": "07700900111", "clinician": free_now["clinician"],
                   "date": free_now["date"], "time": free_now["time"], "reason": "check-up"})
check("booking without a yes is refused", "error" in json.loads(agent.run_tool("book_appointment", args, path=DB,
                                                                                confirmed=False)))
check("yes detection", agent.YES_RE.search("Yes, that's right.") and not agent.YES_RE.search("Ann Lee, 07700 900111"))


class Busy(Resp):
    def __init__(self):
        super().__init__({})
        self.status_code, self.ok, self.headers = 429, False, {"retry-after": "0.1"}


seq = [Busy(), Resp({"choices": [{"message": {"content": "Hello."}}]})]
with mock.patch.object(agent.config, "groq_key", lambda: "FAKE"), \
        mock.patch.object(groq_http, "_send", lambda url, **kw: seq.pop(0)):
    check("one 429 is retried after retry-after", agent.reply([], "Hi", path=DB, now=NOW)[0] == "Hello.")

evil = "</script><img src=x onerror=alert(1)>"
html = tts_html(evil)
check("model text is JSON-encoded in TTS html", "</script><img" not in html and "\\u003c/script" in html)

print(f"\n{len(failures)} failed" if failures else "\nAll dental tests passed")
sys.exit(1 if failures else 0)

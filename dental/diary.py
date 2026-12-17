"""Practice diary: a tiny SQLite file with clinicians, 30-minute slots and handover notes.

Every rule (slot exists, is free, caller owns the booking) is enforced here in Python, so the LLM
can only ask for things; it can never write the diary directly.
"""
import datetime as dt
import os
import random
import re
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diary.db")

CLINICIANS = [
    ("Dr Sarah Patel", "dentist"),
    ("Dr James Whitfield", "dentist"),
    ("Emma Clarke", "hygienist"),
]
TIMES = [f"{h:02d}:{m:02d}" for h in range(9, 17) for m in (0, 30) if h != 13]  # lunch 13:00-14:00
WORKING_DAYS = 5
TAKEN = "(existing patient)"   # placeholder for slots that were already booked before the demo

# Demo patient with an existing appointment, for the "move" / "cancel" part of the call.
# 07700 900xxx is Ofcom's range reserved for drama, so it is never a real number.
DEMO_PATIENT = ("John Smith", "07700900123", "check-up")


class DiaryError(Exception):
    """A message that is safe to hand back to the model (and to the caller)."""


def working_days(start, n=WORKING_DAYS):
    days, d = [], start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += dt.timedelta(days=1)
    return days


def connect(path=None):
    con = sqlite3.connect(path or DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def reset(path=None, today=None, seed=7):
    """(Re)build the diary: the next 5 working days from `today`, about 45 % already booked."""
    today = today or dt.date.today()
    con = connect(path)
    with con:
        con.executescript("""
            DROP TABLE IF EXISTS slots; DROP TABLE IF EXISTS clinicians; DROP TABLE IF EXISTS handovers;
            CREATE TABLE clinicians (id INTEGER PRIMARY KEY, name TEXT UNIQUE, role TEXT);
            CREATE TABLE slots (id INTEGER PRIMARY KEY, clinician_id INTEGER, start TEXT,
                                patient TEXT, phone TEXT, reason TEXT, booked_by_ai INTEGER DEFAULT 0,
                                UNIQUE (clinician_id, start));
            CREATE TABLE handovers (id INTEGER PRIMARY KEY, created TEXT, caller TEXT, phone TEXT, summary TEXT);
        """)
        con.executemany("INSERT INTO clinicians (name, role) VALUES (?, ?)", CLINICIANS)
        rng = random.Random(seed)
        for cid in range(1, len(CLINICIANS) + 1):
            for day in working_days(today):
                for t in TIMES:
                    taken = rng.random() < 0.45
                    con.execute("INSERT INTO slots (clinician_id, start, patient) VALUES (?, ?, ?)",
                                (cid, f"{day.isoformat()} {t}", TAKEN if taken else None))
        name, phone, reason = DEMO_PATIENT
        demo_day = working_days(today)[1].isoformat()
        con.execute("UPDATE slots SET patient=?, phone=?, reason=? WHERE clinician_id=1 AND start=?",
                    (name, phone, reason, f"{demo_day} 10:30"))
    con.close()


def ensure(path=None, today=None):
    """Create the diary if missing, or rebuild it when its week has passed."""
    today = today or dt.date.today()
    p = path or DB_PATH
    if os.path.exists(p):
        con = connect(p)
        try:
            last = con.execute("SELECT MAX(start) FROM slots").fetchone()[0]
        except sqlite3.Error:
            last = None
        con.close()
        if last and last[:10] >= today.isoformat():
            return
    reset(p, today)


# ---------- helpers ----------
def spoken(start):
    """'2026-12-18 09:30' -> 'Friday 18 December at 9:30am'."""
    d = dt.datetime.strptime(start, "%Y-%m-%d %H:%M")
    h = d.hour % 12 or 12
    ampm = "am" if d.hour < 12 else "pm"
    return f"{d:%A} {d.day} {d:%B} at {h}:{d:%M}{ampm}"


def norm_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    if digits.startswith("44") and len(digits) == 12:
        digits = "0" + digits[2:]
    return digits


def _valid_phone(digits):
    return 10 <= len(digits) <= 11


def _date(value):
    try:
        return dt.date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        raise DiaryError("Please give the date as YYYY-MM-DD.")


def _time(value):
    m = re.fullmatch(r"\s*(\d{1,2})[:.](\d{2})\s*", str(value or ""))
    if not m:
        raise DiaryError("Please give the time as HH:MM (24-hour).")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _clinician(con, name):
    """Match 'Patel', 'dr patel', 'the hygienist'... Returns a row or raises DiaryError."""
    q = re.sub(r"\b(dr|doctor|mr|mrs|ms|miss)\b\.?", "", str(name or "").lower()).strip()
    rows = con.execute("SELECT * FROM clinicians").fetchall()
    hits = [r for r in rows if q and (q in r["name"].lower() or q == r["role"])]
    if len(hits) != 1:
        names = ", ".join(f"{r['name']} ({r['role']})" for r in rows)
        raise DiaryError(f"Unknown clinician '{name}'. The clinicians are: {names}.")
    return hits[0]


def _names_match(a, b):
    ta = set(re.findall(r"[a-z]+", str(a).lower()))
    tb = set(re.findall(r"[a-z]+", str(b).lower()))
    return bool(ta & tb)


def diary_range(con):
    lo, hi = con.execute("SELECT MIN(start), MAX(start) FROM slots").fetchone()
    return lo[:10], hi[:10]


# ---------- tools the model can call ----------
def list_clinicians(path=None):
    con = connect(path)
    rows = con.execute("SELECT name, role FROM clinicians").fetchall()
    lo, hi = diary_range(con)
    con.close()
    return {"clinicians": [dict(r) for r in rows], "diary_open_from": lo, "diary_open_to": hi,
            "hours": "Monday to Friday, 9am to 5pm, closed 1pm to 2pm for lunch, 30-minute appointments"}


def check_availability(date=None, clinician=None, part_of_day=None, path=None, now=None, limit=5):
    now = now or dt.datetime.now()
    con = connect(path)
    try:
        lo, hi = diary_range(con)
        sql = ("SELECT s.start, c.name, c.role FROM slots s JOIN clinicians c ON c.id = s.clinician_id "
               "WHERE s.patient IS NULL AND s.start > ?")
        args = [now.strftime("%Y-%m-%d %H:%M")]
        if date:
            d = _date(date).isoformat()
            if not lo <= d <= hi:
                return {"free_slots": [], "note": f"The diary is only open from {lo} to {hi}."}
            sql += " AND substr(s.start, 1, 10) = ?"
            args.append(d)
        if clinician:
            sql += " AND c.id = ?"
            args.append(_clinician(con, clinician)["id"])
        if part_of_day in ("morning", "afternoon"):
            sql += " AND substr(s.start, 12, 5) " + ("< '13:00'" if part_of_day == "morning" else ">= '13:00'")
        rows = con.execute(sql + " ORDER BY s.start, c.id LIMIT ?", args + [limit]).fetchall()
    finally:
        con.close()
    slots = [{"date": r["start"][:10], "time": r["start"][11:], "clinician": r["name"],
              "spoken": spoken(r["start"])} for r in rows]
    return {"free_slots": slots} if slots else {"free_slots": [], "note": "No free slots match that request."}


def book_appointment(patient_name, phone, clinician, date, time, reason="", additional=False, path=None, now=None):
    """additional: True only for a genuine extra appointment; otherwise an existing booking must be moved."""
    now = now or dt.datetime.now()
    name = " ".join(str(patient_name or "").split())[:60]
    digits = norm_phone(phone)
    if len(name) < 2:
        raise DiaryError("I need the patient's full name.")
    if not _valid_phone(digits):
        raise DiaryError("That phone number doesn't look right; UK numbers have 10 or 11 digits.")
    start = f"{_date(date).isoformat()} {_time(time)}"
    if start <= now.strftime("%Y-%m-%d %H:%M"):
        raise DiaryError("That time has already passed.")
    if not additional:
        existing = find_appointments(name, digits, path=path, now=now)["appointments"]
        if existing:
            e = existing[0]
            raise DiaryError(f"This caller already has an appointment on {e['spoken']} (appointment_id "
                             f"{e['appointment_id']}). To change it use move_appointment; only if they want an "
                             "extra appointment, call book_appointment again with additional=true.")
    con = connect(path)
    try:
        c = _clinician(con, clinician)
        with con:
            cur = con.execute("UPDATE slots SET patient=?, phone=?, reason=?, booked_by_ai=1 "
                              "WHERE clinician_id=? AND start=? AND patient IS NULL",
                              (name, digits, str(reason or "")[:80], c["id"], start))
        if cur.rowcount != 1:
            exists = con.execute("SELECT 1 FROM slots WHERE clinician_id=? AND start=?", (c["id"], start)).fetchone()
            raise DiaryError("That slot is already taken." if exists
                             else "There is no appointment slot at that time with that clinician.")
    finally:
        con.close()
    return {"booked": True, "patient": name, "clinician": c["name"], "when": spoken(start)}


def find_appointments(patient_name, phone, path=None, now=None):
    """Upcoming appointments for this caller. Name AND phone must match (no other patients' details)."""
    now = now or dt.datetime.now()
    digits = norm_phone(phone)
    con = connect(path)
    rows = con.execute("SELECT s.id, s.start, s.patient, s.reason, c.name FROM slots s "
                       "JOIN clinicians c ON c.id = s.clinician_id WHERE s.phone = ? AND s.start > ? "
                       "ORDER BY s.start", (digits, now.strftime("%Y-%m-%d %H:%M"))).fetchall()
    con.close()
    mine = [r for r in rows if _names_match(r["patient"], patient_name)]
    if not mine:
        return {"appointments": [], "note": "No upcoming appointment found for that name and phone number."}
    return {"appointments": [{"appointment_id": r["id"], "clinician": r["name"], "reason": r["reason"],
                              "date": r["start"][:10], "time": r["start"][11:], "spoken": spoken(r["start"])}
                             for r in mine]}


def _owned(con, appointment_id, phone):
    row = con.execute("SELECT * FROM slots WHERE id = ?", (appointment_id,)).fetchone()
    if not row or row["patient"] in (None, TAKEN) or row["phone"] != norm_phone(phone):
        raise DiaryError("I can't find that appointment for this caller. Look it up with find_appointments first.")
    return row


def cancel_appointment(appointment_id, phone, path=None):
    con = connect(path)
    try:
        row = _owned(con, appointment_id, phone)
        with con:
            con.execute("UPDATE slots SET patient=NULL, phone=NULL, reason=NULL, booked_by_ai=0 WHERE id=?",
                        (row["id"],))
    finally:
        con.close()
    return {"cancelled": True, "was": spoken(row["start"])}


def move_appointment(appointment_id, phone, new_date, new_time, clinician=None, path=None, now=None):
    """Move in one transaction: the new slot is taken and the old one freed together, or nothing changes."""
    now = now or dt.datetime.now()
    start = f"{_date(new_date).isoformat()} {_time(new_time)}"
    if start <= now.strftime("%Y-%m-%d %H:%M"):
        raise DiaryError("That time has already passed.")
    con = connect(path)
    try:
        row = _owned(con, appointment_id, phone)
        cid = _clinician(con, clinician)["id"] if clinician else row["clinician_id"]
        with con:
            cur = con.execute("UPDATE slots SET patient=?, phone=?, reason=?, booked_by_ai=1 "
                              "WHERE clinician_id=? AND start=? AND patient IS NULL",
                              (row["patient"], row["phone"], row["reason"], cid, start))
            if cur.rowcount != 1:
                raise DiaryError("That new slot isn't free. Check availability first.")
            con.execute("UPDATE slots SET patient=NULL, phone=NULL, reason=NULL, booked_by_ai=0 WHERE id=?",
                        (row["id"],))
        name = con.execute("SELECT name FROM clinicians WHERE id=?", (cid,)).fetchone()[0]
    finally:
        con.close()
    return {"moved": True, "from": spoken(row["start"]), "to": spoken(start), "clinician": name}


def hand_over_to_reception(summary, caller_name="", phone="", path=None):
    con = connect(path)
    with con:
        con.execute("INSERT INTO handovers (created, caller, phone, summary) VALUES (?, ?, ?, ?)",
                    (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), str(caller_name or "")[:60],
                     norm_phone(phone), str(summary or "")[:300]))
    con.close()
    return {"handed_over": True, "note": "The reception team will call the patient back during opening hours."}


# ---------- read-only views for the page ----------
def snapshot(path=None):
    """(free slots per day per clinician, appointments from the demo, handover notes) for the sidebar."""
    con = connect(path)
    free = con.execute("SELECT substr(s.start,1,10) AS day, c.name AS clinician, "
                       "SUM(s.patient IS NULL) AS free FROM slots s JOIN clinicians c ON c.id=s.clinician_id "
                       "GROUP BY day, c.id ORDER BY day, c.id").fetchall()
    booked = con.execute("SELECT s.start, c.name AS clinician, s.patient, s.reason FROM slots s "
                         "JOIN clinicians c ON c.id=s.clinician_id WHERE s.patient IS NOT NULL AND s.patient != ? "
                         "ORDER BY s.start", (TAKEN,)).fetchall()
    notes = con.execute("SELECT created, caller, summary FROM handovers ORDER BY id DESC").fetchall()
    con.close()
    return [dict(r) for r in free], [dict(r) for r in booked], [dict(r) for r in notes]

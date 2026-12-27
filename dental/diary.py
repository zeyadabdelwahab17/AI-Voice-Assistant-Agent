"""Practice diary: one SQLite file per practice (dental/data/<id>.db), built from its settings file.

Every rule (slot exists, is free, fits the service length, caller owns the booking) is enforced here
in Python, so the LLM can only ask for things; it can never write the diary directly.
"""
import datetime as dt
import difflib
import os
import random
import re
import sqlite3

from dental import clock
from dental.practices import DAYS

TAKEN = "(existing patient)"   # anonymous placeholder bookings made when the diary is built


class DiaryError(Exception):
    """A message that is safe to hand back to the model (and to the caller)."""


# ---------- building the diary from the practice file ----------
def connect(practice):
    os.makedirs(os.path.dirname(practice.db_path), exist_ok=True)
    con = sqlite3.connect(practice.db_path)
    con.row_factory = sqlite3.Row
    return con


def _hhmm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _mins(hhmm):
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


def works(clinician, day):
    return DAYS[day.weekday()] in clinician["days"]


def slot_times(practice, day):
    """Slot start times ('HH:MM') on `day` from the opening hours, skipping lunch.
    [] when closed: that weekday, a bank holiday, or one of the practice's own closures."""
    if practice.closed_on(day):
        return []
    hours = practice.hours(DAYS[day.weekday()])
    if not hours:
        return []
    open_, close, lunch = hours
    out = []
    for m in range(open_, close - practice.slot + 1, practice.slot):
        if lunch and m < lunch[1] and m + practice.slot > lunch[0]:
            continue
        out.append(_hhmm(m))
    return out


def open_days(practice, start, n=None):
    n = n or int(practice.data.get("diary", {}).get("working_days", 5))
    days, d = [], start
    while len(days) < n and d < start + dt.timedelta(days=60):
        if slot_times(practice, d) and any(works(c, d) for c in practice.clinicians):
            days.append(d)
        d += dt.timedelta(days=1)
    return days


SCHEMA = """
DROP TABLE IF EXISTS slots; DROP TABLE IF EXISTS appointments; DROP TABLE IF EXISTS clinicians;
DROP TABLE IF EXISTS handovers;
CREATE TABLE clinicians (id INTEGER PRIMARY KEY, name TEXT UNIQUE, role TEXT);
CREATE TABLE appointments (id INTEGER PRIMARY KEY, patient TEXT, phone TEXT, service TEXT,
                           clinician_id INTEGER, start TEXT, minutes INTEGER,
                           status TEXT DEFAULT 'booked', booked_by_ai INTEGER DEFAULT 0);
CREATE TABLE slots (id INTEGER PRIMARY KEY, clinician_id INTEGER, start TEXT, appointment_id INTEGER,
                    UNIQUE (clinician_id, start));
CREATE TABLE handovers (id INTEGER PRIMARY KEY, created TEXT, caller TEXT, phone TEXT, summary TEXT);
"""


def reset(practice, today=None):
    """(Re)build this practice's diary: open days from `today`, part already taken, plus the demo patient."""
    today = today or clock.today()
    settings = practice.data.get("diary", {})
    rng = random.Random(settings.get("seed", 7))
    share = float(settings.get("prebooked_share", 0.45))
    days = open_days(practice, today)
    con = connect(practice)
    try:
        with con:
            con.executescript(SCHEMA)
            con.executemany("INSERT INTO clinicians (name, role) VALUES (?, ?)",
                            [(c["name"], c["role"]) for c in practice.clinicians])
            for cid, c in enumerate(practice.clinicians, start=1):
                for day in days:
                    if works(c, day):
                        con.executemany("INSERT INTO slots (clinician_id, start) VALUES (?, ?)",
                                        [(cid, f"{day.isoformat()} {t}") for t in slot_times(practice, day)])
            _seed_demo_patient(con, practice, days)
            free = con.execute("SELECT id, clinician_id, start FROM slots WHERE appointment_id IS NULL "
                               "ORDER BY id").fetchall()
            for s in free:
                if rng.random() < share:
                    cur = con.execute("INSERT INTO appointments (patient, clinician_id, start, minutes) "
                                      "VALUES (?, ?, ?, ?)", (TAKEN, s["clinician_id"], s["start"], practice.slot))
                    con.execute("UPDATE slots SET appointment_id=? WHERE id=?", (cur.lastrowid, s["id"]))
    finally:
        con.close()


def _seed_demo_patient(con, practice, days):
    dp = practice.data["demo_patient"]
    service = practice.service(dp["service"])
    idx = min(int(dp.get("day_index", 1)), len(days) - 1)
    for day, (cid, c) in ((d, x) for d in days[idx:] + days[:idx]          # first day a matching
                          for x in enumerate(practice.clinicians, start=1)):  # clinician works
        if c["role"] == service["role"] and works(c, day):
            start = f"{day.isoformat()} {dp.get('time', '10:00')}"
            starts = _run(practice, start, service["minutes"])
            got = con.execute(f"SELECT COUNT(*) FROM slots WHERE clinician_id=? AND start IN "
                              f"({','.join('?' * len(starts))})", [cid, *starts]).fetchone()[0]
            if got == len(starts):
                cur = con.execute("INSERT INTO appointments (patient, phone, service, clinician_id, start, minutes) "
                                  "VALUES (?, ?, ?, ?, ?, ?)", (dp["name"], norm_phone(dp["phone"]),
                                                                service["name"], cid, start, service["minutes"]))
                con.execute(f"UPDATE slots SET appointment_id=? WHERE clinician_id=? AND start IN "
                            f"({','.join('?' * len(starts))})", [cur.lastrowid, cid, *starts])
                return


def ensure(practice, today=None):
    """Create the diary if missing; rebuild it when its days have passed or the practice file changed."""
    today = today or clock.today()
    if os.path.exists(practice.db_path):
        con = connect(practice)
        try:
            last = con.execute("SELECT MAX(start) FROM slots").fetchone()[0]
            days = [dt.date.fromisoformat(r[0]) for r in con.execute("SELECT DISTINCT substr(start,1,10) FROM slots")]
            names = [r[0] for r in con.execute("SELECT name FROM clinicians ORDER BY id")]
            con.execute("SELECT 1 FROM appointments LIMIT 1")
        except sqlite3.Error:
            last, names, days = None, [], []
        finally:
            con.close()
        if (last and last[:10] >= today.isoformat() and names == [c["name"] for c in practice.clinicians]
                and not any(practice.closed_on(d) for d in days)):      # built before a closure was known
            return
    reset(practice, today)


# ---------- helpers ----------
def spoken(start):
    """'2026-12-18 09:30' -> 'Friday 18 December at 9:30am'."""
    d = dt.datetime.strptime(start, "%Y-%m-%d %H:%M")
    h = d.hour % 12 or 12
    return f"{d:%A} {d.day} {d:%B} at {h}:{d:%M}{'am' if d.hour < 12 else 'pm'}"


def norm_phone(phone):
    digits = re.sub(r"\D", "", str(phone or ""))
    if digits.startswith("44") and len(digits) == 12:
        digits = "0" + digits[2:]
    return digits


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


def _future(start, now):
    if start <= now.strftime("%Y-%m-%d %H:%M"):
        raise DiaryError("That time has already passed.")


def _run(practice, start, minutes):
    """Slot starts covered by an appointment of `minutes` beginning at `start`."""
    day, t = start[:10], _mins(start[11:16])
    return [f"{day} {_hhmm(t + i * practice.slot)}" for i in range(max(1, minutes // practice.slot))]


def _service(practice, name):
    s = practice.service(name)
    if not s:
        raise DiaryError(f"Unknown service '{name}'. Services: {', '.join(x['name'] for x in practice.services)}.")
    return s


_TITLE = re.compile(r"\b(dr|doctor|mr|mrs|ms|miss|mx)\b\.?", re.I)


def _words(text):
    return re.findall(r"[a-z]+", _TITLE.sub(" ", str(text or "").lower()))


def _close(a, b):
    """Same word, or nearly (speech recognition: 'Jayne' for 'Jane', 'Morten' for 'Morton')."""
    return a == b or (len(a) >= 4 and len(b) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8)


def match_clinician(names, text):
    """The one clinician `text` names, matched loosely: full, partial or misheard ('Jayne Morten',
    'Dr Morton', 'Jane' -> 'Dr Jane Morton'). None if no name, or two fit equally well."""
    said = _words(text)
    scores = {n: sum(any(_close(w, x) for x in said) for w in _words(n)) for n in names}
    best = max(scores.values(), default=0)
    top = [n for n, sc in scores.items() if sc == best]
    return top[0] if best and len(top) == 1 else None


def _clinician(con, name, role=None):
    q = _TITLE.sub("", str(name or "").lower()).strip()
    rows = con.execute("SELECT * FROM clinicians ORDER BY id").fetchall()
    hits = [r for r in rows if q and q == r["role"]]
    if not hits:
        found = match_clinician([r["name"] for r in rows], name)
        hits = [r for r in rows if r["name"] == found]
    if len(hits) != 1:
        raise DiaryError(f"Unknown clinician '{name}'. The clinicians are: "
                         f"{', '.join(r['name'] + ' (' + r['role'] + ')' for r in rows)}.")
    if role and hits[0]["role"] != role:
        raise DiaryError(f"{hits[0]['name']} is a {hits[0]['role']}; that service needs a {role}.")
    return hits[0]


def _names_match(a, b):
    return bool(set(re.findall(r"[a-z]+", str(a).lower())) & set(re.findall(r"[a-z]+", str(b).lower())))


def diary_range(con):
    lo, hi = con.execute("SELECT MIN(start), MAX(start) FROM slots").fetchone()
    return lo[:10], hi[:10]


def _take(con, practice, appointment_id, cid, start, minutes):
    """Attach the slots for this appointment, all or nothing. Call inside `with con:` (rolls back on error)."""
    starts = _run(practice, start, minutes)
    cur = con.execute(f"UPDATE slots SET appointment_id=? WHERE clinician_id=? AND appointment_id IS NULL "
                      f"AND start IN ({','.join('?' * len(starts))})", [appointment_id, cid, *starts])
    if cur.rowcount != len(starts):
        raise DiaryError("That time isn't free for the full appointment length. Check availability first.")


# ---------- tools the model can call ----------
def check_availability(practice, service, date=None, clinician=None, part_of_day=None, now=None, limit=5):
    """Start times where the whole service fits with one clinician of the right role, earliest first."""
    now = now or clock.now()
    s = _service(practice, service)
    if date and _date(date) < now.date():
        day, same = _date(date), _same_weekday(practice, _date(date), now)
        return _next_free(practice, service, clinician, now, limit,
                          f"{day.isoformat()} has already passed (today is {now:%A} {now.day} {now:%B %Y})."
                          + (f" The coming {same:%A} is {same.isoformat()}: its free times are in next_free_slots."
                             if same else ""), after=same, only_day=same, part_of_day=part_of_day)
    if date and practice.closed_on(_date(date)):
        day = _date(date)
        return _next_free(practice, service, clinician, now, limit,
                          f"The practice is closed on {day:%A} {day.day} {day:%B}: {practice.closed_on(day)}.",
                          after=day)
    con = connect(practice)
    try:
        lo, hi = diary_range(con)
        if date:
            d = _date(date).isoformat()
            if not lo <= d <= hi:
                same = _same_weekday(practice, _date(date), now)
                return _next_free(practice, service, clinician, now, limit,
                                  f"The diary is only open from {lo} to {hi}."
                                  + (f" The coming {same:%A} is {same.isoformat()}: its free times are in "
                                     "next_free_slots." if same else ""), after=same, only_day=same,
                                  part_of_day=part_of_day)
        cids = ([_clinician(con, clinician, s["role"])["id"]] if clinician else
                [r["id"] for r in con.execute("SELECT id FROM clinicians WHERE role=?", (s["role"],))])
        names = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM clinicians")}
        free = {(r["clinician_id"], r["start"]) for r in con.execute(
            f"SELECT clinician_id, start FROM slots WHERE appointment_id IS NULL AND start > ? "
            f"AND clinician_id IN ({','.join('?' * len(cids))})", [now.strftime("%Y-%m-%d %H:%M"), *cids])}
    finally:
        con.close()
    gap = max(30, s["minutes"])               # spread the options instead of 9:00, 9:15, 9:30...
    picked, last = [], {}
    for cid, start in sorted(free, key=lambda x: (x[1], x[0])):
        if date and start[:10] != d:
            continue
        if part_of_day == "morning" and start[11:] >= "12:00" or part_of_day == "afternoon" and start[11:] < "12:00":
            continue
        if not all((cid, x) in free for x in _run(practice, start, s["minutes"])):
            continue
        prev = last.get((cid, start[:10]))
        if prev is not None and _mins(start[11:]) - prev < gap:
            continue
        last[(cid, start[:10])] = _mins(start[11:])
        picked.append({"date": start[:10], "time": start[11:], "clinician": names[cid], "spoken": spoken(start)})
        if len(picked) >= limit:
            break
    if not picked:
        if date or part_of_day in ("morning", "afternoon"):
            return _next_free(practice, service, clinician, now, limit, "Nothing is free then.",
                              after=_date(date) if date else None)
        return {"service": s["name"], "free_slots": [], "note": "No free times match that request."}
    return {"service": s["name"], "minutes": s["minutes"], "free_slots": picked}


def _open_days(practice, now):
    """Diary days that still have slots after `now`, in order."""
    con = connect(practice)
    try:
        return [dt.date.fromisoformat(r[0]) for r in con.execute(
            "SELECT DISTINCT substr(start,1,10) FROM slots WHERE start > ? ORDER BY 1",
            (now.strftime("%Y-%m-%d %H:%M"),))]
    finally:
        con.close()


def _same_weekday(practice, day, now):
    """The first open diary day, from today, with the same weekday as `day` (a misread date), or None."""
    return next((d for d in _open_days(practice, now) if d.weekday() == day.weekday()), None)


def _next_free(practice, service, clinician, now, limit, why, after=None, only_day=None, part_of_day=None):
    """No match for that day/time: say so, and give the next free times instead of a dead end.
    after: start looking on this day (the caller asked about it), not today; falls back to the earliest.
    only_day: the free times on just this day (a misread date mapped to the coming same weekday)."""
    nxt = {"free_slots": []}
    if only_day:
        nxt = check_availability(practice, service, only_day.isoformat(), clinician=clinician, now=now, limit=limit,
                                 part_of_day=part_of_day)
        nxt.setdefault("free_slots", [])
        if not nxt["free_slots"] and part_of_day:
            nxt = check_availability(practice, service, only_day.isoformat(), clinician=clinician, now=now,
                                     limit=limit)
            nxt.setdefault("free_slots", [])
    if not nxt["free_slots"] and after:
        for d in _open_days(practice, now):
            if d > after:
                nxt = check_availability(practice, service, d.isoformat(), clinician=clinician, now=now, limit=limit)
                nxt.setdefault("free_slots", [])
                if nxt["free_slots"]:
                    break
    if not nxt["free_slots"]:
        nxt = check_availability(practice, service, clinician=clinician, now=now, limit=limit)
    return {"service": nxt.get("service"), "free_slots": [], "next_free_slots": nxt["free_slots"],
            "note": why + (" The next free times are in next_free_slots: offer those." if nxt["free_slots"]
                           else " There are no free times for this service in the diary.")}


def book_appointment(practice, patient_name, phone, service, clinician, date, time, additional=False, now=None):
    """additional: True only for a genuine extra appointment; otherwise an existing booking must be moved."""
    now = now or clock.now()
    name = " ".join(str(patient_name or "").split())[:60]
    digits = norm_phone(phone)
    if len(name) < 2:
        raise DiaryError("I need the patient's full name.")
    if not 10 <= len(digits) <= 11:
        raise DiaryError("That phone number doesn't look right; UK numbers have 10 or 11 digits.")
    s = _service(practice, service)
    start = f"{_date(date).isoformat()} {_time(time)}"
    _future(start, now)
    if not additional:
        existing = find_appointments(practice, name, digits, now=now)["appointments"]
        if existing:
            e = existing[0]
            raise DiaryError(f"This caller already has an appointment on {e['spoken']} (appointment_id "
                             f"{e['appointment_id']}). To change it use move_appointment; only if they want an "
                             "extra appointment, call book_appointment again with additional=true.")
    con = connect(practice)
    try:
        c = _clinician(con, clinician, s["role"])
        with con:
            cur = con.execute("INSERT INTO appointments (patient, phone, service, clinician_id, start, minutes, "
                              "booked_by_ai) VALUES (?, ?, ?, ?, ?, ?, 1)",
                              (name, digits, s["name"], c["id"], start, s["minutes"]))
            _take(con, practice, cur.lastrowid, c["id"], start, s["minutes"])
    finally:
        con.close()
    return {"booked": True, "appointment_id": cur.lastrowid, "patient": name, "service": s["name"],
            "clinician": c["name"], "when": spoken(start), "minutes": s["minutes"]}


def find_appointments(practice, patient_name, phone, now=None):
    """Upcoming appointments for this caller. Name AND phone must match (no other patients' details)."""
    now = now or clock.now()
    con = connect(practice)
    rows = con.execute("SELECT a.*, c.name AS clinician FROM appointments a JOIN clinicians c ON c.id = a.clinician_id "
                       "WHERE a.status='booked' AND a.phone = ? AND a.start > ? ORDER BY a.start",
                       (norm_phone(phone), now.strftime("%Y-%m-%d %H:%M"))).fetchall()
    con.close()
    mine = [r for r in rows if _names_match(r["patient"], patient_name)]
    if not mine:
        return {"appointments": [], "note": "No upcoming appointment found for that name and phone number."}
    return {"appointments": [{"appointment_id": r["id"], "service": r["service"], "clinician": r["clinician"],
                              "date": r["start"][:10], "time": r["start"][11:], "spoken": spoken(r["start"])}
                             for r in mine]}


def _owned(con, appointment_id, phone):
    row = con.execute("SELECT * FROM appointments WHERE id = ?", (appointment_id,)).fetchone()
    if (not row or row["status"] != "booked" or row["patient"] == TAKEN or not row["phone"]
            or row["phone"] != norm_phone(phone)):
        raise DiaryError("I can't find that appointment for this caller. Look it up with find_appointments first.")
    return row


def cancel_appointment(practice, appointment_id, phone):
    con = connect(practice)
    try:
        row = _owned(con, appointment_id, phone)
        with con:
            con.execute("UPDATE slots SET appointment_id=NULL WHERE appointment_id=?", (row["id"],))
            con.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (row["id"],))
    finally:
        con.close()
    return {"cancelled": True, "was": spoken(row["start"])}


def move_appointment(practice, appointment_id, phone, new_date, new_time, clinician=None, now=None):
    """Same service and length; the old slots are freed and the new ones taken together, or nothing changes."""
    now = now or clock.now()
    start = f"{_date(new_date).isoformat()} {_time(new_time)}"
    _future(start, now)
    con = connect(practice)
    try:
        row = _owned(con, appointment_id, phone)
        s = practice.service(row["service"])
        role = s["role"] if s else None
        cid = _clinician(con, clinician, role)["id"] if clinician else row["clinician_id"]
        with con:
            con.execute("UPDATE slots SET appointment_id=NULL WHERE appointment_id=?", (row["id"],))
            try:
                _take(con, practice, row["id"], cid, start, row["minutes"])
            except DiaryError:
                who = con.execute("SELECT name FROM clinicians WHERE id=?", (cid,)).fetchone()[0]
                raise DiaryError(f"That time isn't free with {who}. If the free time is with another "
                                 "clinician, pass that clinician to move_appointment.")
            con.execute("UPDATE appointments SET start=?, clinician_id=?, booked_by_ai=1 WHERE id=?",
                        (start, cid, row["id"]))
        name = con.execute("SELECT name FROM clinicians WHERE id=?", (cid,)).fetchone()[0]
    finally:
        con.close()
    return {"moved": True, "appointment_id": row["id"], "from": spoken(row["start"]), "to": spoken(start),
            "clinician": name}


def hand_over_to_reception(practice, summary, caller_name="", phone=""):
    con = connect(practice)
    with con:
        con.execute("INSERT INTO handovers (created, caller, phone, summary) VALUES (?, ?, ?, ?)",
                    (clock.now().strftime("%Y-%m-%d %H:%M"), str(caller_name or "")[:60],
                     norm_phone(phone), str(summary or "")[:300]))
    con.close()
    return {"handed_over": True, "note": "The reception team will call the patient back during opening hours."}


# ---------- read-only views for the page ----------
def snapshot(practice, now=None):
    """(free slots per day per clinician, patient appointments, handover notes) for the sidebar.
    Slots that have already started (UK time) are never counted as free."""
    now = (now or clock.now()).strftime("%Y-%m-%d %H:%M")
    con = connect(practice)
    free = con.execute("SELECT substr(s.start,1,10) AS day, c.name AS clinician, "
                       "SUM(s.appointment_id IS NULL AND s.start > ?) AS free "
                       "FROM slots s JOIN clinicians c ON c.id=s.clinician_id "
                       "GROUP BY day, c.id ORDER BY day, c.id", (now,)).fetchall()
    booked = con.execute("SELECT a.start, c.name AS clinician, a.patient, a.service FROM appointments a "
                         "JOIN clinicians c ON c.id=a.clinician_id WHERE a.status='booked' AND a.patient != ? "
                         "ORDER BY a.start", (TAKEN,)).fetchall()
    notes = con.execute("SELECT created, caller, summary FROM handovers ORDER BY id DESC").fetchall()
    con.close()
    return [dict(r) for r in free], [dict(r) for r in booked], [dict(r) for r in notes]


def clock_time(hhmm):
    """'09:00' -> '9:00'."""
    return f"{int(hhmm[:2])}:{hhmm[3:5]}"


def day_label(day):
    """date -> 'Tue 29 Dec'."""
    return f"{day:%a} {day.day} {day:%b}"


def next_free_text(slots):
    """[('2026-12-29', '09:00'), ...] -> 'Tue 29 Dec, 9:00 · 9:30 · 10:00' (days separated by ' · ')."""
    parts, last_day = [], None
    for d, t in slots:
        if d != last_day:
            parts.append(f"{day_label(dt.date.fromisoformat(d))}, {clock_time(t)}")
            last_day = d
        else:
            parts.append(clock_time(t))
    return " · ".join(parts)


def overview(practice, now=None, n_next=3):
    """Everything the sidebar shows, in plain terms (no slot counts). Times that have started are left out.
    clinicians: [{name, role ('Dentist'/'Hygienist'), next: [(date, time)], status: free|full|off}]
    closed:     [(date, reason)] whole-day closures inside the diary's dates
    booked:     [{id, start, when, service, clinician, role, patient}] (demo patient + booked by the assistant)
    week:       [{day, label, closed, cells: {clinician name: 'Free'|'Busy'|'Off'}}]"""
    now_s = (now or clock.now()).strftime("%Y-%m-%d %H:%M")
    con = connect(practice)
    try:
        rows = con.execute("SELECT c.name, s.start, s.appointment_id FROM slots s JOIN clinicians c "
                           "ON c.id = s.clinician_id ORDER BY s.start, c.id").fetchall()
        booked = con.execute("SELECT a.id, a.start, a.service, c.name AS clinician, c.role, a.patient "
                             "FROM appointments a JOIN clinicians c ON c.id = a.clinician_id "
                             "WHERE a.status = 'booked' AND a.patient != ? ORDER BY a.start", (TAKEN,)).fetchall()
    finally:
        con.close()
    names = [c["name"] for c in practice.clinicians]
    days = sorted({r["start"][:10] for r in rows})
    free = {n: [] for n in names}
    works_on = {n: set() for n in names}
    free_on = {n: set() for n in names}
    for r in rows:
        works_on[r["name"]].add(r["start"][:10])
        if r["appointment_id"] is None and r["start"] > now_s:
            free[r["name"]].append((r["start"][:10], r["start"][11:16]))
            free_on[r["name"]].add(r["start"][:10])
    clinicians = []
    for c in practice.clinicians:
        n = c["name"]
        upcoming = [d for d in works_on[n] if d >= now_s[:10]]
        status = "free" if free[n] else ("full" if upcoming else "off")
        clinicians.append({"name": n, "role": c["role"].capitalize(), "next": free[n][:n_next], "status": status})
    closed = []
    if days:
        d, last = dt.date.fromisoformat(now_s[:10]), dt.date.fromisoformat(days[-1])
        while d <= last:
            if practice.closed_on(d):
                closed.append((d, practice.closed_on(d)))
            d += dt.timedelta(days=1)
    closed_days = {d.isoformat(): why for d, why in closed}
    week = []
    for d in sorted(set(days) | set(closed_days)):
        if d < now_s[:10]:
            continue
        cells = {n: ("Free" if d in free_on[n] else "Busy" if d in works_on[n] else "Off") for n in names}
        week.append({"day": d, "label": day_label(dt.date.fromisoformat(d)), "closed": closed_days.get(d),
                     "cells": cells})
    return {"clinicians": clinicians, "closed": closed,
            "booked": [{**dict(b), "when": f"{day_label(dt.date.fromisoformat(b['start'][:10]))}, "
                                         f"{clock_time(b['start'][11:16])}"} for b in booked],
            "week": week}

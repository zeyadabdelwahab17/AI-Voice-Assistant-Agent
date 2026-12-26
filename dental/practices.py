"""Practice settings: one YAML file per practice in dental/practices/. No practice details live in code.

A file is checked on load, so a typo fails loudly at startup instead of mid-call.
"""
import datetime as dt
import json
import os
import re
from dataclasses import dataclass, field

import yaml

import config
from dental import clock

HERE = os.path.dirname(os.path.abspath(__file__))
PRACTICES_DIR = os.path.join(HERE, "practices")
DATA_DIR = config.get("DENTAL_DATA_DIR", os.path.join(HERE, "data"))   # diaries + call log (gitignored)
BANK_HOLIDAYS_PATH = os.path.join(HERE, "bank_holidays.json")          # from gov.uk, saved in the repo
_BANK_HOLIDAYS = {}


def bank_holidays():
    """{date: name} for England and Wales, from dental/bank_holidays.json (never fetched live)."""
    if not _BANK_HOLIDAYS:
        with open(BANK_HOLIDAYS_PATH, encoding="utf-8") as f:
            for e in json.load(f)["events"]:
                name = e["title"] + (f" ({e['notes'].lower()})" if e.get("notes") else "")
                _BANK_HOLIDAYS[dt.date.fromisoformat(e["date"])] = name
    return _BANK_HOLIDAYS
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = dict(zip(DAYS, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")))
REQUIRED = ("id", "name", "address", "phone", "slot_minutes", "opening_hours", "clinicians", "services",
            "policies", "faqs", "demo_patient")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class PracticeError(Exception):
    pass


def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


@dataclass
class Practice:
    data: dict
    source: str = ""
    db_path: str = field(init=False)

    def __post_init__(self):
        self.db_path = os.path.join(DATA_DIR, f"{self.id}.db")

    # short accessors
    id = property(lambda self: self.data["id"])
    name = property(lambda self: self.data["name"])
    slot = property(lambda self: int(self.data["slot_minutes"]))
    clinicians = property(lambda self: self.data["clinicians"])
    services = property(lambda self: self.data["services"])

    def hours(self, day_key):
        """(open, close, lunch or None) in minutes, or None when closed that day."""
        h = self.data["opening_hours"].get(day_key)
        if not h or h == "closed":
            return None
        lunch = self.data.get("lunch")
        return _minutes(h[0]), _minutes(h[1]), (tuple(map(_minutes, lunch)) if lunch else None)

    def closed_on(self, day):
        """Why the practice is closed all day on `day` (a bank holiday or its own closure), or None."""
        own = {str(c["date"]): c.get("reason") or "closed" for c in self.data.get("closures") or []}
        if day.isoformat() in own:
            return own[day.isoformat()]
        if self.data.get("bank_holidays", "england-and-wales") and day in bank_holidays():
            return bank_holidays()[day] + ", bank holiday"
        return None

    def closures_ahead(self, today, days=45):
        """[(date, reason)] for whole-day closures from `today` on (bank holidays + its own)."""
        out = []
        for i in range(days):
            d = today + dt.timedelta(days=i)
            why = self.closed_on(d)
            if why:
                out.append((d, why))
        return out

    def service(self, name):
        """Match a service by name, case-insensitive ('check up' == 'Check-up'). None if unknown."""
        key = re.sub(r"[^a-z]", "", str(name or "").lower())
        for s in self.services:
            if re.sub(r"[^a-z]", "", s["name"].lower()) == key:
                return s
        return None

    def facts(self, today=None):
        """Plain-text fact sheet for the prompt: the ONLY practice information the model may use."""
        d = self.data
        today = today or clock.today()
        hours = "; ".join(
            f"{DAY_NAMES[k]} {v[0]}-{v[1]}" if isinstance(v, list) else f"{DAY_NAMES[k]} closed"
            for k, v in d["opening_hours"].items())
        if d.get("lunch"):
            hours += f" (closed for lunch {d['lunch'][0]}-{d['lunch'][1]})"
        clinicians = "; ".join(f"{c['name']} ({c['role']}, works {', '.join(DAY_NAMES[x] for x in c['days'])})"
                               for c in d["clinicians"])
        bands = {b["band"]: b for b in (d.get("nhs_charges") or {}).get("bands", [])}

        def price(s):
            out = f", private {s['price']}" if s.get("price") else ", private price not listed"
            if s.get("nhs_band"):
                out += f", or on the NHS: {s['nhs_band']} {bands[s['nhs_band']]['price']}"
            return out
        services = "; ".join(f"{s['name']}: {s['minutes']} min with a {s['role']}{price(s)}" for s in d["services"])
        lines = [f"Practice: {d['name']}", f"Address: {d['address']}", f"Phone: {d['phone']}",
                 f"Opening hours: {hours}", f"Clinicians: {clinicians}", f"Services: {services}"]
        if d.get("price_notes"):
            lines.append(f"Price notes: {d['price_notes']}")
        if bands:
            nhs = d["nhs_charges"]
            lines.append("Official NHS dental charges in England from " + str(nhs.get("applies_from", "")) + ": "
                         + "; ".join(f"{b['band']} {b['price']} ({b['covers']})" for b in bands.values())
                         + (f". {nhs['note']}" if nhs.get("note") else ""))
        ahead = self.closures_ahead(today)
        lines.append("Closed all day on England and Wales bank holidays" + (
            ". Coming up: " + "; ".join(f"{x:%A} {x.day} {x:%B %Y}: {why}" for x, why in ahead) if ahead else ""))
        lines += [f"Policy - {k.replace('_', ' ')}: {v}" for k, v in d["policies"].items()]
        lines += [f"FAQ - {f['q']} -> {f['a']}" for f in d["faqs"]]
        return "\n".join(lines)

    def prices(self):
        """Every £ amount written anywhere in the file (the only amounts the assistant may say)."""
        return set(_amounts(" ".join(_strings(self.data))))


def _strings(value):
    """Every string and number inside a parsed YAML value."""
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [str(value)]


def _amounts(text):
    """'£28', '£ 95.00', '95 pounds' -> {'28', '95'} (pence kept when not .00)."""
    found = re.findall(r"£\s?(\d+(?:\.\d{1,2})?)|(\d+(?:\.\d{1,2})?)\s*pounds?\b", str(text), re.I)
    out = []
    for a, b in found:
        v = a or b
        out.append(v[:-3] if v.endswith(".00") else v)
    return out


def validate(d, source=""):
    where = f"{os.path.basename(source)}: " if source else ""
    missing = [k for k in REQUIRED if k not in d]
    if missing:
        raise PracticeError(f"{where}missing {', '.join(missing)}")
    if not re.fullmatch(r"[a-z0-9_-]+", str(d["id"])):
        raise PracticeError(f"{where}id must be lowercase letters, digits, - or _")
    slot = d["slot_minutes"]
    if slot not in (10, 15, 20, 30):
        raise PracticeError(f"{where}slot_minutes must be 10, 15, 20 or 30")
    for k, v in d["opening_hours"].items():
        if k not in DAYS:
            raise PracticeError(f"{where}unknown day '{k}' (use {', '.join(DAYS)})")
        if v != "closed" and not (isinstance(v, list) and len(v) == 2 and all(_HHMM.match(str(t)) for t in v)
                                  and _minutes(v[0]) < _minutes(v[1])):
            raise PracticeError(f"{where}opening_hours.{k} must be [\"HH:MM\", \"HH:MM\"] or closed")
    if d.get("lunch") is not None and not (len(d["lunch"]) == 2 and all(_HHMM.match(str(t)) for t in d["lunch"])):
        raise PracticeError(f"{where}lunch must be [\"HH:MM\", \"HH:MM\"]")
    roles = set()
    for c in d["clinicians"]:
        if not {"name", "role", "days"} <= set(c) or not set(c["days"]) <= set(DAYS):
            raise PracticeError(f"{where}each clinician needs name, role and days ({', '.join(DAYS)})")
        roles.add(c["role"])
    for s in d["services"]:
        if not {"name", "minutes", "role"} <= set(s):
            raise PracticeError(f"{where}each service needs name, minutes and role")
        if s["minutes"] % slot:
            raise PracticeError(f"{where}service '{s['name']}' minutes must be a multiple of slot_minutes ({slot})")
        if s["role"] not in roles:
            raise PracticeError(f"{where}service '{s['name']}' needs a {s['role']}, but no clinician has that role")
    nhs = d.get("nhs_charges")
    bands = set()
    if nhs is not None:
        for b in nhs.get("bands") or []:
            if not {"band", "price", "covers"} <= set(b):
                raise PracticeError(f"{where}each nhs_charges band needs band, price and covers")
            bands.add(b["band"])
    for s in d["services"]:
        if s.get("nhs_band") and s["nhs_band"] not in bands:
            raise PracticeError(f"{where}service '{s['name']}' has nhs_band '{s['nhs_band']}', "
                                "which isn't in nhs_charges.bands")
    for c in d.get("closures") or []:
        try:
            dt.date.fromisoformat(str(c["date"]))
        except (KeyError, TypeError, ValueError):
            raise PracticeError(f"{where}each closure needs a date as \"YYYY-MM-DD\" and a reason")
    dp = d["demo_patient"]
    if not {"name", "phone", "service"} <= set(dp):
        raise PracticeError(f"{where}demo_patient needs name, phone and service")
    return d


def load(path):
    with open(path, encoding="utf-8") as f:
        return Practice(validate(yaml.safe_load(f) or {}, path), path)


def load_all(folder=None):
    """{id: Practice}, sorted by file name. Raises PracticeError on a bad file or a duplicate id."""
    folder = folder or PRACTICES_DIR
    out = {}
    for fn in sorted(os.listdir(folder)):
        if fn.endswith((".yaml", ".yml")) and not fn.startswith("_"):
            p = load(os.path.join(folder, fn))
            if p.id in out:
                raise PracticeError(f"{fn}: duplicate id '{p.id}'")
            out[p.id] = p
    if not out:
        raise PracticeError(f"No practice files in {folder}")
    return out

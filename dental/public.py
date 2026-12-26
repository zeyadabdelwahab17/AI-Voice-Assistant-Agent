"""Public mode for an online copy of the dental demo. Off unless the setting DENTAL_PUBLIC is "1".

Settings (Streamlit secrets -> environment -> default), read each time so they can change without code:
  DENTAL_PUBLIC                  "1" turns public mode on. Locally it's off: no caps, nothing changes.
  DENTAL_PUBLIC_DAILY_REQUESTS   Groq requests a day for the whole public app (all visitors), default 30.
                                 Whisper and every chat request count; emergency lines need none.
  DENTAL_PUBLIC_TURNS            caller turns per visitor (browser session), default 6.

In public mode each visitor gets their own diary copies and an in-memory call log (never written to
disk), so one visitor never sees another's calls or bookings.
"""
import datetime as dt
import os
import shutil
import tempfile
import threading
import time

import config
from dental import diary
from dental.practices import HERE, Practice

RESTING = ("The demo is resting until tomorrow: today's free allowance of AI requests is used up. "
           "The video shows it working.")
NOTICE = ("This is a demo with fictional practices. Please don't give your real name or phone number. "
          "Calls aren't saved and are cleared when you close the page.")
VISIT_DONE = ("That's the end of the demo for this visit ({n} caller turns). "
              "The video shows a full call, and the Checks page shows the saved test runs.")
SAVED_RUNS = (("First live run", os.path.join(HERE, "first_live_run.json")),
              ("Rerun of the 4 that failed, after the fixes", os.path.join(HERE, "rerun_live.json")))
VISIT_PREFIX = "dental-visit-"
VISIT_MAX_AGE = 6 * 3600          # seconds; older visitor diaries are deleted


def enabled():
    return str(config.get("DENTAL_PUBLIC", "0")).strip().lower() in ("1", "true", "yes", "on")


def _int(name, default):
    try:
        return max(0, int(str(config.get(name, default)).strip()))
    except ValueError:
        return int(default)


def daily_limit():
    return _int("DENTAL_PUBLIC_DAILY_REQUESTS", "30")


def turn_limit():
    return _int("DENTAL_PUBLIC_TURNS", "6")


class DailyRequests:
    """Groq requests used today by all visitors (in memory: resets at UTC midnight and on reboot)."""

    def __init__(self, today=lambda: dt.datetime.now(dt.timezone.utc).date()):
        self._today, self._lock, self._day, self.used = today, threading.Lock(), None, 0

    def _roll(self):
        if self._today() != self._day:
            self._day, self.used = self._today(), 0

    def take(self, limit):
        with self._lock:
            self._roll()
            if self.used >= limit:
                return False
            self.used += 1
            return True

    def remaining(self, limit):
        with self._lock:
            self._roll()
            return max(0, limit - self.used)


class Budget:
    """What the agent and the page use: take() before each Groq request; False means stop."""
    message = RESTING

    def __init__(self, counter, limit):
        self.counter, self.limit = counter, limit

    def take(self):
        return self.counter.take(self.limit)

    def remaining(self):
        return self.counter.remaining(self.limit)


def sweep(base=None, now=None):
    """Delete visitor diary folders older than VISIT_MAX_AGE."""
    base, now = base or tempfile.gettempdir(), now or time.time()
    try:
        names = os.listdir(base)
    except OSError:
        return
    for name in names:
        path = os.path.join(base, name)
        if name.startswith(VISIT_PREFIX) and os.path.isdir(path):
            try:
                if now - os.path.getmtime(path) > VISIT_MAX_AGE:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                pass


def visitor_practices(all_practices, store):
    """Copies of the practices whose diaries live in this visitor's own temp folder.
    `store` is the visitor's session state (a dict-like); the copies are kept in it."""
    if store.get("visit_practices") is None:
        sweep()
        folder = tempfile.mkdtemp(prefix=VISIT_PREFIX)
        copies = {}
        for pid, p in all_practices.items():
            c = Practice(p.data, p.source)
            c.db_path = os.path.join(folder, f"{pid}.db")
            diary.reset(c)
            copies[pid] = c
        store["visit_practices"] = copies
    return store["visit_practices"]

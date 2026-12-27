"""Call log: every call to the receptionist, saved locally as JSON lines (dental/data/calls.jsonl).

One line per event, appended as it happens, so a call that is cut off mid-way is still logged:
  {"call", "ts", "practice", "practice_name", "kind": "start" | "turn" | "error", ...}
Calls are rebuilt from the lines when the log is read; a damaged line is skipped, never fatal.
The file holds callers' names and numbers: it stays on this machine (gitignored). No keys are logged.
"""
import datetime as dt
import json
import os
import threading
import uuid

from dental import clock, practices

_lock = threading.Lock()
MAX_TEXT = 1000

BOOKED, MOVED, CANCELLED, HANDED, FAILED, ANSWERED = (
    "Booked", "Moved", "Cancelled", "Handed to reception", "Failed", "Answered (no booking)")
_OUTCOME_OF_TOOL = {"book_appointment": BOOKED, "move_appointment": MOVED, "cancel_appointment": CANCELLED,
                    "hand_over_to_reception": HANDED, "price_guard": HANDED}
OUTCOMES = (BOOKED, MOVED, CANCELLED, HANDED, FAILED, ANSWERED)


def default_path():
    return os.path.join(practices.DATA_DIR, "calls.jsonl")


def new_id():
    return uuid.uuid4().hex[:12]


def _clip(text):
    return str(text if text is not None else "")[:MAX_TEXT]


def _write(event, path=None, now=None):
    """path: a file, or a list (public mode: the visitor's in-memory log, never written to disk)."""
    event = {"ts": (now or clock.now()).isoformat(timespec="seconds"), **event}
    if isinstance(path, list):
        path.append(json.loads(json.dumps(event, ensure_ascii=False)))
        return
    path = path or default_path()
    line = json.dumps(event, ensure_ascii=False)
    with _lock:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def start(call_id, practice, greeting, path=None, now=None):
    _write({"call": call_id, "practice": practice.id, "practice_name": practice.name, "kind": "start",
            "greeting": _clip(greeting)}, path, now)


def compact(actions):
    """agent.reply's actions -> the small, safe shape stored in the log (and used by the checks)."""
    kept = []
    for a in actions or []:
        item = {"tool": a.get("tool"), "ok": bool(a.get("ok"))}
        if a.get("by"):
            item["by"] = a["by"]                       # "code": made by our code, not the model
        if a.get("emergency"):
            item["emergency"], item["emergency_reason"] = a["emergency"], a.get("reason", "")
        if a.get("error"):
            item["error"] = _clip(a["error"])
        if a.get("tool") == "hand_over_to_reception":
            item["reason"] = _clip((a.get("args") or {}).get("summary")
                                   or (a.get("result") or {}).get("reason") or "")
        if a.get("tool") == "price_guard":
            amounts = ", ".join(f"£{x}" if x[:1].isdigit() else x
                                for x in (a.get("result") or {}).get("blocked_amounts", []))
            item["reason"] = f"Price not in the practice file (blocked: {amounts})"
        if a.get("tool") == "check_availability":
            args, r = a.get("args") or {}, a.get("result") or {}
            item["asked"] = {k: _clip(args[k])[:60] for k in ("service", "date", "part_of_day", "clinician")
                             if args.get(k)}
            if a.get("ok"):
                first = (r.get("free_slots") or r.get("next_free_slots") or [None])[0]
                item.update(found=len(r.get("free_slots") or []), next_found=len(r.get("next_free_slots") or []))
                if first:
                    item["first"] = f"{first.get('date')} {first.get('time')} {first.get('clinician')}"
                if r.get("note"):
                    item["note"] = _clip(r["note"])
        if a.get("tool") == "no_free_guard":
            item["reason"] = "Reply said nothing was free, but the diary had times"
        if a.get("ok") and a.get("tool") in ("book_appointment", "move_appointment", "cancel_appointment"):
            r = a.get("result") or {}
            item["detail"] = _clip(r.get("when") or r.get("to") or r.get("was") or "")
        kept.append(item)
    return kept


def people(actions):
    """Patient/caller names the receptionist used in tool calls (so a call can be anonymised later)."""
    out = []
    for a in actions or []:
        for k in ("patient_name", "caller_name"):
            v = (a.get("args") or {}).get(k)
            if isinstance(v, str) and v.strip() and v.strip() not in out:
                out.append(_clip(v.strip()))
    return out


def turn(call_id, practice, caller, reply, actions, via="typed", ms=None, path=None, now=None,
         error=None, stage=None, quota=None):
    """One caller turn. actions: the list agent.reply returned. A turn that failed part-way passes
    error (the user-safe message) + stage, and the actions that already happened before the failure."""
    event = {"call": call_id, "practice": practice.id, "practice_name": practice.name, "kind": "turn",
             "via": via, "caller": _clip(caller), "reply": _clip(reply), "actions": compact(actions),
             "people": people(actions), "ms": ms}
    if error:
        event.update(error=_clip(error), stage=stage or "assistant")
    if quota:
        event["quota"] = _quota(quota)
    _write(event, path, now)


def _quota(q):
    """QuotaError.quota -> the safe part kept in the log: which limit, and when Groq said it clears."""
    return {k: q.get(k) for k in ("limit", "retry_after_s", "resets_at") if q.get(k) is not None}


def quota_text(q):
    """'Groq says its tokens-per-day quota clears at 16:14 UK time on Sun 27 Dec' or ''."""
    if not q or not q.get("resets_at"):
        return ""
    try:
        at = dt.datetime.fromisoformat(q["resets_at"])
    except (TypeError, ValueError):
        return ""
    what = f" {q['limit'].replace(' ', '-')}" if q.get("limit") else ""
    return f"Groq says its{what} quota clears at {at:%H:%M} UK time on {at:%a} {at.day} {at:%b}"


def error(call_id, practice, message, stage, caller=None, via=None, path=None, now=None, quota=None):
    """A turn that failed. message: the fixed, user-safe text shown to the caller (never a raw exception).
    stage: 'input' (recording/text rejected), 'speech' (Whisper), 'assistant' (LLM), 'limit', 'app'."""
    _write({"call": call_id, "practice": practice.id, "practice_name": practice.name, "kind": "error",
            "stage": stage, "message": _clip(message), "caller": _clip(caller) if caller else None, "via": via,
            **({"quota": _quota(quota)} if quota else {})},
           path, now)


def read_events(path=None):
    if isinstance(path, list):
        return [e for e in path if isinstance(e, dict) and e.get("call") and e.get("ts") and e.get("kind")]
    path = path or default_path()
    if not os.path.exists(path):
        return []
    events = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
                if isinstance(e, dict) and e.get("call") and e.get("ts") and e.get("kind"):
                    events.append(e)
            except ValueError:
                continue           # a damaged line (e.g. power cut mid-write) is skipped
    return events


STAGE_NAMES = {"input": "Recording or text rejected", "speech": "Speech recognition", "assistant": "Assistant",
               "limit": "Demo limit", "app": "App error"}


def summarize(events):
    """Events of ONE call -> dict for the review view."""
    events = sorted(events, key=lambda e: e["ts"])
    first = events[0]
    transcript, outcomes, handoffs, failures, issues, done = [], [], [], [], [], []
    by_code, emergencies = [], []
    for e in events:
        if e["kind"] == "start" and e.get("greeting"):
            transcript.append(("Receptionist", e["greeting"], None))
        elif e["kind"] == "turn":
            transcript.append(("Caller", e.get("caller", ""), e.get("via")))
            if e.get("error"):
                transcript.append(("System", e["error"], None))
                failures.append(f"{STAGE_NAMES.get(e.get('stage'), e.get('stage'))}: {e['error']}"
                                + (f" ({quota_text(e.get('quota'))})" if quota_text(e.get("quota")) else ""))
            else:
                transcript.append(("Receptionist", e.get("reply", ""), None))
            for a in e.get("actions") or []:
                label = _OUTCOME_OF_TOOL.get(a.get("tool"))
                if a.get("ok") and label:
                    if label not in outcomes:
                        outcomes.append(label)
                    if label == HANDED:
                        handoffs.append(a.get("reason") or "No reason given")
                        if a.get("by") == "code":
                            by_code.append(a.get("reason") or "")
                        if a.get("emergency"):
                            emergencies.append(f"{a['emergency']}: {a.get('emergency_reason', '')}")
                    elif a.get("detail"):
                        done.append(f"{label}: {a['detail']}")
                elif not a.get("ok") and a.get("error") and not a["error"].startswith("Not done yet"):
                    issues.append(f"{a.get('tool')}: {a['error']}")
        elif e["kind"] == "error":
            failures.append(f"{STAGE_NAMES.get(e.get('stage'), e.get('stage'))}: {e.get('message', '')}"
                            + (f" ({quota_text(e.get('quota'))})" if quota_text(e.get("quota")) else ""))
            if e.get("caller"):
                transcript.append(("Caller", e["caller"], e.get("via")))
            transcript.append(("System", e.get("message", ""), None))
    turns = sum(e["kind"] == "turn" for e in events)
    if not outcomes:
        outcomes = [FAILED] if failures else [ANSWERED]
    return {"call": first["call"], "practice": first.get("practice"), "practice_name": first.get("practice_name"),
            "started": first["ts"], "ended": events[-1]["ts"], "turns": turns, "outcomes": outcomes,
            "outcome": " · ".join(outcomes), "handoff_reasons": handoffs, "failure_reasons": failures,
            "issues": issues, "done": done, "transcript": transcript,
            "caught_by_code": by_code, "emergencies": emergencies}


def events_of(call_id, path=None):
    return [e for e in read_events(path) if e["call"] == call_id]


def calls(day=None, practice_id=None, path=None):
    """Summaries of the calls that started on `day` (default today), newest first.
    A call with no caller turn and no error (someone just opened the page) isn't a call."""
    day = (day or clock.today()).isoformat()
    grouped = {}
    for e in read_events(path):
        grouped.setdefault(e["call"], []).append(e)
    out = []
    for evs in grouped.values():
        if not any(e["kind"] in ("turn", "error") for e in evs):
            continue
        s = summarize(evs)
        if s["started"][:10] == day and (practice_id is None or s["practice"] == practice_id):
            out.append(s)
    return sorted(out, key=lambda s: s["started"], reverse=True)


def totals(summaries):
    """{outcome: number of calls with that outcome} plus 'Calls'."""
    t = {"Calls": len(summaries), **{o: 0 for o in OUTCOMES}}
    for s in summaries:
        for o in s["outcomes"]:
            t[o] += 1
    return t

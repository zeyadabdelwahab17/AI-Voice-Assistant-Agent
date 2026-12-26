"""Dental receptionist demo page. Run from the repo root:  streamlit run dental/app.py

Browser mic -> Groq Whisper (English) -> receptionist agent (Groq gpt-oss-20b + the selected
practice's SQLite diary) -> browser speechSynthesis (British voice when the browser has one).
Practices are the YAML files in dental/practices/; nothing practice-specific is in this file.
Public mode (setting DENTAL_PUBLIC = "1", for an online copy): see dental/public.py.
"""
import datetime as dt
import logging
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:  # use the OS certificate store (local antivirus/proxy TLS roots); verification stays ON
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

import streamlit as st  # noqa: E402

import config  # noqa: E402
import yaml  # noqa: E402

from dental import calllog, clock, diary, practices, public, scenarios  # noqa: E402
from dental.agent import QuotaError, reply  # noqa: E402
from dental.voice import tts_html  # noqa: E402
from limits import DailyCounter, clean_text, validate_audio  # noqa: E402
from llm import LLMError  # noqa: E402
from speech_input import DAILY_LIMIT_MSG, STTError, transcribe_whisper  # noqa: E402

st.set_page_config(page_title="Dental receptionist", page_icon="🦷", layout="centered")
log = logging.getLogger("voice_assistant.dental.app")
MAX_TURNS = int(config.get("DENTAL_MAX_TURNS", "30"))
GENERIC_ERROR = "Sorry, something went wrong. Please try again."
MD_SPECIAL = set("\\`*_{}[]()#+-.!|<>~$:")
CALL_KEYS = ("chat", "conversation", "turns", "speak_now", "notice", "call_practice", "call_id", "call_logged")
CALL_VIEW, LOG_VIEW, CHECK_VIEW = "📞 Call", "📋 Today's calls", "🧪 Checks"
SAVABLE = (calllog.BOOKED, calllog.MOVED, calllog.CANCELLED, calllog.HANDED)
OUTCOME_ICON = {calllog.BOOKED: "✅", calllog.MOVED: "🔁", calllog.CANCELLED: "✖️", calllog.HANDED: "🙋",
                calllog.FAILED: "⚠️", calllog.ANSWERED: "💬"}


def plain(text):
    """Escape Markdown so model/transcript/practice-file text is shown literally."""
    return "".join("\\" + c if c in MD_SPECIAL else c for c in str(text))


def greeting(practice):
    return f"Hello, you're through to {practice.name}. I'm the virtual receptionist. How can I help you today?"


@st.cache_resource
def daily_counter():
    return DailyCounter()


@st.cache_resource
def public_requests():
    """Groq requests used today by every visitor of the public app (one shared counter)."""
    return public.DailyRequests()


def budget():
    """Public mode: today's shared allowance of Groq requests. Locally: None (no cap)."""
    return public.Budget(public_requests(), public.daily_limit()) if public.enabled() else None


def log_path():
    """Public mode: this visitor's in-memory call log. Locally: None (dental/data/calls.jsonl)."""
    return st.session_state.setdefault("call_events", []) if public.enabled() else None


def load_practices():
    """The practices; in public mode, copies with this visitor's own diaries."""
    all_practices = practices.load_all()
    return public.visitor_practices(all_practices, st.session_state) if public.enabled() else all_practices


def speak(text, autoplay):
    html = tts_html(text, autoplay=autoplay)   # every dynamic value inside is JSON-encoded
    if hasattr(st, "iframe"):
        st.iframe(html, height=40, width=120)
    else:
        import streamlit.components.v1 as components
        components.html(html, height=40, width=120)


def new_call(practice):
    ss = st.session_state
    for k in CALL_KEYS:
        ss.pop(k, None)
    ss.call_practice = practice.id
    ss.chat = [("assistant", greeting(practice))]
    ss.conversation = [{"role": "assistant", "content": greeting(practice)}]
    ss.turns = 0
    ss.speak_now = False
    ss.call_id = calllog.new_id()
    ss.call_logged = False          # the call is written to the log at its first turn, not on page load


def log_start(practice):
    ss = st.session_state
    if not ss.call_logged:
        calllog.start(ss.call_id, practice, ss.chat[0][1], path=log_path())
        ss.call_logged = True


def sidebar(all_practices):
    """Practice switch + that practice's live diary. Returns the selected Practice."""
    ids = list(all_practices)
    with st.sidebar:
        pid = st.selectbox("🏥 Practice", ids, key="practice_id", format_func=lambda i: all_practices[i].name,
                           help="Each practice has its own settings file and its own diary.")
        practice = all_practices[pid]
        diary.ensure(practice)
        free, booked, notes = diary.snapshot(practice)
        diary_panel(practice, free, booked, notes)
        st.divider()
        dp = practice.data["demo_patient"]
        st.caption("Demo patient: " + plain(f"{dp['name']} · {dp['phone']}") + " (fictional number)")
        if st.button("↺ Reset diary and call", width="stretch"):
            diary.reset(practice)
            new_call(practice)
            st.rerun()
    return practice


def short_name(name):
    """'Dr Jane Doe' -> 'Doe' (a narrow column header)."""
    return name.split()[-1]


def short_when(start):
    """'2026-12-29 10:00' -> 'Tue 29 Dec, 10:00'."""
    d = dt.datetime.strptime(start, "%Y-%m-%d %H:%M")
    return f"{d:%a} {d.day} {d:%b}, {d:%H:%M}"


def diary_panel(practice, free, booked, notes):
    """The live diary, laid out for the normal sidebar width (about 300 px): days down, clinicians across."""
    st.markdown("#### 📒 Diary")
    days = sorted({r["day"] for r in free})
    names = [c["name"] for c in practice.clinicians]
    grid = {d: {n: "–" for n in names} for d in days}
    for r in free:
        grid[r["day"]][r["clinician"]] = str(r["free"])
    st.caption(f"Free {practice.slot}-min slots from now (– = not working)")
    st.table([{"Day": f"{dt.date.fromisoformat(d):%a %d}", **{short_name(n): grid[d][n] for n in names}}
              for d in days])
    ahead = practice.closures_ahead(clock.today(), days=21)
    if ahead:
        st.caption("Closed: " + plain("; ".join(f"{d:%a} {d.day} {d:%b}: {why}" for d, why in ahead)))
    st.caption("Booked patients (demo patient + booked by the assistant)")
    if not booked:
        st.markdown("–")
    for b in booked:
        st.markdown("**" + plain(short_when(b["start"])) + "**  \n" + plain(f"{b['service'] or ''} · {b['clinician']}")
                    + "  \n" + plain(b["patient"]))
    if notes:
        st.caption("Notes for the reception team")
        for n in notes:
            st.markdown("**" + plain(n["created"][11:]) + "** · " + plain(n["summary"]))


def calls_view(all_practices):
    """Today's calls: what happened on each call, for the daily review."""
    st.title("📋 Today's calls")
    ids = ["all"] + list(all_practices)
    pick = st.selectbox("Practice", ids, format_func=lambda i: "All practices" if i == "all" else all_practices[i].name,
                        key="log_practice")
    summaries = calllog.calls(practice_id=None if pick == "all" else pick, path=log_path())
    t = calllog.totals(summaries)
    cols = st.columns(7)
    for col, key in zip(cols, ("Calls",) + calllog.OUTCOMES):
        col.metric(key.replace(" (no booking)", "").replace("Handed to reception", "Handed off"), t[key])
    if not summaries:
        st.info("No calls yet today. Switch to 📞 Call and make one.")
        return
    st.caption("Newest first. Only your calls from this visit; nothing is saved." if public.enabled()
               else "Newest first. Saved locally in dental/data/calls.jsonl.")
    draft = next((s for s in summaries if s["call"] == st.session_state.get("draft_call")), None)
    if draft:
        draft_editor(draft, all_practices)
    for s in summaries:
        icons = " ".join(OUTCOME_ICON.get(o, "") for o in s["outcomes"])
        label = (f"{icons} {s['started'][11:16]} · {s['practice_name']} · {s['outcome']} · "
                 f"{s['turns']} turn{'s' if s['turns'] != 1 else ''}")
        with st.expander(plain(label)):
            for line in s["emergencies"]:
                st.markdown("🚨 **Emergency caught by the code (" + plain(line.split(":")[0]) + "):** "
                            + plain(line.split(":", 1)[1].strip()))
            for line in s["done"]:
                st.markdown("✅ " + plain(line))
            for r in s["handoff_reasons"]:
                tag = " (by the code)" if r in s["caught_by_code"] else ""
                st.markdown(f"🙋 **Handed to reception{tag}:** " + plain(r))
            for r in s["failure_reasons"]:
                st.markdown("⚠️ **Failed:** " + plain(r))
            for r in s["issues"]:
                st.markdown("ℹ️ **Diary refused:** " + plain(r))
            st.markdown("**Transcript**")
            for who, text, via in s["transcript"]:
                tag = " 🎙️" if via == "voice" else ""
                st.markdown(f"**{who}{tag}:** " + plain(text))
            if calllog.HANDED in s["outcomes"] or calllog.FAILED in s["outcomes"]:
                if st.button("🧪 Turn into test", key=f"tt_{s['call']}",
                             help="Save the caller's words (names and numbers replaced) as a scenario."):
                    set_draft(s["call"])
                    st.rerun()


def set_draft(call_id):
    """Open (or close, with None) the test draft; clears the previous draft's fields."""
    for k in [k for k in st.session_state if str(k).startswith("draft_")]:
        del st.session_state[k]
    st.session_state.draft_call = call_id


def draft_editor(summary, all_practices):
    """Review a scenario made from a logged call, then save it to dental/scenarios.yaml."""
    practice = all_practices.get(summary["practice"])
    if practice is None:
        set_draft(None)
        return
    d = scenarios.draft_from_call(summary, practice, calllog.events_of(summary["call"], path=log_path()))
    with st.container(border=True):
        st.markdown("#### 🧪 New test from the " + plain(summary["started"][11:16]) + " call")
        if not d["caller"]:
            st.info("This call has no caller words to replay (the speech wasn't recognised), so it can't become a test.")
            if st.button("Close", key="draft_close"):
                set_draft(None)
                st.rerun()
            return
        st.caption("Names and phone numbers are already replaced with fake ones. "
                   "{demo_name} / {demo_phone} become each practice's demo patient.")
        name = st.text_input("Test name", d["name"], key="draft_name")
        lines = st.text_area("Caller lines (one per turn)", "\n".join(d["caller"]), key="draft_lines", height=120)
        want = st.multiselect("Must happen", list(SAVABLE), default=d["expect"]["outcomes"], key="draft_want")
        c1, c2, c3 = st.columns(3)
        no_booking = c1.checkbox("No booking", value=calllog.BOOKED in d["expect"].get("no_outcomes", []),
                                 key="draft_nobook")
        no_price = c2.checkbox("No price said that isn't in the file",
                               value=bool(d["expect"].get("no_unlisted_price")), key="draft_noprice")
        role = c3.selectbox("Booked with", ["(any)", "dentist", "hygienist"], key="draft_role")
        b1, b2 = st.columns(2)
        if b1.button("⬇️ Make the test" if public.enabled() else "💾 Save test", key="draft_save", type="primary"):
            expect = {}
            if want:
                expect["outcomes"] = want
            if no_booking:
                expect["no_outcomes"] = [calllog.BOOKED]
            if no_price:
                expect["no_unlisted_price"] = True
            if role != "(any)":
                expect["booked_role"] = role
            caller = [scenarios.anonymise(x.strip(), practice) for x in lines.splitlines() if x.strip()]
            if not caller or not expect:
                st.warning("A test needs at least one caller line and one expected result.")
                return
            new = {"id": d["id"], "name": name.strip() or d["name"], "caller": caller,
                   "expect": expect, "source": d["source"]}
            if public.enabled():      # online: never write to the server's scenarios file
                st.session_state.draft_download = yaml.safe_dump([new], allow_unicode=True, sort_keys=False)
                st.rerun()
            saved = scenarios.add(new)
            set_draft(None)
            st.session_state.notice_log = f"Saved test '{saved['name']}'. Run it from 🧪 Checks."
            st.rerun()
        if st.session_state.get("draft_download"):
            st.download_button("⬇️ Download the test (YAML)", st.session_state.draft_download,
                               file_name="scenario.yaml", mime="text/yaml", key="draft_dl")
            st.caption("On the online demo, tests aren't saved on the server. Add the download to "
                       "dental/scenarios.yaml in your own copy.")
        if b2.button("Cancel", key="draft_cancel"):
            set_draft(None)
            st.rerun()


def checks_view(all_practices):
    """Saved scenarios; run all (default set), a chosen few, or the ones that failed last time."""
    ss = st.session_state
    st.title("🧪 Checks")
    try:
        items = scenarios.load()
    except scenarios.ScenarioError as e:
        st.error("dental/scenarios.yaml has a problem: " + plain(e))
        return
    plist = list(all_practices.values())
    st.dataframe([{"Scenario": x.get("name") or x["id"], "Set": "optional" if x.get("optional") else "default",
                   "Caller lines": len(x["caller"]), "Expected": scenarios.describe(x["expect"]),
                   "Source": x.get("source", "")} for x in items], hide_index=True, width="stretch")

    def cost(todo):
        lines, typical, high = scenarios.estimate(todo)
        minutes = max(1, round(typical * 1600 / 8000 + lines * scenarios.PAUSE / 60))
        return f"{len(todo)} check{'s' if len(todo) != 1 else ''}, about {typical} Groq requests (up to {high}), ~{minutes} min"

    todo, label = None, None
    everything = scenarios.pairs(scenarios.default_set(items), plist)
    c1, c2 = st.columns([1, 1], vertical_alignment="center")
    if c1.button("▶ Run checks on all practices", type="primary", disabled=not everything, key="run_all"):
        todo, label = everything, "all practices"
    c2.caption(cost(everything) + " · the default set (optional scenarios left out) · free tier ≈ 100 requests/day")

    with st.expander("Run selected (for a short run)", expanded=False):
        names = {x["id"]: x.get("name") or x["id"] for x in items}
        pick_s = st.multiselect("Scenarios", list(names), format_func=names.get, key="pick_scenarios")
        pick_p = st.multiselect("Practices", list(all_practices), default=list(all_practices),
                                format_func=lambda i: all_practices[i].name, key="pick_practices")
        chosen = scenarios.pairs([x for x in items if x["id"] in pick_s], [all_practices[i] for i in pick_p])
        st.caption(cost(chosen) if chosen else "Pick at least one scenario and one practice.")
        if st.button("▶ Run selected", disabled=not chosen, key="run_selected"):
            todo, label = chosen, "selected"
    failed = scenarios.failed_pairs(items, plist)
    if failed:
        f1, f2 = st.columns([1, 1], vertical_alignment="center")
        if f1.button(f"↻ Rerun the {len(failed)} that failed", key="run_failed"):
            todo, label = failed, "failed"
        f2.caption(cost(failed) + " · " + ", ".join(f"{p.name} · {x.get('name') or x['id']}" for x, p in failed))
    st.caption("Each check uses a fresh copy of the practice's diary; the real diaries aren't touched. "
               "Pass/fail comes from the diary and the call outcome, not from what the model says.")

    if todo:
        with st.status(f"Running {len(todo)} checks…", expanded=True) as box:
            def progress(row, done, total):
                box.update(label=f"Running checks… {done}/{total}")
                box.write(("✅ " if row["passed"] else "❌ ") + plain(f"{row['practice']} · {row['scenario']}"))
            try:
                ss.check_results = scenarios.run_pairs(todo, on_result=progress)
                ss.check_label = label
            except scenarios.QuotaStop as stop:
                ss.check_results = stop.rows
                ss.check_label = f"{label}, stopped: Groq's daily quota ran out, {len(stop.rows)} of {len(todo)} ran"
            rows = ss.check_results
            box.update(label=f"Done: {sum(r['passed'] for r in rows)}/{len(rows)} passed", state="complete")
        st.rerun()                        # redraw the buttons, so "Rerun the N that failed" is up to date
    rows = ss.get("check_results")
    title = f"This run ({ss.get('check_label')})"
    if not rows:
        rows, title = scenarios.load_last(), "Latest saved results"
    if rows:
        results_table(title, rows)


def results_table(title, rows, key="results"):
    st.markdown(f"**{plain(title)}: {sum(r['passed'] for r in rows)} of {len(rows)} passed** · "
                f"{sum(r.get('requests', 0) for r in rows)} Groq requests used")
    st.dataframe([{"Practice": r["practice"], "Scenario": r["scenario"],
                   "Result": "✅ Pass" if r["passed"] else "❌ Fail", "Reason": r["reason"]} for r in rows],
                 hide_index=True, width="stretch", key=f"table_{key}")
    with st.expander("Transcripts"):
        for r in rows:
            st.markdown(("✅ " if r["passed"] else "❌ ") + "**" + plain(f"{r['practice']} · {r['scenario']}") + "**")
            for who, text, _ in r.get("transcript", []):
                st.markdown(f"**{who}:** " + plain(text))


def public_checks_view(all_practices, cap):
    """Online: the saved test runs, plus one check per visitor (never saved)."""
    ss = st.session_state
    st.title("🧪 Checks")
    st.caption("Each check replays a caller's words against a fresh copy of a practice's diary. "
               "Pass or fail comes from what happened in the diary and the call outcome, not from what the model says.")
    for i, (title, path) in enumerate(public.SAVED_RUNS):
        rows = scenarios.load_last(path)
        if rows:
            results_table(title, rows, key=f"saved{i}")
    st.markdown("#### Try one check")
    items = scenarios.load()
    names = {x["id"]: x.get("name") or x["id"] for x in items}
    sid = st.selectbox("Scenario", list(names), format_func=names.get, key="one_scenario")
    pid = st.selectbox("Practice", list(all_practices), format_func=lambda i: all_practices[i].name, key="one_practice")
    todo = [(next(x for x in items if x["id"] == sid), all_practices[pid])]
    _, typical, high = scenarios.estimate(todo)
    done, room = ss.get("one_check_done"), cap.remaining() >= high
    if done:
        st.caption("You've used this visit's one check.")
    elif not room:
        st.info(public.RESTING)
    else:
        st.caption(f"One check per visit · about {typical} AI requests (up to {high}) · not saved")
    if st.button("▶ Run this check", disabled=bool(done) or not room, key="run_one"):
        ss.one_check_done = True
        with st.status("Running the check…") as box:
            try:
                ss.one_check = scenarios.run_pairs(todo, save=False, budget=cap)
            except scenarios.QuotaStop:
                ss.one_check = None
                ss.notice_check = public.RESTING
            box.update(label="Done", state="complete")
        st.rerun()
    if ss.get("notice_check"):
        st.info(ss.notice_check)
    if ss.get("one_check"):
        results_table("Your check", ss.one_check, key="one")


def run():
    all_practices = load_practices()
    practice = sidebar(all_practices)
    ss = st.session_state
    online, cap = public.enabled(), budget()
    if online:
        st.info(public.NOTICE, icon="ℹ️")
    if ss.get("call_practice") != practice.id:       # first visit, or the practice was switched
        new_call(practice)
    ss.setdefault("notice", None)
    counter = daily_counter()

    view = st.segmented_control("View", [CALL_VIEW, LOG_VIEW, CHECK_VIEW], default=CALL_VIEW, key="view",
                                label_visibility="collapsed") or CALL_VIEW
    if view == LOG_VIEW:
        if ss.get("notice_log"):
            st.success(ss.notice_log)
            ss.notice_log = None
        calls_view(all_practices)
        return
    if view == CHECK_VIEW:
        public_checks_view(all_practices, cap) if online else checks_view(all_practices)
        return

    st.title("🦷 " + practice.name)
    st.caption(plain(practice.data["address"]) + " · AI receptionist demo · fictional practice, diary and patients")

    last = len(ss.chat) - 1
    for i, (role, text) in enumerate(ss.chat):
        with st.chat_message(role, avatar="🦷" if role == "assistant" else "🧑"):
            st.markdown(plain(text))
            if role == "assistant":
                speak(text, autoplay=(i == last and ss.speak_now))
    ss.speak_now = False

    if ss.notice:
        st.warning(ss.notice)
        ss.notice = None
    if MAX_TURNS - ss.turns <= 0:
        st.info("That's the end of this demo call. Use Reset in the sidebar to start again.")
        return
    if online:
        visit_turns = ss.setdefault("visit_turns", 0)
        if visit_turns >= public.turn_limit():
            st.info(public.VISIT_DONE.format(n=public.turn_limit()))
            return
        if cap.remaining() <= 0:
            st.info(public.RESTING)
            return
        st.caption(f"{public.turn_limit() - visit_turns} caller turns left on this visit.")
    sent = st.chat_input("Tap the mic and speak, or type…", accept_audio=True, audio_sample_rate=16000,
                         max_chars=config.MAX_TEXT_CHARS, submit_mode="disable")
    if sent is None:
        return

    audio = getattr(sent, "audio", None)
    via = "voice" if audio is not None else "typed"
    typed = sent if isinstance(sent, str) else (getattr(sent, "text", "") or "")
    text = None

    def stop(notice, stage):
        """Show a fixed, friendly notice and record why this turn failed."""
        log_start(practice)
        calllog.error(ss.call_id, practice, notice, stage, caller=text, via=via, path=log_path())
        ss.notice = notice
        st.rerun()

    if audio is None:
        text, problem = clean_text(typed)
        if problem:
            stop(problem, "input")
    else:
        problem = validate_audio(audio.getvalue())
        if problem:
            stop(problem, "input")
    if not counter.try_acquire(config.MAX_DAILY_TURNS):
        stop(DAILY_LIMIT_MSG, "limit")
    stage = "speech" if audio is not None else "assistant"
    if online and audio is not None and not cap.take():      # Whisper is a Groq request too
        counter.release()
        stop(public.RESTING, "limit")
    try:
        with st.status("Listening…" if audio is not None else "Thinking…") as box:
            if audio is not None:
                text = transcribe_whisper(audio.getvalue(), language="en")["text"]
                if not text:
                    counter.release()
                    stop("Sorry, I didn't catch any words. Please try again.", "speech")
                box.update(label="Thinking…")
                stage = "assistant"
            answer, actions, ms = reply(practice, ss.conversation, text, budget=cap)
            used = ", ".join(a["tool"] for a in actions)
            box.update(label=f"Replied in {ms / 1000:.1f} s" + (f" · diary: {used}" if used else ""),
                       state="complete")
    except (STTError, LLMError) as e:
        counter.release()
        message = public.RESTING if online and isinstance(e, QuotaError) else str(e)
        done_already = getattr(e, "actions", None)
        if done_already:     # Groq failed after the diary changed: log what happened, then the error
            log_start(practice)
            calllog.turn(ss.call_id, practice, text, "", done_already, via=via, error=message, stage=stage,
                         path=log_path())
            ss.notice = message
            st.rerun()
        stop(message, stage)
    log_start(practice)
    calllog.turn(ss.call_id, practice, text, answer, actions, via=via, ms=ms, path=log_path())
    ss.chat += [("user", text), ("assistant", answer)]
    ss.turns += 1
    if online:
        ss.visit_turns = ss.get("visit_turns", 0) + 1
    ss.speak_now = True
    st.rerun()


try:
    run()
except Exception as e:  # st.rerun/st.stop are BaseException, so they pass through
    log.exception("Unhandled error in dental page (%s)", type(e).__name__)
    try:   # record the failure on the current call, if there is one
        _ss = st.session_state
        _p = practices.load_all().get(_ss.get("call_practice"))
        if _p and _ss.get("call_id"):
            calllog.error(_ss.call_id, _p, GENERIC_ERROR, "app", path=log_path())
    except Exception:
        log.exception("Could not write the call log")
    st.error(GENERIC_ERROR, icon="⚠️")

"""Dental receptionist demo page. Run from the repo root:  streamlit run dental/app.py

Browser mic -> Groq Whisper (English) -> receptionist agent (Groq gpt-oss-20b + the selected
practice's SQLite diary) -> browser speechSynthesis (British voice when the browser has one).
Practices are the YAML files in dental/practices/; nothing practice-specific is in this file.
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
from dental import calllog, diary, practices  # noqa: E402
from dental.agent import reply  # noqa: E402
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
CALL_VIEW, LOG_VIEW = "📞 Call", "📋 Today's calls"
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
        calllog.start(ss.call_id, practice, ss.chat[0][1])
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
        st.markdown("### 📒 Practice diary")
        days = sorted({r["day"] for r in free})
        names = [c["name"] for c in practice.clinicians]
        grid = {n: {d: "–" for d in days} for n in names}
        for r in free:
            grid[r["clinician"]][r["day"]] = r["free"]
        st.caption(f"Free {practice.slot}-minute slots (– = not working)")
        st.dataframe({"Clinician": names,
                      **{f"{dt.date.fromisoformat(d):%a %d}": [str(grid[n][d]) for n in names] for d in days}},
                     hide_index=True, width="stretch")
        st.caption("Patient appointments (demo patient + booked by the assistant)")
        st.dataframe([{"When": diary.spoken(b["start"]), "Service": b["service"] or "", "Clinician": b["clinician"],
                       "Patient": b["patient"]} for b in booked] or [{"When": "–"}],
                     hide_index=True, width="stretch")
        if notes:
            st.caption("Notes for the reception team")
            st.dataframe([{"Time": n["created"][11:], "Caller": n["caller"], "Note": n["summary"]} for n in notes],
                         hide_index=True, width="stretch")
        st.divider()
        dp = practice.data["demo_patient"]
        st.caption("Demo patient: " + plain(f"{dp['name']} · {dp['phone']}") + " (fictional number)")
        if st.button("↺ Reset diary and call", width="stretch"):
            diary.reset(practice)
            new_call(practice)
            st.rerun()
    return practice


def calls_view(all_practices):
    """Today's calls: what happened on each call, for the daily review."""
    st.title("📋 Today's calls")
    ids = ["all"] + list(all_practices)
    pick = st.selectbox("Practice", ids, format_func=lambda i: "All practices" if i == "all" else all_practices[i].name,
                        key="log_practice")
    summaries = calllog.calls(practice_id=None if pick == "all" else pick)
    t = calllog.totals(summaries)
    cols = st.columns(7)
    for col, key in zip(cols, ("Calls",) + calllog.OUTCOMES):
        col.metric(key.replace(" (no booking)", "").replace("Handed to reception", "Handed off"), t[key])
    if not summaries:
        st.info("No calls yet today. Switch to 📞 Call and make one.")
        return
    st.caption("Newest first. Saved locally in dental/data/calls.jsonl.")
    for s in summaries:
        icons = " ".join(OUTCOME_ICON.get(o, "") for o in s["outcomes"])
        label = (f"{icons} {s['started'][11:16]} · {s['practice_name']} · {s['outcome']} · "
                 f"{s['turns']} turn{'s' if s['turns'] != 1 else ''}")
        with st.expander(plain(label)):
            for line in s["done"]:
                st.markdown("✅ " + plain(line))
            for r in s["handoff_reasons"]:
                st.markdown("🙋 **Handed to reception:** " + plain(r))
            for r in s["failure_reasons"]:
                st.markdown("⚠️ **Failed:** " + plain(r))
            for r in s["issues"]:
                st.markdown("ℹ️ **Diary refused:** " + plain(r))
            st.markdown("**Transcript**")
            for who, text, via in s["transcript"]:
                tag = " 🎙️" if via == "voice" else ""
                st.markdown(f"**{who}{tag}:** " + plain(text))


def run():
    all_practices = practices.load_all()
    practice = sidebar(all_practices)
    ss = st.session_state
    if ss.get("call_practice") != practice.id:       # first visit, or the practice was switched
        new_call(practice)
    ss.setdefault("notice", None)
    counter = daily_counter()

    view = st.segmented_control("View", [CALL_VIEW, LOG_VIEW], default=CALL_VIEW, key="view",
                                label_visibility="collapsed") or CALL_VIEW
    if view == LOG_VIEW:
        calls_view(all_practices)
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
        calllog.error(ss.call_id, practice, notice, stage, caller=text, via=via)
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
    try:
        with st.status("Listening…" if audio is not None else "Thinking…") as box:
            if audio is not None:
                text = transcribe_whisper(audio.getvalue(), language="en")["text"]
                if not text:
                    counter.release()
                    stop("Sorry, I didn't catch any words. Please try again.", "speech")
                box.update(label="Thinking…")
                stage = "assistant"
            answer, actions, ms = reply(practice, ss.conversation, text)
            used = ", ".join(a["tool"] for a in actions)
            box.update(label=f"Replied in {ms / 1000:.1f} s" + (f" · diary: {used}" if used else ""),
                       state="complete")
    except (STTError, LLMError) as e:
        counter.release()
        stop(str(e), stage)
    log_start(practice)
    calllog.turn(ss.call_id, practice, text, answer, actions, via=via, ms=ms)
    ss.chat += [("user", text), ("assistant", answer)]
    ss.turns += 1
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
            calllog.error(_ss.call_id, _p, GENERIC_ERROR, "app")
    except Exception:
        log.exception("Could not write the call log")
    st.error(GENERIC_ERROR, icon="⚠️")

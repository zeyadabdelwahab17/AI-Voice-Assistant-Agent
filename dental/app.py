"""Dental receptionist demo page. Run from the repo root:  streamlit run dental/app.py

Browser mic -> Groq Whisper (English) -> receptionist agent (Groq gpt-oss-20b + SQLite diary)
-> browser speechSynthesis (British voice when the browser has one).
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
from dental import diary  # noqa: E402
from dental.agent import PRACTICE, reply  # noqa: E402
from dental.voice import tts_html  # noqa: E402
from limits import DailyCounter, clean_text, validate_audio  # noqa: E402
from llm import LLMError  # noqa: E402
from speech_input import DAILY_LIMIT_MSG, STTError, transcribe_whisper  # noqa: E402

st.set_page_config(page_title="Dental receptionist", page_icon="🦷", layout="centered")
log = logging.getLogger("voice_assistant.dental.app")
MAX_TURNS = int(config.get("DENTAL_MAX_TURNS", "30"))
GREETING = (f"Good day, you're through to {PRACTICE}. I'm the virtual receptionist. "
            "How can I help you today?")
GENERIC_ERROR = "Sorry, something went wrong. Please try again."
MD_SPECIAL = set("\\`*_{}[]()#+-.!|<>~$:")


def plain(text):
    """Escape Markdown so model/transcript text is shown literally."""
    return "".join("\\" + c if c in MD_SPECIAL else c for c in str(text))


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


def sidebar():
    free, booked, notes = diary.snapshot()
    with st.sidebar:
        st.markdown("### 📒 Practice diary")
        days = sorted({r["day"] for r in free})
        names = [n for n, _ in diary.CLINICIANS]
        grid = {n: {d: 0 for d in days} for n in names}
        for r in free:
            grid[r["clinician"]][r["day"]] = r["free"]
        st.caption("Free 30-minute slots")
        st.dataframe({"Clinician": names,
                      **{f"{dt.date.fromisoformat(d):%a %d}": [grid[n][d] for n in names] for d in days}},
                     hide_index=True, width="stretch")
        st.caption("Patient appointments (demo patient + booked by the assistant)")
        st.dataframe([{"When": diary.spoken(b["start"]), "Clinician": b["clinician"], "Patient": b["patient"],
                       "Reason": b["reason"] or ""} for b in booked] or [{"When": "–"}],
                     hide_index=True, width="stretch")
        if notes:
            st.caption("Notes for the reception team")
            st.dataframe([{"Time": n["created"][11:], "Caller": n["caller"], "Note": n["summary"]} for n in notes],
                         hide_index=True, width="stretch")
        st.divider()
        st.caption("Demo patient: John Smith · 07700 900123 (fictional number)")
        if st.button("↺ Reset diary and call", width="stretch"):
            diary.reset()
            for k in ("chat", "conversation", "turns", "speak_now"):
                st.session_state.pop(k, None)
            st.rerun()


def run():
    diary.ensure()
    ss = st.session_state
    ss.setdefault("chat", [("assistant", GREETING)])
    ss.setdefault("conversation", [{"role": "assistant", "content": GREETING}])
    ss.setdefault("turns", 0)
    ss.setdefault("speak_now", False)
    ss.setdefault("notice", None)
    counter = daily_counter()

    st.title("🦷 " + PRACTICE)
    st.caption("AI receptionist demo · speak or type · fictional practice, diary and patients")
    sidebar()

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
    left = MAX_TURNS - ss.turns
    if left <= 0:
        st.info("That's the end of this demo call. Use Reset in the sidebar to start again.")
        return
    sent = st.chat_input("Tap the mic and speak, or type…", accept_audio=True, audio_sample_rate=16000,
                         max_chars=config.MAX_TEXT_CHARS, submit_mode="disable")
    if sent is None:
        return

    def stop(notice):
        ss.notice = notice
        st.rerun()

    audio = getattr(sent, "audio", None)
    typed = sent if isinstance(sent, str) else (getattr(sent, "text", "") or "")
    if audio is None:
        text, problem = clean_text(typed)
        if problem:
            stop(problem)
    else:
        problem = validate_audio(audio.getvalue())
        if problem:
            stop(problem)
    if not counter.try_acquire(config.MAX_DAILY_TURNS):
        stop(DAILY_LIMIT_MSG)
    try:
        with st.status("Listening…" if audio is not None else "Thinking…") as box:
            if audio is not None:
                text = transcribe_whisper(audio.getvalue(), language="en")["text"]
                if not text:
                    counter.release()
                    stop("Sorry, I didn't catch any words. Please try again.")
                box.update(label="Thinking…")
            answer, tools, ms = reply(ss.conversation, text)
            box.update(label=f"Replied in {ms / 1000:.1f} s" + (f" · diary: {', '.join(tools)}" if tools else ""),
                       state="complete")
    except (STTError, LLMError) as e:
        counter.release()
        stop(str(e))
    ss.chat += [("user", text), ("assistant", answer)]
    ss.turns += 1
    ss.speak_now = True
    st.rerun()


try:
    run()
except Exception as e:  # st.rerun/st.stop are BaseException, so they pass through
    log.exception("Unhandled error in dental page (%s)", type(e).__name__)
    st.error(GENERIC_ERROR, icon="⚠️")

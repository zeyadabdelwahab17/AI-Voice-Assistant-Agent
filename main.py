import logging

import streamlit as st
import streamlit.components.v1 as components

import config
import ui_static as ui
from llm import LLMError, get_llm_response
from speech_input import DAILY_LIMIT_MSG, STTError

st.set_page_config(page_title="Voice Assistant Agent", page_icon="🎤", layout="centered")

MD_SPECIAL = set("\\`*_{}[]()#+-.!|<>~$:")
GENERIC_ERROR = "Something went wrong. Please try again."
APP_ERROR = "Something went wrong. Please refresh the page. / حصلت مشكلة، اعمل ريفريش للصفحة."
log = logging.getLogger("voice_assistant.app")


def plain(text):
    """Escape Markdown so model/transcript text is shown literally (no links, images, HTML, LaTeX)."""
    return "".join("\\" + c if c in MD_SPECIAL else c for c in str(text))


def run_local():
    from database import get_recent_conversation, save_conversation
    from speech_input import recognize_speech
    from speech_output import speak_text

    st.title("🎤 Voice Assistant Agent")
    st.caption(f"Local mode · Vosk + Ollama ({config.OLLAMA_MODEL}) + pyttsx3 · memory: SQLite")

    if st.button("Start Listening"):
        with st.spinner("🎙 Listening... please speak."):
            try:
                query = recognize_speech()
            except STTError as e:
                st.error(str(e))
                return
        if not query:
            st.error("❌ Sorry, I couldn't understand your speech.")
            return
        st.success("✅ You said: " + plain(query))

        try:
            with st.spinner("Thinking..."):
                response, status, ms = get_llm_response(query, get_recent_conversation(config.MEMORY_TURNS))
        except LLMError as e:
            st.error(str(e))
            save_conversation(query, None, "error", 0)
            return

        st.markdown("**🤖 Response:** " + plain(response))
        st.markdown(f"⏱️ *Status:* `{status}` – *Response time:* `{ms} ms`")
        if not speak_text(response):
            st.warning("Could not play the voice reply (pyttsx3 not available).")
        if not save_conversation(query, response, status, ms):
            st.warning("⚠️ Failed to log this conversation.")


@st.cache_resource
def daily_counter():
    """One counter shared by every session of this app process."""
    from limits import DailyCounter

    return DailyCounter()


# Fits "🔊 تشغيل" / "🔊 Play" / "🔇" with room to spare; the widget hides overflow, so never scrollbars.
TTS_FRAME_W, TTS_FRAME_H = 120, 40


def tts_frame(text, autoplay, rate):
    """Speech widget: fixed HTML, every model-derived value inside is JSON-encoded (speech_output)."""
    from speech_output import browser_tts_html

    if hasattr(st, "iframe"):
        st.iframe(browser_tts_html(text, autoplay=autoplay, rate=rate), height=TTS_FRAME_H, width=TTS_FRAME_W,
                  alt="Play reply")
    else:  # older Streamlit
        components.html(browser_tts_html(text, autoplay=autoplay, rate=rate), height=TTS_FRAME_H, width=TTS_FRAME_W)


def scroll_to_latest():
    """Static helper frame (ui_static) that scrolls the newest reply into view, then hides itself."""
    if hasattr(st, "iframe"):
        st.iframe(ui.SCROLL_TO_LATEST, height=1)
    else:
        components.html(ui.SCROLL_TO_LATEST, height=1)


def no_arabic_voice_notice():
    """Static notice (ui_static); its own script hides it when an Arabic voice exists or after dismissal."""
    if hasattr(st, "iframe"):
        st.iframe(ui.NO_AR_VOICE_NOTICE, height=42)
    else:
        components.html(ui.NO_AR_VOICE_NOTICE, height=42)


def turn_meta(m):
    """Caption under a reply: language tag + timings (all values produced by our own code)."""
    stt = "typed" if m.get("stt_ms") is None else f"STT {int(m['stt_ms'])} ms"
    llm = f"LLM {int(m['llm_ms'])} ms" if m.get("llm_ms") is not None else "LLM –"
    return f"**{'AR' if m.get('lang') == 'ar' else 'EN'}** · {stt} · {llm}"


def run_demo():
    from limits import clean_text, validate_audio
    from pipeline import LANGUAGE_CHOICES, run_text_turn, run_turn

    ss = st.session_state
    ss.setdefault("history", [])     # list of dicts {q, a, lang, stt_ms, llm_ms}; last 5 are memory
    ss.setdefault("turns_used", 0)
    ss.setdefault("notice", None)
    ss.setdefault("speak_now", False)
    ss.setdefault("autoplay", True)
    ss.setdefault("rate", 1.0)
    counter = daily_counter()

    st.markdown(ui.CSS, unsafe_allow_html=True)
    st.markdown(ui.HEADER, unsafe_allow_html=True)

    left = max(0, config.MAX_TURNS - ss.turns_used)
    daily_full = counter.reached(config.MAX_DAILY_TURNS)
    can_ask = left > 0 and not daily_full
    pending_text = None
    audio = None
    lang_label = "Auto"

    def chips():
        """The 4 'Try asking' examples; returns the clicked one (or None)."""
        clicked = None
        cols = st.columns(2)
        for i, example in enumerate(ui.EXAMPLES):
            if cols[i % 2].button(example, key=f"ex_{i}", use_container_width=True):
                clicked = example
        return clicked

    # ---------- sidebar ----------
    with st.sidebar:
        st.markdown(ui.HOW_IT_WORKS)
        st.divider()
        st.markdown("**Turns left**")
        st.progress(left / config.MAX_TURNS, text=f"{left} of {config.MAX_TURNS} turns left this session")
        st.divider()
        st.markdown("**Settings**")
        st.toggle("Auto-play voice", key="autoplay")
        st.slider("Voice speed", min_value=0.8, max_value=1.3, step=0.05, key="rate")
        if st.button("🗑️ New conversation", key="new_conv", use_container_width=True,
                     help="Clears the chat and memory. Turns already used stay counted."):
            ss.history = []
            ss.notice = None
            ss.speak_now = False
            st.rerun()
        st.markdown(ui.FOOTER, unsafe_allow_html=True)

    # ---------- conversation (or welcome block when empty) ----------
    if any(m.get("lang") == "ar" for m in ss.history):
        no_arabic_voice_notice()
    if not ss.history:
        with st.container(border=True):
            st.markdown(ui.WELCOME_ANCHOR, unsafe_allow_html=True)
            st.markdown(ui.WELCOME, unsafe_allow_html=True)
            if can_ask:
                with st.container(key="chips"):
                    pending_text = chips()
        st.markdown(ui.FOOTER, unsafe_allow_html=True)
    else:
        last = len(ss.history) - 1
        for i, m in enumerate(ss.history):
            with st.chat_message("user"):
                st.markdown(plain(m["q"]))
            with st.chat_message("assistant"):
                st.markdown(plain(m["a"]))
                c1, c2 = st.columns([1, 4], vertical_alignment="center")
                with c1:
                    tts_frame(m["a"], autoplay=(i == last and ss.speak_now and ss.autoplay), rate=ss.rate)
                c2.caption(turn_meta(m))
        if ss.speak_now:                       # a new reply just arrived: bring it above the dock
            scroll_to_latest()
        ss.speak_now = False
    status_box = st.empty()

    # ---------- input dock (pinned to the bottom) ----------
    with st.bottom:
        if ss.notice:
            st.warning(ss.notice)
            ss.notice = None
        if daily_full:
            st.info(DAILY_LIMIT_MSG)
        elif left <= 0:
            st.info(f"You've used all {config.MAX_TURNS} turns for this session. "
                    "Run the app locally for unlimited use.")
        else:
            c1, c2 = st.columns([3, 2], vertical_alignment="center")
            with c1:
                lang_label = st.segmented_control(
                    "Speech language", list(LANGUAGE_CHOICES), default="Auto", required=True,
                    key="stt_lang", label_visibility="collapsed",
                    help=f"Language of your voice question (max {int(config.MAX_RECORD_SECONDS)} s). "
                         "Auto detects Arabic or English.") or "Auto"
            c2.caption(f"{left}/{config.MAX_TURNS} turns left")
            if ss.history:
                with st.expander("💡 Try asking"):
                    pending_text = chips() or pending_text
            sent = st.chat_input(ui.INPUT_PLACEHOLDER, key="ask", accept_audio=True, audio_sample_rate=16000,
                                 max_chars=config.MAX_TEXT_CHARS,
                                 max_upload_size=max(1, int(config.MAX_AUDIO_BYTES // (1024 * 1024))),
                                 submit_mode="disable")
            if sent is not None:
                if getattr(sent, "audio", None) is not None:
                    audio = sent.audio                 # voice wins if both were sent
                else:
                    pending_text = sent if isinstance(sent, str) else (getattr(sent, "text", "") or "")

    # ---------- process a new turn (after the page is drawn) ----------
    if not can_ask or (pending_text is None and audio is None):
        return

    def reset(notice=None):
        ss.notice = notice
        st.rerun()

    def finish(entry):
        ss.history.append(entry)
        ss.history = ss.history[-config.MAX_TURNS:]
        ss.turns_used += 1
        ss.speak_now = True
        reset()

    STEPS = {"transcribing": ("Transcribing…", "📝 Transcribing"), "thinking": ("Thinking…", "🧠 Thinking")}

    if pending_text is not None:                       # typed or example chip: no Whisper
        text, problem = clean_text(pending_text)
        if problem:
            reset(problem)
        if not counter.try_acquire(config.MAX_DAILY_TURNS):
            reset(DAILY_LIMIT_MSG)
        answer = lang = llm_ms = error = None
        try:
            with status_box.status("Thinking…", expanded=True) as box:
                def step(name):
                    box.update(label=STEPS[name][0])
                    box.write(STEPS[name][1])
                answer, lang, llm_ms = run_text_turn(text, ss.history, on_step=step)
                box.write("🔊 Speaking")
                box.update(label="Speaking…", state="complete")
        except LLMError as e:
            error = str(e)
        except Exception:
            error = GENERIC_ERROR
        if error:
            counter.release()
            reset(error)
        finish({"q": text, "a": answer, "lang": lang, "stt_ms": None, "llm_ms": llm_ms})

    data = audio.getvalue()                            # voice turn
    problem = validate_audio(data)                     # size + duration, checked here on the server
    if problem:
        reset(problem)
    if not counter.try_acquire(config.MAX_DAILY_TURNS):
        reset(DAILY_LIMIT_MSG)                         # no Groq call
    heard = answer = llm_ms = error = None
    try:
        with status_box.status("Listening…", expanded=True) as box:
            box.write("🎙️ Listening: recording received")

            def step(name):
                box.update(label=STEPS[name][0])
                box.write(STEPS[name][1])
            heard, answer, llm_ms = run_turn(data, LANGUAGE_CHOICES.get(lang_label, "auto"), ss.history,
                                             counter, config.MAX_DAILY_TURNS, on_step=step)
            if answer:
                box.write("🔊 Speaking")
                box.update(label="Speaking…", state="complete")
    except (STTError, LLMError) as e:
        error = str(e)                                 # fixed, user-safe messages
    except Exception:
        error = GENERIC_ERROR                          # never show raw exception text
    if error:
        counter.release()                              # failed turn doesn't count (retries already made still do)
        reset(error)
    if not heard["text"]:
        reset("I couldn't hear any words. Please try again.")
    finish({"q": heard["text"], "a": answer, "lang": heard["language"],
            "stt_ms": heard.get("stt_ms"), "llm_ms": llm_ms})


def run_demo_safe():
    """Last line of defence: any unexpected error is logged server-side and visitors see one fixed,
    bilingual message (no traceback, no file paths). st.rerun()/st.stop() raise BaseException
    subclasses, so they pass through untouched."""
    try:
        run_demo()
    except Exception as e:
        log.exception("Unhandled error in demo page (%s)", type(e).__name__)
        st.error(APP_ERROR, icon="⚠️")


if config.MODE == "demo":
    run_demo_safe()
else:
    run_local()

import streamlit as st
import streamlit.components.v1 as components

import config
import ui_static as ui
from llm import LLMError, get_llm_response
from speech_input import DAILY_LIMIT_MSG, STTError

st.set_page_config(page_title="Voice Assistant Agent", page_icon="🎤", layout="centered")

MD_SPECIAL = set("\\`*_{}[]()#+-.!|<>~$:")
GENERIC_ERROR = "Something went wrong. Please try again."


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


def tts_frame(text, autoplay, rate):
    """Speech widget: fixed HTML, every model-derived value inside is JSON-encoded (speech_output)."""
    from speech_output import browser_tts_html

    if hasattr(st, "iframe"):
        st.iframe(browser_tts_html(text, autoplay=autoplay, rate=rate), height=54)
    else:  # older Streamlit
        components.html(browser_tts_html(text, autoplay=autoplay, rate=rate), height=54)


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
    ss.setdefault("rec_n", 0)        # bump to reset the recorder widget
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
            ss.rec_n += 1
            st.rerun()

    # ---------- record area (hero) ----------
    audio = None
    lang_label = "Auto"
    pending_text = None
    with st.container(border=True):
        st.markdown(ui.HERO_ANCHOR, unsafe_allow_html=True)
        if daily_full:
            st.info(DAILY_LIMIT_MSG)
        elif left <= 0:
            st.info(f"You've used all {config.MAX_TURNS} turns for this session. "
                    "Run the app locally for unlimited use.")
        else:
            lang_label = st.segmented_control("Speech language", list(LANGUAGE_CHOICES), default="Auto",
                                              required=True, key="stt_lang") or "Auto"
            audio = st.audio_input("Record your question · سجّل سؤالك", sample_rate=16000,
                                   key=f"rec_{ss.rec_n}")
            st.caption(f"{left} of {config.MAX_TURNS} turns left · max {int(config.MAX_RECORD_SECONDS)} s per recording")
        status_box = st.empty()
        if ss.notice:
            st.warning(ss.notice)
            ss.notice = None

    # ---------- try asking + typed question ----------
    if can_ask:
        st.caption("TRY ASKING")
        cols = st.columns(2)
        for i, example in enumerate(ui.EXAMPLES):
            if cols[i % 2].button(example, key=f"ex_{i}", use_container_width=True):
                pending_text = example
        with st.form("typed", clear_on_submit=True, border=False):
            c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
            typed = c1.text_input("Or type your question / أو اكتب سؤالك", max_chars=config.MAX_TEXT_CHARS,
                                  placeholder="Type here… · اكتب هنا…")
            if c2.form_submit_button("Send", use_container_width=True):
                pending_text = typed

    # ---------- conversation ----------
    if ss.history:
        st.caption("CONVERSATION")
        last = len(ss.history) - 1
        for i, m in enumerate(ss.history):
            with st.chat_message("user"):
                st.markdown(plain(m["q"]))
            with st.chat_message("assistant"):
                st.markdown(plain(m["a"]))
                tts_frame(m["a"], autoplay=(i == last and ss.speak_now and ss.autoplay), rate=ss.rate)
                st.caption(turn_meta(m))
        ss.speak_now = False

    st.markdown(ui.FOOTER, unsafe_allow_html=True)

    # ---------- process a new turn (after the page is drawn) ----------
    if not can_ask or (pending_text is None and audio is None):
        return

    def reset(notice=None):
        ss.notice = notice
        ss.rec_n += 1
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


if config.MODE == "demo":
    run_demo()
else:
    run_local()

import streamlit as st
import streamlit.components.v1 as components

import config
from llm import LLMError, get_llm_response
from speech_input import DAILY_LIMIT_MSG, STTError

st.set_page_config(page_title="Voice Assistant Agent", page_icon="🎤", layout="centered")
st.title("🎤 Voice Assistant Agent")


def run_local():
    from database import get_recent_conversation, save_conversation
    from speech_input import recognize_speech
    from speech_output import speak_text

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
        st.success(f"✅ You said: {query}")

        try:
            with st.spinner("Thinking..."):
                response, status, ms = get_llm_response(query, get_recent_conversation(config.MEMORY_TURNS))
        except LLMError as e:
            st.error(str(e))
            save_conversation(query, None, "error", 0)
            return

        st.markdown(f"**🤖 Response:** {response}")
        st.markdown(f"⏱️ *Status:* `{status}` – *Response time:* `{ms} ms`")
        if not speak_text(response):
            st.warning("Could not play the voice reply (pyttsx3 not available).")
        if not save_conversation(query, response, status, ms):
            st.warning("⚠️ Failed to log this conversation.")


MD_SPECIAL = set("\\`*_{}[]()#+-.!|<>~$:")
GENERIC_ERROR = "Something went wrong. Please try again."


def plain(text):
    """Escape Markdown so model/transcript text is shown literally (no links, images, HTML, LaTeX)."""
    return "".join("\\" + c if c in MD_SPECIAL else c for c in str(text))


@st.cache_resource
def daily_counter():
    """One counter shared by every session of this app process."""
    from limits import DailyCounter

    return DailyCounter()


def run_demo():
    from limits import validate_audio
    from pipeline import LANGUAGE_CHOICES, run_turn
    from speech_output import browser_tts_html

    ss = st.session_state
    ss.setdefault("history", [])     # list of (question, answer); last 5 are sent as memory
    ss.setdefault("turns_used", 0)
    ss.setdefault("rec_n", 0)        # bump to reset the recorder widget
    ss.setdefault("notice", None)
    ss.setdefault("speak_now", False)
    counter = daily_counter()

    st.caption(
        f"Demo · Groq Whisper + {config.GROQ_LLM_MODEL} · voice by your browser · "
        f"remembers the last {config.MEMORY_TURNS} turns · English / العربية"
    )

    for q, a in ss.history:
        with st.chat_message("user"):
            st.markdown(plain(q))
        with st.chat_message("assistant"):
            st.markdown(plain(a))

    if ss.history:
        # Fixed HTML; every model-derived value inside is JSON-encoded (see speech_output).
        widget = browser_tts_html(ss.history[-1][1], autoplay=ss.speak_now)
        if hasattr(st, "iframe"):
            st.iframe(widget, height=50)
        else:  # older Streamlit
            components.html(widget, height=50)
        ss.speak_now = False

    if ss.notice:
        st.warning(ss.notice)
        ss.notice = None

    if counter.reached(config.MAX_DAILY_TURNS):
        st.info(DAILY_LIMIT_MSG)
        return

    left = config.MAX_TURNS - ss.turns_used
    if left <= 0:
        st.info(f"You've used all {config.MAX_TURNS} voice turns for this session. "
                "Run the app locally for unlimited use.")
        return

    st.caption(f"{left} of {config.MAX_TURNS} voice turns left · max {int(config.MAX_RECORD_SECONDS)} s per recording")
    lang_label = st.radio("Speech language", list(LANGUAGE_CHOICES), horizontal=True, key="stt_lang")
    audio = st.audio_input("Record your question (English or Arabic)", sample_rate=16000, key=f"rec_{ss.rec_n}")
    if audio is None:
        return

    def reset(notice=None):
        ss.notice = notice
        ss.rec_n += 1
        st.rerun()

    data = audio.getvalue()
    problem = validate_audio(data)          # size + duration, checked here on the server
    if problem:
        reset(problem)
    if not counter.try_acquire(config.MAX_DAILY_TURNS):
        reset(DAILY_LIMIT_MSG)              # no Groq call

    question = answer = error = None
    try:
        with st.spinner("Transcribing and thinking..."):
            heard, answer = run_turn(data, LANGUAGE_CHOICES[lang_label], ss.history,
                                     counter, config.MAX_DAILY_TURNS)
        question = heard["text"]
    except (STTError, LLMError) as e:
        error = str(e)                      # fixed, user-safe messages
    except Exception:
        error = GENERIC_ERROR               # never show raw exception text

    if error:
        counter.release()                   # failed turn doesn't count (Whisper retries already made still do)
        reset(error)
    if not question:
        reset("I couldn't hear any words. Please try again.")

    ss.history.append((question, answer))
    ss.history = ss.history[-config.MAX_TURNS:]
    ss.turns_used += 1
    ss.speak_now = True
    reset()


if config.MODE == "demo":
    run_demo()
else:
    run_local()

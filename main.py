import streamlit as st
import streamlit.components.v1 as components

import config
from llm import LLMError, get_llm_response
from speech_input import STTError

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


def run_demo():
    from speech_input import transcribe_groq, wav_duration
    from speech_output import browser_tts_html

    ss = st.session_state
    ss.setdefault("history", [])     # list of (question, answer); last 5 are sent as memory
    ss.setdefault("turns_used", 0)
    ss.setdefault("rec_n", 0)        # bump to reset the recorder widget
    ss.setdefault("notice", None)
    ss.setdefault("speak_now", False)

    st.caption(
        f"Demo · Groq Whisper + {config.GROQ_LLM_MODEL} · voice by your browser · "
        f"remembers the last {config.MEMORY_TURNS} turns · English / العربية"
    )

    for q, a in ss.history:
        with st.chat_message("user"):
            st.write(q)
        with st.chat_message("assistant"):
            st.write(a)

    if ss.history:
        components.html(browser_tts_html(ss.history[-1][1], autoplay=ss.speak_now), height=50)
        ss.speak_now = False

    if ss.notice:
        st.warning(ss.notice)
        ss.notice = None

    left = config.MAX_TURNS - ss.turns_used
    if left <= 0:
        st.info(f"You've used all {config.MAX_TURNS} voice turns for this session. "
                "Reload the page later to start over, or run the app locally for unlimited use.")
        return

    st.caption(f"{left} of {config.MAX_TURNS} voice turns left · max {int(config.MAX_RECORD_SECONDS)} s per recording")
    audio = st.audio_input("Record your question (English or Arabic)", key=f"rec_{ss.rec_n}")
    if audio is None:
        return

    def reset(notice=None):
        ss.notice = notice
        ss.rec_n += 1
        st.rerun()

    data = audio.getvalue()
    seconds = wav_duration(data)
    if seconds is not None and seconds > config.MAX_RECORD_SECONDS:
        reset(f"That recording is {seconds:.0f} s. Please keep it under {int(config.MAX_RECORD_SECONDS)} s.")
    if seconds is not None and seconds < 0.5:
        reset("That recording was too short. Please try again.")

    try:
        with st.spinner("Transcribing..."):
            question = transcribe_groq(data)
        if not question:
            reset("I couldn't hear any words. Please try again.")
        with st.spinner("Thinking..."):
            answer, _, _ = get_llm_response(question, ss.history, mode="demo")
    except (STTError, LLMError) as e:
        reset(str(e))  # failed calls don't count as a turn

    ss.history.append((question, answer))
    ss.history = ss.history[-config.MAX_TURNS:]
    ss.turns_used += 1
    ss.speak_now = True
    reset()


if config.MODE == "demo":
    run_demo()
else:
    run_local()

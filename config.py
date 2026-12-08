"""Settings: Streamlit secrets first, then environment / .env, then defaults.

Keys are read here and never printed or logged.
"""
import os

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass


def get(name, default=None):
    try:
        import streamlit as st

        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets.toml, or not running under Streamlit
        pass
    value = os.environ.get(name)
    return value if value not in (None, "") else default


MODE = (get("ASSISTANT_MODE", "local") or "local").strip().lower()

# Local mode
OLLAMA_URL = get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = get("OLLAMA_MODEL", "mistral")
VOSK_MODEL_PATH = get("VOSK_MODEL_PATH", "vosk-model-small-en-us-0.15")

# Demo mode (Groq). Never qwen/qwen3.8-27b (shop bot) or openai/gpt-oss-120b (medical bot).
# llama-3.3-70b-versatile is not available on the free tier (model_not_found).
GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_LLM_MODEL = get("GROQ_LLM_MODEL", "openai/gpt-oss-20b")
GROQ_STT_MODEL = get("GROQ_STT_MODEL", "whisper-large-v3-turbo")        # language detection + English
# Arabic speech: whisper-large-v3 understood Egyptian dialect clearly better than turbo in an A/B on
# real recordings. Set it equal to GROQ_STT_MODEL to skip the extra call in Auto mode.
GROQ_STT_MODEL_AR = get("GROQ_STT_MODEL_AR", "whisper-large-v3")
STT_PROMPT_MODES = ("off", "generic", "context")


def _stt_prompt_mode(value):
    """Whisper prompt for Arabic: off (default; prompts made large-v3 hallucinate in the A/B),
    generic (common Egyptian words), context (generic + the previous user turn)."""
    value = str(value).strip().lower()
    return value if value in STT_PROMPT_MODES else "off"


GROQ_STT_PROMPT = _stt_prompt_mode(get("GROQ_STT_PROMPT", "off"))
FORBIDDEN_GROQ_MODELS = {"qwen/qwen3.8-27b", "openai/gpt-oss-120b"}


def _reasoning_effort(value):
    value = (value or "low").strip().lower()
    return value if value in ("low", "medium", "high") else "low"


def _int_in(value, default, lo, hi):
    try:
        return max(lo, min(hi, int(float(value))))
    except (TypeError, ValueError):
        return default


# gpt-oss is a reasoning model: keep thinking short for fast spoken answers (secrets-configurable)
GROQ_REASONING_EFFORT = _reasoning_effort(get("GROQ_REASONING_EFFORT", "low"))
# includes reasoning tokens; 300 is plenty for a 1-3 sentence answer (live: 7-31 reasoning tokens)
GROQ_MAX_COMPLETION_TOKENS = _int_in(get("GROQ_MAX_COMPLETION_TOKENS", "300"), 300, 50, 4096)
GROQ_CONNECT_TIMEOUT = _int_in(get("GROQ_CONNECT_TIMEOUT", "5"), 5, 1, 30)   # seconds
GROQ_CONNECT_RETRIES = _int_in(get("GROQ_CONNECT_RETRIES", "1"), 1, 0, 2)    # hard cap 2

MEMORY_TURNS = 5
MAX_TURNS = int(get("MAX_TURNS", "10"))
MAX_RECORD_SECONDS = float(get("MAX_RECORD_SECONDS", "30"))
MAX_DAILY_TURNS = int(get("MAX_DAILY_TURNS", "150"))       # shared by ALL sessions (in-memory)
MAX_AUDIO_BYTES = int(float(get("MAX_AUDIO_MB", "2")) * 1024 * 1024)
MAX_TEXT_CHARS = int(get("MAX_TEXT_CHARS", "300"))           # typed / example-chip questions
REQUEST_TIMEOUT = 30


def groq_key():
    return get("GROQ_API_KEY")

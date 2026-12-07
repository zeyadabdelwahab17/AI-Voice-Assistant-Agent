"""STATIC HTML/CSS for the demo page ("Studio" design).

Rule: everything here is a fixed constant. Never format user input, transcripts or LLM replies
into these strings; they are the only values allowed with unsafe_allow_html (tests enforce it).
"""

REPO_URL = "https://github.com/zeyadabdelwahab17/AI-Voice-Assistant-Agent"

ACCENT = "#7C5CFF"

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@400;500;600;700&display=swap');

html, body, .stApp, .stMarkdown, p, li, label, h1, h2, h3, h4, input, textarea,
button p, [data-testid="stCaptionContainer"], [data-testid="stWidgetLabel"] {
  font-family: 'IBM Plex Sans Arabic', 'Segoe UI', system-ui, sans-serif !important;
}
/* keep Streamlit's icon font for its own icons */
[data-testid="stIconMaterial"], .material-symbols-rounded {
  font-family: 'Material Symbols Rounded' !important;
}

/* centered column, max ~760px */
[data-testid="stMainBlockContainer"], .block-container { max-width: 760px; padding-top: 2.2rem; }

/* header */
.va-header h1 { font-size: 2.1rem; font-weight: 700; margin: 0; letter-spacing: -0.01em; }
.va-header .va-ar { font-size: 1.15rem; color: #B9B3FF; margin: .15rem 0 .4rem; direction: rtl; text-align: left; }
.va-header .va-ar span { unicode-bidi: isolate; }
.va-header .va-tag { color: #A7A7B5; margin: 0 0 .7rem; }
.va-badge { display: inline-block; font-size: .78rem; padding: .18rem .6rem; border-radius: 999px;
  margin: 0 .35rem .35rem 0; border: 1px solid #7C5CFF66; color: #E8E8EE; background: #7C5CFF1F; }
.va-badge.muted { border-color: #2C2D38; background: #17181F; color: #A7A7B5; }

/* hero / record card */
[data-testid="stVerticalBlockBorderWrapper"]:has(.va-hero-anchor) {
  border-color: #7C5CFF55 !important;
  background: linear-gradient(180deg, #7C5CFF14 0%, #17181F00 70%);
}
.va-section { font-size: .78rem; text-transform: uppercase; letter-spacing: .08em; color: #8E8EA0;
  margin: 0 0 .35rem; }

/* chat bubbles: direction follows each paragraph's first strong character (= dir="auto") */
[data-testid="stChatMessageContent"] p, [data-testid="stChatMessageContent"] li {
  unicode-bidi: plaintext; text-align: start;
}
[data-testid="stChatMessage"] { border-radius: 14px; padding: .7rem .85rem; }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) { background: #17181F; }
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) {
  background: #7C5CFF12; border: 1px solid #7C5CFF33;
}

/* example chips */
.va-chips + div button, div[data-testid="stHorizontalBlock"] button[kind="secondary"] { border-radius: 999px; }
[data-testid="stTextInput"] input { unicode-bidi: plaintext; }

/* footer */
.va-footer { text-align: center; color: #8E8EA0; font-size: .85rem; margin-top: 2.2rem;
  padding-top: 1rem; border-top: 1px solid #23242E; }
.va-footer a { color: #B9B3FF; text-decoration: none; }

@media (max-width: 480px) {
  [data-testid="stMainBlockContainer"], .block-container { padding-left: 1rem; padding-right: 1rem; padding-top: 1.2rem; }
  .va-header h1 { font-size: 1.6rem; }
}
</style>
"""

HEADER = """
<div class="va-header">
  <h1>Voice Assistant Agent</h1>
  <p class="va-ar"><span>مساعد صوتي بالعربي والإنجليزي</span></p>
  <p class="va-tag">Talk or type in Arabic or English. Get a short spoken answer.</p>
  <span class="va-badge">☁️ Cloud demo</span><span class="va-badge muted">💻 Offline version available</span>
</div>
"""

HERO_ANCHOR = '<span class="va-hero-anchor"></span>'

FOOTER = f"""
<div class="va-footer">
  <a href="{REPO_URL}" target="_blank" rel="noopener noreferrer">GitHub repo</a>
  &nbsp;·&nbsp; Built by Zeyad Abdelwahab
</div>
"""

HOW_IT_WORKS = """
**How it works**

🎙️ Mic → 📝 Groq Whisper → 🧠 gpt-oss-20b → 🔊 Browser voice

**Demo (this page)**
- Groq Whisper · gpt-oss-20b · your browser's voice
- Audio and text are sent to Groq

**Offline version**
- Vosk · Ollama · pyttsx3
- Data never leaves the machine
"""

# Example questions ("Try asking"): 2 Arabic, 2 English
EXAMPLES = [
    "ما هي عاصمة اليابان؟",
    "اقترح عليّ عشاء سريع وصحي",
    "What is the tallest mountain in the world?",
    "Explain AI in one sentence.",
]

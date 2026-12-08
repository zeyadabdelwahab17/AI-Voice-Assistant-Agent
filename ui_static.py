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

/* header sound-wave: 5 bars, subtle; static CSS only */
.va-title { display: flex; align-items: center; gap: .7rem; }
.va-wave { display: inline-flex; align-items: center; gap: 3px; height: 26px; }
.va-wave i { display: block; width: 4px; height: 100%; border-radius: 2px; background: #7C5CFF;
  transform-origin: center; transform: scaleY(.3); opacity: .85; animation: va-bar 1.3s ease-in-out infinite; }
.va-wave i:nth-child(2) { animation-delay: -1.1s; }
.va-wave i:nth-child(3) { animation-delay: -0.9s; }
.va-wave i:nth-child(4) { animation-delay: -0.7s; }
.va-wave i:nth-child(5) { animation-delay: -0.5s; }
@keyframes va-bar { 0%, 100% { transform: scaleY(.3); } 50% { transform: scaleY(1); } }
@media (prefers-reduced-motion: reduce) {
  .va-wave i { animation: none; }
  .va-wave i:nth-child(2), .va-wave i:nth-child(4) { transform: scaleY(.65); }
  .va-wave i:nth-child(3) { transform: scaleY(.9); }
}

/* welcome block (empty state) */
[data-testid="stVerticalBlockBorderWrapper"]:has(.va-welcome-anchor) {
  border-color: #7C5CFF55 !important;
  background: linear-gradient(180deg, #7C5CFF14 0%, #17181F00 80%);
}

/* input dock (st.bottom) */
[data-testid="stBottomBlockContainer"] { max-width: 760px; padding-top: .6rem; padding-bottom: 1rem; }
[data-testid="stBottom"] > div { background: #0E0F13; border-top: 1px solid #23242E; }
[data-testid="stBottom"] [data-testid="stCaptionContainer"] { margin-top: -.2rem; }
[data-testid="stChatInput"] textarea { unicode-bidi: plaintext; }
[data-testid="stBottom"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; align-items: center; gap: .6rem; }
[data-testid="stBottom"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] { min-width: 0 !important; width: auto !important; }
[data-testid="stBottom"] [data-testid="stExpander"] summary { padding-top: .35rem; padding-bottom: .35rem; }

/* reply row: play button + meta on one line, also on phones */
[data-testid="stChatMessage"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: .6rem; align-items: center; }
[data-testid="stChatMessage"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] { min-width: 0 !important; width: auto !important; flex: 0 1 auto !important; }
[data-testid="stChatMessage"] iframe { display: block; }
[data-testid="stChatMessage"] [data-testid="stCaptionContainer"] { white-space: nowrap; }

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
.st-key-chips button, [data-testid="stExpander"] button[kind="secondary"] { border-radius: 999px; }

/* footer (sidebar, and main page in the empty state) */
.va-footer { text-align: center; color: #8E8EA0; font-size: .85rem; margin-top: 1.2rem;
  padding-top: .8rem; border-top: 1px solid #23242E; }
.va-footer a { color: #B9B3FF; text-decoration: none; }

@media (max-width: 480px) {
  [data-testid="stMainBlockContainer"], .block-container { padding-left: 1rem; padding-right: 1rem; padding-top: 1.2rem; }
  .va-header h1 { font-size: 1.55rem; }
  .va-wave { height: 20px; }
  [data-testid="stBottomBlockContainer"] { padding-left: .8rem; padding-right: .8rem; padding-bottom: .6rem; }
}
</style>
"""

HEADER = """
<div class="va-header">
  <div class="va-title"><h1>Voice Assistant Agent</h1>
    <span class="va-wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span></div>
  <p class="va-ar"><span>مساعد صوتي بالعربي والإنجليزي</span></p>
  <p class="va-tag">Talk or type in Arabic or English. Get a short spoken answer.</p>
  <span class="va-badge">☁️ Cloud demo</span><span class="va-badge muted">💻 Offline version available</span>
</div>
"""

WELCOME_ANCHOR = '<span class="va-welcome-anchor"></span>'

WELCOME = """
<p style="margin:0 0 .2rem;font-weight:600;font-size:1.05rem">👋 Ask me anything, by voice or text</p>
<p style="margin:0 0 .6rem;color:#A7A7B5">Use the mic or the box at the bottom, or try one of these:</p>
"""

# Shown ONCE (per tab) when a reply is Arabic and the browser has no Arabic voice. Static; it runs in
# its own frame and collapses that frame when it is not needed or after it is dismissed.
NO_AR_VOICE_NOTICE = """
<style>
  html, body { margin: 0; background: transparent; }
  #n { display: none; align-items: center; gap: 10px; font: 13px 'Segoe UI', sans-serif; color: #E8E8EE;
       background: #7C5CFF1F; border: 1px solid #7C5CFF66; border-radius: 10px; padding: 7px 10px; }
  #n span { flex: 1; }
  #x { background: none; border: 0; color: #B9B3FF; font-size: 16px; cursor: pointer; padding: 0 4px; }
</style>
<div id="n" role="status"><span>🔇 No Arabic voice in this browser. Try Microsoft Edge for Arabic speech.</span>
  <button id="x" aria-label="Dismiss">✕</button></div>
<script>
const KEY = "va-no-ar-voice-dismissed";
function collapse() {
  try {
    const f = window.frameElement;
    const box = f && f.closest('[data-testid="stElementContainer"]');
    (box || f).style.display = "none";
  } catch (e) { document.getElementById("n").style.display = "none"; }
}
function decide() {
  const s = window.speechSynthesis;
  const hasAr = s && s.getVoices().some(v => String(v.lang || "").replace("_", "-").toLowerCase().startsWith("ar"));
  let dismissed = false;
  try { dismissed = sessionStorage.getItem(KEY) === "1"; } catch (e) {}
  if (hasAr || dismissed) { collapse(); return; }
  const n = document.getElementById("n");
  n.style.display = "flex";
  try { window.frameElement.style.height = (n.offsetHeight + 2) + "px"; } catch (e) {}
}
document.getElementById("x").onclick = () => { try { sessionStorage.setItem(KEY, "1"); } catch (e) {} collapse(); };
const s = window.speechSynthesis;
if (s && s.getVoices().length) decide();
else { if (s) s.onvoiceschanged = () => { s.onvoiceschanged = null; decide(); }; setTimeout(decide, 1500); }
</script>
"""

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

# Rendered (in a 1px frame) only right after a new reply: scrolls the chat so the newest reply sits
# just above the input dock, then hides its own frame. Static; no user content.
SCROLL_TO_LATEST = """
<script>
function go() {
  try {
    const doc = window.parent.document;
    const msgs = doc.querySelectorAll('[data-testid="stChatMessage"]');
    if (!msgs.length) return;
    let el = msgs[msgs.length - 1].parentElement;
    while (el && el !== doc.body) {
      const st = window.parent.getComputedStyle(el);
      if (/(auto|scroll)/.test(st.overflowY) && el.scrollHeight > el.clientHeight) { el.scrollTop = el.scrollHeight; break; }
      el = el.parentElement;
    }
    window.parent.scrollTo(0, doc.documentElement.scrollHeight);
  } catch (e) {}
}
setTimeout(go, 250); setTimeout(go, 900);
setTimeout(() => { try { const f = window.frameElement;
  (f.closest('[data-testid="stElementContainer"]') || f).style.display = "none"; } catch (e) {} }, 1000);
</script>
"""

# Bottom dock
INPUT_PLACEHOLDER = "Type or tap 🎙️ · اكتب أو سجّل"

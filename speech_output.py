"""Voice output: pyttsx3 on the local machine, or the browser's speechSynthesis in demo mode."""
import html
import json

from llm import is_arabic

# Voice preference per reply language: exact locale first, then any voice of that language.
VOICE_PREFS = {"ar": ["ar-EG", "ar"], "en": ["en-US", "en"]}
NO_VOICE_NOTE = {
    "ar": "No Arabic voice in this browser. Try Microsoft Edge for Arabic speech.",
    "en": "No English voice in this browser.",
}

# Pure function (no DOM), also run by tests/test_offline.py under Node.
# voices: [{lang: "ar-EG", ...}], prefs: ["ar-EG", "ar"]. Returns a voice or null.
PICK_VOICE_JS = """
function pickVoice(voices, prefs) {
  const norm = (l) => String(l || "").replace("_", "-").toLowerCase();
  for (const pref of prefs) {
    const p = pref.toLowerCase();
    const exact = p.includes("-");
    const hit = voices.find(v => exact ? norm(v.lang) === p
                                       : (norm(v.lang) === p || norm(v.lang).startsWith(p + "-")));
    if (hit) return hit;
  }
  return null;
}
"""


def speak_text(text):
    """Local mode: speak through the system TTS engine (imported lazily)."""
    try:
        import pyttsx3
    except ImportError:
        return False
    try:
        engine = pyttsx3.init()
        engine.setProperty("rate", 150)
        engine.say(text)
        engine.runAndWait()
        return True
    except Exception:
        return False


def _js_literal(value):
    """JSON for embedding inside <script>: model text can't close the tag or inject HTML."""
    s = json.dumps(value)  # ensure_ascii=True also escapes U+2028/U+2029
    return s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def browser_tts_html(text, autoplay=True):
    """Demo mode: HTML/JS that reads `text` aloud with the browser's built-in voices.

    Browsers may block speech that was not started by a click inside the frame, so a
    play button is always shown as well. All dynamic values are encoded.
    """
    lang = "ar" if is_arabic(text) else "en"
    label = html.escape("🔊 تشغيل الرد" if lang == "ar" else "🔊 Play reply")
    payload = _js_literal({
        "text": text,
        "prefs": VOICE_PREFS[lang],
        "note": NO_VOICE_NOTE[lang],
        "auto": bool(autoplay),
    })
    return f"""
<button id="say" style="font:14px sans-serif;padding:6px 14px;border-radius:8px;border:1px solid #ccc;cursor:pointer">{label}</button>
<span id="note" style="font:12px sans-serif;color:#888;margin-left:8px"></span>
<script>
{PICK_VOICE_JS}
const p = {payload};
const synth = window.speechSynthesis;
const note = (t) => {{ document.getElementById('note').textContent = t; }};
function say() {{
  if (!synth) {{ note('Speech is not supported in this browser.'); return; }}
  const v = pickVoice(synth.getVoices(), p.prefs);
  if (!v) {{ note(p.note); return; }}
  synth.cancel();
  const u = new SpeechSynthesisUtterance(p.text);
  u.voice = v;
  u.lang = v.lang;
  synth.speak(u);
}}
document.getElementById('say').onclick = say;
if (synth) {{
  const start = () => {{ if (p.auto) say(); else if (!pickVoice(synth.getVoices(), p.prefs)) note(p.note); }};
  if (synth.getVoices().length) start(); else synth.onvoiceschanged = () => {{ synth.onvoiceschanged = null; start(); }};
}}
</script>
"""

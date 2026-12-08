"""Voice output: pyttsx3 on the local machine, or the browser's speechSynthesis in demo mode."""
import html
import json

from llm import is_arabic

# Voice preference per reply language: exact locale first, then any voice of that language.
VOICE_PREFS = {"ar": ["ar-EG", "ar"], "en": ["en-US", "en"]}
# Short tooltip on the 🔊 button when it can't speak (the full Arabic notice is shown once, ui_static).
NO_VOICE_NOTE = {
    "ar": "No Arabic voice in this browser",
    "en": "No English voice in this browser",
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


def clamp_rate(rate):
    """Speech speed for speechSynthesis, always a float in 0.5-2.0 (UI slider is 0.8-1.3)."""
    try:
        r = float(rate)
    except (TypeError, ValueError):
        return 1.0
    return 1.0 if r != r else min(2.0, max(0.5, r))  # r != r catches NaN


def browser_tts_html(text, autoplay=True, rate=1.0):
    """Demo mode: HTML/JS that reads `text` aloud with the browser's built-in voices.

    Browsers may block speech that was not started by a click inside the frame, so a
    play button is always shown as well. All dynamic values are encoded.
    """
    lang = "ar" if is_arabic(text) else "en"
    label = html.escape("🔊 تشغيل" if lang == "ar" else "🔊 Play")
    payload = _js_literal({
        "text": text,
        "prefs": VOICE_PREFS[lang],
        "note": NO_VOICE_NOTE[lang],
        "auto": bool(autoplay),
        "rate": clamp_rate(rate),
    })
    return f"""
<style>
  html, body {{ margin: 0; padding: 0; height: 100%; overflow: hidden; background: transparent; }}
  body {{ display: flex; align-items: center; }}
  #say {{ font: 500 13px 'IBM Plex Sans Arabic', 'Segoe UI', sans-serif; padding: 5px 12px; border-radius: 999px;
         line-height: 1.2; white-space: nowrap; box-sizing: border-box; max-width: 100%;
         border: 1px solid #7C5CFF88; background: #7C5CFF1F; color: #E8E8EE; cursor: pointer; }}
  #say:hover {{ background: #7C5CFF40; }}
  #say.off {{ opacity: .55; border-color: #44455A; background: transparent; cursor: help; }}
</style>
<button id="say" title="">{label}</button>
<script>
{PICK_VOICE_JS}
const p = {payload};
const synth = window.speechSynthesis;
const btn = document.getElementById('say');
const note = (t) => {{ btn.textContent = '🔇'; btn.title = t; btn.setAttribute('aria-label', t); btn.classList.add('off'); }};
function say() {{
  if (!synth) {{ note('Speech is not supported in this browser.'); return; }}
  const v = pickVoice(synth.getVoices(), p.prefs);
  if (!v) {{ note(p.note); return; }}
  synth.cancel();
  const u = new SpeechSynthesisUtterance(p.text);
  u.voice = v;
  u.lang = v.lang;
  u.rate = p.rate;
  synth.speak(u);
}}
btn.onclick = say;
if (synth) {{
  const start = () => {{ if (p.auto) say(); else if (!pickVoice(synth.getVoices(), p.prefs)) note(p.note); }};
  if (synth.getVoices().length) start(); else synth.onvoiceschanged = () => {{ synth.onvoiceschanged = null; start(); }};
}}
</script>
"""

"""Voice output: pyttsx3 on the local machine, or the browser's speechSynthesis in demo mode."""
import json

from llm import is_arabic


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


def browser_tts_html(text, autoplay=True):
    """Demo mode: HTML/JS that reads `text` aloud with the browser's built-in voices.

    Browsers may block speech that was not started by a click inside the frame, so a
    play button is always shown as well.
    """
    lang = "ar-SA" if is_arabic(text) else "en-US"
    label = "🔊 تشغيل الرد" if lang.startswith("ar") else "🔊 Play reply"
    payload = json.dumps({"text": text, "lang": lang, "auto": bool(autoplay)})
    # Keep model text from closing the <script> tag or injecting HTML.
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f"""
<button id="say" style="font:14px sans-serif;padding:6px 14px;border-radius:8px;border:1px solid #ccc;cursor:pointer">{label}</button>
<span id="note" style="font:12px sans-serif;color:#888;margin-left:8px"></span>
<script>
const p = {payload};
const synth = window.speechSynthesis;
function pickVoice() {{
  const vs = synth.getVoices();
  const base = p.lang.slice(0, 2);
  return vs.find(v => v.lang === p.lang) || vs.find(v => v.lang && v.lang.startsWith(base)) || null;
}}
function say() {{
  if (!synth) {{ document.getElementById('note').textContent = 'Speech not supported in this browser.'; return; }}
  synth.cancel();
  const u = new SpeechSynthesisUtterance(p.text);
  u.lang = p.lang;
  const v = pickVoice();
  if (v) u.voice = v;
  else if (p.lang.startsWith('ar')) document.getElementById('note').textContent = 'No Arabic voice installed in this browser/OS.';
  synth.speak(u);
}}
document.getElementById('say').onclick = say;
if (p.auto && synth) {{
  if (synth.getVoices().length) say(); else synth.onvoiceschanged = () => {{ synth.onvoiceschanged = null; say(); }};
}}
</script>
"""

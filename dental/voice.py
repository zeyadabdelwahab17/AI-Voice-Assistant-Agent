"""Browser speech for the receptionist: British English voice first, then US, then any English."""
import html

from speech_output import PICK_VOICE_JS, _js_literal

# Edge/Chrome on Windows usually have Microsoft Sonia/Libby/Ryan (en-GB); Chrome has "Google UK English".
VOICE_PREFS = ["en-GB", "en-US", "en"]


def tts_html(text, autoplay=True, rate=1.0):
    """Play button + optional autoplay. `text` is model output: only ever embedded via _js_literal."""
    payload = _js_literal({"text": text, "prefs": VOICE_PREFS, "auto": bool(autoplay), "rate": float(rate)})
    label = html.escape("🔊 Play")
    return f"""
<style>
  html, body {{ margin: 0; height: 100%; overflow: hidden; background: transparent; }}
  body {{ display: flex; align-items: center; }}
  #say {{ font: 500 13px 'Segoe UI', sans-serif; padding: 5px 12px; border-radius: 999px; cursor: pointer;
         border: 1px solid #7C5CFF88; background: #7C5CFF1F; color: #E8E8EE; white-space: nowrap; }}
  #say:hover {{ background: #7C5CFF40; }}
</style>
<button id="say">{label}</button>
<script>
{PICK_VOICE_JS}
const p = {payload};
const synth = window.speechSynthesis;
const btn = document.getElementById('say');
function say() {{
  if (!synth) {{ btn.textContent = '🔇'; return; }}
  // natural/online voices (Edge "Sonia/Libby Online (Natural)", Chrome "Google UK English") sound far less robotic
  const nice = (x) => /natural|online|google/i.test(x.name) ? 0 : 1;
  const v = pickVoice([...synth.getVoices()].sort((a, b) => nice(a) - nice(b)), p.prefs);
  synth.cancel();
  const u = new SpeechSynthesisUtterance(p.text);
  if (v) {{ u.voice = v; u.lang = v.lang; }} else {{ u.lang = 'en-GB'; }}
  u.rate = p.rate;
  synth.speak(u);
}}
btn.onclick = say;
if (synth && p.auto) {{
  if (synth.getVoices().length) say(); else synth.onvoiceschanged = () => {{ synth.onvoiceschanged = null; say(); }};
}}
</script>
"""

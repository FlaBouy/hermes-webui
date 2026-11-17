"""Rebuild the v4 state Codex reviewed at 17:22Z (before the hydration fix).

Usage: python3 reconstruct_v4_prehydration.py <candidate-v4> <out-dir>
Reverses only the hydration-fix edits in static/biggy-brand.js and static/boot.js.
"""
import shutil
import sys
from pathlib import Path

src, out = Path(sys.argv[1]), Path(sys.argv[2])
shutil.copytree(src, out)


def cut(text, start, end, replacement, keep_end=True):
    a = text.index(start)
    b = text.index(end, a)
    return text[:a] + replacement + (text[b:] if keep_end else text[b + len(end):])


boot = out / "static" / "boot.js"
s = boot.read_text()
s = cut(s, "  // Biggy speech controls may already be on screen;", "}\nwindow._mirrorSpeechSettingsFromServer", "")
boot.write_text(s)

brand = out / "static" / "biggy-brand.js"
s = brand.read_text()
OLD_ROUTE = """  // Argus/Smedley personalities and explicit non-Austin voices keep their
  // ElevenLabs identity; only Biggy's own Austin speech follows the setting.
  function smedleySpeechRoute(opts, voiceId) {
    if (opts.personality || (voiceId && voiceId !== SMEDLEY_AUSTIN_VOICE_ID)) {
      return { provider: 'elevenlabs' };
    }
    let provider = '';
    let voice = '';
    try {
      provider = localStorage.getItem('hermes-biggy-smedley-tts-provider') || '';
      voice = localStorage.getItem('hermes-biggy-voicestudio-voice') || '';
    } catch (_) {
      return { provider: 'unreadable' };
    }
    if (provider !== 'voicestudio') return { provider: 'elevenlabs' };
    return { provider: 'voicestudio', voice: voice || 'expr-voice-2-m' };
  }

"""
s = cut(s, "  const SMEDLEY_SPEECH_STORAGE = {", "  // Wrap the shared Stop entry point;", OLD_ROUTE)
s = s.replace(
    "    else if (provider === 'setting') message = `Smedley speech paused: the speech provider setting could not be confirmed (${code}). Nothing was sent.`;\n",
    "",
)
s = s.replace(
    "reportSmedleySpeechFailure(new Error(route.code), 'setting');",
    "reportSmedleySpeechFailure(new Error('SPEECH_PROVIDER_PREFERENCE_UNREADABLE'), 'voicestudio');",
)
s = s.replace("  function installSmedleyAudioPolicy() {\n    installSmedleySpeechSettingsListeners();\n", "  function installSmedleyAudioPolicy() {\n")
OLD_CONTROL = """    const status = el('span', 'biggy-speech-provider-status');
    status.setAttribute('role', 'status');
    const cached = (key, fallback) => {
      try { return localStorage.getItem(key) || fallback; } catch (_) { return fallback; }
    };
    const sync = () => {
      provider.value = cached('hermes-biggy-smedley-tts-provider', 'elevenlabs') === 'voicestudio' ? 'voicestudio' : 'elevenlabs';
      const saved = cached('hermes-biggy-voicestudio-voice', 'expr-voice-2-m');
      voice.value = SMEDLEY_VOICESTUDIO_PRESETS.some(([value]) => value === saved) ? saved : 'expr-voice-2-m';
      voice.hidden = provider.value !== 'voicestudio';
      // The session-control class forces display with !important.
      if (voice.hidden) voice.style.setProperty('display', 'none', 'important');
      else voice.style.removeProperty('display');
    };
    const save = async (settingKey, storageKey, select) => {
      const value = select.value;
      provider.disabled = true;
      voice.disabled = true;
      status.textContent = 'Saving…';
      try {
        if (typeof window.api !== 'function') throw new Error('settings service unavailable');
        const saved = await window.api('/api/settings', {
          method: 'POST',
          body: JSON.stringify({ [settingKey]: value }),
        });
        if (!saved || saved[settingKey] !== value) throw new Error('server did not confirm the setting');
        try { localStorage.setItem(storageKey, value); } catch (_) {}
        status.textContent = '';
      } catch (error) {
        status.textContent = `Not saved (${String(error && error.message || error).slice(0, 120)}). Speech setting unchanged.`;
      } finally {
        provider.disabled = false;
        voice.disabled = false;
        sync();
      }
    };
    provider.addEventListener('change', () => save('biggy_smedley_tts_provider', 'hermes-biggy-smedley-tts-provider', provider));
    voice.addEventListener('change', () => save('biggy_voicestudio_voice', 'hermes-biggy-voicestudio-voice', voice));
    wrap.append(provider, voice, status);
    controls.appendChild(wrap);
    sync();
  }

"""
s = cut(s, "    const status = el('span', 'biggy-speech-provider-status');", "  function installSettingsSessionControls() {", OLD_CONTROL)
brand.write_text(s)
print("rebuilt", out)

/* Biggy Smedley room TTS client helpers (candidate — testable without DOM). */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  root.BiggySmedleyTtsClient = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const ALISTAR_VOICE_ID = 'rvugSNzdY0NcpG2PKe4B';
  const KNOWN_PRESETS = [];
  for (let n = 2; n <= 5; n++) {
    KNOWN_PRESETS.push('expr-voice-' + n + '-m', 'expr-voice-' + n + '-f');
  }

  function normalizeProvider(raw) {
    const v = String(raw || '').trim().toLowerCase();
    return v === 'voicestudio' ? 'voicestudio' : 'elevenlabs';
  }

  function readPrefs(storage) {
    storage = storage || {};
    return {
      provider: normalizeProvider(storage['hermes-biggy-smedley-tts-provider']),
      vsVoice: String(storage['hermes-biggy-voicestudio-voice'] || 'expr-voice-2-m').trim(),
    };
  }

  function resolveEffectiveProvider(prefs, opts) {
    opts = opts || {};
    const voiceId = String(opts.voice_id || opts.voiceId || '').trim();
    const personality = String(opts.personality || '').trim().toLowerCase();
    if (personality === 'argus' || personality === 'jarvis' || voiceId === ALISTAR_VOICE_ID) {
      return 'elevenlabs';
    }
    return prefs.provider;
  }

  function parseSpeakFailure(status, bodyText) {
    let payload = null;
    try { payload = bodyText ? JSON.parse(bodyText) : null; } catch (_) {}
    if (payload && (payload.error || payload.terminal_status)) {
      return String(payload.error || payload.terminal_status);
    }
    return 'HTTP_' + String(status);
  }

  function formatUserMessage(code) {
    code = String(code || 'SPEAK_FAILED');
    if (code.indexOf('VOICESTUDIO_') === 0) {
      return 'Smedley room TTS failed (' + code + '). VoiceStudio local only — ElevenLabs was not used.';
    }
    return 'Smedley room TTS failed (' + code + ').';
  }

  async function speakWithTransport(body, transport, reportFailure) {
    const result = await transport('/speak', {
      method: 'POST',
      timeoutMs: 190000,
      timeoutToast: false,
      retries: 0,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    return result;
  }

  async function speakWithTransportCatch(body, transport, reportFailure) {
    try {
      return await speakWithTransport(body, transport, reportFailure);
    } catch (err) {
      const msg = String((err && err.message) || '');
      const m = msg.match(/HTTP_\d+:\s*(\{.*\})/);
      let code = msg;
      if (m) {
        code = parseSpeakFailure(parseInt(msg.match(/HTTP_(\d+)/)[1], 10), m[1]);
      } else if (/VOICESTUDIO_[A-Z0-9_]+/.test(msg)) {
        code = msg.match(/VOICESTUDIO_[A-Z0-9_]+/)[0];
      }
      if (typeof reportFailure === 'function') reportFailure(code, null);
      throw err;
    }
  }

  return {
    ALISTAR_VOICE_ID,
    KNOWN_PRESETS,
    readPrefs,
    resolveEffectiveProvider,
    parseSpeakFailure,
    formatUserMessage,
    speakWithTransport,
    speakWithTransportCatch,
  };
}));

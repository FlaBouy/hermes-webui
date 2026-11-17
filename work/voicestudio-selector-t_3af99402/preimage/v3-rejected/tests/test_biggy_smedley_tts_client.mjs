import { createRequire } from 'module';
import assert from 'assert';

const require = createRequire(import.meta.url);
const client = require('../candidate/static/biggy-smedley-tts-client.js');

assert.strictEqual(
  client.resolveEffectiveProvider({ provider: 'voicestudio', vsVoice: 'expr-voice-2-m' }, { personality: 'argus' }),
  'elevenlabs',
);

assert.strictEqual(
  client.resolveEffectiveProvider({ provider: 'voicestudio', vsVoice: 'expr-voice-2-m' }, {}),
  'voicestudio',
);

const code = client.parseSpeakFailure(503, JSON.stringify({ error: 'VOICESTUDIO_BUSY' }));
assert.strictEqual(code, 'VOICESTUDIO_BUSY');
assert(client.formatUserMessage(code).includes('ElevenLabs was not used'));

let reported = null;
const transport = async () => {
  throw new Error('HTTP_503: ' + JSON.stringify({ error: 'VOICESTUDIO_UNAVAILABLE' }));
};
try {
  await client.speakWithTransportCatch({ text: 'hi' }, transport, (c) => { reported = c; });
} catch (_) {
  assert.strictEqual(reported, 'VOICESTUDIO_UNAVAILABLE');
}

console.log('biggy-smedley-tts-client.mjs ok');

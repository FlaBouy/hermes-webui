/* VoiceModule GUI client: the three GUI inputs and the GUI's side of the display link.

   Inputs (each one only captures, sends and shows the result; the harness owns the turn):
     typed        sendText(text)               (call wake(false) when he starts typing)
     ptt          pttDown() / pttUp()          the microphone button in the prompt pane: hold to talk
     biggy_voice  startVoice() / stopVoice()   the Biggy Voice button: open conversation, hands free
   Also: stop(), a status feed (flags, work mode) and the pane-command link (the page reports its open panes,
   receives one command at a time, runs it with the executor it was given, and confirms).

   No framework, no build step. Works from any page that can reach the harness at `base`
   (same origin by default). `token` is only needed when the page is not on Smedley itself.
   `headers` (an object, or a function returning one) adds headers to every call: the WebUI glue uses it for
   the WebUI's own request token when the harness is reached through the WebUI.

   const vm = VoiceModule.create({ base: "", token: "", onTurn, onState, onStatus, getPanes, runPane });
*/
(function (root) {
  "use strict";
  var RATE = 16000;                 // what the hearing service expects
  var SPEECH_VOLUME = 0.75;         // Biggy's spoken replies, 25% below full (Rick, 2026-12-02)
  var VAD = { start: 0.018, stop: 0.010, startMs: 120, hangMs: 900, minMs: 350, maxMs: 30000, prerollMs: 300 };

  function wav(samples) {           // Float32 mono @16 kHz -> 16-bit PCM WAV
    var buffer = new ArrayBuffer(44 + samples.length * 2), view = new DataView(buffer), i;
    function text(at, s) { for (var k = 0; k < s.length; k++) view.setUint8(at + k, s.charCodeAt(k)); }
    text(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); text(8, "WAVE"); text(12, "fmt ");
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, RATE, true); view.setUint32(28, RATE * 2, true); view.setUint16(32, 2, true);
    view.setUint16(34, 16, true); text(36, "data"); view.setUint32(40, samples.length * 2, true);
    for (i = 0; i < samples.length; i++) {
      var v = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true);
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  function resample(chunk, from) {  // simple averaging down-sampler; speech only needs 16 kHz
    if (from === RATE) return chunk;
    var ratio = from / RATE, out = new Float32Array(Math.floor(chunk.length / ratio));
    for (var i = 0; i < out.length; i++) {
      var a = Math.floor(i * ratio), b = Math.min(chunk.length, Math.floor((i + 1) * ratio)), sum = 0;
      for (var k = a; k < b; k++) sum += chunk[k];
      out[i] = b > a ? sum / (b - a) : 0;
    }
    return out;
  }

  function join(chunks) {
    var n = 0, i, at = 0;
    for (i = 0; i < chunks.length; i++) n += chunks[i].length;
    var out = new Float32Array(n);
    for (i = 0; i < chunks.length; i++) { out.set(chunks[i], at); at += chunks[i].length; }
    return out;
  }

  function rms(chunk) {
    var sum = 0;
    for (var i = 0; i < chunk.length; i++) sum += chunk[i] * chunk[i];
    return Math.sqrt(sum / Math.max(1, chunk.length));
  }

  function create(options) {
    options = options || {};
    var base = (options.base || "").replace(/\/$/, "");
    var synologyBinding=null;
    var clientId = options.clientId || ("page-" + Math.random().toString(36).slice(2) + Date.now().toString(36));
    var state = "idle";             // idle | listening | hearing | thinking | speaking
    var mic = null;                 // { stream, context, node, source }
    var mode = "";                  // "" | "ptt" | "voice"
    var chunks = [], preroll = [], speechMs = 0, quietMs = 0, loudMs = 0, inSpeech = false;
    var player = null, playerUrl = "", lastStop = 0, timers = [], closed = false, busy = false, pttHeld = false;
    // Which screen is Rick at? The harness sends a pane command to the page a turn came from, or, for the pedal,
    // to the page he touched last. So every page reports how long since he last touched it.
    var lastTouch = Date.now(), watchSelected = false;
    function touched() { lastTouch = Date.now(); }
    ["pointerdown", "keydown", "wheel", "touchstart"].forEach(function (name) {
      try { root.addEventListener(name, touched, { capture: true, passive: true }); } catch (e) {}
    });

    function micError(e) {          // plain words for the three ways a microphone can fail
      var name = e && e.name || "";
      if (name === "NotAllowedError" || name === "SecurityError") return "the microphone is blocked for this page";
      if (name === "NotFoundError" || name === "OverconstrainedError") return "no microphone was found";
      if (name === "NotReadableError") return "the microphone is in use by something else";
      return (e && e.message) || "the microphone could not be opened";
    }

    function emit(name, value) { try { if (options[name]) options[name](value); } catch (e) { /* display only */ } }
    function setState(next, note) { state = next; emit("onState", { state: next, mode: mode, note: note || "" }); }
    function headers(extra) {
      var h = extra || {}, more = null, key;
      try { more = typeof options.headers === "function" ? options.headers() : options.headers; } catch (e) {}
      for (key in (more || {})) if (Object.prototype.hasOwnProperty.call(more, key)) h[key] = more[key];
      if (options.token) h.Authorization = "Bearer " + options.token;
      return h;
    }
    function call(path, init, timeoutMs) {
      init = init || {};
      init.headers = headers(init.headers);
      var timer = null;
      if (timeoutMs && root.AbortController) {
        var controller = new root.AbortController();
        init.signal = controller.signal;
        timer = setTimeout(function () { controller.abort(); }, timeoutMs);
      }
      return fetch(base + path, init).then(function (r) {
        return r.json().then(function (body) { if (!r.ok) throw new Error(body.error || ("HTTP " + r.status)); return body; });
      }).finally(function () { if (timer !== null) clearTimeout(timer); });
    }

    // ---- wake: tell the harness Rick has started, so hearing and the model are warm when his words arrive ----
    var lastWake = 0;
    function wake(hearing) {
      var now = Date.now();
      if (now - lastWake < 3000) return;
      lastWake = now;
      touched();
      call("/v1/wake", { method: "POST", headers: { "Content-Type": "application/json" },
                         body: JSON.stringify({ hearing: hearing !== false, client_id: clientId }) }).catch(function () {});
    }

    // ---- playback ---------------------------------------------------------------
    function stopPlayback() {
      if (player) { try { player.pause(); } catch (e) {} player = null; }
      if (playerUrl) { URL.revokeObjectURL(playerUrl); playerUrl = ""; }
    }
    function play(turn) {
      var id = turn && turn.speech && turn.speech.audio_id;
      if (!id) return Promise.resolve(false);
      return fetch(base + "/v1/audio/" + id, { headers: headers() }).then(function (r) {
        if (!r.ok) throw new Error("no audio");
        return r.blob();
      }).then(function (blob) {
        stopPlayback();
        playerUrl = URL.createObjectURL(blob);
        player = new Audio(playerUrl);
        player.volume = SPEECH_VOLUME;
        setState("speaking");
        return new Promise(function (done) {
          var mine = player;
          function end(ok) { if (player === mine) stopPlayback(); done(ok); }
          mine.onended = function () { end(true); };
          mine.onerror = function () { end(false); };
          mine.onpause = function () { end(false); };
          mine.play().catch(function () { end(false); });
        });
      }).catch(function () { return false; });
    }

    // Plays one reply and reports whether sound actually STARTED (2026-11-15: a watch reply sent to the screen was
    // counted as spoken when nothing was heard, and the phone had been given no audio). True only once the browser
    // says the audio is playing; false if it could not be fetched, was blocked, or had not started within 3 s, and
    // in that case nothing is left playing, so the phone can speak it instead without the two overlapping.
    function playStarted(id) {
      return new Promise(function (resolve) {
        var settled = false, mine = null;
        function fin(value) { if (!settled) { settled = true; clearTimeout(timer); resolve(value); } }
        function rest() { setState(mode === "voice" || mode === "ptt" ? "listening" : "idle"); }
        var timer = setTimeout(function () { if (mine && player === mine) { stopPlayback(); rest(); } fin(false); }, 3000);
        fetch(base + "/v1/audio/" + id, { headers: headers() }).then(function (r) {
          if (!r.ok) throw new Error("no audio");
          return r.blob();
        }).then(function (blob) {
          if (settled) return;
          stopPlayback();
          playerUrl = URL.createObjectURL(blob);
          player = mine = new Audio(playerUrl);
          mine.volume = SPEECH_VOLUME;
          function end() { if (player === mine) stopPlayback(); rest(); }
          mine.onplaying = function () { setState("speaking"); fin(true); };
          mine.onended = end;
          mine.onerror = function () { end(); fin(false); };
          mine.play().catch(function () { end(); fin(false); });
        }).catch(function () { fin(false); });
      });
    }

    // ---- one turn ---------------------------------------------------------------
    function finish(turn) {
      emit("onTurn", turn);
      if (mode === "ptt") { busy = false; setState("listening"); return Promise.resolve(turn); }   // Rick is already talking again: do not speak over him
      return play(turn).then(function () { busy = false; setState(mode === "voice" || mode === "ptt" ? "listening" : "idle"); return turn; });
    }
    function failed(source, error) {
      busy = false;
      var turn = { source: source, status: "failed", heard: "", reply: "I couldn't reach the voice service.",
                   failed_link: "page to harness (" + (error && error.message || "network") + ")",
                   announcements: [], speech: {}, timings: {} };
      emit("onTurn", turn);
      setState(mode === "voice" ? "listening" : "idle", turn.failed_link);
      return turn;
    }
    function sendText(text, options) {
      text = String(text || "").trim();
      if (!text) return Promise.resolve(null);
      var replied, replyArrived = new Promise(function (r) { replied = r; });
      busy = true; stopPlayback(); setState("thinking"); touched();
      // Report the just-opened pane before a contextual question; a failed heartbeat preserves the turn route.
      var freshPane = root.AbortController ? pollPanes(500) : Promise.resolve();
      var done = Promise.resolve(freshPane).catch(function () {}).then(function () {
        return call("/v1/turn", { method: "POST", headers: { "Content-Type": "application/json" },
                                  body: JSON.stringify(Object.assign({ source: "typed", text: text, client_id: clientId }, options && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(options.synology_request_id||'') ? {synology_request_id:options.synology_request_id} : {}, options && options.memory_context === true ? {memory_context: true, text_only: options.text_only === true, ...(options.owner_procedure === true ? {owner_procedure:true} : {})} : {})) });
      }).then(function (turn) { replied(turn); return finish(turn); },
              function (e) { var f = failed("typed", e); replied(f); return f; });
      // .reply settles as soon as the answer arrives; the promise itself still waits for speech to end.
      done.reply = replyArrived;
      return done;
    }
    function sendAudio(source, samples) {
      if (samples.length < RATE * VAD.minMs / 1000) { setState(mode === "voice" ? "listening" : "idle", "too short"); return Promise.resolve(null); }
      busy = true; setState("hearing"); touched();
      return call("/v1/turn?source=" + source + "&client=" + encodeURIComponent(clientId), { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wav(samples) })
        .then(finish, function (e) { return failed(source, e); });
    }

    // ---- microphone -------------------------------------------------------------
    function openMic() {
      if (mic) return Promise.resolve(mic);
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia)
        return Promise.reject(new Error("this page cannot use the microphone (it needs https or localhost)"));
      return navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } })
        .then(function (stream) {
          var Ctx = root.AudioContext || root.webkitAudioContext, context = new Ctx();
          var source = context.createMediaStreamSource(stream), node = context.createScriptProcessor(2048, 1, 1);
          var quiet = context.createGain(); quiet.gain.value = 0;       // keep the graph running, play nothing
          node.onaudioprocess = function (event) { heard(resample(new Float32Array(event.inputBuffer.getChannelData(0)), context.sampleRate)); };
          source.connect(node); node.connect(quiet); quiet.connect(context.destination);
          mic = { stream: stream, context: context, node: node, source: source };
          return mic;
        });
    }
    function closeMic() {
      if (!mic) return;
      try { mic.node.disconnect(); mic.source.disconnect(); } catch (e) {}
      mic.stream.getTracks().forEach(function (t) { t.stop(); });
      try { mic.context.close(); } catch (e) {}
      mic = null;
    }
    function heard(chunk) {
      var ms = chunk.length * 1000 / RATE;
      if (mode === "ptt") { chunks.push(chunk); speechMs += ms; if (speechMs >= VAD.maxMs) pttUp(); return; }
      if (mode !== "voice" || busy || state === "speaking") { preroll = []; inSpeech = false; chunks = []; return; }
      var level = rms(chunk);
      if (!inSpeech) {
        preroll.push(chunk);
        while (preroll.length * ms > VAD.prerollMs) preroll.shift();
        loudMs = level >= VAD.start ? loudMs + ms : 0;
        if (loudMs >= VAD.startMs) { wake(true); inSpeech = true; chunks = preroll.slice(); preroll = []; speechMs = 0; quietMs = 0; setState("listening", "hearing you"); }
        return;
      }
      chunks.push(chunk); speechMs += ms;
      quietMs = level < VAD.stop ? quietMs + ms : 0;
      if (quietMs >= VAD.hangMs || speechMs >= VAD.maxMs) {
        var samples = join(chunks); chunks = []; inSpeech = false; loudMs = 0;
        sendAudio("biggy_voice", samples);
      }
    }

    function pttDown() {
      if (mode === "voice" || mode === "ptt" || pttHeld) return Promise.resolve(false);
      pttHeld = true; stopPlayback(); wake(true);
      return openMic().then(function () {
        if (!pttHeld) { closeMic(); setState("idle", "too short"); return false; }   // released before the microphone opened
        chunks = []; speechMs = 0; mode = "ptt"; setState("listening"); return true;
      }, function (e) { pttHeld = false; setState("idle", micError(e)); return false; });
    }
    function pttUp() {
      pttHeld = false;
      if (mode !== "ptt") return Promise.resolve(null);
      var samples = join(chunks); chunks = []; mode = ""; closeMic();
      return sendAudio("ptt", samples);
    }
    function startVoice() {
      if (mode) return Promise.resolve(false);
      wake(true);
      return openMic().then(function () { mode = "voice"; inSpeech = false; preroll = []; chunks = []; loudMs = 0; setState("listening"); return true; },
                            function (e) { setState("idle", micError(e)); return false; });
    }
    function stopVoice() {
      if (mode !== "voice") return;
      mode = ""; chunks = []; inSpeech = false; closeMic(); stopPlayback(); setState("idle");
    }
    function stop() {               // the Stop control: silence now, and tell the harness to end running turns
      stopPlayback();
      return call("/v1/stop", { method: "POST" }).catch(function () { return null; });
    }
    function stopMine() {           // 2026-12-16: end only this page's own turns (qualification runner timeout)
      return call("/v1/stop", { method: "POST", headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ client: clientId }) }, 10000).catch(function () { return null; });   // review 105: bounded
    }

    // ---- status feed and pane link ---------------------------------------------
    function pollStatus() {
      call("/v1/status").then(function (status) {
        if (status.last_stop && status.last_stop !== lastStop) { if (lastStop) stopPlayback(); lastStop = status.last_stop; }
        emit("onStatus", status);
      }, function () { emit("onStatus", null); });
    }
    function pollPanes(timeoutMs) {
      if (!options.runPane) return Promise.resolve();
      var panes = []; try { panes = (options.getPanes && options.getPanes()) || []; } catch (e) {}
      return call("/v1/gui/poll", { method: "POST", headers: { "Content-Type": "application/json" },
                             body: JSON.stringify({ client_id: clientId, panes: panes, visible: !document.hidden,
                                                    visual: options.getVisualContext ? options.getVisualContext() : null,
                                                    idle_s: Math.round((Date.now() - lastTouch) / 100) / 10 }) }, timeoutMs)
        .then(function (reply) {
          var binding=reply&&reply.synology_binding;
          synologyBinding=binding&&binding.schema==='biggy.synology.binding.v1'&&binding.protocol===1&&binding.client_id===clientId&&typeof binding.session_id==='string'&&typeof binding.eligible==='boolean'?Object.assign({},binding,{at:Date.now()}):null;
          if (reply && (reply.watch_selected === true) !== watchSelected) {
            watchSelected = reply.watch_selected === true; emit("onWatch", watchSelected);
          }
          var command = reply && reply.command;
          if (!command) return;
          Promise.resolve().then(function () { return options.runPane(command); }).then(
            function (result) { return { ok: !(result && result.ok === false), detail: (result && result.detail) || "" }; },
            function (error) { return { ok: false, detail: String(error && error.message || error).slice(0, 180) }; }
          ).then(function (result) {
            return call("/v1/gui/ack", { method: "POST", headers: { "Content-Type": "application/json" },
                                         body: JSON.stringify({ client_id: clientId, command_id: command.id, ok: result.ok, detail: result.detail }) });
          }).catch(function () {});
        }, function () {});
    }
    function selectWatch(selected) {   // this screen acts for the watch (true), or the watch answers on the phone (false)
      return call("/v1/gui/watch", { method: "POST", headers: { "Content-Type": "application/json" },
                                     body: JSON.stringify({ client_id: clientId, selected: selected === true }) })
        .then(function (reply) { watchSelected = reply.selected === true; emit("onWatch", watchSelected); return watchSelected; },
              function () { return watchSelected; });
    }
    timers.push(setInterval(pollStatus, 2000)); timers.push(setInterval(pollPanes, 1000));
    pollStatus();

    return {
      // play one reply this page did not ask for (a watch request set to act on this screen): by its audio id
      playAudio: function (id) { return play({ speech: { audio_id: String(id || "") } }); },
      playAudioStarted: function (id) { return playStarted(String(id || "")); },
      sendApprovedOwnerProcedureText: function (text) { return sendText(text, {memory_context:true, text_only:true, owner_procedure:true}); },
      wake: wake, sendText: sendText, pttDown: pttDown, pttUp: pttUp, startVoice: startVoice, stopVoice: stopVoice, stop: stop, stopMine: stopMine,
      selectWatch: selectWatch, clientId: clientId,
      synologyBinding: function(){return synologyBinding&&Date.now()-synologyBinding.at<3000?Object.assign({},synologyBinding):null;},
      state: function () { return { state: state, mode: mode, watchSelected: watchSelected }; },
      close: function () { if (closed) return; closed = true; timers.forEach(clearInterval); stopVoice(); closeMic(); stopPlayback(); }
    };
  }

  root.VoiceModule = { create: create, _wav: wav, _resample: resample };
})(typeof window !== "undefined" ? window : this);

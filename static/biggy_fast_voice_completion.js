/**
 * Owned-session guards for typed fast-voice (/api/chat/start) completion map handoff.
 */
(function initBiggyFastVoiceCompletion(root) {
  const api = {};

  function sidEq(a, b) {
    return String(a || '') === String(b || '');
  }

  function startDataSessionId(startData) {
    if (!startData || typeof startData !== 'object') return '';
    if (startData.session_id) return String(startData.session_id);
    const sess = startData.session;
    if (sess && typeof sess === 'object' && sess.session_id) return String(sess.session_id);
    return '';
  }

  api.homeDismissBlockingCompletion = function homeDismissBlockingCompletion(ctx) {
    const sid = String(ctx.activeSid || '');
    const baseline = Number(ctx.homeDismissBaselineAt || 0);
    const peek = ctx.homeDismissPeek && typeof ctx.homeDismissPeek === 'object'
      ? ctx.homeDismissPeek
      : { session: '', at: 0 };
    if (!sid || String(peek.session || '') !== sid) return false;
    const at = Number(peek.at || 0);
    if (!at) return false;
    return at > baseline;
  };

  api.shouldApplyReturnedSession = function shouldApplyReturnedSession(ctx) {
    if (api.homeDismissBlockingCompletion(ctx)) return false;
    const activeSid = ctx.activeSid;
    const currentSessionId = ctx.currentSessionId;
    const startData = ctx.startData || {};
    if (!sidEq(currentSessionId, activeSid)) return false;
    const rspSid = startDataSessionId(startData) || String(activeSid || '');
    return sidEq(rspSid, activeSid);
  };

  api.findLatestOwnedAssistant = function findLatestOwnedAssistant(ctx) {
    const messages = ctx.messages;
    const correlation = String(ctx.correlation || '');
    if (!Array.isArray(messages)) return null;
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i];
      if (!m || m.role !== 'assistant') continue;
      if (!m.biggy_fast_voice_route) return null;
      if (correlation && String(m._correlation_id || '') !== correlation) return null;
      return m;
    }
    return null;
  };

  api.mergeStartDataOntoAssistant = function mergeStartDataOntoAssistant(msg, startData, correlation) {
    if (!msg || msg.role !== 'assistant' || !startData) return msg;
    const out = Object.assign({}, msg);
    const mergeKeys = [
      'radar_view_model',
      'map_view_model',
      'weather_briefing',
      'delivery_presentation',
      'weather_parameters',
      'governed_handoff_request_id',
      'native_plan_provenance',
      'owner_request_verbatim',
      'direct_governed_read',
      'capability_owners',
      'route_display',
      'olympus_receipt',
    ];
    for (const k of mergeKeys) {
      if (startData[k] != null && startData[k] !== '' && out[k] == null) out[k] = startData[k];
    }
    const corr = String(correlation || '');
    if (!out._correlation_id && corr) out._correlation_id = corr;
    if (startData.direct_governed_read || startData.backend === 'governed_pa') out.direct_governed_read = true;
    const speaker = String(startData.voice_personality || startData.dialog_speaker || '').toLowerCase();
    const stormMap = startData.delivery_presentation === 'gulf_storm_tracking_map';
    if (speaker === 'argus' || stormMap) {
      out.assistant_identity = 'argus';
      out.argus_response = true;
      out.voice_personality = 'argus';
    } else if (startData.direct_governed_read || startData.backend === 'governed_pa') {
      out.assistant_identity = out.assistant_identity || speaker || 'biggy';
      out.voice_personality = speaker || out.voice_personality || out.assistant_identity;
      delete out.argus_response;
    }
    if (out.capability_owners?.pa === 'biggy') out.assistant_identity = 'biggy';
    return out;
  };

  api.shouldOpenFastVoiceMap = function shouldOpenFastVoiceMap(ctx, scopedAssistant) {
    if (!scopedAssistant || typeof scopedAssistant !== 'object') return false;
    if (ctx.duplicateReceipt) return false;
    if (ctx.bootHydration) return false;
    if (api.homeDismissBlockingCompletion(ctx)) return false;
    if (!sidEq(ctx.currentSessionId, ctx.activeSid)) return false;
    const rspSid = startDataSessionId(ctx.startData) || String(ctx.activeSid || '');
    if (!sidEq(rspSid, ctx.activeSid)) return false;

    const corr = String(ctx.correlation || '');
    if (corr && scopedAssistant._correlation_id && String(scopedAssistant._correlation_id) !== corr) return false;

    const pres = scopedAssistant.delivery_presentation;
    const radarVm = scopedAssistant.radar_view_model;
    const wantsMap = pres === 'gulf_storm_tracking_map' || (radarVm && radarVm.auto_open_in_gui_dialog);
    const wantsTravel = scopedAssistant.route_display !== 'olympus' && scopedAssistant.map_view_model?.available === true;
    return !!(wantsMap || wantsTravel);
  };

  api.runFastVoiceMapHandoff = function runFastVoiceMapHandoff(ctx, hooks) {
    const h = hooks || {};
    const startData = ctx.startData || {};
    const correlation = String(
      startData._correlation_id ||
        startData.correlation_id ||
        startData.governed_handoff_request_id ||
        (startData.voice_timing && startData.voice_timing.request_id) ||
        ''
    );
    const baseCtx = Object.assign({}, ctx, { correlation });
    let scoped = api.findLatestOwnedAssistant(baseCtx);
    if (scoped) scoped = api.mergeStartDataOntoAssistant(scoped, startData, correlation);
    if (!api.shouldOpenFastVoiceMap(baseCtx, scoped)) {
      return { opened: false, reason: api.homeDismissBlockingCompletion(baseCtx) ? 'home_dismissed' : 'guarded', scoped: !!scoped };
    }
    if (typeof h.handoffTravelVisuals === 'function') {
      h.handoffTravelVisuals([scoped], correlation, { liveCompletion: true });
    }
    if (typeof h.tryNowcoastAutoOpen === 'function'
        && (scoped.delivery_presentation === 'gulf_storm_tracking_map' || scoped.radar_view_model?.auto_open_in_gui_dialog)) {
      h.tryNowcoastAutoOpen(scoped.radar_view_model, correlation, true);
    }
    return { opened: true, reason: 'live', scoped: true };
  };


  api.resolveReturnedSessionApply = function resolveReturnedSessionApply(ctx) {
    if (api.homeDismissBlockingCompletion(ctx)) {
      return { applySession: false, homeBlocked: true };
    }
    return { applySession: api.shouldApplyReturnedSession(ctx), homeBlocked: false };
  };

  api.composeFastVoiceStatus = function composeFastVoiceStatus(startData) {
    const data = startData || {};
    if (data.tts_final_queue_failed) return 'Audio could not be confirmed. The written answer is saved.';
    if (data.capability_owners?.pa === 'biggy') return 'Biggy · governed read';
    if (data.voice_personality === 'argus' || data.delivery_presentation === 'gulf_storm_tracking_map') {
      return 'Biggy · GPT → A.R.G.U.S.';
    }
    if (data.direct_governed_read || data.backend === 'governed_pa') return 'Biggy · governed read';
    if (data.backend === 'gpt') return 'Biggy · GPT';
    if (data.voice_timing && data.voice_timing.fallback_reason) {
      return 'Biggy · Local fallback: ' + data.voice_timing.fallback_reason;
    }
    if (data.backend && data.backend !== 'local') return 'Biggy · ' + data.backend;
    return 'Biggy';
  };

  api.runFastVoicePostStartBranch = function runFastVoicePostStartBranch(ctx, state, hooks, mapHooks) {
    const startData = ctx.startData || {};
    const homeBlocked = api.homeDismissBlockingCompletion(ctx);
    const applySession = !homeBlocked && api.shouldApplyReturnedSession(ctx);
    const presentUI = applySession;
    const h = hooks || {};
    const st = state || {};

    const readSession = () => (typeof st.getSession === 'function' ? st.getSession() : st.session);
    const readMessages = () => {
      if (typeof st.getMessages === 'function') {
        const live = st.getMessages();
        return Array.isArray(live) ? live : [];
      }
      return Array.isArray(st.messages) ? st.messages : [];
    };

    const returnedSession = startData.session && typeof startData.session === 'object' ? startData.session : null;
    if (returnedSession && applySession) {
      const merged = Object.assign({}, readSession() || {}, returnedSession, { active_stream_id: null });
      if (typeof st.setSession === 'function') st.setSession(merged);
      else st.session = merged;
      if (Array.isArray(returnedSession.messages)) {
        if (typeof st.setMessages === 'function') st.setMessages(returnedSession.messages);
        else st.messages = returnedSession.messages;
      }
    } else if (startData.reply && applySession) {
      const messages = readMessages();
      const alreadyShown = messages.some(
        (m) =>
          m &&
          m.role === 'assistant' &&
          m.biggy_fast_voice_route &&
          String(m.content || '') === String(startData.reply)
      );
      if (!alreadyShown) {
        const next = messages.concat([
          {
            role: 'assistant',
            content: String(startData.reply),
            biggy_fast_voice_route: true,
            voice_personality: startData.voice_personality || 'biggy',
          },
        ]);
        if (typeof st.setMessages === 'function') st.setMessages(next);
        else st.messages = next;
      }
    }

    let handoffOut = null;
    if (presentUI) {
      if (typeof h.removeThinking === 'function') h.removeThinking();
      if (typeof h.setBusy === 'function') h.setBusy(false);
      if (typeof h.updateSendBtn === 'function') h.updateSendBtn();
      if (typeof h.renderMessages === 'function') h.renderMessages();
      if (typeof h.renderArgusLane === 'function') h.renderArgusLane();
      if (typeof api.runFastVoiceMapHandoff === 'function') {
        const messages = readMessages();
        handoffOut = api.runFastVoiceMapHandoff(
          Object.assign({}, ctx, {
            messages,
            duplicateReceipt: !!startData.duplicate_receipt,
            bootHydration: !!ctx.bootHydration,
          }),
          mapHooks || {}
        );
      }
      if (typeof h.setComposerStatus === 'function') {
        h.setComposerStatus(api.composeFastVoiceStatus(startData));
      }
      if (
        !startData.duplicate_receipt
        && !(startData.tts_server_queued || startData.tts_final_queued)
        && !startData.tts_final_queue_failed
        && !startData.suppress_speech
        && typeof h.autoReadLastAssistant === 'function'
      ) {
        h.autoReadLastAssistant();
      }
    }

    if (typeof h.renderSessionList === 'function') h.renderSessionList();

    return { homeBlocked, applySession, presented: presentUI, handoffOut };
  };

  root.BiggyFastVoiceCompletion = api;
})(typeof window !== 'undefined' ? window : globalThis);

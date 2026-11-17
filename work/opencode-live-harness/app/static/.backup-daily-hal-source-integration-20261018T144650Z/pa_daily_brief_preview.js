(function (scope) {
  'use strict';
  const SECTIONS = {
    commitments: 'Today and next commitments', changes: 'Changes and attention',
    weather: 'Weather', owner_feeds: 'Owner feeds', projects_gui: 'Projects and GUI',
    plan_together: 'Plan the day together', coverage: 'Coverage'
  };
  const STATES = new Set(['verified', 'stale', 'unavailable', 'restricted','policy_deferred']);
  const KINDS = new Set(['fact', 'inference', 'proposal']);
  const bounded = (value, limit = 200) => typeof value === 'string' && value.length > 0 && value.length <= limit;

  const chicagoDateOf = value => {
    const ms = typeof value === 'number' ? value : Date.parse(value);
    if (!Number.isFinite(ms)) return null;
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Chicago' }).format(new Date(ms));
  };

  function parseForecastRow(text) {
    if (typeof text !== 'string' || !text.includes('; forecast period ')) return null;
    const m = /^(.*?): ([\d.-]+) F, (.*?); forecast period ([^–]+)–([^;]+);/.exec(text);
    if (!m) return null;
    const start = Date.parse(m[4].trim());
    const end = Date.parse(m[5].trim());
    if (!Number.isFinite(start) || !Number.isFinite(end)) return null;
    return { name: m[1].trim(), temp: m[2], summary: m[3], start, end,
      line: `${m[1]}: ${m[2]} F, ${m[3]}` };
  }

  function selectTodayTonight(periods, localDate) {
    const sorted = periods.filter(Boolean).sort((a, b) => a.start - b.start);
    const today = sorted.find(p => chicagoDateOf(p.start) === localDate && !/night/i.test(p.name));
    const tonight = sorted.find(p => chicagoDateOf(p.start) === localDate && /night/i.test(p.name));
    return { today, tonight };
  }

  function calendarCoverageReady(sources) {
    return sources.some(s => ['verified', 'stale'].includes(s.state) && s.coverage?.complete === true);
  }

  function parsePrivateReminderCount(text) {
    const m = /^(\d+) restricted calendar reminder\(s\)/.exec(String(text));
    return m ? Number(m[1]) : 0;
  }

  function summarizeSourceGaps(gaps) {
    if (!Array.isArray(gaps) || !gaps.length) return null;
    const groups = new Set();
    for (const gap of gaps) {
      const g = String(gap).toLowerCase();
      if (g.includes('calendar')) groups.add('calendar');
      else if (g.includes('weather') || g.includes('nws')) groups.add('weather');
      else if (g.includes('mail') || g.includes('usps')) groups.add('mail and deliveries');
      else if (g.includes('planner')) groups.add('tasks');
      else if (g.includes('phone') || g.includes('comms')) groups.add('phone');
      else if (g.includes('subscription')) groups.add('subscriptions');
      else if (g.includes('oura')) groups.add('Oura');
      else if (g.includes('silver')) groups.add('silver');
      else groups.add('other saved sources');
    }
    return 'Collection gaps remain for: ' + [...groups].sort().join(', ') + '.';
  }

  function parseNwsAlertLine(text) {
    if (typeof text !== 'string' || !text.startsWith('NWS point alert: ')) return null;
    const m = /^NWS point alert: ([^;]+); sent [^;]+; expires ([^;]+);/.exec(text);
    return m ? { title: m[1].trim(), expires: m[2].trim() } : { title: text.slice(18).split(';')[0].trim(), expires: null };
  }

  function isHistoricalMailText(text) {
    return typeof text === 'string' && (/^Historical /.test(text) || (/404/.test(text) && /USPS|digest/i.test(text)));
  }

  const briefFormatProjection = {
    chicagoDateOf, parseForecastRow, selectTodayTonight, parseNwsAlertLine, isHistoricalMailText,
    calendarCoverageReady, parsePrivateReminderCount, summarizeSourceGaps
  };

  // Object key order is not evidence; arrays and every raw string remain exact.
  function stableEvidence(value) {
    if(Array.isArray(value)) return '['+value.map(stableEvidence).join(',')+']';
    if(value && typeof value==='object') return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+stableEvidence(value[key])).join(',')+'}';
    return JSON.stringify(value);
  }

  function createDailyBriefPreview(root, options = {}) {
    if (!root) throw new Error('Preview root required');
    const doc = options.document || root.ownerDocument;
    const fetcher = options.fetch || ((...args) => scope.fetch(...args));
    const now = options.now || (() => Date.now());
    let requestId = root.getAttribute('data-request-id');
    const suppliedSavedRequest = root.getAttribute('data-saved-request-id');
    const savedRequestId = suppliedSavedRequest===null ? requestId : suppliedSavedRequest;
    const pins = new Map();
    const retainedFinalPins = new Map();
    let pendingRefreshId=null, refreshScope=null, unresolvedSession=null, previousReceiptId=null;
    const currentScope=()=>{
      try {
        const value=(options.currentRefreshScope || scope.__biggyBriefCurrentRefreshScope)?.();
        return value && value.profile==='biggy' && typeof value.session_id==='string' && value.session_id.length>0 && value.session_id.length<=128 ? {profile:value.profile,session_id:value.session_id} : null;
      }catch(_){return null;}
    };
    const sameScope=value=>{const current=currentScope();return current && value && current.profile===value.profile && current.session_id===value.session_id;};
    const newRequest=options.newRequestId || (()=>scope.crypto?.randomUUID?.());
    const validRequest=value=>typeof value==='string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(value);
    if (!bounded(requestId)) throw new Error('Stable request ID required');
    const expected = { profile: root.getAttribute('data-profile'), routine_id: root.getAttribute('data-routine-id') };
    let busy = false, destroyed = false, sequence = 0, unresolved = false;
    let terminalRefreshScope = null, terminalRefreshId=null;
    let collecting = false;
    let snapshotPin = null;
    const element = (tag, text) => {
      const el = doc.createElement(tag);
      if (text !== undefined) el.textContent = String(text);
      return el;
    };
    const title = element('h2', 'Daily Brief');
    title.setAttribute('class', 'brief-title');
    title.hidden = true;
    const status = element('p', 'Reading saved preview…');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    const delivery = element('p', 'Delivery: not started. Preview only.');
    const build = element('button', 'Collect current Brief');
    build.type = 'button';
    build.setAttribute('class', 'brief-collect-btn');
    let todayReady = false;
    const independent = element('button', 'Collect in this new conversation');
    independent.type='button'; independent.hidden=true;
    const previous = element('button','Read previous receipt'); previous.type='button'; previous.hidden=true;
    const recover = element('button', 'Read this receipt');
    const saved = element('button','View saved snapshot');saved.type='button';
    recover.type = 'button';
    const content = element('div');
    const controlsPanel = element('details');
    controlsPanel.setAttribute('class', 'brief-controls');
    controlsPanel.appendChild(element('summary', 'Snapshot controls'));
    controlsPanel.appendChild(delivery);
    controlsPanel.appendChild(build);
    controlsPanel.appendChild(independent);
    controlsPanel.appendChild(recover);
    controlsPanel.appendChild(previous);
    controlsPanel.appendChild(saved);
    content.setAttribute('class', 'brief-content');
    root.replaceChildren(status, content, controlsPanel);
    const chicagoToday = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Chicago' }).format(new Date(now()));
    const formatFriendlyDate = iso => {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso;
      try {
        return new Intl.DateTimeFormat('en-US', {
          timeZone: 'America/Chicago', weekday: 'long', month: 'long', day: 'numeric', year: 'numeric'
        }).format(new Date(iso + 'T12:00:00Z'));
      } catch (_) { return iso; }
    };
    const syncPrimaryLabel = () => {
      build.textContent = todayReady ? 'Refresh current Brief' : 'Collect current Brief';
    };
    const controls = () => {
      syncPrimaryLabel();
      build.disabled = busy || unresolved || collecting || pendingRefreshId!==null || terminalRefreshId!==null || destroyed;
      const current=currentScope();
      independent.hidden=!(unresolvedSession && current && current.session_id!==unresolvedSession && (pendingRefreshId || terminalRefreshId));
      independent.disabled=busy || destroyed || independent.hidden;
      previous.hidden=!previousReceiptId;
      previous.disabled=busy || destroyed;
      recover.disabled = busy || destroyed;
      saved.disabled = busy || destroyed || !bounded(savedRequestId);
      root.setAttribute('aria-busy', busy ? 'true' : 'false');
    };
    const age = value => {
      const parsed = typeof value === 'string' ? Date.parse(value) : NaN;
      const elapsed = now() - parsed;
      return Number.isFinite(parsed) && elapsed >= 0 ? `${Math.floor(elapsed / 60000)} minutes old` : 'age unknown';
    };
    const stamp = value => {
      const parsed = typeof value === 'string' ? Date.parse(value) : NaN;
      return Number.isFinite(parsed) ? new Intl.DateTimeFormat('en-US', {
        dateStyle: 'medium', timeStyle: 'short', timeZone: 'America/Chicago'
      }).format(parsed) + ' America/Chicago' : 'unknown';
    };

    function validate(data, expectedRequest) {
      const pinned=pins.get(expectedRequest), retainedPin=retainedFinalPins.get(expectedRequest);
      if(retainedPin && data?.state!=='ready' && data?.retained_final_available!==true) throw new Error('Retained final disappeared');
      if (!data || data.schema !== 'pa.brief.preview.v1' || data.request_id !== expectedRequest ||
          !bounded(data.profile) || !bounded(data.routine_id) ||
          !['ready', 'not_collected', 'collection_uncertain', 'collection_failed'].includes(data.state)) {
        throw new Error('Invalid preview');
      }
      for (const key of ['profile', 'routine_id']) {
        if (expected[key] && expected[key] !== data[key]) throw new Error('Changed authority');
      }
      if (data.delivery !== undefined && data.delivery !== 'not_started') throw new Error('Unsupported delivery');
      if (pinned && data.state !== 'ready') throw new Error('Previously displayed snapshot unavailable');
      let presentation = null;
      if (data.state === 'ready') {
        const snapshot = data.snapshot;
        if(retainedPin && stableEvidence(snapshot)!==retainedPin.snapshot) throw new Error('Retained source changed before commit');
        if (!snapshot || !bounded(snapshot.presentation_json, 1000000) ||
            !bounded(snapshot.presentation_revision) ||
            snapshot.local_date !== data.local_date || snapshot.run_id !== 'daily-brief:' + data.local_date) {
          throw new Error('Invalid snapshot');
        }
        if (pinned && (pinned.run !== snapshot.run_id ||
            pinned.revision !== snapshot.presentation_revision || pinned.text !== snapshot.presentation_json)) {
          throw new Error('Changed immutable snapshot');
        }
        presentation = JSON.parse(snapshot.presentation_json);
        if (!presentation || presentation.local_date !== data.local_date ||
            !presentation.sections || typeof presentation.sections !== 'object' || Array.isArray(presentation.sections)) {
          throw new Error('Invalid presentation');
        }
      }
      if(data.view_kind==='current_refresh' && data.state==='ready') {
        if(data.profile!=='biggy' || !validRequest(data.request_id) || data.snapshot.view_kind!=='current_refresh'
          || data.snapshot.refresh_id!==expectedRequest || presentation.view_kind!=='current_refresh'
          || presentation.refresh_id!==expectedRequest || typeof data.source_complete!=='boolean'
          || presentation.source_complete!==data.source_complete || !Array.isArray(data.source_gaps)
          || data.source_gaps.some(g=>typeof g!=='string') || data.core_status!==(data.source_complete?'COMPLETED':'PARTIAL_EVIDENCE')) {
          throw new Error('Current refresh scope or coverage mismatch');
        }
      }
      if(data.pre_admission_refusal!==undefined) {
        if(data.view_kind!=='current_refresh' || data.state!=='collection_failed' || data.execution!=='not_started'
          || data.snapshot!==null || data.final_answer!==false || data.replay_allowed!==false
          || typeof data.intent_reserved!=='boolean' || typeof data.session_id!=='string' || !data.session_id
          || !['history_reconciliation_required','scope_unresolved','journal_unavailable','request_already_reserved'].includes(data.pre_admission_refusal)) throw new Error('Invalid pre-admission refusal');
      }
      if(data.terminal_attested===true) {
        const proof=data.terminal_evidence;
        if(data.view_kind!=='current_refresh' || data.state!=='collection_failed' || data.snapshot!==null
          || data.final_answer!==false || data.replay_allowed!==false || data.next_refresh_allowed!==true
          || data.next_refresh_requires_distinct_session!==true || !proof || proof.request_id!==expectedRequest
          || proof.session_id!==data.session_id || proof.profile!=='biggy'
          || !['interrupted','failed'].includes(proof.terminal_status)
          || !/^[0-9a-f]{64}$/.test(proof.source_packet_hash || '')) throw new Error('Terminal refresh receipt mismatch');
      }
      if(data.retained_final_available!==undefined) {
        const u=data.retained_final_preview, c=u?.core_receipt, current=currentScope();
        if(data.retained_final_available!==true || data.state!=='collection_uncertain'
          || data.execution!=='retained_final_not_committed' || data.current_revision_committed!==false
          || data.snapshot!==null || data.final_answer!==false || data.terminal_attested===true
          || data.view_kind!=='current_refresh' || !validRequest(expectedRequest)
          || !current || current.profile!==data.profile || current.session_id!==data.session_id
          || !u || u.request_id!==expectedRequest || u.session_id!==data.session_id || u.profile!==data.profile
          || u.local_date!==data.local_date || typeof u.source_complete!=='boolean'
          || !Array.isArray(u.source_gaps) || u.source_gaps.some(g=>typeof g!=='string')
          || u.source_complete!==(u.source_gaps.length===0)
          || u.core_status!==(u.source_complete?'COMPLETED':'PARTIAL_EVIDENCE')
          || u.core_final_answer!==u.source_complete
          || !/^[0-9a-f]{64}$/.test(u.source_packet_hash || '')
          || !c || c.phase!=='final_disposition' || c.request_id!==expectedRequest
          || c.session_id!==data.session_id || c.profile!==data.profile || c.namespace!=='daily_brief'
          || c.answer_scope!=='qualified_daily_brief_sources_only' || c.permitted!==true
          || c.status!==u.core_status || c.final_answer!==u.core_final_answer
          || c.source_packet_hash!==u.source_packet_hash || c.core_execution_id!==u.core_execution_id
          || typeof u.core_execution_id!=='string' || !u.core_execution_id
          || ['digest','current_revision_digest','committed_at'].some(k=>k in data || k in u)) {
          throw new Error('Uncommitted retained final mismatch');
        }
        if(retainedPin && stableEvidence(u)!==retainedPin.payload) throw new Error('Retained final changed');
        presentation=validate({schema:data.schema,profile:data.profile,routine_id:data.routine_id,
          request_id:expectedRequest,state:'ready',view_kind:'current_refresh',local_date:data.local_date,
          snapshot:u.snapshot,source_complete:u.source_complete,source_gaps:u.source_gaps,
          core_status:u.core_status},expectedRequest);
      }
      return presentation;
    }

    function paint(data, presentation, readOnlyProjection=false) {
      expected.profile = data.profile;
      expected.routine_id = data.routine_id;
      const notStarted=data.execution==='not_started' && data.pre_admission_refusal!==undefined;
      const confirmedTerminal=(data.terminal_attested===true || notStarted) && data.state==='collection_failed';
      if(!readOnlyProjection) {
      if(confirmedTerminal) {terminalRefreshScope=data.session_id;terminalRefreshId=notStarted && data.intent_reserved===false ? previousReceiptId : data.request_id;pendingRefreshId=null;}
      else {terminalRefreshId=null;if(data.view_kind==='current_refresh' && data.state!=='ready') pendingRefreshId=data.request_id;}
      if(data.view_kind==='current_refresh' && data.state==='ready' && pendingRefreshId===data.request_id) pendingRefreshId=null;
      collecting = pendingRefreshId!==null;
      unresolved = pendingRefreshId!==null;
      unresolvedSession=data.view_kind==='current_refresh' && data.state!=='ready' ? data.session_id : null;
      }
      if(data.retained_final_available===true) {
        const u=data.retained_final_preview;
        if(!readOnlyProjection) refreshScope={profile:data.profile,session_id:data.session_id};
        retainedFinalPins.set(data.request_id,{payload:stableEvidence(u),snapshot:stableEvidence(u.snapshot)});
        status.textContent='Verified Core result recovered; current Brief has not been committed. Nothing was resent.';
        const notes=[element('p','Retained Core evidence — uncommitted. No current Brief revision or delivery receipt was created.'),
          element('p',`Source collection boundary: ${stamp(u.snapshot.evidence_cutoff)}. Each source retains its original clocks and gaps.`)];
        renderSheet(presentation,notes,{...data,snapshot:u.snapshot,source_complete:u.source_complete,source_gaps:u.source_gaps});
        return;
      }
      if (data.auto_prepare && typeof data.auto_prepare === 'object' && data.auto_prepare.schema === 'pa.brief.auto_prepare.view.v1') {
        const ap = data.auto_prepare;
        const today = ap.today;
        if (today && today.local_date === chicagoToday() && today.readiness === 'ready') todayReady = true;
        else todayReady = false;
        if (ap.preparing) {
          status.textContent = 'Automatic prepare is running for today. This view will not recollect; your last saved Brief is unchanged until prepare completes.';
        } else if (data.state !== 'ready' && ap.enabled && ap.due && today && today.readiness === 'missing') {
          status.textContent = 'Automatic prepare is due for today (ready by ' + ap.ready_by_local_time + ' ' + ap.timezone + '). Your last saved Brief is unchanged until prepare completes.';
        } else if (data.state !== 'ready' && today && today.readiness === 'uncertain') {
          status.textContent = 'Today\'s automatic prepare is unresolved. Read this receipt or use Refresh in a different idle conversation; nothing will be resent automatically.';
        }
      }
      if (data.state !== 'ready') {
        const messages = {
          not_collected: 'No snapshot has been collected for this request.',
          collection_uncertain: 'Collection is uncertain. Read the same request to recover; no automatic retry.',
          collection_failed: 'Collection failed. Review is needed; no automatic retry.'
        };
        if(!readOnlyProjection) collecting = !confirmedTerminal && (pendingRefreshId!==null || data.state !== 'not_collected');
        status.textContent = notStarted ? 'Collection did not start: this conversation needs reconciliation or is unavailable. Open a different idle Biggy conversation for a new explicit collection. Previous receipts remain unchanged.' : confirmedTerminal ? 'Source interpretation '+data.terminal_evidence.terminal_status+' before a current Brief was saved. Nothing was resent. Use a different idle Biggy conversation for a new explicit refresh.' : messages[data.state]+(unresolvedSession ? ' For an independent collection, open a different idle Biggy conversation and reopen Brief.' : '');
        if(data.state==='collection_uncertain' && data.native_readiness?.request_absent===true
          && data.native_readiness.reason==='history_reconciliation_required') {
          const current=currentScope();
          status.textContent='No native admission is recorded for this request. Its original conversation is blocked by an older retained receipt. The old request remains unresolved. '+(current && current.session_id!==unresolvedSession ? 'Collect independently in this new conversation when ready.' : 'Open a different idle Biggy conversation and reopen Brief for a new explicit collection.');
        }
        if(!snapshotPin) content.replaceChildren();
        return;
      }
      todayReady = data.local_date === chicagoToday() && data.view_kind === 'current_refresh';
      status.textContent = data.view_kind==='current_refresh'
        ? `${data.local_date} · ${data.source_complete?'Daily Brief collected':'Brief preview — partial sources'} · ${stamp(data.snapshot.evidence_cutoff)}`
        : `${data.local_date} · Saved Brief · ${stamp(data.snapshot.evidence_cutoff)}`;
      syncPrimaryLabel();
      snapshotPin = { run: data.snapshot.run_id, revision: data.snapshot.presentation_revision, text: data.snapshot.presentation_json };
      pins.set(data.request_id,snapshotPin);
      const nodes = [element('p', data.view_kind==='current_refresh' ? `Collection boundary: ${stamp(data.snapshot.evidence_cutoff)}. Each source retains its own observation and fetch clocks.` : `Evidence cutoff: ${stamp(data.snapshot.evidence_cutoff)}`)];
      for (const [key, label] of Object.entries(SECTIONS)) {
        const section = element('section');
        section.appendChild(element('h3', label));
        const part = presentation.sections[key];
        if (!part || !Array.isArray(part.sources) || part.sources.length === 0) {
          section.appendChild(element('p', 'Coverage gap: no qualified source.'));
        } else {
          if (part.gap) section.appendChild(element('p', 'Coverage gap: ' + String(part.gap).slice(0, 200)));
          for (const source of part.sources.slice(0, 100)) {
            if (!source || typeof source !== 'object') {
              section.appendChild(element('p', 'Coverage gap: malformed source.'));
              continue;
            }
            const name = typeof source.source === 'string' ? source.source.slice(0, 200) : 'Unknown source';
            const restricted = source.state === 'restricted' || name.toLowerCase() === 'oura';
            const state = restricted ? 'restricted' : STATES.has(source.state) ? source.state : 'unavailable';
            section.appendChild(element('p', `${name}: ${state}`));
            if(source.state==='policy_deferred' || name.toLowerCase()==='media') {
              section.appendChild(element('p','Deferred by owner policy. No source values included.'));continue;
            }
            if (restricted) {
              section.appendChild(element('p', 'Private source: glass only. No values included.'));
              continue;
            }
            section.appendChild(element('p', `Observed: ${stamp(source.observed_at)} (${age(source.observed_at)}); fetched: ${stamp(source.fetched_at)}.`));
            if (source.gap) section.appendChild(element('p', 'Coverage gap: ' + String(source.gap).slice(0, 200)));
            if (source.coverage && source.coverage.complete === false) section.appendChild(element('p', 'Partial coverage.'));
            if (Array.isArray(source.rows)) {
              for (const row of source.rows.slice(0, 100)) {
                if (row && KINDS.has(row.kind) && typeof row.text === 'string') {
                  section.appendChild(element('p', `${row.kind}: ${row.text.slice(0, 5000)}`));
                } else section.appendChild(element('p', 'Coverage gap: unsupported evidence.'));
              }
              if (source.rows.length > 100) section.appendChild(element('p', 'More evidence is omitted from this bounded preview.'));
            }
          }
          if (part.sources.length > 100) section.appendChild(element('p', 'Additional sources omitted from this bounded preview.'));
        }
        nodes.push(section);
      }
      renderSheet(presentation, nodes, data);
    }

    let closeDetail = null;
    const onDetailKey = event => {
      if (event.key === 'Escape' && closeDetail) {
        event.preventDefault(); event.stopPropagation(); closeDetail();
      }
    };
    root.addEventListener('keydown', onDetailKey);

    function renderSheet(presentation, originalNodes, data) {
      const sheet = element('div'); sheet.setAttribute('class', 'brief-sheet');
      const detail = element('div'); detail.setAttribute('class', 'brief-detail');
      detail.setAttribute('role', 'region'); detail.hidden = true;
      const original = element('div'); original.setAttribute('class', 'brief-diagnostics'); original.hidden = true;
      for (const node of originalNodes) original.appendChild(node);
      const sourceList = key => Array.isArray(presentation.sections[key]?.sources) ? presentation.sections[key].sources.slice(0,100).filter(s=>s && typeof s==='object') : [];
      const all = Object.keys(SECTIONS).filter(k=>k!=='coverage').flatMap(sourceList);
      const sources = (...names) => all.filter(s=>names.includes(String(s.source).toLowerCase()));
      const restricted = source => source.state === 'restricted' || String(source.source).toLowerCase() === 'oura';
      const deferred = source => source.state==='policy_deferred' || String(source.source).toLowerCase()==='media';
      const rows = source => restricted(source) || deferred(source) ? [] : Array.isArray(source.rows) ? source.rows.slice(0,100).filter(r=>r && KINDS.has(r.kind) && typeof r.text==='string') : [];
      const state = list => !list.length ? 'Unavailable' : list.every(restricted) ? 'Restricted' : list.every(deferred) ? 'Deferred by owner policy' : list.some(s=>s.state==='stale') ? 'Stale' : list.some(s=>!STATES.has(s.state) || s.state==='unavailable') ? 'Unavailable' : list.some(s=>s.gap || s.coverage?.complete===false) ? 'Partial coverage' : 'Verified';
      const addText = (parent, value, cls='') => { const n=element('p',value); if(cls)n.setAttribute('class',cls);parent.appendChild(n);return n; };
      const sourceTaskPayload = (source,item) => {
        const id=item?.record_id, canonical='office_planner:biggy:'+id;
        const positive=value=>Number.isSafeInteger(value) && value>0;
        const clock=value=>value===null || typeof value==='string' && value.length<=80
          && /^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));
        const day=data.local_date;
        if(data.state!=='ready' || data.profile!=='biggy' || data.retained_final_available===true
          || data.current_revision_committed===false || String(source?.source).toLowerCase()!=='planner'
          || !['verified','stale'].includes(source.state) || item?.kind!=='fact'
          || item.namespace!=='office_planner' || typeof id!=='string' || !/^[A-Za-z0-9_-]{1,128}$/.test(id)
          || typeof day!=='string' || !/^\d{4}-\d{2}-\d{2}$/.test(day)
          || !Number.isFinite(Date.parse(day+'T00:00:00Z')) || new Date(day+'T00:00:00Z').toISOString().slice(0,10)!==day
          || data.snapshot?.local_date!==day || data.snapshot.run_id!=='daily-brief:'+day
          || !/^[a-f0-9]{64}$/.test(data.snapshot.presentation_revision || '')) return null;
        let revision;
        if(data.view_kind==='current_refresh') {
          if((item.profile!==undefined && item.profile!=='biggy') || item.source_id!==canonical
            || !positive(item.native_revision)
            || item.canonical_source_id!==undefined && item.canonical_source_id!==canonical
            || item.record_revision!==undefined && item.record_revision!==item.native_revision
            || item.version!==undefined && item.version!==item.native_revision) return null;
          revision=item.native_revision;
        }else {
          if(item.profile!=='biggy' || item.canonical_source_id!==canonical || !positive(item.record_revision)
            || item.version!==item.record_revision
            || item.native_revision!==undefined && item.native_revision!==item.record_revision) return null;
          revision=item.record_revision;
        }
        const cutoff=data.snapshot.evidence_cutoff ?? null, observed=source.observed_at ?? null;
        if(!clock(cutoff) || !clock(observed))return null;
        return {schema:'biggy.brief-source-task-review.v1',profile:'biggy',namespace:'office_planner',
          record_id:id,native_revision:revision,canonical_source_id:canonical,
          local_date:day,run_id:data.snapshot.run_id,snapshot_revision:data.snapshot.presentation_revision,
          evidence_cutoff:cutoff,planner_observed_at:observed};
      };
      const openDetail = (label, list, note, trigger, custom=null, taskReview=null) => {
        if(destroyed)return;
        const back=element('button','Back to top sheet');back.type='button';back.setAttribute('class','brief-back');
        const heading=element('h3',label);heading.setAttribute('tabindex','-1');
        detail.replaceChildren(back,heading);detail.setAttribute('aria-label',label);
        if(note)addText(detail,note,'brief-muted');
        if(custom) { custom.hidden=false;detail.appendChild(custom); }
        else for(const source of list) {
          const section=element('section');section.appendChild(element('h4',String(source.source).slice(0,200)+' · '+state([source])));
          if(deferred(source))addText(section,'Deferred by owner policy. No values included.');
          else if(restricted(source))addText(section,'Private source · restricted. No values included.');
          else {
            addText(section,`Observed: ${stamp(source.observed_at)} (${age(source.observed_at)}). Fetched: ${stamp(source.fetched_at)}.`,'brief-muted');
            if(source.gap)addText(section,'Coverage gap: '+String(source.gap).slice(0,200),'brief-warning');
            if(source.coverage?.complete===false)addText(section,'Partial coverage.','brief-warning');
            for(const item of rows(source))addText(section,`${item.kind}: ${item.text.slice(0,5000)}`);
            if(!rows(source).length)addText(section,'No qualified facts shown.');
            if(source.rows?.length>100)addText(section,'More evidence is omitted from this bounded preview.');
          }
          detail.appendChild(section);
        }
        if(taskReview && String(taskReview.source?.source).toLowerCase()==='planner') {
          const payload=sourceTaskPayload(taskReview.source,taskReview.item);
          const review=element('button','Review source task');review.type='button';review.disabled=!payload;
          const reviewStatus=addText(detail,payload
            ? 'Opens the exact Office Planner task for review after checking its current revision. Nothing is changed unless you explicitly save.'
            : 'Exact Office Planner review is unavailable for this Brief’s source identity, revision or saved state. Nothing was opened.','brief-muted');
          const provenance=taskReview.item?.source;
          addText(detail,typeof provenance==='string' && provenance.length>0 && provenance.length<=500
            && !/[\u0000-\u001f\u007f]/.test(provenance)
            ? 'Original task source: '+provenance
            : 'Original task provenance is not included in this Brief; planner names the evidence source, not its author.','brief-muted');
          review.addEventListener('click',()=>{
            if(destroyed || !payload)return;
            const open=options.reviewSourceTask || scope.__biggyReviewBriefSourceTask;
            if(typeof open!=='function') {reviewStatus.textContent='Source-task review is unavailable in this Biggy view. Nothing was opened.';return;}
            try {
              const result=open({...payload});
              reviewStatus.textContent=result?.opened===true
                ? 'Source task review opened. This saved Brief is unchanged; no task changes have been submitted.'
                : typeof result?.message==='string' && result.message.length>0 && result.message.length<=500
                  ? result.message : 'Source task review could not open. Nothing was changed.';
            }catch(_){reviewStatus.textContent='Source task review could not open. Nothing was changed.';}
          });
          detail.appendChild(review);
        }
        closeDetail=()=>{
          if(custom){custom.hidden=true;content.appendChild(custom);}
          detail.hidden=true;sheet.hidden=false;status.hidden=false;controlsPanel.hidden=false;
          closeDetail=null;trigger.focus?.({preventScroll:true});
        };
        back.addEventListener('click',()=>closeDetail?.());
        sheet.hidden=true;detail.hidden=false;status.hidden=true;controlsPanel.hidden=true;
        heading.focus?.({preventScroll:true});scope.scrollTo?.(0,0);
      };
      const sectionCard = (label,list,note='') => {
        const section=element('section');section.setAttribute('class','brief-category');
        const heading=element('h3');const link=element('button',label+' ↗');link.type='button';
        link.setAttribute('class','brief-category-link');link.setAttribute('aria-label','Open '+label+' details');
        heading.appendChild(link);section.appendChild(heading);
        link.addEventListener('click',()=>openDetail(label,list,note,link));
        return section;
      };
      const appendAttention = (parent, lines) => {
        if (!lines.length) return;
        const det = element('details');
        det.setAttribute('class', 'brief-attention');
        det.appendChild(element('summary', `Sources need attention (${lines.length})`));
        const ul = element('ul');
        ul.setAttribute('class', 'brief-compact-list');
        for (const line of lines) ul.appendChild(element('li', line));
        det.appendChild(ul);
        parent.appendChild(det);
      };
      const appendNewsList = (parent, items) => {
        const ul = element('ul');
        ul.setAttribute('class', 'brief-compact-list');
        for (const item of items) {
          const li = element('li');
          const headline = item.text.split('; source ')[0].split('. Retrieved ')[0].slice(0, 500);
          const urlM = /Source (https?:\/\/\S+)/.exec(item.text);
          if (urlM) {
            const a = element('a', headline);
            a.href = urlM[1].replace(/\.+$/, '');
            a.setAttribute('rel', 'noopener noreferrer');
            li.appendChild(a);
          } else li.textContent = headline;
          ul.appendChild(li);
        }
        parent.appendChild(ul);
      };
      const table = (parent, labels, entries) => {
        const t=element('table');const head=element('thead');const tr=element('tr');
        for(const label of labels){const th=element('th',label);th.setAttribute('scope','col');if(label==='When')th.setAttribute('class','brief-when');tr.appendChild(th);}head.appendChild(tr);t.appendChild(head);
        const body=element('tbody');for(const entry of entries){const line=element('tr');for(const value of entry){const cell=element('td');if(value && typeof value==='object' && value.tagName)cell.appendChild(value);else cell.textContent=String(value);line.appendChild(cell);}body.appendChild(line);}t.appendChild(body);parent.appendChild(t);
      };
      const itemLink = (label, source, item, note='') => {
        const link=element('button',label);link.type='button';link.setAttribute('class','brief-item-link');
        link.setAttribute('aria-label','Open '+label+' details');
        link.addEventListener('click',()=>openDetail(label,[{...source,rows:[item]}],note,link,null,{source,item}));return link;
      };
      const header=element('header');header.setAttribute('class','brief-header');
      header.appendChild(element('h2',formatFriendlyDate(presentation.local_date)));
      addText(header,`Snapshot through ${stamp(data.snapshot.evidence_cutoff)} (${age(data.snapshot.evidence_cutoff)})`,'brief-muted');

      const planner=sources('planner');
      const tasks=planner.flatMap(source=>rows(source).map(item=>({source,item,match:/^(.*?) \| status=([^|]+) \| priority=([^|]+) \| due=([^|]+) \| timezone=(.+)$/.exec(item.text)})));
      const decisions=sourceList('plan_together').flatMap(source=>rows(source));
      const mail=sources('mail');
      const calendar=sources('calendar');
      const calendarReady=calendarCoverageReady(calendar);
      const weatherSources=sources('weather','weather_alerts');
      const updates=[];
      const mailFactRows=mail.flatMap(rows);
      const currentExpectations=mailFactRows.filter(r=>/^Last-known Amazon/.test(r.text)&&!isHistoricalMailText(r.text));
      const historicalMail=mailFactRows.filter(r=>isHistoricalMailText(r.text));
      if(!calendarReady)updates.push('Calendar needs an update.');
      if(!currentExpectations.length)updates.push('Current carrier/delivery status is not in this saved snapshot (historical expectations stay in details).');
      if(!sources('silver').flatMap(rows).some(r=>r.text.startsWith('Silver spot XAG/USD: ')))updates.push('Silver spot is not included in this saved snapshot.');
      if(!sources('oura').some(s=>rows(s).length))updates.push('Oura wellness is not included in this saved snapshot.');
      if(!sources('phone','comms').some(s=>rows(s).length))updates.push('Phone review source is not connected in this snapshot.');
      if(!sources('subscriptions').some(s=>rows(s).length))updates.push('Subscription review source is not connected in this snapshot.');
      const gapSummary=summarizeSourceGaps(data.source_gaps);
      if(gapSummary)updates.push(gapSummary);

      const tasksSection=sectionCard('Tasks',planner.concat(sourceList('plan_together')),'Open Planner tasks and saved decisions; list order is not a priority ranking.');
      const waiting=tasks.filter(t=>!t.match || t.match[2]!=='done');
      addText(tasksSection,`${waiting.length} open · ${tasks.length} stored`,'brief-muted');
      const taskPreview=waiting.slice(0,5);
      const taskList=element('ul');taskList.setAttribute('class','brief-compact-list');
      for(const t of taskPreview){
        const label=t.match?t.match[1]:t.item.text.split(' | ')[0];
        const li=element('li');li.appendChild(itemLink(label,t.source,t.item));taskList.appendChild(li);
      }
      if(taskPreview.length)tasksSection.appendChild(taskList);
      if(waiting.length>5){
        const allTasks=element('details');
        allTasks.appendChild(element('summary',`All ${waiting.length} open tasks`));
        table(allTasks,['Task'],waiting.map(t=>{
          const label=t.match?t.match[1]:t.item.text.split(' | ')[0];
          return [itemLink(label,t.source,t.item)];
        }));
        tasksSection.appendChild(allTasks);
      }
      for(const item of decisions.slice(0,4))addText(tasksSection,item.kind+': '+item.text.slice(0,5000));
      if(!waiting.length&&!decisions.length)addText(tasksSection,'No open tasks or decisions shown.');
      const known=tasks.filter(t=>t.match),done=known.filter(t=>t.match[2]==='done').length;
      if(known.length)addText(tasksSection,`${done} of ${known.length} stored tasks marked done`,'brief-muted');
      const plannerReview=element('button','Review current Planner in Biggy');
      plannerReview.type='button';plannerReview.setAttribute('class','brief-item-link');
      const plannerReviewStatus=addText(tasksSection,'','brief-muted');
      plannerReviewStatus.hidden=true;
      plannerReview.addEventListener('click',()=>{
        plannerReviewStatus.hidden=false;
        const prepare=options.preparePlannerReview || scope.__biggyPrepareBriefPlannerReview;
        if(typeof prepare!=='function'){
          plannerReviewStatus.textContent='The Biggy handoff is unavailable. Nothing was sent; the saved Brief is preserved.';return;
        }
        const nativeIdentityQualified=tasks.length>0 && tasks.every(({item})=>
          (item.namespace==='office_planner' && item.profile==='biggy' && typeof item.record_id==='string'
          && /^[A-Za-z0-9_-]{1,128}$/.test(item.record_id)
          && item.canonical_source_id==='office_planner:biggy:'+item.record_id
          && Number.isSafeInteger(item.record_revision) && item.record_revision>0 && item.version===item.record_revision)
          || data.view_kind==='current_refresh' && typeof item.record_id==='string'
          && /^[A-Za-z0-9_-]{1,128}$/.test(item.record_id) && item.source_id==='office_planner:biggy:'+item.record_id
          && Number.isSafeInteger(item.native_revision) && item.native_revision>0);
        const observation=planner.length===1 ? planner[0].observed_at : null;
        const result=prepare({schema:'biggy.brief-planner-handoff.v1',profile:data.profile,
          local_date:data.local_date,run_id:data.snapshot.run_id,snapshot_revision:data.snapshot.presentation_revision,
          evidence_cutoff:data.snapshot.evidence_cutoff || null,planner_observed_at:observation || null,
          native_identity_qualified:nativeIdentityQualified});
        plannerReviewStatus.textContent=result?.message || 'Nothing was sent; the saved Brief is preserved.';
      });
      tasksSection.appendChild(plannerReview);

      const agenda=sectionCard('Today & tomorrow',calendar,'Public calendar entries only. Private reminder text is withheld (count may still appear below).');
      if(!calendarReady)addText(agenda,'Calendar unavailable in this snapshot — needs an update.','brief-muted');
      else {
        const tomorrow=new Date(presentation.local_date+'T12:00:00Z');tomorrow.setUTCDate(tomorrow.getUTCDate()+1);
        const dates=[presentation.local_date,tomorrow.toISOString().slice(0,10)];const events=[];
        for(let i=0;i<2;i++){
          for(const source of calendar)for(const item of rows(source)){
            const match=/^(.*?); (\{.*?\}); transparency=([^.]*)/.exec(item.text);if(!match)continue;
            let timing;try{timing=JSON.parse(match[2]);}catch(_){continue;}
            const start=timing.start_date||timing.start,end=timing.end_date_exclusive||timing.end;
            if(typeof start!=='string'||typeof end!=='string'||start.slice(0,10)>dates[i]||(timing.kind==='all_day'?end.slice(0,10)<=dates[i]:end.slice(0,10)<dates[i]))continue;
            events.push((i?'Tomorrow':'Today')+': '+match[1]+(timing.kind==='all_day'?' · all day':' · '+start)+(match[3]==='transparent'?' · free time unaffected':''));
          }
          for(const source of sources('mail'))for(const item of rows(source))if(item.text.startsWith('Chief-qualified mail announcement:')&&item.text.includes('Expected/referenced date '+dates[i]+'.'))events.push((i?'Tomorrow':'Today')+': '+item.text.split('. ')[0].replace('Chief-qualified mail announcement: ','')+' · announcement; attendance unknown');
        }
        if(events.length){
          const eventList=element('ul');eventList.setAttribute('class','brief-compact-list');
          for(const line of events.slice(0,8))eventList.appendChild(element('li',line));
          agenda.appendChild(eventList);
        } else addText(agenda,'No public events on covered dates.','brief-muted');
        let privateReminders=0;
        for(const source of calendar)for(const item of rows(source))if(/restricted calendar reminder/.test(item.text))privateReminders+=parsePrivateReminderCount(item.text);
        if(privateReminders)addText(agenda,`${privateReminders} private reminder(s) on calendar (details withheld).`,'brief-muted');
      }

      const w=sectionCard('Weather & alerts',weatherSources,'NWS observation, forecast periods, and point alerts from saved evidence.');
      w.setAttribute('class','brief-category brief-span-full');
      const temp=weatherSources.flatMap(rows).map(r=>/^(\S+) station temperature ([-\d.]+) F;/.exec(r.text)).find(Boolean);
      if(temp){addText(w,temp[2]+'°F','brief-value');addText(w,'Observed station '+temp[1],'brief-muted');}
      else addText(w,'Current observation unavailable','brief-muted');
      const alertRows=weatherSources.filter(s=>s.source==='weather_alerts').flatMap(rows);
      const noAlertRow=alertRows.find(r=>r.text.startsWith('No active NWS alerts returned'));
      if(noAlertRow)addText(w,'No active NWS alerts at queried point.','brief-muted');
      else for(const item of alertRows){
        const alert=parseNwsAlertLine(item.text);
        if(alert)addText(w,`${alert.title} · expires ${stamp(alert.expires)}`);
      }
      const forecastPeriods=weatherSources.filter(s=>s.source==='weather').flatMap(rows).map(r=>parseForecastRow(r.text)).filter(Boolean);
      const {today:fcToday,tonight:fcTonight}=selectTodayTonight(forecastPeriods,presentation.local_date);
      if(fcToday)addText(w,'Today · '+fcToday.line);
      else if(forecastPeriods.length)addText(w,'Today · no qualified day period for '+presentation.local_date,'brief-muted');
      if(fcTonight)addText(w,'Tonight · '+fcTonight.line);
      else if(forecastPeriods.length)addText(w,'Tonight · no qualified night period for '+presentation.local_date,'brief-muted');

      const football=sources('football');const auburn=sectionCard('Auburn game',football,'Next qualified game from saved ESPN schedule evidence.');
      const next=football.flatMap(rows).map(r=>({r,date:r.text.match(/: (\d{4}-\d{2}-\d{2});/)?.[1]})).filter(v=>v.date&&v.date>=presentation.local_date).sort((a,b)=>a.date.localeCompare(b.date))[0];
      addText(auburn,next?next.r.text.split('. Direct ESPN')[0]:'No qualified upcoming game shown');

      const projects=sources('projects_gui');const project=sectionCard('Projects',projects,'Saved project names only; progress % is not inferred.');
      const projectRows=projects.flatMap(source=>rows(source).map(item=>({source,item})));
      if(projectRows.length){
        const projectList=element('ul');projectList.setAttribute('class','brief-compact-list');
        for(const {source,item} of projectRows.slice(0,4)){
          const name=item.text.match(/^Saved project: (.*?)\. /)?.[1]||item.text;
          const li=element('li');li.appendChild(itemLink(name,source,item));projectList.appendChild(li);
        }
        project.appendChild(projectList);
        if(projectRows.length>4)addText(project,`+${projectRows.length-4} more in details`,'brief-muted');
      } else addText(project,'No saved projects in this snapshot.');

      const newsSources=sources('news');const news=sectionCard('News',newsSources,'Headlines from saved news evidence only.');
      const newsRows=newsSources.flatMap(rows);
      if(newsRows.length)appendNewsList(news,newsRows.slice(0,5));
      else addText(news,'No qualified news items');

      const deliveries=sectionCard('Deliveries',mail,'Current expectations only; historical USPS digest and 404 notices are under details → Historical.');
      if(currentExpectations.length)table(deliveries,['Item','Expected'],currentExpectations.slice(0,6).map(r=>[
        r.text.includes('snacks')?'Amazon · snacks':r.text.includes('electronics')?'Amazon · electronics':'Delivery',
        r.text.match(/Expected\/referenced date (\d{4}-\d{2}-\d{2})/)?.[1]||'Unknown'
      ]));
      else addText(deliveries,'No current delivery expectations in this snapshot.');
      if(historicalMail.length)addText(deliveries,`${historicalMail.length} historical notice(s) — open details`,'brief-muted');

      sheet.appendChild(header);
      sheet.appendChild(w);
      sheet.appendChild(agenda);
      sheet.appendChild(auburn);
      sheet.appendChild(news);
      sheet.appendChild(deliveries);
      sheet.appendChild(tasksSection);
      sheet.appendChild(project);
      appendAttention(sheet, updates);
      addText(sheet,'Media: collection deferred by owner policy (not shown).','brief-media-line brief-muted');
      const diagnostics=element('button','Sources & snapshot diagnostics');diagnostics.type='button';diagnostics.setAttribute('class','brief-diagnostics-link');
      diagnostics.addEventListener('click',()=>openDetail('Sources & snapshot diagnostics',[],data.view_kind==='current_refresh'?'Current refresh evidence; this read does not recollect.':'Original saved evidence; no recollection.',diagnostics,original));sheet.appendChild(diagnostics);
      closeDetail=null;content.replaceChildren(sheet,detail,original);
    }

    const csrf = () => {
      if (options.csrfToken !== undefined) return options.csrfToken;
      try { return scope.parent?.__HERMES_CONFIG__?.csrfToken || ''; } catch (_) { return ''; }
    };

    async function operation(post, savedView=false, independentRefresh=false, previousView=false) {
      if (destroyed || busy || (post && (unresolved || collecting || terminalRefreshId) && !independentRefresh)) return false;
      let invocationScope=null;
      let priorRequestId=null;
      if(post) {
        invocationScope=currentScope();
        if(independentRefresh) {
          if(!(pendingRefreshId || terminalRefreshId) || !unresolvedSession || !invocationScope || invocationScope.session_id===unresolvedSession) return false;
          priorRequestId=pendingRefreshId || terminalRefreshId;
        }
        if(terminalRefreshScope && invocationScope?.session_id===terminalRefreshScope) {
          status.textContent='Use a different idle Biggy conversation for a new refresh. This interrupted request will not be replayed.';return false;
        }
        const fresh=newRequest();
        if(!invocationScope || !validRequest(fresh) || fresh===requestId || pins.has(fresh)) {
          status.textContent='Open the same idle Biggy conversation with an empty composer to collect current sources. Your draft and saved Brief are unchanged.';return false;
        }
        if(priorRequestId) previousReceiptId=priorRequestId;
        requestId=fresh;refreshScope=invocationScope;pendingRefreshId=fresh;terminalRefreshId=null;
      }else if(savedView) {if(!bounded(savedRequestId))return false;}
      // Saved navigation selects this GET only; retain the current receipt identity.
      const operationId=previousView ? previousReceiptId : savedView ? savedRequestId : requestId;
      if(!savedView && refreshScope && !sameScope(refreshScope)) {
        status.textContent='The Biggy conversation changed. Nothing was sent or replaced.';return false;
      }
      busy = true;
      const mine = ++sequence;
      controls();
      status.textContent = post ? 'Collecting current sources through Core…' : 'Reading the existing receipt…';
      if (post) unresolved = true; // Any lost outcome requires GET reconciliation first.
      try {
        const url = post ? '/api/biggy/pa/daily-brief/collect' :
          '/api/biggy/pa/daily-brief/preview?request_id=' + encodeURIComponent(operationId);
        const response = await fetcher(url, post ? {
          method: 'POST', credentials: 'include', headers: {
            'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': csrf()
          }, body: JSON.stringify({...{mode:'current_refresh',session_id:invocationScope.session_id,request_id:operationId},...(priorRequestId ? {prior_request_id:priorRequestId} : {})})
        } : { method: 'GET', credentials: 'include', cache: 'no-store' });
        if (!response || !response.ok) throw new Error('Preview unavailable');
        const data = await response.json();
        const presentation = validate(data,operationId);
        if (destroyed || mine !== sequence || (!savedView && refreshScope && !sameScope(refreshScope))) return false;
        paint(data, presentation, savedView || previousView);
        if(previousView) status.textContent='Previous receipt: '+(data.state==='collection_uncertain' ? 'still unresolved' : data.state==='ready' ? 'saved result available' : 'collection did not complete')+'. Read this receipt returns to the active current request.';
        return true;
      } catch (_) {
        if (!destroyed && mine === sequence) {
          status.textContent = unresolved ?
            'Current refresh outcome unknown. Read this exact receipt; nothing will be resent.' :
            'Preview unavailable. Read saved preview to try recovery.';
          if (!snapshotPin && !retainedFinalPins.has(operationId)) content.replaceChildren(); // Retain the dated facts already shown.
        }
        return false;
      } finally {
        if (!destroyed && mine === sequence) { busy = false; controls(); }
      }
    }
    const onBuild = () => operation(true);
    const onIndependent = () => operation(true,false,true);
    const onPrevious = () => previousReceiptId ? operation(false,false,false,true) : false;
    const onRecover = () => {if(pendingRefreshId)requestId=pendingRefreshId;return operation(false);};
    const onSaved = () => operation(false,true);
    build.addEventListener('click', onBuild);
    independent.addEventListener('click',onIndependent); previous.addEventListener('click',onPrevious);
    recover.addEventListener('click', onRecover);
    saved.addEventListener('click',onSaved);
    controls();
    return {
      init: () => {
        const prepared = root.getAttribute('data-prepared-request-id');
        if (bounded(prepared) && prepared === savedRequestId && prepared !== requestId) {
          return operation(false, true);
        }
        if (bounded(savedRequestId) && savedRequestId !== requestId) {
          return operation(false, true);
        }
        return operation(false);
      },
      collect: onBuild, collectIndependent:onIndependent, previous:onPrevious, recover: onRecover, saved:onSaved,
      testPaint: (data, presentation) => paint(data, presentation, true),
      destroy() {
        destroyed = true; sequence++; busy = false;
        root.removeEventListener('keydown', onDetailKey);
        closeDetail = null;
        build.removeEventListener('click', onBuild);
        independent.removeEventListener('click',onIndependent); previous.removeEventListener('click',onPrevious);
        recover.removeEventListener('click', onRecover);
        saved.removeEventListener('click',onSaved);
        controls();
      }
    };
  }

  if (typeof module === 'object' && module.exports) module.exports = { createDailyBriefPreview, briefFormatProjection };
  else {
    scope.createDailyBriefPreview = createDailyBriefPreview;
    const start = () => {
      const root = scope.document.getElementById('daily-brief-preview');
      if (root && root.getAttribute('data-preview-initialized') !== 'true') {
        root.setAttribute('data-preview-initialized', 'true');
        createDailyBriefPreview(root, { csrfToken: root.getAttribute('data-csrf-token') ?? undefined }).init();
      }
    };
    if (scope.document.readyState === 'loading') scope.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
})(typeof window === 'object' ? window : globalThis);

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

  function calendarAgendaStatus(sources, cutoff, currentTime) {
    const aware = value => typeof value === 'string' && /T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value));
    const boundary = aware(cutoff) ? Math.min(Date.parse(cutoff), currentTime) : NaN;
    const clocks = sources.map(source => source.observed_at);
    const qualified = sources.length > 0 && Number.isFinite(boundary)
      && clocks.every(value => aware(value) && Date.parse(value) <= boundary);
    const clock = qualified ? clocks.reduce((oldest, value) => Date.parse(value) < Date.parse(oldest) ? value : oldest) : null;
    const incomplete = !qualified || !calendarCoverageReady(sources);
    const privateItems = sources.some(source => Number.isSafeInteger(source.coverage?.restricted_count) && source.coverage.restricted_count > 0
      || Array.isArray(source.rows) && source.rows.some(row => parsePrivateReminderCount(row?.text) > 0));
    return {
      clockText: clock ? 'Calendar checked ' + formatBriefStamp(clock) : 'Calendar check time unavailable.',
      emptyText: incomplete ? 'Calendar information is incomplete.' : 'No public items.',
      privateText: privateItems ? 'Private calendar items are omitted from this two-day view.' : null
    };
  }

  function youtubeLiveRows(source, cutoff) {
    if (!source || !['verified','stale'].includes(source.state) || source.coverage?.contract !== 'brief-youtube-subscriptions-v1'
      || !['newest_public_uploads_from_current_subscriptions','newest_public_uploads_from_preferred_subscriptions'].includes(source.coverage.selection) || typeof source.coverage.complete !== 'boolean'
      || !Number.isSafeInteger(source.coverage.subscription_count) || source.coverage.subscription_count<0 || source.coverage.subscription_count>5000
      || !Number.isSafeInteger(source.coverage.checked_channel_count) || source.coverage.checked_channel_count<0 || source.coverage.checked_channel_count>source.coverage.subscription_count
      || !Array.isArray(source.rows) || source.rows.length > 4 || source.coverage.observed_at !== source.observed_at
      || !Number.isFinite(Date.parse(source.observed_at)) || Date.parse(source.observed_at) > Date.parse(cutoff)) return null;
    const preferred=source.coverage.selection==='newest_public_uploads_from_preferred_subscriptions';
    const preferredIds=source.coverage.preferred_channel_ids;
    if(preferred && (!Array.isArray(preferredIds) || preferredIds.length!==4 || new Set(preferredIds).size!==4
      || preferredIds.some(id=>!/^UC[A-Za-z0-9_-]{22}$/.test(id)) || source.coverage.preferred_channel_count!==4
      || JSON.stringify(source.coverage.bias_channel_ids)!==JSON.stringify(preferredIds.slice(0,2))
      || source.coverage.selection_scope!=='preferred_channel_uploads'
      || source.coverage.selection_basis!=='owner_approved_historical_four'
      || source.coverage.scan_scope!=='first_upload_page_per_preferred_channel'
      || !/^[a-f0-9]{64}$/.test(source.coverage.preferences_hash||'')))return null;
    const channels=new Set();
    const seen=new Set();let previous=null;
    for (const row of source.rows) {
      if (row?.kind!=='fact' || !/^[A-Za-z0-9_-]{11}$/.test(row.video_id) || !/^UC[A-Za-z0-9_-]{22}$/.test(row.channel_id)
        || row.source_id!=='youtube:video:'+row.video_id || row.public_status!=='public' || seen.has(row.video_id)
        || ![row.title,row.channel_title].every(value=>typeof value==='string'&&value.length>0&&value.length<=1000)
        || !/T.*(?:Z|[+-]\d{2}:\d{2})$/.test(row.published_at) || !Number.isFinite(Date.parse(row.published_at))
        || Date.parse(row.published_at)>Date.parse(source.observed_at)) return null;
      if(preferred && (!preferredIds.includes(row.channel_id)||channels.has(row.channel_id)))return null;
      channels.add(row.channel_id);
      const order=[-Date.parse(row.published_at),row.video_id];
      // Source revisions canonically sort rows by stable source ID. Display sorts by publication below.
      previous=order;seen.add(row.video_id);
    }
    const ordered=[...source.rows].sort(preferred?(a,b)=>preferredIds.indexOf(a.channel_id)-preferredIds.indexOf(b.channel_id):(a,b)=>Date.parse(b.published_at)-Date.parse(a.published_at)||(a.video_id<b.video_id?-1:a.video_id>b.video_id?1:0));
    if((!preferred && source.coverage.selection_scope!==(source.coverage.complete?'all_current_subscription_uploads':'newest_among_checked_uploads')) || JSON.stringify(source.coverage.ordered_video_ids)!==JSON.stringify(ordered.map(row=>row.video_id)))return null;
    return ordered;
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
      else if (g.split(':')[0] === 'news') groups.add('news feed');
      else if (g.includes('planner')) groups.add('tasks');
      else if (g.includes('phone') || g.includes('comms')) groups.add('phone');
      else if (g.includes('subscription')) groups.add('subscriptions');
      else if (g.includes('oura')) groups.add('Oura');
      else if (g.includes('silver')) groups.add('silver');
      else groups.add('other saved sources');
    }
    return 'Some information is missing for: ' + [...groups].sort().join(', ') + '.';
  }

  function parseNwsAlertLine(text) {
    if (typeof text !== 'string' || !text.startsWith('NWS point alert: ')) return null;
    const body=text.slice('NWS point alert: '.length);
    if(body.startsWith('{')) {
      try {const value=JSON.parse(body.split('; retrieved ')[0]);return typeof value.event==='string' && value.event.length<=200 && typeof value.expires==='string' ? {title:value.event,expires:value.expires}:null;}catch(_){return null;}
    }
    const m = /^NWS point alert: ([^;]+); sent [^;]+; expires ([^;]+);/.exec(text);
    return m ? { title: m[1].trim(), expires: m[2].trim() } : null;
  }

  function isHistoricalMailText(text) {
    return typeof text === 'string' && (/^Historical /.test(text) || (/404/.test(text) && /USPS|digest/i.test(text)));
  }

  function isHalSilverFact(text) {
    return typeof text === 'string' && (/^Silver futures_proxy:/.test(text) || /^Silver dashboard_reference:/.test(text));
  }

  function hasAdmittedSilver(silverSources, rowReader) {
    return silverSources.some(s => ['verified', 'stale'].includes(s.state)
      && rowReader(s).some(r => isHalSilverFact(r.text) || r.text.startsWith('Silver spot XAG/USD: ')));
  }

  function hasAdmittedOura(ouraSources, rowReader) {
    return ouraSources.some(s => ['verified', 'stale'].includes(s.state) && rowReader(s).length > 0);
  }

  function formatBriefStamp(value) {
    const parsed = typeof value === 'string' ? Date.parse(value) : NaN;
    return Number.isFinite(parsed) ? new Intl.DateTimeFormat('en-US', {
      dateStyle: 'medium', timeStyle: 'short', timeZone: 'America/Chicago'
    }).format(parsed) + ' CT' : 'unknown';
  }

  function paneClockLabel(value,currentTime) {
    return typeof value==='string' && /T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value)) && Date.parse(value)<=currentTime
      ? formatBriefStamp(value) : 'Not collected';
  }

  function compactHalSilverLine(text) {
    if (!isHalSilverFact(text)) return String(text).split(' Session change')[0].slice(0, 280);
    const price = /^Silver [^:]+: ([\d.]+) ([^ ]+)/.exec(text);
    const collector = /HAL dashboard collector updated (\S+) \(not provider quote time\)/.exec(text);
    const priceBit = price ? `${price[1]} ${price[2]}` : '';
    const clockBit = ''; // Source clocks remain in metadata/tooltips, never pane prose.
    const proxy=String(text).startsWith('Silver futures_proxy:');
    const symbol=/source=([^; ]+)/.exec(String(text))?.[1];
    return `${proxy?'SI=F futures proxy':symbol?symbol+' silver reference':'Silver reference'} · ${priceBit}${clockBit}.`;
  }

  function headerSilverSummary(sources) {
    for(const source of Array.isArray(sources)?sources:[]){
      if(!['verified','stale'].includes(source?.state))continue;
      for(const row of Array.isArray(source.rows)?source.rows:[]){
        const m=/^Silver (futures_proxy|dashboard_reference): ([\d.]+) ([^ ]+)/.exec(String(row?.text||''));
        if(!m || !Number.isFinite(Number(m[2])) || Number(m[2])<=0)continue;
        const proxy=m[1]==='futures_proxy';
        if(source.coverage?.instrument && source.coverage.instrument!==m[1])continue;
        const symbol=typeof source.coverage?.source_symbol==='string'?source.coverage.source_symbol.slice(0,32):proxy?'SI=F':null;
        return {title:proxy?'Silver · '+(symbol||'SI=F')+' futures':'Silver reference'+(symbol?' · '+symbol:''),value:m[2]+' '+m[3],observed:source.observed_at,stale:source.state==='stale',ttl:source.coverage?.secondary_stale_after_s||900,note:'Quote time unavailable.'};
      }
    }
    return null;
  }

  function admittedOuraSource(source) {
    const c=source?.coverage;return ['verified','stale'].includes(source?.state) && c?.summary_contract==='hal-dashboard-oura-summary-v1' && c.cache_authorized===true && c.cache_mock===false && c.scope==='hal_passive_oura_cache';
  }

  function headerOuraSummary(sources) {
    const metrics=[];
    for(const source of Array.isArray(sources)?sources:[]){
      if(!admittedOuraSource(source))continue;
      const definitions=[['readiness_score','Readiness',/^Oura readiness score: ([\d.]+);/],['sleep_score','Sleep score',/^Oura sleep score: ([\d.]+);/],['current_hr','HR',/^Oura current HR sample: ([\d.]+) bpm;/]];
      for(const [key,label,pattern] of definitions){
        const row=(Array.isArray(source.rows)?source.rows:[]).find(r=>r?.kind==='fact' && r.source_id==='hal:oura:'+key);
        const match=pattern.exec(String(row?.text||''));
        if(match && Number.isFinite(Number(match[1])) && Number(match[1])>=0 && Number(match[1])<=(key==='current_hr'?300:100))metrics.push({label,value:match[1]+(key==='current_hr'?' bpm':'')});
      }
      for(const [key,label,pattern] of [['total_sleep','Total Sleep',/^Oura total sleep: ((?:[0-9]|[1-3][0-9]|4[0-8])h [0-5][0-9]m);/],['resilience_level','Resilience',/^Oura resilience: ((?:limited|adequate|solid|strong|exceptional));/]]){const row=(Array.isArray(source.rows)?source.rows:[]).find(r=>r?.kind==='fact' && r.source_id==='hal:oura:'+key);const match=pattern.exec(String(row?.text||''));if(match)metrics.push({label,value:match[1]});}
      if(metrics.length)return {metrics,observed:source.observed_at,stale:source.state==='stale'};
    }
    return null;
  }

  function compactOuraLine(text) {
    let line = String(text).replace(/; (?:metric sample clock unknown; |sample clock unknown; )?cache observed \S+\.$/, '').trim();
    line = line.replace(/^Oura (total_sleep_duration|total_sleep): (.+)$/, 'Oura sleep duration: $2 (unit not supplied)');
    return line.replace(/^Oura ([a-z_]+):/, (_, key) => 'Oura '+key.replace(/_/g, ' ')+':').slice(0, 220);
  }

  const gmailMessageUrl=id=>typeof id==='string'&&/^[a-f0-9]{1,64}$/.test(id)?'https://mail.google.com/mail/u/0/#inbox/'+id:null;
  function briefNavigationTarget(host,profile){
    try{
      if(profile!=='biggy'||host.location.pathname!=='/api/biggy/pa/daily-brief/view'||host.parent===host||host.parent.location.origin!==host.location.origin)return null;
      const top=host.parent,doc=top.document,own=host.frameElement;
      if(!own||own!==doc.getElementById('biggyPlannerBriefFrame')||own.contentWindow!==host)return null;
      const context=top.biggyWorkspaceTaskReviewContext?.();if(context?.profile!=='biggy'||typeof context.session_id!=='string'||!context.session_id)return null;
      const close=doc.getElementById('biggyPlannerCloseWorkspace');if(close?.getAttribute('aria-label')!=='Close Brief')return null;
      const frames=[...own.parentElement.querySelectorAll('iframe')].filter(frame=>frame!==own&&frame.contentWindow.location.origin===host.location.origin&&frame.contentWindow.location.pathname==='/biggy-workspace/');
      if(frames.length!==1)return null;return {top,doc,frame:frames[0],win:frames[0].contentWindow,document:frames[0].contentDocument,close,context};
    }catch(_){return null;}
  }
  function nativeBriefNavigation(host,profile,kind,item=null,record=null){
    const target=briefNavigationTarget(host,profile);if(!target)return false;
    const same=()=>{const current=target.top.biggyWorkspaceTaskReviewContext?.();return current?.profile==='biggy'&&current.session_id===target.context.session_id;};
    try{
      if(kind==='notes'){const buttons=[...target.document.querySelectorAll('#biggy-workspace-notes-entry button[aria-controls="biggy-workspace-notes-dialog"]')];if(buttons.length!==1||!same())return false;target.close.click();buttons[0].click();return true;}
      if(kind==='planner'){if(!same())return false;target.close.click();target.document.getElementById('inbox-list')?.focus?.();return true;}
      if(kind==='projects'){const buttons=[...target.doc.querySelectorAll('.biggy-projects-launcher button')].filter(b=>b.textContent.trim()==='PROJECT REVIEWS');if(buttons.length!==1||!same())return false;target.close.click();buttons[0].click();return true;}
      if(kind==='task'){
        const id=item?.record_id,title=record?.title;
        if(item?.namespace!=='workspace_task'||item.profile&&item.profile!=='biggy'||typeof id!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(id)||item.source_id!=='workspace_task:biggy:'+id||!Number.isSafeInteger(item.native_revision)||item.native_revision<1||typeof title!=='string')return false;
        const candidates=[...target.document.querySelectorAll('#inbox-list [data-task-id], .block[data-task-id]')].filter(n=>n.dataset.taskId===id&&(n.querySelector('strong')||n.querySelector('.title'))?.textContent===title);
        if(candidates.length!==1||!same())return false;candidates[0].click();const selected=target.win.BiggyWorkspaceSelection?.get?.();
        if(selected?.kind!=='workspace_task'||selected.id!==id||selected.title!==title||!same())return false;target.close.click();return true;
      }
      if(kind==='calendar'){
        if(!record||typeof item?.calendar_id!=='string'||typeof item.event_id!=='string'||!['flabouy@gmail.com','myse69@gmail.com','1pv5gp1evujj8ceaf3d4od9ico@group.calendar.google.com','en.usa#holiday@group.v.calendar.google.com'].includes(item.calendar_id)||item.restricted===true||item.visibility==='private')return false;
        const timing=item.timing;if(!timing)return false;
        const equal=(a,b)=>typeof a==='string'&&typeof b==='string'&&(timing.kind==='all_day'?a===b:Number.isFinite(Date.parse(a))&&Date.parse(a)===Date.parse(b));
        const start=timing.start_utc||timing.start_local||timing.start_date,end=timing.end_utc||timing.end_local||timing.end_date_exclusive;
        const blocks=[...target.document.querySelectorAll('.cal-block, .cal-chip, .month-item.cal-item')].filter(n=>n.title?.startsWith(record.title+' — '));if(blocks.length>8)return false;
        for(const block of blocks){if(!same())return false;block.click();const selected=target.win.BiggyWorkspaceSelection?.get?.();if(selected?.kind!=='calendar_event'||!(selected.calendarId===item.calendar_id||selected.calendarId==='primary'&&item.calendar_id==='flabouy@gmail.com')||selected.eventId!==item.event_id||selected.summary!==record.title||!equal(selected.start,start)||!equal(selected.end,end))continue;
          const links=[...target.document.querySelectorAll('#selected-card a[href]')].filter(a=>{try{const u=new URL(a.href);return u.protocol==='https:'&&!u.username&&!u.password&&!u.port&&((u.hostname==='calendar.google.com'&&u.pathname.startsWith('/calendar/'))||(u.hostname==='www.google.com'&&u.pathname.startsWith('/calendar/')));}catch(_){return false;}});if(links.length!==1||!same())return false;links[0].click();return true;
        }
      }
    }catch(_){}return false;
  }
  function shippingMessageTarget(packet,item,display,at){
    if(packet?.schema!=='pa.brief.inbox-display.v1'||packet.profile!=='biggy'||packet.account!=='flabouy@gmail.com'||packet.complete!==true||packet.authority!=='current-inbox-metadata-only-not-Core-receipt'||display?.kind!=='notice'||!(at-Date.parse(packet.read_at)>=-30000&&at-Date.parse(packet.read_at)<=120000))return null;
    const match=/^mail:([a-f0-9]{1,64})$/.exec(item?.source_id||'');if(!match)return null;
    const rows=(packet.messages||[]).filter(m=>m.id===match[1]&&m.subject===display.title&&Number.isFinite(Date.parse(m.date))&&Date.parse(m.date)===Date.parse(display.issued));return rows.length===1?gmailMessageUrl(match[1]):null;
  }

  function safeOwnerUrl(value) {
    try {const u=new URL(value);return u.protocol==='https:' && !u.username && !u.password ? u.href:null;}catch(_){return null;}
  }

  function parseNewsDisplay(text) {
    const raw = String(text);
    const sourceM = /(?:; )?source (https?:\/\/\S+)/i.exec(raw);
    const publisherM = /^(.+?) — ([^;]+); published/i.exec(raw);
    const pubM = /published ([^;]+);/i.exec(raw);
    const headline = publisherM ? publisherM[1] : raw.split(/; source | Source https?:\/\//i)[0]
      .replace(/\. Retrieved .*$/i, '').replace(/\. Published .*$/i, '').trim();
    return { headline: headline.slice(0, 300),
      url: sourceM ? safeOwnerUrl(sourceM[1].replace(/\.+$/, '')) : null,
      publisher: publisherM ? publisherM[2].trim() : null,
      published: pubM && !pubM[1].startsWith('date ') ? pubM[1].trim() : null,
      publishedDate: (/published date (\d{4}-\d{2}-\d{2}) \(exact time and timezone unknown\)/.exec(raw)||[])[1]||null };
  }

  function quarantinedProofTask(item) {
    if(item?.namespace!=='workspace_task')return false;
    const proofs=[['b600e6335a6249919fc34b7c630f5b2b','s10-poc-synthetic-origin-proof'],['cd10be4af75249f8872eb35247641037','poc-synthetic-task-1']];
    return proofs.some(([id,title])=>item.record_id===id && item.source_id==='workspace_task:biggy:'+id && String(item.text||'').split(' | ')[0]===title);
  }

  function parseTaskDisplay(item) {
    const parts = String(item.text || '').split(' | ');
    const legacy = /^(.*?) \| status=([^|]+) \| priority=([^|]+) \| due=([^|]+) \| timezone=(.+)$/.exec(String(item.text));
    const status = item.status || (legacy ? legacy[2] : parts[1]);
    const priority = item.priority || (legacy ? legacy[3] : parts[2]);
    const duePart = parts.find(p => /^due(?:=| )/.test(p));
    const due = item.due || (legacy ? legacy[4] : duePart?.replace(/^due(?:=| )/, '')) || 'not set';
    return { title: legacy ? legacy[1] : parts[0],
      status: ['open','waiting','done','archived'].includes(status) ? status : null,
      priority: ['high','normal','low'].includes(priority) ? priority : null, due };
  }

  function parseProjectDisplay(item) {
    const match=/^Saved project: (.+?)\. (\d+) explicitly linked Planner tasks \((\d+) open, (\d+) waiting, (\d+) done\)\. Project progress and accepted milestones unqualified\.$/.exec(String(item?.text||''));
    if(!match || match[1].length>500)return null;
    const counts=match.slice(2).map(Number);if(counts.some(n=>!Number.isSafeInteger(n)||n<0||n>100000))return null;
    return {name:match[1],linked:counts[0],open:counts[1],waiting:counts[2],done:counts[3],note:'Project progress and milestones are not confirmed.'};
  }

  function calendarRecord(item) {
    if(!item || item.restricted===true || item.visibility==='private' || item.source_id==='calendar:restricted-count')return null;
    let timing=item.timing,title=item.title;
    if(!timing || typeof timing!=='object'){
      const match=/^(?:appointments|holidays|milestones): (.*?); (\{.*?\}); transparency=/.exec(String(item.text||''));
      if(!match)return null;title=match[1];try{timing=JSON.parse(match[2]);}catch(_){return null;}
    }
    if(typeof title!=='string'||!title.trim()||title.length>1000)return null;
    if(timing.kind==='all_day'){
      const start=timing.start_date,end=timing.end_date_exclusive;
      const valid=day=>typeof day==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(day)&&Number.isFinite(Date.parse(day+'T12:00:00Z'))&&new Date(day+'T12:00:00Z').toISOString().slice(0,10)===day;
      if(!valid(start)||!valid(end)||start>=end)return null;
      return {title,startDay:start,endDay:end,allDay:true,timeLabel:'All day'};
    }
    if(timing.kind!=='timed')return null;
    const clock=value=>typeof value==='string'&&/T.*(?:Z|[+-]\d{2}:\d{2})$/.test(value)&&Number.isFinite(Date.parse(value));
    const startRaw=timing.start_utc||timing.start_local||timing.start,endRaw=timing.end_utc||timing.end_local||timing.end;
    if(!clock(startRaw)||!clock(endRaw))return null;
    const start=Date.parse(startRaw),end=Date.parse(endRaw);
    if(!Number.isFinite(start)||!Number.isFinite(end)||start>=end)return null;
    const fmt=new Intl.DateTimeFormat('en-US',{timeZone:'America/Chicago',hour:'numeric',minute:'2-digit'});
    const endParts=new Intl.DateTimeFormat('en-US',{timeZone:'America/Chicago',hourCycle:'h23',hour:'2-digit',minute:'2-digit',second:'2-digit'}).formatToParts(new Date(end));
    const midnight=endParts.filter(p=>['hour','minute','second'].includes(p.type)).every(p=>p.value==='00');
    return {title,startDay:chicagoDateOf(start),endDay:chicagoDateOf(end),allDay:false,endsAtMidnight:midnight,timeLabel:fmt.format(new Date(start))+'–'+fmt.format(new Date(end))+' CT'};
  }

  function calendarRecordOnDay(record,day) {
    return !!record && record.startDay<=day && (record.allDay?day<record.endDay:day<record.endDay || day===record.endDay&&!record.endsAtMidnight);
  }

  function deliveryRecord(item,day,observedAt=null) {
    const raw=String(item?.text||'');
    const notice=/^Recent mail subject: (.+); issued (.+?)\. This is message evidence/.exec(raw);
    if(notice && /\b(?:order|shipment|shipped|shipping|delivery|package)\b/i.test(notice[1]) && /T.*(?:Z|[+-]\d{2}:\d{2})$/.test(notice[2]) && Number.isFinite(Date.parse(notice[2]))){if(observedAt!==null && (!Number.isFinite(Date.parse(observedAt)) || Date.parse(notice[2])>Date.parse(observedAt)))return null;const issuedDay=chicagoDateOf(notice[2]);if(issuedDay>day)return null;const floor=new Date(day+'T12:00:00Z');floor.setUTCDate(floor.getUTCDate()-2);return {kind:issuedDay<floor.toISOString().slice(0,10)?'history':'notice',title:notice[1],issued:notice[2],noticeLabel:/\b(?:shipment|shipped|shipping|delivery|package)\b/i.test(notice[1])?'Shipping notice':'Order-related notice',note:'Mail notice · arrival date and carrier status not verified.'};}
    const historical=isHistoricalMailText(raw)||item?.evidence_kind==='historical_expectation';
    if(!/(?:Amazon|USPS|\bpackage\b|\border\b|\bshipment\b|\bdelivery\b)/i.test(raw))return null;
    if(!historical && !raw.startsWith('Last-known Amazon'))return null;
    const match=/Expected\/referenced date (\d{4}-\d{2}-\d{2})/.exec(raw);
    const expected=typeof item?.expected_date==='string'?item.expected_date:match?.[1]||null;
    const descriptor=raw.replace(/^Historical expectation:\s*/,'').split('Expected/referenced date')[0];
    const amazon=/^Last-known Amazon\b/i.test(descriptor);
    const title=amazon&&/snacks/i.test(descriptor)?'Amazon snacks order':amazon&&/electronics/i.test(descriptor)?'Amazon electronics order':amazon?'Amazon order':'USPS package notice';
    return {kind:historical||!expected||expected<day?'history':'expectation',title,expected,note:'Last-known expectation · current carrier status and receipt unknown.'};
  }

  function parseGlassForecastLine(text) {
    const m=/^Glass daily forecast ([^:]+): hi (unknown|[-\d.]+) F, lo (unknown|[-\d.]+) F, (unknown|[\d.]+)% precip, ([^;]+);/.exec(String(text));
    if(!m)return null;
    const value=(v,lo,hi)=>v==='unknown'?null:Number.isFinite(Number(v))&&Number(v)>=lo&&Number(v)<=hi?v:undefined;
    const hi=value(m[2],-100,150),lo=value(m[3],-100,150),pop=value(m[4],0,100);if([hi,lo,pop].some(v=>v===undefined))return null;
    const extended=/; detail (\{.*\}); HAL/.exec(String(text));let extra={};try{extra=extended?JSON.parse(extended[1]):{};}catch(_){}
    return {label:m[1].trim(),hi,lo,pop,short:m[5].trim(),narrative:typeof extra.narrative==='string'?extra.narrative.slice(0,1500):null,date:typeof extra.date==='string'?extra.date:null,wind:typeof extra.wind==='string'?extra.wind.slice(0,120):null,provider:extra.provider==='NWS'?'NWS':null,buildClock:(/HAL glass_weather_v1 cache build ([^; ]+)\./.exec(String(text))||[])[1]||null};
  }

  function fullConditionLabel(value) {
    const raw=String(value||'').trim();
    return ({'p cloudy':'Partly Cloudy','p. cloudy':'Partly Cloudy','m cloudy':'Mostly Cloudy','m sunny':'Mostly Sunny'})[raw.toLowerCase()]||raw;
  }

  function conditionIconKind(value) {
    const condition=fullConditionLabel(value).toLowerCase();
    if(/thunder|t-storm/.test(condition))return 'storm';
    if(/snow|flurr/.test(condition))return 'snow';
    if(/rain|shower|drizzle/.test(condition))return 'rain';
    if(/partly cloudy|mostly sunny/.test(condition))return 'partly-cloudy';
    if(/cloud|overcast|fog|mist/.test(condition))return 'cloud';
    if(/^(sunny|clear)$/.test(condition))return 'sun';
    return 'unknown';
  }

  function forecastDisplayDate(card,index) {
    const label=String(card.label||'').toLowerCase();
    const aligned=day=>{const weekday=new Intl.DateTimeFormat('en-US',{timeZone:'UTC',weekday:'short'}).format(day).toLowerCase();return index===0 && label==='today' || label.slice(0,3)===weekday;};
    if(typeof card.date==='string' && /^\d{4}-\d{2}-\d{2}$/.test(card.date)){
      const supplied=new Date(card.date+'T12:00:00Z');
      return Number.isFinite(supplied.getTime()) && supplied.toISOString().slice(0,10)===card.date && aligned(supplied)?card.date:null;
    }
    if(card.date!=null)return null;
    const base=card.buildClock && chicagoDateOf(card.buildClock);
    if(!base || !Number.isSafeInteger(index) || index<0 || index>4)return null;
    const day=new Date(base+'T12:00:00Z');day.setUTCDate(day.getUTCDate()+index);
    // Dates belong to this captured forecast sequence, never the current wall clock.
    return aligned(day)?day.toISOString().slice(0,10):null;
  }

  function parseGlassLocationLine(text) {
    const m = /^Glass weather location: ([^;]+);/.exec(String(text));
    return m ? m[1].trim() : null;
  }

  function parseGlassCurrentLine(text) {
    const m = /^Glass current observation: (.+); station (.+); observed ([^;]+); source ([^;]+);/.exec(String(text));
    if (!m) return null;
    const bits = m[1].split(', ').map(s => s.trim()).filter(Boolean);
    const out = { temp: null, condition: null, wind: null, humidity: null, heatIndex: null,
      station: m[2].trim(), observed: m[3].trim(), sourceLabel: m[4].trim() };
    if (bits.length) {
      const tempM = /^([\d.-]+) F$/.exec(bits[0]);
      if (tempM) out.temp = tempM[1];
      for (let i = 1; i < bits.length; i++) {
        const b = bits[i];
        if (b.startsWith('wind ')) out.wind = b.slice(5);
        else if (b.startsWith('humidity ')) out.humidity = b.slice(9);
        else if (b.startsWith('heat index ')) out.heatIndex = b.slice(11);
        else if (!out.condition) out.condition = b;
      }
    }
    return out;
  }

  function parseGlassTropicalSummary(text) {
    const m = /^Glass tropical summary: (.+); HAL/.exec(String(text));
    if (!m) return null;
    const fields = {};
    for (const part of m[1].split('; ')) {
      const eq = part.indexOf('=');
      if (eq < 1) continue;
      fields[part.slice(0, eq).trim()] = part.slice(eq + 1).trim();
    }
    const outlook = fields.outlook_days;
    return {
      status: fields.status || 'unknown',scope:fields.scope||null,count:Number.isFinite(Number(fields.count))?Number(fields.count):null,
      notExpected: fields.not_expected === 'True' || fields.not_expected === 'true'
        ? true : fields.not_expected === 'False' || fields.not_expected === 'false' ? false : null,
      outlookDays: outlook && outlook !== 'None' && outlook !== 'null' ? Number(outlook) : null,
      clock: fields.clock || null, ttl: Number(fields.ttl), qualified: fields.qualified==='True',
      error: fields.error && fields.error !== 'none' ? fields.error : null
    };
  }

  function parseGlassTropicalActive(text) {
    const m = /^Glass tropical active: ([^;]+); ([^;]+); ([^;]+); moving ([^;]+); ([^;]+); basin ([^;]+);/.exec(String(text));
    const advisory=/; advisory ([^;]+); advisory_state=(current|stale);/.exec(String(text));
    return m ? { name: m[1].trim(), category: m[2].trim(), intensity: m[3].trim(),
      movement: m[4].trim(), position: m[5].trim(), basin: m[6].trim(),advisory:advisory?.[1]||null,advisoryStale:!advisory||advisory[2]!=='current'||!Number.isFinite(Date.parse(advisory[1])) } : null;
  }

  function parseGlassTropicalFormation(text) {
    const m = /^Glass tropical formation: (.+); basin (.+); 48h (.+); 7d (.+); product (.+);/.exec(String(text));
    return m ? { area: m[1].trim(), basin: m[2].trim(), p48: m[3].trim(), p7: m[4].trim(), product: m[5].trim() } : null;
  }

  function parseGlassWeatherLink(text) {
    const m = /^Glass weather link: ([^;]+); (https:\/\/\S+)\./.exec(String(text));
    return m ? { label: m[1].trim(), url: m[2] } : null;
  }

  function isTechnicalWeatherFactText(text) {
    const raw = String(text);
    if (/^KFLLYNNH60 station temperature/.test(raw)) return true;
    if (/HAL glass_weather_v1 cache build/.test(raw)) return true;
    if (/Cache build .+; read /.test(raw)) return true;
    if (/^Glass tropical summary:/.test(raw)) return true;
    if (/forecast period .+–.+; issued/.test(raw)) return true;
    return false;
  }

  function assembleWeatherOwnerView(factTexts, alertTexts, localDate=null) {
    const texts = Array.isArray(factTexts) ? factTexts : [];
    const current = texts.map(parseGlassCurrentLine).find(Boolean);
    const location = texts.map(parseGlassLocationLine).find(Boolean);
    const glassForecast=texts.map(parseGlassForecastLine).filter(Boolean).slice(0,5);
    const periods=texts.map(parseForecastRow).filter(Boolean);
    const sourceDate=localDate||periods.map(p=>chicagoDateOf(p.start)).filter(Boolean).sort()[0];
    const forecast=glassForecast.length?glassForecast:selectDailyForecastCards(periods,sourceDate);
    const tropicalSummary = texts.map(parseGlassTropicalSummary).find(Boolean);
    const tropicalActive = texts.map(parseGlassTropicalActive).filter(Boolean);
    const tropicalFormation = texts.map(parseGlassTropicalFormation).filter(Boolean);
    const links = texts.map(parseGlassWeatherLink).filter(Boolean);
    const nwsAlerts = (Array.isArray(alertTexts) ? alertTexts : []).map(t => parseNwsAlertLine(t)).filter(Boolean);
    const noNws = (Array.isArray(alertTexts) ? alertTexts : []).some(t => String(t).startsWith('No active NWS alerts returned'));
    return { current, location, forecast, tropicalSummary, tropicalActive, tropicalFormation, links, nwsAlerts, noNws };
  }

  function mergeWeatherDisplay(saved,live,tropical=null) {
    let result=Array.isArray(saved)?saved.slice():[];
    if(live?.source==='weather'&&live.coverage?.scope==='hal_gui_weather_display_only'&&Array.isArray(live.rows)){
      const prior=result.filter(s=>s?.source==='weather').flatMap(s=>s.rows||[]);
      const summary=live.rows.map(r=>parseGlassTropicalSummary(r.text)).find(Boolean);
      const fallback=!summary||!summary.qualified||summary.error;
      const ids=new Set(live.rows.map(r=>r.source_id));
      const extra=fallback?prior.filter(r=>/^glass:tropical:/.test(r.source_id||'')&&!ids.has(r.source_id)):[];
      result=result.filter(s=>s?.source!=='weather').concat({...live,rows:live.rows.concat(extra)});
    }
    if(tropical?.schema==='pa.brief.nhc-display.v1'&&tropical.authority==='existing-public-nhc-display-only-not-Core-receipt'&&STATES.has(tropical.state)&&Array.isArray(tropical.rows)&&tropical.rows.length<=50){
      result=result.map(s=>s?.source==='weather'?{...s,rows:(s.rows||[]).filter(r=>!/^glass:tropical:/.test(r.source_id||''))}:s);
      result.push({source:'weather',state:tropical.state,coverage:tropical.coverage,observed_at:tropical.coverage?.nhc_fetched_at,rows:tropical.rows.filter(r=>r?.kind==='fact'&&/^glass:tropical:/.test(r.source_id||'')&&typeof r.text==='string')});
    }
    return result;
  }

  function tropicalOwnerHeadline(view, sourceStates, now=Date.now()) {
    const summary=view.tropicalSummary;
    if(!summary)return 'Storm information not included in this snapshot. Current status is unconfirmed.';
    const clock=Date.parse(summary.clock),owner=sourceStates.find(s=>Array.isArray(s?.rows)&&s.rows.some(r=>/^Glass tropical summary:/.test(r.text||'')));
    if(!Number.isFinite(clock)||clock>now||!Number.isFinite(summary.ttl)||summary.ttl<=0||now-clock>Math.min(summary.ttl,900)*1000||owner&&owner.state!=='verified'||view.tropicalActive.some(s=>s.advisoryStale||!Number.isFinite(Date.parse(s.advisory))||Date.parse(s.advisory)>now||now-Date.parse(s.advisory)>7*3600000))return 'Storm information is out of date or unavailable. Current status is unconfirmed.';
    if(summary.error||!summary.qualified)return 'Storm information is incomplete. Current status is unconfirmed.';
    if(view.tropicalActive.length)return null;
    if(summary.status==='quiet'&&summary.notExpected===true&&Number.isInteger(summary.outlookDays)&&summary.outlookDays>0)return `At the recorded NHC check, no active named storms were reported; no Atlantic tropical development was expected during the ${summary.outlookDays}-day outlook.`;
    if(summary.status==='quiet'&&summary.scope==='active_cyclones_only')return 'No active cyclones returned at the recorded NHC check. Formation outlook was not checked.';
    if(summary.status==='watching')return 'NHC is monitoring tropical development in the Atlantic.';
    return 'Current storm status is unconfirmed.';
  }

  function ownerFactText(source, item, sourceContext=null) {
    const raw=String(item.text||'');
    if(source==='planner') {if(quarantinedProofTask(item))return null;const t=parseTaskDisplay(item);return [t.title,t.status?'Status '+t.status:null,t.priority?'Priority '+t.priority:null,t.due!=='not set'?'Due '+t.due:null,typeof item.source_updated_at==='string'&&Number.isFinite(Date.parse(item.source_updated_at))?'Last changed '+formatBriefStamp(item.source_updated_at):null].filter(Boolean).join(' · ');}
    if(source==='projects_gui'){const p=parseProjectDisplay(item);return p?p.name+(p.linked?' · '+p.linked+' linked tasks ('+p.open+' open, '+p.waiting+' waiting, '+p.done+' done)':''):null;}
    if(source==='oura') return /^hal:oura:(?:readiness_score|sleep_score|current_hr|sleep_night_ended|total_sleep|resilience_level)$/.test(String(item.source_id||''))?compactOuraLine(raw):null;
    if(source==='silver') return compactHalSilverLine(raw);
    if(source==='news') return parseNewsDisplay(raw).headline;
    if(source==='weather_alerts'){const a=parseNwsAlertLine(raw);return a?a.title+' · expires '+formatBriefStamp(a.expires):raw.startsWith('No active NWS alerts returned')?'No active local alerts at the recorded check.':null;}
    if(source==='weather') return null;
    if(source==='calendar'){const record=calendarRecord(item);return record?record.title+' · '+record.startDay+' · '+record.timeLabel:null;}
    if(source==='mail'){const observed=sourceContext?.observed_at;const record=observed?deliveryRecord(item,chicagoDateOf(observed),observed):null;return record?.kind==='notice'?record.noticeLabel+' · '+record.title+' · Issued '+formatBriefStamp(record.issued):null;}
    const clean=raw.split(/; (?:source |observed |fetched |retrieved |cache |schema|provider |coverage|transport)|\. (?:Source |Retrieved |HAL |Direct |Provider )/i)[0]
      .replace(/\b(?:timezone|status|priority|due)=/g,'').replace(/^fact: /,'');
    if(/(?:schema|cache|source_id|request_id|traceback|reconnect|configure|https?:\/\/|\{.*[:=]|SOURCE_REQUESTED)/i.test(clean)) return null;
    return clean.slice(0,2000);
  }

  function selectDailyForecastCards(periods, localDate, limit=5) {
    const byDay=new Map();
    for(const p of periods.filter(Boolean).slice().sort((a,b)=>a.start-b.start)){
      const date=chicagoDateOf(p.start),temperature=Number(p.temp);
      if(!date||date<localDate||!Number.isFinite(temperature)||temperature< -100||temperature>150||p.end<=p.start||/^overnight$/i.test(p.name))continue;
      if(!byDay.has(date))byDay.set(date,{label:p.name.replace(/\s+Night$/i,''),hi:null,lo:null,pop:null,short:p.summary,date,provider:'NWS'});
      const row=byDay.get(date);if(/night/i.test(p.name))row.lo=p.temp;else{row.hi=p.temp;row.short=p.summary;}
    }
    return [...byDay.entries()].sort((a,b)=>a[0].localeCompare(b[0])).slice(0,limit).map(([,row])=>row);
  }

  function parseFootballFact(text) {
    const raw = String(text);
    const result = /^RESULT (.+?): (\d{4}-\d{2}-\d{2}); final Auburn (.+?) – opponent (.+?) \(([^)]+)\)/.exec(raw);
    if (result) {
      return { kind: 'result', name: result[1], date: result[2], auburn: result[3], opp: result[4], outcome: result[5] };
    }
    const upcoming = /^(?:UPCOMING )?(.+?): (\d{4}-\d{2}-\d{2}); kickoff (.+?) America\/Chicago/.exec(raw);
    if (upcoming) return { kind: 'upcoming', name: upcoming[1], date: upcoming[2], kickoff: upcoming[3] };
    return null;
  }

  function calendarFeedState(calendar) {
    if (!calendar.length) return 'missing';
    if (calendarCoverageReady(calendar)) return 'ready';
    if (calendar.some(s => s.state === 'unavailable' && s.gap)) return 'unavailable';
    if (calendar.some(s => ['verified', 'stale'].includes(s.state))) return 'partial';
    return 'missing';
  }

  function attentionActionFor(line) {
    const lower = String(line).toLowerCase();
    if (lower.includes('milestone calendar role')) return 'Source limitation: assign the existing milestone calendar role in the source inventory; refreshing cannot assign it.';
    if (lower.includes('project progress')) return 'Source limitation: saved project records do not supply production progress or accepted milestones; review the project source records.';
    if (lower.includes('calendar')) return 'Action: Refresh current Brief from Snapshot controls, or open Office Planner calendar in Biggy.';
    if (lower.includes('silver')) return 'Silver reference missing from this snapshot — refresh Brief after HAL metals feed is current.';
    if (lower.includes('oura')) return 'Oura summary missing from this snapshot — refresh Brief after wellness cache is current.';
    if (lower.includes('phone')) return 'Action: Phone/comms source not connected in this snapshot; no automated reconnect in Brief UI.';
    if (lower.includes('subscription')) return 'Action: Subscription review source not connected; configure via existing Planner/source inventory (no purchase flow here).';
    if (lower.includes('delivery') || lower.includes('mail')) return 'Action: Refresh Brief to re-read mail-derived delivery expectations.';
    return 'Some sources need attention — use Snapshot controls to refresh when feeds are current.';
  }

  function fitBriefRows(sheet,host=scope) {
    if(!sheet?.querySelectorAll || !host?.requestAnimationFrame)return ()=>{};
    const panes=Array.from(sheet.querySelectorAll(':scope > .brief-category')).filter(n=>!n.classList.contains('brief-weather-panel'));
    let frame=null,disposed=false,lastWidth=null;
    const reset=()=>{for(const pane of panes){pane.style.height='';pane.removeAttribute('data-brief-row-scroll');pane.removeAttribute('tabindex');pane.removeAttribute('role');pane.removeAttribute('aria-label');}};
    const measure=()=>{
      frame=null;if(disposed || sheet.hidden)return;reset();
      const groups=new Map();
      for(const pane of panes){const r=pane.getBoundingClientRect();if(!r.width||!r.height)continue;const top=Math.round(r.top);if(!groups.has(top))groups.set(top,[]);groups.get(top).push({pane,height:r.height});}
      for(const group of groups.values()){
        if(group.length<2)continue;
        const shortAgenda=group.filter(({pane})=>pane.classList.contains('brief-agenda')&&['1','2'].includes(pane.getAttribute('data-brief-calendar-count')));
        const preservedWorkRow=group.some(({pane})=>pane.classList.contains('brief-tasks')&&pane.getAttribute('data-brief-fixed-row-height')==='120');
        const height=preservedWorkRow?120:Math.max(Math.min(...group.map(r=>r.height)),...shortAgenda.map(r=>r.height));
        for(const {pane,height:natural} of group){pane.style.height=height+'px';if(natural>height+0.5){pane.setAttribute('data-brief-row-scroll','true');pane.setAttribute('tabindex','0');pane.setAttribute('role','region');pane.setAttribute('aria-label',(pane.querySelector('h3')?.textContent||'Brief section').replace(' ↗','')+' · scroll for more');}}
      }
    };
    const schedule=()=>{if(!disposed&&frame===null)frame=host.requestAnimationFrame(measure);};
    const observer=host.ResizeObserver?new host.ResizeObserver(entries=>{const width=entries[0]?.contentRect?.width;if(width!==lastWidth){lastWidth=width;schedule();}}):null;
    observer?.observe(sheet);host.addEventListener?.('resize',schedule);sheet.addEventListener('toggle',schedule,true);schedule();
    const cleanup=()=>{disposed=true;observer?.disconnect();host.removeEventListener?.('resize',schedule);sheet.removeEventListener('toggle',schedule,true);if(frame!==null)host.cancelAnimationFrame?.(frame);reset();};cleanup.refresh=schedule;return cleanup;
  }

  const briefFormatProjection = {
    gmailMessageUrl, briefNavigationTarget, nativeBriefNavigation, shippingMessageTarget, fitBriefRows, chicagoDateOf, parseForecastRow, selectTodayTonight, parseNwsAlertLine, isHistoricalMailText,
    calendarCoverageReady, calendarAgendaStatus, paneClockLabel, youtubeLiveRows, parsePrivateReminderCount, summarizeSourceGaps,
    isHalSilverFact, hasAdmittedSilver, hasAdmittedOura, compactHalSilverLine, compactOuraLine, parseNewsDisplay, parseTaskDisplay,
    parseGlassForecastLine, parseGlassLocationLine, parseGlassCurrentLine, parseGlassTropicalSummary,
    parseGlassTropicalActive, parseGlassTropicalFormation, parseGlassWeatherLink, isTechnicalWeatherFactText,
    assembleWeatherOwnerView, mergeWeatherDisplay, tropicalOwnerHeadline, selectDailyForecastCards, parseFootballFact,
    calendarFeedState, attentionActionFor, ownerFactText, fullConditionLabel, conditionIconKind, forecastDisplayDate, headerSilverSummary, headerOuraSummary, quarantinedProofTask, parseProjectDisplay, calendarRecord, calendarRecordOnDay, deliveryRecord
  };

  // Object key order is not evidence; arrays and every raw string remain exact.
  function stableEvidence(value) {
    if(Array.isArray(value)) return '['+value.map(stableEvidence).join(',')+']';
    if(value && typeof value==='object') return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+stableEvidence(value[key])).join(',')+'}';
    return JSON.stringify(value);
  }

  function createDailyBriefPreview(root, options = {}) {
    let workflowMount=null;
    if (!root) throw new Error('Preview root required');
    const doc = options.document || root.ownerDocument;
    const fetcher = options.fetch || ((...args) => scope.fetch(...args));
    const now = options.now || (() => Date.now());
    function setPaneClock(pane,value) {
      const heading=[...pane.children].find(node=>node.tagName==='H3');if(!heading)return;
      heading.classList.add('brief-pane-heading');let clock=heading.querySelector('.brief-pane-clock');
      if(!clock){clock=element('span');clock.setAttribute('class','brief-pane-clock');heading.appendChild(clock);}
      clock.textContent=paneClockLabel(value,now());clock.setAttribute('data-brief-collection-clock','1');
    }
    function sourceClock(list) {
      if(!list.length)return null;
      const clocks=list.filter(source=>['verified','stale'].includes(source.state)).map(source=>String(source.source).toLowerCase()==='news'?(source.coverage?.fetched_at||source.fetched_at):(source.coverage?.cache_updated||source.coverage?.cache_observed_at||source.observed_at));
      if(!clocks.length||clocks.some(value=>paneClockLabel(value,now())==='Not collected'))return null;
      return clocks.reduce((oldest,value)=>Date.parse(value)<Date.parse(oldest)?value:oldest);
    }
    let youtubeDialog=null,youtubeDialogBody=null,youtubeStart=null,youtubeBusy=false,youtubeReturnFocus=null;
    async function youtubePost(path,body) {
      const response=await fetcher('/api/biggy/pa/daily-brief/youtube/'+path,{method:'POST',credentials:'include',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':csrf()},body:JSON.stringify(body)});
      const value=await response.json();
      if(!response.ok||value?.profile!=='biggy'||value.schema!=='brief.youtube.connect.v1'){
        const error=new Error('youtube_connection_incomplete');error.userMessage=typeof value?.message==='string'&&value.message.length<=300?value.message:'Connection did not finish. Start a new connection when ready.';throw error;
      }return value;
    }
    function youtubeMessage(text) {youtubeDialogBody.replaceChildren(element('p',text));}
    function youtubeDone(value) {
      if(value.state==='connected'){
        options.youtubeConnection={schema:'brief.youtube.connection.v1',profile:'biggy',connected:true};
        for(const button of root.querySelectorAll('[data-brief-youtube-connect]'))button.textContent='Reconnect';
        youtubeMessage('YouTube connected. Use Collect now to update your videos.');return;
      }
      if(value.state==='channel_context_unsupported'){youtubeMessage('Google returned more than one YouTube channel. Start a new connection and select the channel whose subscriptions you use.');return;}
      throw Error('youtube_connection_incomplete');
    }
    function openYoutubeDialog(trigger) {
      youtubeReturnFocus=trigger;
      if(!youtubeDialog){
        youtubeDialog=element('dialog');youtubeDialog.setAttribute('class','brief-youtube-dialog');youtubeDialog.setAttribute('aria-labelledby','brief-youtube-dialog-title');
        const head=element('header');head.setAttribute('class','brief-youtube-dialog-header');const title=element('h2','Connect YouTube');title.id='brief-youtube-dialog-title';const close=element('button','Close');close.type='button';close.addEventListener('click',()=>youtubeDialog.close());head.append(title,close);
        youtubeDialogBody=element('div');youtubeDialogBody.setAttribute('class','brief-youtube-dialog-body');youtubeDialogBody.setAttribute('aria-live','polite');youtubeMessage('Connect Google to read the newest public uploads from your subscriptions.');
        const footer=element('footer');youtubeStart=element('button','Start a new connection');youtubeStart.type='button';footer.appendChild(youtubeStart);
        youtubeDialog.append(head,youtubeDialogBody,footer);root.appendChild(youtubeDialog);
        youtubeDialog.addEventListener('close',()=>{if(youtubeReturnFocus?.isConnected)youtubeReturnFocus.focus({preventScroll:true});});
        youtubeStart.addEventListener('click',async()=>{
          if(youtubeBusy)return;youtubeBusy=true;youtubeStart.disabled=true;youtubeMessage('Preparing your Google authorization…');
          try{
            const value=await youtubePost('connect',{});const url=new URL(value.auth_url);
            if(value.state!=='consent_required'||url.protocol!=='https:'||url.hostname!=='accounts.google.com'||url.username||url.password)throw Error('youtube_consent_url_invalid');
            const link=element('a','Authorize YouTube reading');link.setAttribute('href',url.href);link.setAttribute('target','_blank');link.setAttribute('rel','noopener noreferrer');
            const label=element('label','After authorizing, paste the complete localhost callback URL:');const callback=element('textarea');callback.setAttribute('aria-label','Google authorization callback URL');callback.maxLength=8192;label.appendChild(callback);
            const finish=element('button','Finish connection');finish.type='button';finish.addEventListener('click',async()=>{
              if(youtubeBusy||finish.disabled)return;youtubeBusy=true;finish.disabled=true;callback.disabled=true;youtubeStart.disabled=true;const submitted=callback.value;callback.value='';
              try{youtubeDone(await youtubePost('complete',{callback:submitted}));}catch(error){youtubeMessage(error.userMessage||'Connection did not finish. Start a new connection when ready.');}
              finally{youtubeBusy=false;youtubeStart.disabled=false;}
            });youtubeDialogBody.replaceChildren(link,label,finish);
          }catch(error){youtubeMessage(error.userMessage||'Connection could not start. Your existing Google connection is unchanged.');}
          finally{youtubeBusy=false;youtubeStart.disabled=false;}
        });
      }
      if(!youtubeDialog.open)youtubeDialog.showModal();
    }
    let auburnDisplay=options.auburnDisplay||null,auburnPane=null;
    function paintAuburn(){
      if(!auburnPane)return;
      const packet=auburnDisplay,age=now()-Date.parse(packet?.read_at);
      if(packet?.schema!=='pa.brief.auburn-display.v1'||packet.profile!=='biggy'||packet.authority!=='current-public-sports-display-only-not-Core-receipt'||!(age>=0&&age<=120000)||!packet.components)return;
      const c=packet.components;if(!Object.keys(c).length)return;
      const makePane=(title,label)=>{const section=element('section');section.setAttribute('class','brief-category brief-auburn-pane');section.setAttribute('tabindex','0');section.setAttribute('role','region');section.setAttribute('aria-label',label);section.appendChild(element('h3',title));return section;};
      const left=makePane('Auburn football','Auburn rankings and next game'),middle=makePane('Last game','Auburn last game statistics'),right=makePane('Auburn news','Auburn recent stories');auburnPane.replaceChildren(left,middle,right);auburnPane.setAttribute('title','Auburn public sources checked '+stamp(packet.read_at));for(const pane of [left,middle,right])setPaneClock(pane,packet.read_at);
      const line=(parent,value,cls)=>{const p=element('p',value);if(cls)p.setAttribute('class',cls);parent.appendChild(p);return p;};
      const link=(parent,label,url)=>{if(!/^https:\/\/www\.espn\.com\/(college-football\/(game|story)\/|video\/clip\/)/.test(url||''))return;const a=element('a',label);a.setAttribute('href',url);a.setAttribute('target','_blank');a.setAttribute('rel','noopener noreferrer');parent.appendChild(a);};
      const overview=element('div');overview.setAttribute('class','brief-auburn-overview');if(c.schedule?.record)line(overview,'W/L '+c.schedule.record);if(c.ap)line(overview,'AP '+c.ap.label+(c.ap.points==null?'':' · '+c.ap.points+' points')).setAttribute('title','AP poll issued '+stamp(c.ap.issued_at));if(c.sec)line(overview,'SEC '+(c.sec.tied?'T-':'')+c.sec.place+((c.sec.place%100>=11&&c.sec.place%100<=13)?'th':({1:'st',2:'nd',3:'rd'}[c.sec.place%10]||'th'))+' · '+c.sec.conference_record).setAttribute('title',c.sec.method);left.appendChild(overview);
      const next=c.schedule?.next_game;
      if(next){left.appendChild(element('h4','Next game'));const p=element('p');link(p,'Auburn '+(next.matchup||'vs')+' '+next.opponent,next.url);left.appendChild(p);line(left,[next.venue,next.city].filter(Boolean).join(' · '));const when=new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',...(next.time_confirmed?{hour:'numeric',minute:'2-digit'}:{}),timeZone:'America/Chicago'}).format(new Date(next.date));line(left,when+(next.time_confirmed?' CT':'')+(next.network?' · '+next.network:''));}
      const last=c.schedule?.last_game;
      if(last){const p=element('p');link(p,'Auburn '+last.auburn_score+' — '+last.opponent+' '+last.opponent_score,last.url);p.appendChild(element('span',' · '+new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',timeZone:'America/Chicago'}).format(new Date(last.date))));middle.appendChild(p);
        if(c.stats?.length){const table=element('table');table.setAttribute('class','brief-auburn-stats');table.setAttribute('aria-label','Last game team statistics');const head=element('thead'),hr=element('tr');for(const label of ['','Auburn',last.opponent])hr.appendChild(element('th',label));head.appendChild(hr);table.appendChild(head);const body=element('tbody');for(const stat of c.stats){const row=element('tr');row.appendChild(element('th',stat.label));row.appendChild(element('td',stat.auburn));row.appendChild(element('td',stat.opponent));body.appendChild(row);}table.appendChild(body);middle.appendChild(table);}}
      if(c.stories?.length){const list=element('ul');list.setAttribute('class','brief-compact-list');for(const story of c.stories){const li=element('li');link(li,story.title,story.url);line(li,story.publisher+' · '+new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',timeZone:'America/Chicago'}).format(new Date(story.published_at)),'brief-muted');list.appendChild(li);}right.appendChild(list);}
    }
    let inboxDisplay=options.inboxDisplay||null, inboxPane=null;
    function paintInbox(){
      if(!inboxPane)return;
      const addText=(parent,value,cls)=>{const node=element('p',value);if(cls)node.setAttribute('class',cls);parent.appendChild(node);};
      const access=()=>{const link=element('a','Open Gmail');link.setAttribute('href','https://mail.google.com/mail/u/0/#inbox');link.setAttribute('target','_blank');link.setAttribute('rel','noopener noreferrer');inboxPane.appendChild(link);};
      inboxPane.replaceChildren(element('h3','Emails'));setPaneClock(inboxPane,null);
      const packet=inboxDisplay;
      const age=now()-Date.parse(packet?.read_at);
      if(packet?.schema!=='pa.brief.inbox-display.v1'||packet.profile!=='biggy'||packet.account!=='flabouy@gmail.com'||packet.authority!=='current-inbox-metadata-only-not-Core-receipt'||packet.complete!==true||!Array.isArray(packet.messages)||!(age>=-30000&&age<=120000)){
        addText(inboxPane,packet?'Inbox unavailable.':'Loading Inbox…','brief-muted');access();return;
      }
      inboxPane.setAttribute('title','Inbox read '+stamp(packet.read_at));setPaneClock(inboxPane,packet.read_at);
      if(!packet.messages.length){addText(inboxPane,'Inbox empty.','brief-muted');return;}
      const list=element('ul');list.setAttribute('class','brief-compact-list');
      for(const message of packet.messages){
        if(!/^[a-f0-9]{1,64}$/.test(message.id)||!['https://mail.google.com/mail/u/flabouy%40gmail.com/#inbox/'+message.id,gmailMessageUrl(message.id)].includes(message.url)||typeof message.subject!=='string'||typeof message.from!=='string')continue;
        const li=element('li'),link=element('a',message.subject||'(no subject)');if(/^\d+$/.test(message.internal_date||''))li.setAttribute('title','Received '+stamp(new Date(Number(message.internal_date)).toISOString()));link.setAttribute('href',gmailMessageUrl(message.id));link.setAttribute('target','_blank');link.setAttribute('rel','noopener noreferrer');
        if(message.unread)link.setAttribute('class','brief-email-unread');li.appendChild(link);addText(li,message.from,'brief-muted');list.appendChild(li);
      }
      inboxPane.appendChild(list);
    }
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
    let failedStartRecovery = false;
    let collecting = false, preparingScope = false;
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
    const build = element('button', 'Collect now');
    build.type = 'button';
    build.setAttribute('class', 'brief-collect-btn');
    let todayReady = false;
    const independent = element('button', 'Collect in this new conversation');
    independent.type='button'; independent.hidden=true;
    const previous = element('button','View previous collection'); previous.type='button'; previous.hidden=true;
    const recover = element('button', 'Check collection');
    const saved = element('button','View saved snapshot');saved.type='button';
    recover.type = 'button';
    const content = element('div');
    const controlsPanel = element('details');
    controlsPanel.setAttribute('class', 'brief-controls');
    controlsPanel.appendChild(element('summary', 'Snapshot controls'));
    controlsPanel.appendChild(delivery);
    controlsPanel.appendChild(independent);
    controlsPanel.appendChild(recover);
    controlsPanel.appendChild(previous);
    controlsPanel.appendChild(saved);
    content.setAttribute('class', 'brief-content');
    root.replaceChildren(build, status, content, controlsPanel);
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
      build.textContent = 'Collect now';
    };
    const canCollectIndependent = () => {
      const current=currentScope();
      return !!(unresolvedSession && current && current.session_id!==unresolvedSession && (pendingRefreshId || terminalRefreshId));
    };
    const prepareScope = () => options.prepareCurrentRefreshScope || scope.__biggyPrepareBriefCurrentRefreshScope;
    const canPrepareFailedStart = () => failedStartRecovery && !!terminalRefreshId && typeof prepareScope() === 'function';
    const controls = () => {
      syncPrimaryLabel();
      build.disabled = preparingScope || busy || destroyed || (!canCollectIndependent() && !canPrepareFailedStart() && (unresolved || collecting || pendingRefreshId!==null || terminalRefreshId!==null));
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
    const stamp = formatBriefStamp;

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
          || !['history_reconciliation_required','scope_unresolved','journal_unavailable','request_already_reserved','independent_refresh_required','native_entry_failed'].includes(data.pre_admission_refusal)) throw new Error('Invalid pre-admission refusal');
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
      failedStartRecovery = notStarted && data.pre_admission_refusal==='native_entry_failed' && data.intent_reserved===true;
      if(confirmedTerminal) {terminalRefreshScope=data.session_id;terminalRefreshId=notStarted && data.intent_reserved===false ? previousReceiptId : data.request_id;pendingRefreshId=null;}
      else {terminalRefreshId=null;if(data.view_kind==='current_refresh' && data.state!=='ready') pendingRefreshId=data.request_id;}
      if(data.view_kind==='current_refresh' && data.state==='ready' && pendingRefreshId===data.request_id) pendingRefreshId=null;
      collecting = pendingRefreshId!==null;
      unresolved = pendingRefreshId!==null;
      unresolvedSession=data.view_kind==='current_refresh' && data.state!=='ready' ? data.session_id : null;
      }
      if(data.retained_final_available===true) {
        status.hidden = false;
        status.removeAttribute('class');
        const u=data.retained_final_preview;
        if(!readOnlyProjection) refreshScope={profile:data.profile,session_id:data.session_id};
        retainedFinalPins.set(data.request_id,{payload:stableEvidence(u),snapshot:stableEvidence(u.snapshot)});
        status.textContent='Recovered information is available below. It has not been saved as the current Brief.';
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
          status.textContent = 'Today\'s automatic prepare is unresolved. Check collection or use Refresh in a different idle conversation; nothing will be resent automatically.';
        }
      }
      if (data.state !== 'ready') {
        status.hidden = false;
        status.removeAttribute('class');
        const messages = {
          not_collected: 'No snapshot has been collected for this request.',
          collection_uncertain: 'Collection has not finished. Check again to see whether the saved Brief is ready.',
          collection_failed: 'Collection failed. Review is needed; no automatic retry.'
        };
        if(!readOnlyProjection) collecting = !confirmedTerminal && (pendingRefreshId!==null || data.state !== 'not_collected');
        status.textContent = notStarted ? data.pre_admission_refusal==='native_entry_failed' ? (data.error_code==='privacy_gate_held' ? 'The previous collection was blocked by Security Gate. Collect now explicitly prepares a fresh idle conversation; nothing is replayed.' : 'Collection could not start'+(/^[a-z0-9_]{1,80}$/.test(data.error_code||'')?' ('+data.error_code+')':'')+'. Collect now explicitly prepares a fresh idle conversation; nothing is replayed.') : 'Collection could not start here. Open Brief in a different idle conversation to collect a new snapshot.' : confirmedTerminal ? 'Collection ended before the new Brief was saved. A new collection is available in a different idle conversation.' : messages[data.state]+(unresolvedSession ? ' For an independent collection, open a different idle Biggy conversation and reopen Brief.' : '');
        if(data.auto_prepare?.today?.local_date===chicagoToday()
          && (data.auto_prepare.blocked_reason
            || ['collection_failed','collection_uncertain'].includes(data.auto_prepare.last_outcome))) {
          status.textContent='Today’s automatic Brief was not saved ('
            +String(data.auto_prepare.blocked_reason||data.auto_prepare.last_outcome).slice(0,80)
            +'). Review the failed collection; nothing will be resent automatically.';
        }
        if(data.state==='collection_uncertain' && data.native_readiness?.request_absent===true
          && data.native_readiness.reason==='history_reconciliation_required') {
          const current=currentScope();
          status.textContent='Collection is unavailable in the original conversation. '+(current && current.session_id!==unresolvedSession ? 'Collect independently in this new conversation when ready.' : 'Open a different idle Biggy conversation and reopen Brief for a new explicit collection.');
        }
        if(!readOnlyProjection && data.state==='collection_uncertain' && snapshotPin
          && data.request_id!==savedRequestId && canCollectIndependent()) {
          status.textContent='The saved Brief is shown below. A previous collection remains unresolved; Collect now starts a fresh collection here.';
        }
        if(!snapshotPin) content.replaceChildren();
        return;
      }
      todayReady = data.local_date === chicagoToday() && data.view_kind === 'current_refresh';
      status.textContent = '';
      status.hidden = true;
      status.setAttribute('class', 'brief-status-sr');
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
            const restricted = source.state === 'restricted';
            const state = restricted ? 'restricted' : STATES.has(source.state) ? source.state : 'unavailable';
            section.appendChild(element('p', `${name}: ${state}`));
            if(source.state==='policy_deferred') {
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

    let closeDetail = null, rowFitCleanup=()=>{};
    const onDetailKey = event => {
      if (event.key === 'Escape' && closeDetail) {
        event.preventDefault(); event.stopPropagation(); closeDetail();
      }
    };
    root.addEventListener('keydown', onDetailKey);

    function renderSheet(presentation, originalNodes, data) {
      const ownerCapture=options.ownerBrowserCapture?.schema==='pa.brief.owner-browser-captures.v1'&&options.ownerBrowserCapture.profile==='biggy'&&options.ownerBrowserCapture.authority==='owner-approved-capture-display-only-not-Core-receipt'&&options.ownerBrowserCapture.captured_on===presentation.local_date ? options.ownerBrowserCapture : null;
      const halCandidate=options.ownerBrowserCapture?.profile==='biggy'?options.ownerBrowserCapture.hal_display:null;
      const halDisplay=halCandidate?.schema==='pa.brief.hal-gui-display.v1'&&halCandidate.authority==='passive-HAL-display-only-not-Core-receipt'&&chicagoDateOf(halCandidate.read_at)===presentation.local_date?halCandidate:null;
      const sheet = element('div'); sheet.setAttribute('class', 'brief-sheet');
      const detail = element('div'); detail.setAttribute('class', 'brief-detail');
      detail.setAttribute('role', 'region'); detail.hidden = true;
      // Provenance stays in the retained presentation; owner views contain no raw evidence dump.
      const sourceList = key => Array.isArray(presentation.sections[key]?.sources) ? presentation.sections[key].sources.slice(0,100).filter(s=>s && typeof s==='object') : [];
      const originalSources = Object.keys(SECTIONS).filter(k=>k!=='coverage').flatMap(sourceList);
      const supplement=ownerCapture;
      const captureBound=supplement?.schema==='pa.brief.owner-browser-captures.v1'&&supplement.profile==='biggy'&&supplement.authority==='owner-approved-capture-display-only-not-Core-receipt';
      const savedNewsClock=Math.max(0,...originalSources.filter(s=>s.source==='news').map(s=>Date.parse(s.coverage?.fetched_at||s.fetched_at||s.observed_at)||0));
      const supplementNewsCurrent=captureBound&&supplement.news?.source==='news'&&Date.parse(supplement.news.coverage?.fetched_at||supplement.news.fetched_at)>=savedNewsClock;
      const all = supplementNewsCurrent ? originalSources.filter(s=>s.source!=='news').concat(supplement.news) : originalSources;
      const displaySources=mergeWeatherDisplay(all,halDisplay?.weather,halDisplay?.tropical);
      const sources = (...names) => displaySources.filter(s=>names.includes(String(s.source).toLowerCase()));
      const restricted = source => source.state === 'restricted';
      const deferred = source => source.state==='policy_deferred';
      const evidenceRows = source => restricted(source) || deferred(source) ? [] : Array.isArray(source.rows) ? source.rows.slice(0,100).filter(r=>r && KINDS.has(r.kind) && typeof r.text==='string') : [];
      const rows = source => evidenceRows(source).filter(row=>row.kind==='fact');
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
        if(custom) { custom.hidden=false;detail.appendChild(custom); }
        else for(const source of list) {
          if(deferred(source)||restricted(source)||String(source.source).toLowerCase()==='oura'&&!admittedOuraSource(source))continue;
          if(String(source.source).toLowerCase()==='weather_alerts' && !(source.state==='verified'&&Number.isFinite(Date.parse(source.observed_at))&&now()-Date.parse(source.observed_at)>=0&&now()-Date.parse(source.observed_at)<=900000))continue;
          const section=element('section'),sourceName=String(source.source).toLowerCase();
          if(sourceName==='weather')section.appendChild(weatherContent());
          else if(sourceName==='news')appendNewsList(section,rows(source));
          else for(const item of rows(source)){const human=ownerFactText(sourceName,item,source);if(human)addText(section,human);}
          const clock=sourceName==='news'?(source.coverage?.fetched_at||source.fetched_at):source.observed_at;
          if(section.children.length && Number.isFinite(Date.parse(clock)))section.setAttribute('title','Source collected '+stamp(clock));
          if(section.children.length)detail.appendChild(section);
        }
        if(taskReview && String(taskReview.source?.source).toLowerCase()==='planner' && sourceTaskPayload(taskReview.source,taskReview.item)) {
          const payload=sourceTaskPayload(taskReview.source,taskReview.item);
          const review=element('button','Review source task');review.type='button';review.disabled=!payload;
          const reviewStatus=addText(detail,payload
            ? 'Opens the exact Office Planner task for review after checking its current revision. Nothing is changed unless you explicitly save.'
            : 'This saved task cannot be opened for review. Nothing was changed.','brief-muted');
          const provenance=taskReview.item?.source;
          if(typeof provenance==='string' && provenance.length>0 && provenance.length<=500 && !/[\u0000-\u001f\u007f]/.test(provenance))addText(detail,'Original task source: '+provenance,'brief-muted');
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
          detail.hidden=true;sheet.hidden=false;status.hidden=true;controlsPanel.hidden=false;rowFitCleanup.refresh?.();
          closeDetail=null;trigger.focus?.({preventScroll:true});
        };
        back.addEventListener('click',()=>closeDetail?.());
        sheet.hidden=true;detail.hidden=false;status.hidden=true;controlsPanel.hidden=true;
        heading.focus?.({preventScroll:true});scope.scrollTo?.(0,0);
      };
      const sectionCard = (label,list,note='') => {
        const section=element('section');section.setAttribute('class','brief-category');
        const heading=element('h3');const link=element('button',label);link.type='button';
        link.setAttribute('class','brief-category-link');link.setAttribute('aria-label','Open '+label+' details');
        heading.appendChild(link);section.appendChild(heading);setPaneClock(section,sourceClock(list));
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
        for (const line of lines) {
          const li = element('li');
          li.appendChild(element('span', line));

          ul.appendChild(li);
        }
        det.appendChild(ul);
        parent.appendChild(det);
      };
      const appendNewsList = (parent, items) => {
        const ul = element('ul');
        ul.setAttribute('class', 'brief-compact-list');
        for (const item of items) {
          const li = element('li');
          const { headline, url, publisher, published, publishedDate } = parseNewsDisplay(item.text);
          if (url) {
            const a = element('a', headline);
            a.setAttribute('href',url);
            a.setAttribute('target','_blank');
            a.setAttribute('rel', 'noopener noreferrer');
            li.appendChild(a);
          } else li.appendChild(element('span', headline));
          const bits = [];
          if (publisher) bits.push(publisher);
          if (publisher==='WSJ') bits.push('Subscription may be required');
          if (published) bits.push(stamp(published));
          if (publishedDate) bits.push(new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'}).format(new Date(publishedDate+'T12:00:00Z')));
          if (bits.length) {
            const meta = element('span', ' · ' + bits.join(' · '));
            meta.setAttribute('class', 'brief-muted');
            li.appendChild(meta);
          }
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
        link.addEventListener('click',()=>{const host=options.navigationWindow||scope;if(source.source==='planner'&&nativeBriefNavigation(host,data.profile,'task',item,parseTaskDisplay(item)))return;if(source.source==='calendar'&&nativeBriefNavigation(host,data.profile,'calendar',item,calendarRecord(item)))return;if(source.source==='mail'){const url=shippingMessageTarget(inboxDisplay,item,deliveryRecord(item,presentation.local_date,source.observed_at||data.snapshot.evidence_cutoff),now());if(url&&typeof host.open==='function'){host.open(url,'_blank','noopener,noreferrer');return;}}openDetail(label,[{...source,rows:[item]}],note,link,null,{source,item});});return link;
      };
      const header=element('header');header.setAttribute('class','brief-header');
      const headerDate=element('div');headerDate.setAttribute('class','brief-header-date');headerDate.appendChild(element('h2',formatFriendlyDate(presentation.local_date)));
headerDate.setAttribute('title','Saved Brief source cutoff '+stamp(data.snapshot.evidence_cutoff));header.appendChild(headerDate);

      const planner=sources('planner');
      const rawTasks=planner.flatMap(source=>evidenceRows(source).map(item=>({source,item,display:parseTaskDisplay(item)})));
      const tasks=rawTasks.filter(t=>t.item.kind==='fact'&&!quarantinedProofTask(t.item));
      const decisions=sourceList('plan_together').flatMap(source=>rows(source));
      const mail=sources('mail');
      const calendar=sources('calendar');
      const calendarReady=calendarCoverageReady(calendar);
      const weatherSources=sources('weather','weather_alerts');
      const updates=[];
      const explainedSources=new Set();
      const sourceUpdate=(source,text)=>{updates.push(text);explainedSources.add(source);};
      const mailFactRows=mail.flatMap(rows);
      const deliveryRecords=mail.flatMap(source=>rows(source).map(item=>({source,item,display:deliveryRecord(item,presentation.local_date,source.observed_at||data.snapshot.evidence_cutoff)}))).filter(r=>r.display);
      const currentExpectations=deliveryRecords.filter(r=>r.display.kind!=='history');
      const historicalMail=deliveryRecords.filter(r=>r.display.kind==='history');
      const milestoneRoleMissing=calendar.some(source=>source.coverage?.gaps?.includes('milestone_role_unbound'));
      if(!calendarReady)sourceUpdate('calendar',milestoneRoleMissing
        ? 'Milestones are not included in the calendar.'
        : calendarFeedState(calendar)==='partial' ? 'Calendar information is incomplete.' : 'Calendar information is unavailable in this snapshot.');
      if(!currentExpectations.length)sourceUpdate('mail','Current carrier/delivery status is not in this saved snapshot (historical expectations stay in details).');
      const silverSources=sources('silver');
      const ouraDisplay=halDisplay?.oura?.source?.coverage?.scope==='hal_gui_oura_display_only'?halDisplay.oura:null;
      const ouraSources=ouraDisplay?[ouraDisplay.source]:sources('oura');
      if(!hasAdmittedSilver(silverSources, s=>rows(s)))sourceUpdate('silver','Silver reference is not in this saved snapshot.');
      if(!hasAdmittedOura(ouraSources, s=>rows(s)))sourceUpdate('oura','Oura wellness is not in this saved snapshot.');
      if(!sources('phone','comms').some(s=>rows(s).length))sourceUpdate('phone','Phone information is not included in this snapshot.');
      if(!sources('subscriptions').some(s=>rows(s).length))sourceUpdate('subscriptions','Subscriptions are not included in this snapshot.');
      const projectCoverageMissing=sources('projects_gui').some(source=>source.coverage?.gaps?.some(g=>/project_progress|milestone/.test(g)));
      if(projectCoverageMissing)sourceUpdate('projects_gui','Project progress and accepted milestones are not recorded by the saved project source.');
      const gapSummary=summarizeSourceGaps((data.source_gaps||[]).filter(g=>!explainedSources.has(String(g).split(':')[0])));
      if(gapSummary)updates.push(gapSummary);

      const tasksSection=sectionCard('Tasks',planner.concat(sourceList('plan_together')),'Open Planner tasks and saved decisions; list order is not a priority ranking.');
      const waiting=tasks.filter(t=>!['done','archived'].includes(t.display.status));
      if(tasks.length)addText(tasksSection,`${tasks.length} tasks shown`,'brief-muted');
      const plannerClock=planner.map(s=>s.observed_at).filter(Boolean).sort().pop();if(plannerClock)tasksSection.setAttribute('title','Tasks source '+stamp(plannerClock));
      const taskPreview=waiting;
      const taskList=element('ul');taskList.setAttribute('class','brief-task-grid');
      for(const t of taskPreview){
        const label=t.display.title;
        const li=element('li');
        li.appendChild(itemLink(label,t.source,t.item));
        if(t.display.status){
          const meta=element('span',[t.display.status[0].toUpperCase()+t.display.status.slice(1),t.display.priority&&t.display.priority!=='normal'?'Priority '+t.display.priority:null,t.display.due!=='not set'?'Due '+t.display.due:null].filter(Boolean).join(' · '));
          meta.setAttribute('class','brief-muted');li.appendChild(meta);
        }
        taskList.appendChild(li);
      }
      if(taskPreview.length)tasksSection.appendChild(taskList);
      for(const item of decisions.slice(0,4)){const line=ownerFactText('decision',item);if(line)addText(tasksSection,line);}

      const known=tasks.filter(t=>t.display.status),done=known.filter(t=>t.display.status==='done').length;
      if(done)addText(tasksSection,`${done} tasks marked done`,'brief-muted');
      const plannerReview=element('button','Review current Planner in Biggy');
      plannerReview.type='button';plannerReview.setAttribute('class','brief-item-link');
      const plannerReviewStatus=addText(tasksSection,'','brief-muted');
      plannerReviewStatus.hidden=true;
      plannerReview.addEventListener('click',()=>{
        plannerReviewStatus.hidden=false;
        if(nativeBriefNavigation(options.navigationWindow||scope,data.profile,'planner'))return;
        plannerReviewStatus.textContent='Planner could not be opened in this view.';
      });
      tasksSection.appendChild(plannerReview);

      const accessLink=(label,url)=>{const a=element('a',label);a.setAttribute('href',url);a.setAttribute('target','_blank');a.setAttribute('rel','noopener noreferrer');return a;};
      const sourceAccess=(parent,entries)=>{const bar=element('p');bar.setAttribute('class','brief-source-access');for(const [index,[label,url]] of entries.entries()){if(index)bar.appendChild(element('span',' · '));bar.appendChild(accessLink(label,url));}parent.appendChild(bar);};
      const agenda=sectionCard('Today & tomorrow',calendar);agenda.setAttribute('class','brief-category brief-agenda');
      const agendaStatus=calendarAgendaStatus(calendar,data.snapshot.evidence_cutoff,now());setPaneClock(agenda,sourceClock(calendar));

      const tomorrow=new Date(presentation.local_date+'T12:00:00Z');tomorrow.setUTCDate(tomorrow.getUTCDate()+1);
      const dayList=[presentation.local_date,tomorrow.toISOString().slice(0,10)];let calendarRenderedCount=0;const agendaDays=element('div');agendaDays.setAttribute('class','brief-agenda-days');
      for(const [index,day] of dayList.entries()){
        const dayBlock=element('div');dayBlock.setAttribute('class','brief-agenda-day');dayBlock.appendChild(element('h4',index?'Tomorrow':'Today'));let count=0;
        const list=element('ul');list.setAttribute('class','brief-compact-list');
        for(const source of calendar)for(const item of rows(source)){
          const record=calendarRecord(item);if(!calendarRecordOnDay(record,day))continue;
          const li=element('li');li.appendChild(itemLink(record.title,source,item));const meta=element('span',record.timeLabel);meta.setAttribute('class','brief-muted');li.appendChild(meta);list.appendChild(li);count++;calendarRenderedCount++;
        }
        if(count)dayBlock.appendChild(list);else addText(dayBlock,agendaStatus.emptyText,'brief-muted');agendaDays.appendChild(dayBlock);
      }
      agenda.appendChild(agendaDays);agenda.setAttribute('data-brief-calendar-count',String(calendarRenderedCount));
      if(agendaStatus.privateText)addText(agenda,agendaStatus.privateText,'brief-muted');
      sourceAccess(agenda,[['Open Google Calendar','https://calendar.google.com/calendar/u/0/r']]);

      const appendConditionIcon=(parent,condition)=>{
        const kind=conditionIconKind(condition);
        const svg=doc.createElementNS?doc.createElementNS('http://www.w3.org/2000/svg','svg'):element('svg');
        svg.setAttribute('viewBox','0 0 64 64');svg.setAttribute('class','brief-condition-icon');svg.setAttribute('role','img');svg.setAttribute('aria-label',kind==='unknown'?'Condition symbol unavailable':fullConditionLabel(condition));
        const shape=(tag,attributes)=>{const node=doc.createElementNS?doc.createElementNS('http://www.w3.org/2000/svg',tag):element(tag);for(const [key,value] of Object.entries(attributes))node.setAttribute(key,value);svg.appendChild(node);return node;};
        if(kind==='sun'||kind==='partly-cloudy'){
          shape('circle',{cx:kind==='sun'?32:37,cy:kind==='sun'?31:25,r:13,fill:'var(--brief-accent)',stroke:'var(--brief-warning)','stroke-width':2});
          const cx=kind==='sun'?32:37,cy=kind==='sun'?31:25;
          for(let i=0;i<8;i++){const r=i*Math.PI/4;shape('line',{x1:cx+18*Math.cos(r),y1:cy+18*Math.sin(r),x2:cx+24*Math.cos(r),y2:cy+24*Math.sin(r),stroke:'var(--brief-warning)','stroke-width':3,'stroke-linecap':'round'});}
        }
        if(['partly-cloudy','cloud','rain','storm','snow'].includes(kind))shape('path',{d:'M13 45C3 45 3 31 14 30C14 16 35 13 40 28C56 24 62 45 48 45Z',fill:'var(--brief-ink)',stroke:'var(--brief-muted)','stroke-width':2});
        if(kind==='rain')for(const x of [20,32,44])shape('line',{x1:x,y1:50,x2:x-3,y2:57,stroke:'var(--brief-focus)','stroke-width':3,'stroke-linecap':'round'});
        if(kind==='storm')shape('path',{d:'M32 39L25 51H33L29 61L44 46H35L39 39Z',fill:'var(--brief-accent)'});
        if(kind==='snow')for(const x of [20,32,44]){shape('line',{x1:x,y1:49,x2:x,y2:58,stroke:'var(--brief-focus)','stroke-width':2});shape('line',{x1:x-4,y1:53,x2:x+4,y2:53,stroke:'var(--brief-focus)','stroke-width':2});}
        if(kind==='unknown'){shape('circle',{cx:32,cy:32,r:20,fill:'none',stroke:'var(--brief-muted)','stroke-width':2});const mark=shape('text',{x:32,y:40,'text-anchor':'middle',fill:'var(--brief-ink)','font-size':24});mark.textContent='?';}
        parent.appendChild(svg);
      };
      const weatherContent=()=>{
        const wrap=element('div');wrap.setAttribute('class','brief-weather-layout');
        const wx=weatherSources.filter(s=>String(s.source).toLowerCase()==='weather');
        const view=assembleWeatherOwnerView(wx.flatMap(rows).map(r=>r.text),[],presentation.local_date);
        const weatherRow=element('div');weatherRow.setAttribute('class','brief-weather-row');
        const current=element('div');current.setAttribute('class','brief-weather-current');
        addText(current,view.location||'Local weather','brief-location');
        const legacy=wx.flatMap(rows).map(r=>/^(\S+) station temperature ([-\d.]+) F;/.exec(r.text)).find(Boolean);
        if(view.current?.temp!=null||legacy)addText(current,view.current?.temp!=null?view.current.temp+'°F':legacy[2]+'°F','brief-value');
        if(!view.current&&!legacy)addText(current,'Current observation unavailable.','brief-muted');
        if(view.current){
          const sample=Date.parse(view.current.observed),old=!Number.isFinite(sample)||sample>now()||now()-sample>900000;
          addText(current,(old?'Last observation · ':'Observed · ')+stamp(view.current.observed),'brief-muted');
          if(view.current.sourceLabel==='National Weather Service')addText(current,'National Weather Service','brief-muted');
          if(view.current.condition){const condition=addText(current,view.current.condition,'brief-muted');condition.setAttribute('title','Source: '+view.current.sourceLabel);}
          if(view.current.wind)addText(current,'Wind '+view.current.wind);
          if(view.current.humidity)addText(current,'Humidity '+view.current.humidity);
          if(view.current.heatIndex)addText(current,'Heat index '+view.current.heatIndex.replace(' F','°F'));
          current.setAttribute('title','Station observed '+stamp(view.current.observed));
        }

        const cards=element('div');cards.setAttribute('class','brief-forecast-cards');
        for(const [index,card] of view.forecast.entries()){
          const c=element('article');c.setAttribute('class','brief-forecast-card');c.appendChild(element('h4',card.label));
          const date=forecastDisplayDate(card,index);
          if(date){const d=element('time',new Intl.DateTimeFormat('en-US',{timeZone:'UTC',month:'numeric',day:'numeric'}).format(new Date(date+'T12:00:00Z')));d.setAttribute('datetime',date);d.setAttribute('class','brief-forecast-date');c.appendChild(d);}
          const temps=element('p');temps.setAttribute('class','brief-forecast-temperatures');temps.setAttribute('aria-label','High '+(card.hi==null?'unavailable':card.hi+'°F')+', low '+(card.lo==null?'unavailable':card.lo+'°F'));
          const high=element('span',card.hi==null?'—':card.hi+'°');high.setAttribute('class','brief-high');temps.appendChild(high);temps.appendChild(element('span',' / '));const low=element('span',card.lo==null?'—':card.lo+'°F');low.setAttribute('class','brief-low');temps.appendChild(low);c.appendChild(temps);
          if(conditionIconKind(card.short)!=='unknown')appendConditionIcon(c,card.short);
          addText(c,fullConditionLabel(card.short),'brief-forecast-condition');if(card.pop!=null)addText(c,'Rain chance '+card.pop+'%','brief-rain-chance');
          if(card.narrative||card.wind){const expanded=element('details');expanded.setAttribute('class','brief-forecast-extra');expanded.appendChild(element('summary','Details'));if(card.narrative)addText(expanded,card.narrative,'brief-forecast-narrative');if(card.wind)addText(expanded,'Wind '+card.wind,'brief-muted');c.appendChild(expanded);}
          cards.appendChild(c);
        }

        const forecastLinks=element('p');forecastLinks.setAttribute('class','brief-forecast-links');
        const stormLinks=element('p');stormLinks.setAttribute('class','brief-storm-links');
        const accessLinks=view.links.slice();
        const legacyStationBound=wx.some(source=>source.state==='verified'&&rows(source).some(row=>/^KFLLYNNH60 station temperature -?\d+(?:\.\d+)? F; observed \d{4}-\d{2}-\d{2}T/.test(row.text)));
        if(legacyStationBound){
          for(const [label,url] of [['Wunderground 10-day forecast','https://www.wunderground.com/forecast/us/fl/lynn-haven/32444'],['Wunderground interactive map','https://www.wunderground.com/wundermap?lat=30.2461&lon=-85.6477&zoom=8'],['Wunderground PWS dashboard','https://www.wunderground.com/dashboard/pws/KFLLYNNH60']])if(!accessLinks.some(item=>item.url===url))accessLinks.push({label,url});
        }
        if(!accessLinks.some(item=>item.url==='https://www.nhc.noaa.gov/'))accessLinks.push({label:'National Hurricane Center',url:'https://www.nhc.noaa.gov/'});
        for(const item of accessLinks){const url=safeOwnerUrl(item.url);if(!url)continue;const target=['www.wunderground.com','wunderground.com'].includes(new URL(url).hostname)?forecastLinks:stormLinks;if(target.children.length)target.appendChild(element('span',' · '));const link=element('a',new URL(url).hostname.endsWith('wunderground.com')&&new URL(url).pathname==='/wundermap'?'Wunderground interactive map':item.label);link.setAttribute('href',item.url);link.setAttribute('target','_blank');link.setAttribute('rel','noopener noreferrer');target.appendChild(link);}
        const forecastZone=element('div');forecastZone.setAttribute('class','brief-forecast-zone');forecastZone.appendChild(cards);if(!view.forecast.length)addText(forecastZone,'Forecast unavailable.','brief-muted');else if(view.forecast.some(c=>c.hi==null||c.lo==null))addText(forecastZone,'Some forecast periods are incomplete.','brief-muted');forecastZone.appendChild(forecastLinks);
        weatherRow.appendChild(current);weatherRow.appendChild(forecastZone);wrap.appendChild(weatherRow);

        const storms=element('section');storms.setAttribute('class','brief-storms');storms.appendChild(element('h4','Active Storms'));const stormBody=element('div');stormBody.setAttribute('class','brief-storm-body');stormBody.setAttribute('tabindex','0');stormBody.setAttribute('role','region');stormBody.setAttribute('aria-label','Active storm details');storms.appendChild(stormBody);
        const summary=view.tropicalSummary,clock=Date.parse(summary?.clock);
        const stormDataConfirmed=!!summary&&summary.qualified&&!summary.error&&Number.isFinite(clock)&&clock<=now()&&Number.isFinite(summary.ttl)&&summary.ttl>0&&now()-clock<=Math.min(summary.ttl,900)*1000&&wx.some(source=>source.state==='verified')&&!view.tropicalActive.some(s=>s.advisoryStale)&&!tropicalOwnerHeadline(view,wx,now())?.match(/unconfirmed|incomplete|unavailable|out of date/i);
        if(!stormDataConfirmed)addText(stormBody,tropicalOwnerHeadline(view,wx,now())||'Storm information unavailable. Current status is unconfirmed.','brief-muted');
        if(stormDataConfirmed){
          const headline=tropicalOwnerHeadline(view,wx,now());if(headline&&!/unconfirmed|incomplete|unavailable|not included/i.test(headline))addText(stormBody,headline,'brief-muted');
          for(const storm of view.tropicalActive){addText(stormBody,[storm.name,storm.category].filter(v=>v&&!/unknown|unclassified/i.test(v)).join(' · '));const parts=[storm.intensity,storm.movement&&!/unknown/i.test(storm.movement)?'Moving '+storm.movement:null,storm.basin,storm.position].filter(v=>v&&!/unknown/i.test(v));if(parts.length)addText(stormBody,parts.join(' · '),'brief-muted');}
          for(const area of view.tropicalFormation){addText(stormBody,[area.area,area.basin].filter(v=>v&&!/unknown/i.test(v)).join(' · '));const chances=[];if(!/unknown/i.test(area.p48))chances.push(area.p48+' within 48 hours');if(!/unknown/i.test(area.p7))chances.push(area.p7+' within 7 days');if(chances.length)addText(stormBody,'Formation chance: '+chances.join(' · '),'brief-muted');}
          if(stormBody.children.length)stormBody.setAttribute('title','NHC source collected '+stamp(summary.clock));
        }
        if((options.isolatedBrowserCapturePreview===true||ownerCapture?.schema==='pa.brief.owner-browser-captures.v1') && (ownerCapture?.storms||options.publicStormCapture)?.schema==='daily-brief-nhc-preview-v1'){
          // Keep any stale/unavailable warning beside historical captured advisories.
          addText(stormBody,'NHC advisories','brief-location');
          for(const item of (ownerCapture?.storms||options.publicStormCapture).items.slice(0,2)){
            if(!['https://www.nhc.noaa.gov/text/refresh/MIATWOAT+shtml/191152_MIATWOAT.shtml','https://www.nhc.noaa.gov/text/refresh/MIATCPEP1+shtml/190831.shtml'].includes(item.source_url)||!Number.isFinite(Date.parse(item.issued_at)))continue;
            const entry=element('div');entry.setAttribute('class','brief-captured-storm');const link=element('a',item.title);link.setAttribute('href',item.source_url);link.setAttribute('target','_blank');link.setAttribute('rel','noopener noreferrer');entry.appendChild(link);for(const line of item.lines.slice(0,2))addText(entry,line,'brief-muted');entry.setAttribute('title','NHC advisory issued '+stamp(item.issued_at));stormBody.appendChild(entry);
          }
        }
        const alerts=weatherSources.filter(s=>String(s.source).toLowerCase()==='weather_alerts');
        const validAlerts=alerts.filter(s=>s.state==='verified' && Number.isFinite(Date.parse(s.observed_at)) && now()-Date.parse(s.observed_at)>=0 && now()-Date.parse(s.observed_at)<=900000);
        const alertView=assembleWeatherOwnerView([],validAlerts.flatMap(rows).map(r=>r.text));
        if(!validAlerts.length)addText(stormBody,'Local alerts are not currently verified.','brief-muted');
        if(alertView.nwsAlerts.length || alertView.noNws){addText(stormBody,'Local weather alerts','brief-location');
          if(alertView.noNws){const clear=addText(stormBody,'No active NWS alerts for Lynn Haven.','brief-muted');clear.setAttribute('title','NWS check '+stamp(validAlerts[0].observed_at));}
          for(const alert of alertView.nwsAlerts)addText(stormBody,alert.title+' · expires '+stamp(alert.expires));
        }
        const radarGroup=element('aside');radarGroup.setAttribute('class','brief-weather-right');
        const radar=element('figure');radar.setAttribute('class','brief-radar-snapshot');radar.appendChild(element('h4','Gulf radar snapshot'));
        const radarImage=element('img');radarImage.setAttribute('src','/static/brief-gulf-radar-e5e448b9de10866306dc058b606fcb90f2630dc111e8fd50a683310e37b6bd83.png');radarImage.setAttribute('alt','Actual HAL radar snapshot of the northern Gulf Coast and NW Florida, captured October 19, 2026; RainViewer radar and OpenStreetMap basemap.');radarImage.setAttribute('width','615');radarImage.setAttribute('height','216');radar.appendChild(radarImage);
        const caption=element('figcaption','North Gulf / NW Florida · RainViewer · © OpenStreetMap contributors.');caption.setAttribute('title','Frame Oct 19, 6:10 AM CT; captured 6:15 AM CT. Saved snapshot, not current radar.');radar.appendChild(caption);
        radarImage.addEventListener('error',()=>{radarImage.hidden=true;caption.textContent='Saved radar snapshot unavailable. Open MyRadar for current radar.';});
        const radarLinks=element('p');radarLinks.setAttribute('class','brief-radar-links');
        const launch=element('a','Open MyRadar');launch.setAttribute('href','myradar://');launch.setAttribute('target','_blank');launch.setAttribute('rel','noopener noreferrer');launch.setAttribute('aria-label','Open MyRadar app');radarLinks.appendChild(launch);radarLinks.appendChild(element('span',' · '));const fallback=element('a','MyRadar app launcher');fallback.setAttribute('href','https://myradar.com/openapp/');fallback.setAttribute('target','_blank');fallback.setAttribute('rel','noopener noreferrer');radarLinks.appendChild(fallback);radar.appendChild(radarLinks);storms.appendChild(stormLinks);
        radarGroup.appendChild(radar);radarGroup.appendChild(storms);wrap.appendChild(radarGroup);
        return wrap;
      };
      const w=sectionCard('Weather',weatherSources);w.setAttribute('class','brief-category brief-span-full brief-weather-panel');w.appendChild(weatherContent());

      const headerWidgets=element('div');headerWidgets.setAttribute('class','brief-header-widgets');
      const headerWidget=(label,list,custom=null)=>{const box=element('section');box.setAttribute('class','brief-header-widget');const control=element('button',label);control.type='button';control.setAttribute('class','brief-header-widget-link');control.setAttribute('aria-label','Open '+label+' details');control.addEventListener('click',()=>openDetail(label,list,'',control,custom));const heading=element('h3');heading.appendChild(control);box.appendChild(heading);setPaneClock(box,sourceClock(list));headerWidgets.appendChild(box);return box;};
      const silver=headerSilverSummary(silverSources);
      const silverWidget=headerWidget(silver?.title||'Silver reference',silverSources);
      if(silver){addText(silverWidget,silver.value,'brief-header-value');silverWidget.setAttribute('title','Collected '+stamp(silver.observed)+'.');}
      else silverWidget.hidden=true;
      const oura=ouraDisplay?.summary||headerOuraSummary(ouraSources);
      const ouraCustom=ouraDisplay?element('section'):null;
      if(ouraCustom){for(const metric of ouraDisplay.summary.metrics)addText(ouraCustom,metric.label+': '+(metric.label==='Resilience'?metric.value.charAt(0).toUpperCase()+metric.value.slice(1):metric.value));ouraCustom.setAttribute('title','Oura cache collected '+stamp(ouraDisplay.summary.observed));}
      const ouraWidget=headerWidget('Oura',ouraSources,ouraCustom);
      if(oura){const line=element('div');line.setAttribute('class','brief-oura-metrics');for(const metric of oura.metrics){const bit=element('span');bit.appendChild(element('span',metric.label+' '));const value=element('strong',metric.label==='Resilience'?metric.value.charAt(0).toUpperCase()+metric.value.slice(1):metric.value);bit.appendChild(value);line.appendChild(bit);}ouraWidget.appendChild(line);ouraWidget.setAttribute('title','Collected '+stamp(oura.observed)+'.');}
      else ouraWidget.hidden=true;
      header.appendChild(headerWidgets);

      const football=sources('football');const auburn=sectionCard('Auburn football',football,'Recent final and upcoming games from ESPN schedule evidence (same family as HAL secondary glass).');
      const fbFacts=football.flatMap(rows).map(r=>parseFootballFact(r.text)).filter(Boolean);
      const results=fbFacts.filter(f=>f.kind==='result').sort((a,b)=>b.date.localeCompare(a.date));
      const upcoming=fbFacts.filter(f=>f.kind==='upcoming').sort((a,b)=>a.date.localeCompare(b.date));
      if(results.length)addText(auburn,`Last result · ${results[0].date}: ${results[0].name} — Auburn ${results[0].auburn}, opponent ${results[0].opp} (${results[0].outcome})`);

      if(upcoming.length)addText(auburn,`Next · ${upcoming[0].date}: ${upcoming[0].name} · kickoff ${upcoming[0].kickoff}`);


      for(const game of upcoming.slice(1,6))addText(auburn,game.date+': '+game.name+(!/TBD/i.test(game.kickoff)?' · '+game.kickoff:''));

      const auburnRow=element('div');auburnRow.setAttribute('class','brief-auburn-row brief-football');auburnRow.appendChild(auburn);for(const title of ['Last game','Auburn news']){const placeholder=element('section');placeholder.setAttribute('class','brief-category brief-auburn-pane');placeholder.appendChild(element('h3',title));setPaneClock(placeholder,null);auburnRow.appendChild(placeholder);}auburnPane=auburnRow;paintAuburn();
      const projects=sources('projects_gui');const project=sectionCard('Projects',projects,'Saved projects.');
      const projectRows=projects.flatMap(source=>rows(source).map(item=>({source,item})));
      if(projectRows.length){
        const projectList=element('ul');projectList.setAttribute('class','brief-compact-list');
        for(const {source,item} of projectRows){
          const parsed=parseProjectDisplay(item);if(!parsed)continue;
          const li=element('li');li.appendChild(itemLink(parsed.name,source,item));
          if(parsed.linked){const meta=element('span',' · '+parsed.linked+' linked tasks ('+parsed.open+' open, '+parsed.waiting+' waiting, '+parsed.done+' done)');meta.setAttribute('class','brief-muted');li.appendChild(meta);}
          projectList.appendChild(li);
        }
        project.appendChild(projectList);

      }

      const projectTarget=briefNavigationTarget(options.navigationWindow||scope,data.profile);
      if(projectTarget && [...projectTarget.doc.querySelectorAll('.biggy-projects-launcher button')].filter(b=>b.textContent.trim()==='PROJECT REVIEWS').length===1){const chooser=element('button','Open Project Reviews chooser');chooser.type='button';chooser.setAttribute('class','brief-item-link');chooser.addEventListener('click',()=>nativeBriefNavigation(options.navigationWindow||scope,data.profile,'projects'));project.appendChild(chooser);}
      const projectClock=projects.map(s=>s.observed_at).filter(Boolean).sort().pop();if(projectClock)project.setAttribute('title','Projects source '+stamp(projectClock));

      const newsSources=sources('news');const news=sectionCard('News',newsSources,'Headlines from saved news evidence only.');
      const newsRows=newsSources.flatMap(rows);
      if(newsRows.length){appendNewsList(news,newsRows.slice(0,10));const newsClock=newsSources.map(s=>s.coverage?.fetched_at||s.fetched_at).filter(Boolean).sort().pop();if(newsClock)news.setAttribute('title','News source checked '+stamp(newsClock));}


      const deliveries=sectionCard('Deliveries',mail);deliveries.setAttribute('class','brief-category brief-deliveries');
      const confirmedNotices=currentExpectations.filter(record=>record.display.kind==='notice');
      if(confirmedNotices.length){const list=element('ul');list.setAttribute('class','brief-compact-list');for(const record of confirmedNotices.slice(0,8)){const li=element('li');li.appendChild(itemLink(record.display.title,record.source,record.item));addText(li,record.display.noticeLabel+' · issued '+stamp(record.display.issued),'brief-muted');list.appendChild(li);}deliveries.appendChild(list);}
      const mailClock=mail.map(s=>s.observed_at).filter(Boolean).sort().pop();if(mailClock)deliveries.setAttribute('title','Mail source '+stamp(mailClock));
      sourceAccess(deliveries,[['Amazon orders','https://www.amazon.com/gp/your-account/order-history'],['Open Gmail','https://mail.google.com/mail/u/0/#inbox']]);
      news.setAttribute('class','brief-category brief-news');project.setAttribute('class','brief-category brief-projects');tasksSection.setAttribute('class','brief-category brief-tasks');auburn.setAttribute('class','brief-category brief-auburn-pane');

      const gptPane=element('section');gptPane.setAttribute('class','brief-category brief-gpt-usage');gptPane.appendChild(element('h3','GPT'));setPaneClock(gptPane,halDisplay?.gpt_usage?.observed_at);
      const usage=halDisplay?.gpt_usage;
      if(usage?.schema==='pa.brief.gpt-usage-display.v1'){
        const line=(label,value)=>{const row=element('p');row.appendChild(element('span',label+' '));const strong=element('strong',value);strong.setAttribute('class','brief-gpt-value');row.appendChild(strong);gptPane.appendChild(row);};
        line('Weekly',usage.remaining_percent+'% remaining');
        const resetLabel=new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZone:'America/Chicago'}).format(new Date(usage.reset_at))+' CT';
        line('Reset',resetLabel);line('Extra credits',usage.extra_credits_balance.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}));line('Resets available',String(usage.available_resets));
        gptPane.setAttribute('title','GPT source '+stamp(usage.observed_at)+'; weekly '+usage.used_percent+'% used.');
      }
      const cursorPane=element('section');cursorPane.setAttribute('class','brief-category brief-cursor-usage');cursorPane.appendChild(element('h3','Cursor'));setPaneClock(cursorPane,halDisplay?.cursor_usage?.observed_at);
      const cursor=halDisplay?.cursor_usage;
      if(cursor?.schema==='pa.brief.cursor-usage-display.v1'){
        const resetLabel=value=>new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZone:'America/Chicago'}).format(new Date(value))+' CT';
        for(const meter of cursor.meters){const row=element('p');row.appendChild(element('span',meter.label+' '));const strong=element('strong',meter.remaining_percent+(meter.limit_hit?'% left · Limit hit':'% remaining'));strong.setAttribute('class','brief-gpt-value');row.appendChild(strong);if(!cursor.common_reset_at)row.appendChild(element('span',' · resets '+resetLabel(meter.reset_at)));cursorPane.appendChild(row);}
        if(cursor.common_reset_at){const row=element('p');row.appendChild(element('span','Resets '));row.appendChild(element('strong',resetLabel(cursor.common_reset_at)));cursorPane.appendChild(row);}
        cursorPane.setAttribute('title','Cursor billing-cycle source '+stamp(cursor.observed_at));
      }
      tasksSection.setAttribute('data-brief-fixed-row-height','120');
      sheet.appendChild(header);
      workflowMount?.destroy();workflowMount=null;
      if(scope.BiggyBriefWorkflow){
        const workflow=element('section');sheet.appendChild(workflow);
        workflowMount=scope.BiggyBriefWorkflow.mount(workflow,{presentation,inbox:inboxDisplay,projection:briefFormatProjection,now,itemLink,
          navigate:kind=>nativeBriefNavigation(options.navigationWindow||scope,data.profile,kind),
          loadWorkers:async signal=>{const response=await (options.fetch||scope.fetch)('/api/biggy/pa/daily-brief/preview?workers=1',{credentials:'same-origin',cache:'no-store',signal});if(!response.ok)throw new Error('Worker observation unavailable');return response.json();}});
      }
      sheet.appendChild(w);
      sheet.appendChild(tasksSection);
      sheet.appendChild(project);
      sheet.appendChild(gptPane);
      sheet.appendChild(cursorPane);
      const sourceRow=element('div');sourceRow.setAttribute('class','brief-source-row');
      const leftStack=element('div');leftStack.setAttribute('class','brief-left-stack');leftStack.appendChild(agenda);
      const mailSplit=element('div');mailSplit.setAttribute('class','brief-mail-split');inboxPane=element('section');inboxPane.setAttribute('class','brief-category brief-emails');inboxPane.setAttribute('tabindex','0');inboxPane.setAttribute('role','region');inboxPane.setAttribute('aria-label','Inbox email entries');paintInbox();mailSplit.appendChild(inboxPane);mailSplit.appendChild(deliveries);leftStack.appendChild(mailSplit);
      const videos=element('section');videos.setAttribute('class','brief-category brief-youtube');videos.appendChild(element('h3','YouTube'));
      const videoGrid=element('div');videoGrid.setAttribute('class','brief-youtube-grid');
      // Channel/video identities remain useful after the capture day; keep their saved clock visible.
      const connectYoutube=element('button',options.youtubeConnection?.connected?'Reconnect':'Connect');connectYoutube.type='button';connectYoutube.setAttribute('class','brief-youtube-connect');connectYoutube.setAttribute('aria-label','Connect YouTube');connectYoutube.setAttribute('data-brief-youtube-connect','1');connectYoutube.addEventListener('click',()=>openYoutubeDialog(connectYoutube));setPaneClock(videos,null);videos.querySelector('h3').appendChild(connectYoutube);
      // One card layout for retained captures and newly collected public uploads.
      // Artwork is an explicit channel-ID mapping; no previous channel's art is substituted.
      const channelArtwork = {"UCKTcopY1j-6o5XxlcPyl7Fg":{"artwork_url":"/static/brief-youtube-channel-c806d4092b8ec4dd4cbf27fdbb2739c26499998e58c161c23e786c895bbc3bed.jpg","channel_url":"https://www.youtube.com/@LockedOnAuburn"},"UC5l7RouTQ60oUjLjt1Nh-UQ":{"artwork_url":"/static/brief-youtube-channel-5756164040f8ab32ac589c83d31729fb68e42e6a7057a9d71125109f656dd2b9.jpg","channel_url":"https://www.youtube.com/@airevolutionx"},"UCxQYCrQL8YOJ3CEgL7K6OEQ":{"artwork_url":"/static/brief-youtube-channel-51241b20170bdbe04020e97d93cadc8425cbea06463cab7f036b2e8c211609a5.jpg","channel_url":"https://www.youtube.com/@MACHINEKINDx"},"UC2b2wgxm0vFjQfJJ0iRcFRw":{"artwork_url":"/static/brief-youtube-channel-261d1d9f34b4ce7fac15aed135c1805292455009b0ac032298cec7740e3e3183.jpg","channel_url":"https://www.youtube.com/@AI-GPTWorkshop"}};
      const youtubeCard = item => {
        const card=element('article');card.setAttribute('class','brief-youtube-card');
        if(/^\/static\/brief-youtube-channel-[a-f0-9]{64}\.jpg$/.test(item.artwork_url||'')){
          const image=element('img');image.setAttribute('src',item.artwork_url);image.setAttribute('alt',item.channel+' channel artwork');image.setAttribute('width','64');image.setAttribute('height','64');card.appendChild(image);
        }else{
          const missing=element('span','—');missing.setAttribute('class','brief-youtube-art-unavailable');missing.setAttribute('role','img');missing.setAttribute('aria-label',item.channel+' channel artwork unavailable');card.appendChild(missing);
        }
        addText(card,item.channel,'brief-youtube-channel');
        const video=element('a',item.title);video.setAttribute('href',item.video_url);video.setAttribute('target','_blank');video.setAttribute('rel','noopener noreferrer');video.setAttribute('aria-label',item.title);
        if(item.published_at){video.setAttribute('title','Published '+stamp(item.published_at));video.setAttribute('aria-label',item.title+'. Published '+stamp(item.published_at));}
        card.appendChild(video);
        if(item.channel_url){const channel=element('a','Open channel');channel.setAttribute('href',item.channel_url);channel.setAttribute('target','_blank');channel.setAttribute('rel','noopener noreferrer');channel.setAttribute('aria-label','Open '+item.channel+' channel');card.appendChild(channel);}
        return card;
      };
      const mediaSource=sources('media')[0];const liveRows=youtubeLiveRows(mediaSource,data.snapshot.evidence_cutoff);
      const oldMediaPolicy=mediaSource?.state==='policy_deferred';
      if(liveRows){
        videoGrid.setAttribute('style','flex:none;height:auto;grid-template-rows:repeat(2,auto)');
        const preferred=mediaSource.coverage.selection==='newest_public_uploads_from_preferred_subscriptions';
        videos.querySelector('h3').setAttribute('title',preferred?(mediaSource.coverage.complete?'Latest public uploads from preferred channels':'Latest among checked preferred channels; partial coverage'):(mediaSource.coverage.complete?'Newest subscription uploads':'Newest among checked uploads; partial coverage'));setPaneClock(videos,mediaSource.observed_at);


        for(const item of liveRows)videoGrid.appendChild(youtubeCard({channel:item.channel_title,title:item.title,video_url:'https://www.youtube.com/watch?v='+item.video_id,channel_url:channelArtwork[item.channel_id]?.channel_url||'https://www.youtube.com/channel/'+item.channel_id,artwork_url:channelArtwork[item.channel_id]?.artwork_url||null,published_at:item.published_at}));
        if(!liveRows.length)addText(videos,mediaSource.coverage.complete?'No public uploads available.':'Public uploads are incomplete.','brief-muted');
      }else if(!oldMediaPolicy){setPaneClock(videos,null);}
      // This exception is YouTube-only. Other source supplements still require their original date gates.
      const youtubeCapture=options.ownerBrowserCapture;
      const captureDay=youtubeCapture?.captured_on;
      const validCaptureDay=typeof captureDay==='string' && /^\d{4}-\d{2}-\d{2}$/.test(captureDay)
        && chicagoDateOf(captureDay+'T12:00:00Z')===captureDay && captureDay<=presentation.local_date;
      const youtubePacket=oldMediaPolicy && youtubeCapture?.schema==='pa.brief.owner-browser-captures.v1'
        && youtubeCapture.profile==='biggy' && youtubeCapture.authority==='owner-approved-capture-display-only-not-Core-receipt'
        && validCaptureDay && youtubeCapture.youtube?.schema==='daily-brief-youtube-preview-v1'
        && chicagoDateOf(youtubeCapture.youtube.captured_at)===captureDay
        && Date.parse(youtubeCapture.youtube.captured_at)<=now()+30000 ? youtubeCapture.youtube
        : oldMediaPolicy && options.isolatedBrowserCapturePreview===true ? options.youtubeSelection : null;
      const savedVideos=!!youtubePacket && validCaptureDay && captureDay<presentation.local_date;
      const savedDate=savedVideos ? new Intl.DateTimeFormat('en-US',{timeZone:'America/Chicago',month:'short',day:'numeric',year:'numeric'}).format(new Date(captureDay+'T12:00:00Z')) : null;
      if(savedVideos){setPaneClock(videos,youtubePacket.captured_at);videoGrid.setAttribute('style','flex:none;height:auto;grid-template-rows:repeat(2,auto)');}else if(youtubePacket)setPaneClock(videos,youtubePacket.captured_at);
      if(youtubePacket?.schema==='daily-brief-youtube-preview-v1' && Array.isArray(youtubePacket.items)){
        for(const item of youtubePacket.items.slice(0,4)){
          if(!item || typeof item.channel!=='string' || !item.channel || typeof item.title!=='string' || !item.title
            || !/^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/.test(item.video_url)
            || !/^\/static\/brief-youtube-channel-[a-f0-9]{64}\.jpg$/.test(item.artwork_url)
            || (savedVideos && !/^https:\/\/www\.youtube\.com\/@[A-Za-z0-9_.-]{1,100}$/.test(item.channel_url)))continue;
          videoGrid.appendChild(youtubeCard({...item,channel_url:savedVideos?item.channel_url:null}));
        }
      }
      if(!liveRows && oldMediaPolicy && !videoGrid.children.length)addText(videos,'YouTube videos unavailable.','brief-muted');
      videos.appendChild(videoGrid);if(youtubePacket)videos.setAttribute('title','Video capture '+(youtubePacket.captured_at||'time unavailable')+'; saved channel selection.');for(const [pane,name] of [[agenda,'Today and tomorrow'],[deliveries,'Deliveries'],[videos,'YouTube'],[news,'News']]){pane.setAttribute('tabindex','0');pane.setAttribute('role','region');pane.setAttribute('aria-label',name+' entries');}sourceRow.appendChild(leftStack);sourceRow.appendChild(videos);sourceRow.appendChild(news);sheet.appendChild(sourceRow);
      sheet.appendChild(auburnRow);


      rowFitCleanup();closeDetail=null;content.replaceChildren(sheet,detail);rowFitCleanup=fitBriefRows(sheet);
    }

    const csrf = () => {
      if (options.csrfToken !== undefined) return options.csrfToken;
      try { return scope.parent?.__HERMES_CONFIG__?.csrfToken || ''; } catch (_) { return ''; }
    };

    async function operation(post, savedView=false, independentRefresh=false, previousView=false) {
      if (destroyed || busy || (post && (unresolved || collecting || terminalRefreshId) && !independentRefresh)) return false;
      // A saved ready preview hides the quiet status. Any new operation or
      // refusal must restore it, including a lost/invalid response in catch.
      status.hidden = false;
      status.removeAttribute('class');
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
          status.textContent='Open Daily Brief from Biggy Workspace, then use Collect now with an idle, empty composer. Your draft and saved Brief are unchanged.';return false;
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
      status.textContent = post ? 'Collecting current information…' : 'Reading the saved Brief…';
      if (post) unresolved = true; // Any lost outcome requires GET reconciliation first.
      try {
        const url = post ? '/api/biggy/pa/daily-brief/collect' :
          '/api/biggy/pa/daily-brief/preview?request_id=' + encodeURIComponent(operationId);
        const submitted=post ? {mode:'current_refresh',session_id:invocationScope.session_id,request_id:operationId,...(priorRequestId ? {prior_request_id:priorRequestId} : {})} : null;
        const response = await fetcher(url, post ? {
          method: 'POST', credentials: 'include', headers: {
            'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': csrf()
          }, body: JSON.stringify(submitted)
        } : { method: 'GET', credentials: 'include', cache: 'no-store' });
        if (!response || !response.ok) {const error=new Error('Preview unavailable');if(Number.isInteger(response?.status))error.httpStatus=response.status;throw error;}
        const data = await response.json();
        const presentation = validate(data,operationId);
        if (destroyed || mine !== sequence || (!savedView && refreshScope && !sameScope(refreshScope))) return false;
        if(data.pre_admission_refusal==='independent_refresh_required') {
          const prior=data.independent_requirement;
          if(!post || data.no_effect!==true || data.intent_reserved!==false
            || data.session_id!==invocationScope.session_id || stableEvidence(data.attempted_request)!==stableEvidence(submitted)
            || !prior || !validRequest(prior.request_id) || prior.request_id===operationId
            || prior.profile!==data.profile || prior.routine_id!==data.routine_id) throw new Error('Unqualified refusal');
          const oldPresentation=validate(prior,prior.request_id);
          requestId=prior.request_id; refreshScope=null; terminalRefreshScope=null;
          paint(prior,oldPresentation);
          status.textContent='Collection did not start. The previous request remains unresolved. '+(canCollectIndependent() ? 'Collect now explicitly starts an independent collection in this conversation.' : 'Use a different idle Biggy conversation for an independent collection.');
          return true;
        }
        paint(data, presentation, savedView || previousView);
        if(previousView) status.textContent='Previous collection: '+(data.state==='collection_uncertain' ? 'still unresolved' : data.state==='ready' ? 'saved result available' : 'collection did not complete')+'. Check collection returns to the active current request.';
        return true;
      } catch (error) {
        if (!destroyed && mine === sequence) {
          status.textContent = Number.isInteger(error?.httpStatus) ? (post?'Collection':'Preview')+' request failed (HTTP '+error.httpStatus+'). Check collection before starting anything else; nothing was resent.' : unresolved ?
            'Collection has not finished. Check collection to see whether the new Brief is ready.' :
            'Preview unavailable. Read saved preview to try recovery.';
          if (!snapshotPin && !retainedFinalPins.has(operationId)) content.replaceChildren(); // Retain the dated facts already shown.
        }
        return false;
      } finally {
        if (!destroyed && mine === sequence) { busy = false; controls(); }
      }
    }
    const onBuild = async () => {
      if (destroyed || busy || preparingScope) return false;
      if(canCollectIndependent()) return operation(true,false,true);
      if(canPrepareFailedStart()) {
        const priorSession=unresolvedSession, independentFrom=currentScope()?.session_id;
        preparingScope=true;controls();status.hidden=false;status.textContent='Preparing a fresh Biggy conversation…';
        try {
          await prepareScope()({independentFrom});
          const freshScope=currentScope();
          if(!freshScope || freshScope.session_id===priorSession)throw new Error('brief_independent_scope_required');
        } catch (_) {status.textContent='Collection did not start. Keep Biggy idle with an empty composer, then try Collect now. Your saved Brief and previous request are unchanged.';return false;}
        finally {preparingScope=false;controls();}
        return operation(true,false,true);
      }
      if(unresolved || collecting || pendingRefreshId || terminalRefreshId) return false;
      const prepare = options.prepareCurrentRefreshScope || scope.__biggyPrepareBriefCurrentRefreshScope;
      if (!currentScope() && typeof prepare === 'function') {
        preparingScope = true; controls(); status.hidden = false;
        status.textContent = 'Preparing the Biggy conversation…';
        try { await prepare(); }
        catch (_) {
          status.textContent = 'Collection did not start. Keep Biggy idle with an empty composer, then try Collect now. Your saved Brief is unchanged.';
          return false;
        } finally { preparingScope = false; controls(); }
      }
      return operation(true);
    };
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
      init: async () => {
        // Saved facts and operational custody are separate reads. Neither starts collection.
        if (bounded(savedRequestId) && savedRequestId !== requestId) await operation(false, true);
        return operation(false);
      },
      collect: onBuild, collectIndependent:onIndependent, previous:onPrevious, recover: onRecover, saved:onSaved,
      updateAuburn: value => {if(!destroyed){auburnDisplay=value;paintAuburn();}},
      updateInbox: value => {if(!destroyed){inboxDisplay=value;paintInbox();workflowMount?.updateInbox(value);}},
      updateYouTubeConnection: value => {if(!destroyed && value?.schema==='brief.youtube.connection.v1' && value.profile==='biggy'){options.youtubeConnection=value;for(const button of root.querySelectorAll('[data-brief-youtube-connect]'))button.textContent=value.connected?'Reconnect':'Connect';}},
      testPaint: (data, presentation) => paint(data, presentation, true),
      destroy() {
        workflowMount?.destroy();workflowMount=null;
        destroyed = true; sequence++; busy = false;rowFitCleanup();if(youtubeDialog){youtubeDialog.close();youtubeDialog.remove();youtubeDialog=null;}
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
    const start = async () => {
      const root = scope.document.getElementById('daily-brief-preview');
      if (root && root.getAttribute('data-preview-initialized') !== 'true') {
        root.setAttribute('data-preview-initialized', 'true');
        const auburnAbort=new AbortController(),auburnTimer=scope.setTimeout(()=>auburnAbort.abort(),8000);
        const auburnPromise=scope.fetch('/api/biggy/pa/daily-brief/preview?auburn=1',{credentials:'same-origin',cache:'no-store',signal:auburnAbort.signal}).then(async response=>response.ok?response.json():{}).catch(()=>({})).finally(()=>scope.clearTimeout(auburnTimer));
        const inboxAbort=new AbortController(),inboxTimer=scope.setTimeout(()=>inboxAbort.abort(),8500);
        const inboxPromise=scope.fetch('/api/biggy/pa/daily-brief/preview?inbox=1',{credentials:'same-origin',cache:'no-store',signal:inboxAbort.signal}).then(async response=>response.ok?response.json():{}).catch(()=>({})).finally(()=>scope.clearTimeout(inboxTimer));
        let ownerBrowserCapture=null;
        const captureAbort=new AbortController(),captureTimer=scope.setTimeout(()=>captureAbort.abort(),4500);
        try {
          const response=await scope.fetch('/api/biggy/pa/daily-brief/preview?owner_captures=1',{credentials:'same-origin',cache:'no-store',signal:captureAbort.signal});
          if(response.ok){const value=await response.json();if(value?.schema==='pa.brief.owner-browser-captures.v1'&&value.profile==='biggy'&&value.authority==='owner-approved-capture-display-only-not-Core-receipt')ownerBrowserCapture=value;}
        } catch (_) { /* Optional captured supplement never blocks saved Brief or collection. */ } finally { scope.clearTimeout(captureTimer); }
        const youtubeAbort=new AbortController(),youtubeTimer=scope.setTimeout(()=>youtubeAbort.abort(),3000);
        const youtubePromise=scope.fetch('/api/biggy/pa/daily-brief/youtube/status',{credentials:'same-origin',cache:'no-store',signal:youtubeAbort.signal}).then(response=>response.ok?response.json():null).catch(()=>null).finally(()=>scope.clearTimeout(youtubeTimer));
        const app=createDailyBriefPreview(root, { csrfToken: root.getAttribute('data-csrf-token') ?? undefined,ownerBrowserCapture });app.init();scope.addEventListener('pagehide',()=>app.destroy(),{once:true});youtubePromise.then(value=>app.updateYouTubeConnection(value));inboxPromise.then(value=>app.updateInbox(value));auburnPromise.then(value=>app.updateAuburn(value));
      }
    };
    if (scope.document.readyState === 'loading') scope.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
})(typeof window === 'object' ? window : globalThis);

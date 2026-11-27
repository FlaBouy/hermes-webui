/* Owner-approved daily routine over existing Brief evidence. No storage or actions. */
(function(scope){
  'use strict';
  const clean=(v,n=500)=>typeof v==='string'?v.slice(0,n):'';
  const date=v=>typeof v==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(v)&&Number.isFinite(Date.parse(v+'T12:00:00Z'))&&new Date(v+'T12:00:00Z').toISOString().slice(0,10)===v;
  const nextDay=v=>date(v)?new Date(Date.parse(v+'T12:00:00Z')+86400000).toISOString().slice(0,10):null;
  const clock=v=>typeof v==='string'&&/T.*(?:Z|[+-]\d{2}:\d{2})$/.test(v)&&Number.isFinite(Date.parse(v));
  function evidence(list,now){
    const sources=Array.isArray(list)?list.slice(0,100):[];
    const usable=sources.filter(s=>['verified','stale'].includes(s.state)&&clock(s.observed_at)&&Date.parse(s.observed_at)<=now+30000);
    const complete=!!sources.length&&usable.length===sources.length&&sources.every(s=>s.state==='verified'&&s.coverage?.complete===true&&!s.gap&&!s.coverage?.gaps?.length&&now-Date.parse(s.observed_at)<=86400000);
    return {state:!usable.length?'Unavailable':complete?'Complete at recorded check':'Partial or stale',complete,
      clocks:usable.map(s=>clean(s.source,80)+' · '+s.observed_at),
      rows:usable.flatMap(source=>(Array.isArray(source.rows)?source.rows:[]).slice(0,100).filter(item=>item?.kind==='fact').map(item=>({source,item})))};
  }
  function midnight(day){
    if(!date(day))return NaN;const target=Date.parse(day+'T00:00:00Z');let guess=target;
    const fmt=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Chicago',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
    for(let i=0;i<3;i++){const p=Object.fromEntries(fmt.formatToParts(guess).map(x=>[x.type,x.value]));const local=Date.UTC(+p.year,+p.month-1,+p.day,+p.hour,+p.minute,+p.second);guess=target-(local-guess);}return guess;
  }
  function coversDay(source,day){return date(day)&&clock(source.coverage?.query_start)&&clock(source.coverage?.query_end)&&Date.parse(source.coverage.query_start)<=midnight(day)&&Date.parse(source.coverage.query_end)>=midnight(nextDay(day));}
  function build(presentation,projection,now=Date.now(),workers=null,inbox=null){
    const all=Object.values(presentation?.sections||{}).flatMap(s=>Array.isArray(s?.sources)?s.sources:[]);
    const source=name=>evidence(all.filter(s=>s?.source===name),now);
    const day=date(presentation?.local_date)?presentation.local_date:null,tomorrow=nextDay(day);
    const calendar=source('calendar'),planner=source('planner'),mail=source('mail'),projects=source('projects_gui');
    const events=calendar.rows.map(r=>({...r,record:projection.calendarRecord(r.item)})).filter(r=>r.record);
    const today=events.filter(r=>projection.calendarRecordOnDay(r.record,day));
    const next=events.filter(r=>projection.calendarRecordOnDay(r.record,tomorrow));
    const eventOrder=(a,b)=>(a.record.allDay?-Infinity:Date.parse(a.item.timing?.start_utc||a.item.timing?.start_local||a.item.timing?.start||''))-(b.record.allDay?-Infinity:Date.parse(b.item.timing?.start_utc||b.item.timing?.start_local||b.item.timing?.start||''))||a.record.title.localeCompare(b.record.title);today.sort(eventOrder);next.sort(eventOrder);
    const calendarComplete=which=>calendar.complete&&all.filter(s=>s?.source==='calendar').every(s=>coversDay(s,which));
    const tasks=planner.rows.filter(r=>!projection.quarantinedProofTask(r.item)).map(r=>({...r,record:projection.parseTaskDisplay(r.item)})).filter(r=>r.record.status&&r.record.title);
    const seen=new Set();const uniqueTasks=tasks.filter(r=>{const id=clean(r.item.source_id,250);if(!id||seen.has(id))return false;seen.add(id);return true;});
    const open=uniqueTasks.filter(r=>['open','waiting'].includes(r.record.status));
    const ranked=[...open].sort((a,b)=>{
      const rank=r=>(date(r.record.due)&&r.record.due<day?0:r.record.priority==='high'?1:r.record.due===day?2:r.record.status==='waiting'?3:4);
      return rank(a)-rank(b)||(a.record.due||'').localeCompare(b.record.due||'')||a.record.title.localeCompare(b.record.title);
    });
    const priorities=planner.complete?ranked.filter(r=>r.record.priority==='high'||date(r.record.due)&&r.record.due<=day||r.record.status==='waiting').slice(0,3):[];
    function conflicts(selected){const overlaps=[];
    for(let i=0;i<selected.length;i++)for(let j=i+1;j<selected.length;j++){
      const a=selected[i],b=selected[j],span=r=>{
        const t=r.item.timing;if(!t||t.kind!=='timed'||!(r.item.transparency==='opaque'||/transparency=opaque\b/.test(r.item.text||'')))return null;
        const s=t.start_utc||t.start_local||t.start,e=t.end_utc||t.end_local||t.end;
        return clock(s)&&clock(e)&&Date.parse(s)<Date.parse(e)?[Date.parse(s),Date.parse(e)]:null;
      };
      const x=span(a),y=span(b);if(x&&y&&x[0]<y[1]&&y[0]<x[1]&&overlaps.length<10)overlaps.push(a.record.title+' overlaps '+b.record.title);
    }
    return overlaps;}
    const overlaps=conflicts(today),tomorrowOverlaps=conflicts(next);
    const projectRows=projects.rows.map(r=>({...r,record:projection.parseProjectDisplay(r.item)})).filter(r=>r.record);
    const messages=mail.rows.flatMap(r=>{const id=/^mail:([a-f0-9]{1,64})$/.exec(r.item.source_id||'');const title=clean(r.item.subject||/^Recent mail subject: (.+?); issued /.exec(r.item.text||'')?.[1],240);return id&&title?[{...r,record:{title},href:'https://mail.google.com/mail/u/0/#inbox/'+id[1]}]:[];});
    let inboxReady=false;
    if(inbox?.schema==='pa.brief.inbox-display.v1'&&inbox.profile==='biggy'&&inbox.account==='flabouy@gmail.com'&&inbox.authority==='current-inbox-metadata-only-not-Core-receipt'&&inbox.complete===true&&clock(inbox.read_at)&&now-Date.parse(inbox.read_at)>=-30000&&now-Date.parse(inbox.read_at)<=120000&&Array.isArray(inbox.messages)&&inbox.messages.length<=500){
      inboxReady=true;messages.length=0;
      for(const item of inbox.messages){if(!/^[a-f0-9]{1,64}$/.test(item?.id||'')||typeof item.subject!=='string'||item.subject.length>1000)continue;messages.push({record:{title:(item.unread===true?'Unread · ':'')+(item.subject||'(no subject)')},href:'https://mail.google.com/mail/u/0/#inbox/'+item.id});}
    }

    const workerRows=[];const workerClocks=[];const workerUnavailable=[];let workersAvailable=false;
    if(workers?.schema==='pa.brief.worker-observation.v1'&&clock(workers.observed_at)&&now-Date.parse(workers.observed_at)>=-30000&&now-Date.parse(workers.observed_at)<=120000){
      for(const system of ['paperclip','temporal']){
        const packet=workers[system];if(!packet||packet.unavailable===true||!Array.isArray(packet.recent)){workerUnavailable.push(system+' unavailable');continue;}
        workersAvailable=true;workerClocks.push(system+' · '+(clock(packet.observed_at)?packet.observed_at:workers.observed_at));
        for(const r of packet.recent.slice(0,8)){
          if(!/^[A-Za-z0-9_-]{1,150}$/.test(r.task_id||'')||typeof r.execution!=='string')continue;
          workerRows.push({label:system+' · '+r.task_id+' · '+clean(r.title,160)+' · execution '+clean(r.execution,50),decision:r.pending_owner_decision===true,exception:['failed','error','blocked','escalated_incomplete'].includes(r.execution.toLowerCase())||r.attention==='attention'});
        }
      }
    }
    const decisions=[];
    if(overlaps.length)decisions.push('Review overlapping calendar items before committing to another appointment.');
    if(!calendar.complete)decisions.push('Calendar coverage is incomplete; verify it before scheduling.');
    if(!planner.complete)decisions.push('Task coverage is incomplete; review Planner before choosing priorities.');
    if(workerRows.some(r=>r.decision))decisions.push('Review the pending owner decision in the existing task pane.');
    return {day,tomorrow,calendar,calendarTodayComplete:calendarComplete(day),calendarTomorrowComplete:calendarComplete(tomorrow),planner,mail,projects,today,next,ranked,priorities,overlaps,tomorrowOverlaps,projectRows,messages,
      workerRows,workerClocks,workerUnavailable,workersAvailable,inboxReady,inboxClock:inboxReady?inbox.read_at:null,decisions,
      summary:`Brief for ${day||'an unknown date'}. ${today.length?today.length+' calendar items shown':calendarComplete(day)?'No calendar items at the recorded check':'Calendar unknown'}. ${open.length?open.length+' open or waiting tasks shown':planner.complete?'No open or waiting tasks at the recorded check':'Tasks unknown'}. ${priorities.length?priorities.length+' priority proposals':'No priority proposal'}. Nothing was changed.`};
  }
  const formatClock=value=>clock(value)?new Intl.DateTimeFormat('en-US',{timeZone:'America/Chicago',dateStyle:'medium',timeStyle:'short'}).format(new Date(value))+' CT':'time unavailable';
  const formatClockLine=value=>{const split=value.lastIndexOf(' · ');return split<0?value:value.slice(0,split)+' · '+formatClock(value.slice(split+3));};
  function mount(root,options){
    const doc=root.ownerDocument;let mode='morning',workers=null,inbox=options.inbox,controller=null,timer=null,destroyed=false;
    const node=(tag,text,cls)=>{const n=doc.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
    const lines=(parent,rows,empty)=>{if(!rows.length)parent.append(node('p',empty,'brief-muted'));else{const ul=node('ul',undefined,'brief-compact-list');for(const r of rows){const li=node('li');if(r?.href){const a=node('a',r.label||r.record.title);a.href=r.href;a.target='_blank';a.rel='noopener noreferrer';li.append(a);}else if(r&&typeof r==='object'&&r.item)li.append(options.itemLink(r.label||r.record.title,r.source,r.item));else li.textContent=String(r);ul.append(li);}parent.append(ul);}};
    const abort=()=>{controller?.abort();controller=null;if(timer)clearTimeout(timer);timer=null;};
    function render(){
      if(destroyed)return;const m=build(options.presentation,options.projection,options.now(),workers,inbox);root.replaceChildren();root.className='brief-daily-workflow brief-span-full';
      root.append(node('h3','Daily workflow'));const nav=node('div',undefined,'brief-workflow-controls');
      for(const [key,label] of [['morning','Morning brief'],['evening','End-of-day wrap-up']]){const b=node('button',label);b.type='button';b.setAttribute('aria-pressed',String(mode===key));b.onclick=()=>{mode=key;render();};nav.append(b);}root.append(nav);
      const summary=node('p',m.summary);summary.setAttribute('data-brief-workflow-summary','1');root.append(summary);
      const sections=node('div',undefined,'brief-workflow-sections');root.append(sections);
      const section=(key,title,source)=>{const s=node('section',undefined,'brief-workflow-section');s.dataset.workflowSection=key;s.append(node('h4',title));if(source){s.title=source.clocks.join('; ');s.append(node('p',source.state+' · '+(source.clocks.map(formatClockLine).join('; ')||'check time unavailable'),'brief-muted'));}sections.append(s);return s;};
      const selectedDayComplete=mode==='morning'?m.calendarTodayComplete:m.calendarTomorrowComplete;
      const cal=section('calendar',mode==='morning'?'1. Calendar and conflicts':'1. Tomorrow and calendar carry-forward',{...m.calendar,state:m.calendar.state==='Unavailable'?'Unavailable':selectedDayComplete?'Complete at recorded check':'Partial or day coverage unknown'});
      lines(cal,(mode==='morning'?m.today:m.next).map(r=>({...r,label:r.record.title+' · '+r.record.timeLabel})),(mode==='morning'?m.calendarTodayComplete:m.calendarTomorrowComplete)?'No items returned in the recorded window for this day.':'Calendar for this day is unknown or partial.');
      lines(cal,mode==='morning'?m.overlaps:m.tomorrowOverlaps,'No overlap established from the timed busy items shown; this is not an open-time check.');
      cal.append(node('p','Calendar coverage and hidden/private overlays may limit this view. Open time is not verified.','brief-muted'));
      const tasks=section('tasks',mode==='morning'?'2. Priority, due and waiting tasks':'2. Completed and unresolved work',m.planner);
      lines(tasks,m.ranked.slice(0,8).map(r=>({...r,label:r.record.title+' · '+r.record.status+' · '+r.record.priority+' · due '+r.record.due})),m.planner.complete?'No open or waiting tasks in this recorded source.':'Open tasks are unknown.');
      if(mode==='evening'){
        const done=m.planner.rows.filter(r=>r.item.status==='done').map(r=>({...r,record:options.projection.parseTaskDisplay(r.item)}));
        lines(tasks,done,'Completed-work coverage is not supplied by the current open-task source.');
        tasks.append(node('p','Carry-forward proposal: review unresolved items and choose any new date in Planner. No dates were moved.','brief-muted'));
      }
      const mail=section('mail',mode==='morning'?'3. Mail needing review':'3. Mail and unsent drafts',m.mail);
      lines(mail,m.messages.slice(0,5).map(r=>({...r,label:'Review: '+r.record.title})),m.mail.complete?'No recent message notices in this recorded source.':'Mail attention is unknown.');
      if(m.inboxClock)mail.append(node('p','FlaBouy Inbox checked '+formatClock(m.inboxClock),'brief-muted'));
      mail.append(node('p','Attention and reply need are unclassified; review these messages. Draft inventory is unavailable here; review saved drafts in Mail. Nothing was sent.','brief-muted'));
      const project=section('projects','4. Project Review progress and open items',m.projects);
      lines(project,m.projectRows.map(r=>({...r,label:r.record.name+' · '+r.record.open+' linked open, '+r.record.waiting+' waiting, '+r.record.done+' done'})),'No qualified saved project rows available.');
      project.append(node('p','Review progress and milestones unavailable.','brief-muted'));
      const worker=section('workers','5. Worker outcomes and exceptions');
      worker.append(node('p',m.workerClocks.map(formatClockLine).join('; ')||'No fresh worker observation requested.','brief-muted'));
      lines(worker,m.workerRows.map(r=>r.label+(r.decision?' · owner decision pending':'')),m.workersAvailable?'No visible rows in the bounded queue sample.':'Worker status is unavailable or not checked.');
      if(m.workerUnavailable.length)worker.append(node('p',m.workerUnavailable.join('; '),'brief-muted'));
      worker.append(node('p','Queue samples and execution states do not verify deliverables or complete task coverage. Use the existing task panes for evidence.','brief-muted'));
      const check=node('button',controller?'Checking worker queues…':'Check worker queues');check.type='button';check.disabled=!!controller;
      check.onclick=async()=>{if(controller||destroyed)return;const own=new AbortController();controller=own;timer=setTimeout(()=>own.abort(),8000);render();try{const value=await options.loadWorkers(own.signal);if(!destroyed&&controller===own)workers=value;}catch(_){if(!destroyed&&controller===own)workers=null;}finally{if(controller===own){abort();render();}}};worker.append(check);
      const priorities=section('priorities','Proposed top three and decisions');
      lines(priorities,m.priorities.map(r=>({...r,label:'Proposed: '+(r.record.status==='waiting'?'Follow up — ':'')+r.record.title})),'No priority ranking proposed from the available complete evidence. Choose priorities in Planner.');
      lines(priorities,m.decisions,'No decision identified from the evidence shown; unavailable sources may contain more.');
      const capture=section('capture','During the day');capture.append(node('p','Capture a private note or task with the existing controls. Review dates and links before saving; no capture or recap is saved by opening this Brief.'));
      for(const [kind,label] of [['planner','Open Planner to capture a task'],['notes','Open Notes to capture a private note']]){const b=node('button',label);b.type='button';b.onclick=()=>{if(!options.navigate(kind))capture.append(node('p','Open '+(kind==='notes'?'Notes':'Planner')+' from the existing Workspace controls; this view could not confirm the navigation.','brief-muted'));};capture.append(b);}
    }
    render();return {updateInbox(value){inbox=value;render();},destroy(){destroyed=true;abort();root.replaceChildren();}};
  }
  const api={build,mount};if(typeof module==='object'&&module.exports)module.exports=api;else scope.BiggyBriefWorkflow=api;
})(typeof window==='object'?window:globalThis);

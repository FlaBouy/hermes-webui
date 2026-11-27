import {keyOf,sourceSummary,qualifySource} from '/static/briefing-model.js?v=briefing-poc-v1';
import {mountDailyGoal} from '/static/daily-goal.js?v=planner-goal-morning-20261104';
import {mountDailyWork} from '/static/daily-work.js?v=planner-dispositions-20261028';
const PATHS=new Set(['/biggy-workspace','/biggy-workspace/','/biggy-workspace/index.html']);
if(PATHS.has(location.pathname)&&document.querySelectorAll('#tb-comms').length===1&&document.querySelectorAll('#app').length===1&&document.getElementById('app').dataset.biggyPlannerMounted!=='true')mountBriefing();
function mountBriefing(){
 const names={workspace_task:'Tasks',office_planner:'Office tasks',biggy_note:'Notes',project_review:'Project Reviews',calendar_event:'Calendar',mail_message:'Email',feed_item:'Blogs & feeds'};
 const badges={workspace_task:'Workspace task',office_planner:'Office task',biggy_note:'Note',project_review:'Project Review',calendar_event:'Calendar',mail_message:'Email',feed_item:'Feed'};
 const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
 const button=(text,fn)=>{const n=el('button',text);n.type='button';n.onclick=async()=>{try{return await fn();}catch(error){notice.textContent=error.message;}};return n;};
 const modelKey=ref=>keyOf({type:ref.namespace,account_id:ref.account_id,id:ref.id});
 const reference=row=>({namespace:row.type,account_id:row.account_id,id:row.id,observed_revision:row.revision});
 let columns=[],items=new Map(),history=[],historyMore=false,busy=false,pending=null,showDeferred=false,showHandled=false,selectedFocus=null,bindingId=null,storageError=false,sourceGeneration=0,loadGeneration=0,pendingBinding=null,expandedSources=new Set(),resolvedRows=new Map(),selectionGeneration=0;
 const verifiedPending=new WeakSet();
 const original=document.getElementById('app');
 original.__biggyWorkspaceBriefingSafety=()=>({busy:busy&&!!pending,pending:!!pending});
 const style=el('link');style.rel='stylesheet';style.href='/static/biggy-planner-briefing.css?v=planner-controls-20261028';document.head.append(style);
 const shell=el('main',undefined,'biggy-briefing');shell.id='biggy-planner-briefing';
 const header=el('header'),intro=el('div'),nav=el('nav');intro.append(el('h1','Planner'),el('p','Your work and incoming information, ready for decisions.'));
 const refreshButton=button('Refresh sources',load);header.append(intro,nav);
 const notice=el('p','Loading sources…');notice.setAttribute('role','status');
 const scheduleStatus=el('p','Workspace is preparing. You can return to Briefing while it loads.','biggy-schedule-status');scheduleStatus.hidden=true;
 const decisions=el('details',undefined,'briefing-decisions'),decisionTitle=el('summary','Decisions'),decisionIntro=el('p','Curation is shared across your screens. Marking handled or deferring here leaves the source unchanged.');decisions.open=true;
 const decisionRows=el('div',undefined,'briefing-decision-grid');decisions.append(decisionTitle,decisionIntro,decisionRows);
 const filters=el('div',undefined,'briefing-controls'),deferredButton=button('Show deferred',()=>{showDeferred=!showDeferred;render();}),handledButton=button('Show handled',()=>{showHandled=!showHandled;render();});filters.append(deferredButton,handledButton);
 const root=el('section',undefined,'briefing-columns');root.setAttribute('aria-label','Source briefing');
 const audit=el('details',undefined,'briefing-audit'),auditTitle=el('summary','Decision history'),auditRows=el('div');audit.append(auditTitle,auditRows);
 const recovery=el('div',undefined,'briefing-recovery');
 shell.append(header,notice,recovery,decisions,filters,root,audit);
 const sourceDialog=el('dialog',undefined,'briefing-source-dialog'),sourceHead=el('header'),sourceTitle=el('h2','Source record'),sourceClose=button('Close',()=>sourceDialog.close()),sourceBody=el('div');sourceHead.append(sourceTitle,sourceClose);sourceDialog.append(sourceHead,sourceBody);document.body.append(sourceDialog);
 sourceDialog.addEventListener('keydown',e=>{if(e.key==='Escape')e.stopPropagation();});sourceDialog.addEventListener('close',()=>{sourceGeneration++;selectedFocus?.focus({preventScroll:true});});
 // Step 1 attaches to qualified original nodes. Their private native handlers remain intact.
 const planner=document.querySelector('.planner-body'),left=document.querySelector('.left-rail'),inbox=document.querySelector('.inbox-rail'),taskList=document.getElementById('inbox-list'),mini=document.getElementById('mini-cal'),calendar=document.getElementById('time-canvas');
 const attached=!!(planner&&left&&inbox&&taskList&&mini&&calendar&&mini.parentElement===left&&inbox.parentElement===left&&calendar.parentElement===planner&&document.querySelectorAll('.planner-body').length===1&&document.querySelectorAll('#inbox-list').length===1&&document.querySelectorAll('#mini-cal').length===1&&document.querySelectorAll('#time-canvas').length===1);
 if(attached)original.dataset.biggyPlannerMounted='true';
 let taskObserver=null,taskPassQueued=false;const nativeTaskIds=new Set(),taskDecorations=new WeakMap();
 const taskStatus=el('p',undefined,'briefing-coverage'),sourceOnly=el('details',undefined,'workspace-source-tasks'),sourceOnlyTitle=el('summary','Additional source tasks'),sourceOnlyRows=el('div');sourceOnly.append(sourceOnlyTitle,el('p','Source-only entries use Open source and briefing actions. Original task filters, native review and drag apply to the captured list above.','briefing-coverage'),sourceOnlyRows);
 const notesPane=el('section',undefined,'workspace-notes-decisions'),notesColumn=el('section',undefined,'workspace-notes-column'),workspaceRefresh=refreshButton;
 if(attached){
  left.insertBefore(mini,inbox);
  const calendars=document.getElementById('calendars-section');if(calendars?.parentElement===left&&document.querySelectorAll('#calendars-section').length===1)left.insertBefore(calendars,inbox);
  const taskHeading=inbox.querySelector('h2');if(taskHeading)taskHeading.textContent='Tasks';
  const taskHint=inbox.querySelector(':scope > p.meta');if(taskHint)taskHint.hidden=true;
  const center=el('div',undefined,'workspace-center-stack');calendar.before(center);center.append(calendar,notesPane);
  notesPane.setAttribute('aria-label','Notes and Decisions');notesPane.append(el('h2','Notes & Decisions'),nav,workspaceRefresh,notice,recovery,filters,notesColumn,decisions,audit);
  inbox.append(taskStatus,sourceOnly);
  taskObserver=new MutationObserver(()=>{if(taskPassQueued)return;taskPassQueued=true;queueMicrotask(()=>{taskPassQueued=false;decorateTasks();});});
  taskObserver.observe(taskList,{childList:true});
 }
 // Preserve every original right-rail anchor for native private renderers, while replacing its visible panes.
 const nativeRight=document.querySelector('.right-rail'),rightSources=new Map();
 if(attached&&nativeRight?.parentElement===planner&&document.querySelectorAll('.right-rail').length===1){
  const retained=el('div',undefined,'workspace-retained-right');retained.hidden=true;retained.inert=true;retained.setAttribute('aria-hidden','true');
  for(const child of [...nativeRight.children])retained.append(child);nativeRight.append(retained);
  for(const [id,title] of [['office_planner','Office Tasks'],['mail_message','Email'],['feed_item','Blogs & Feeds']]){const pane=el('section',undefined,'workspace-source-pane');pane.setAttribute('aria-label',title);nativeRight.append(pane);rightSources.set(id,{pane,title});}
 }
 // A native read-only snapshot plus a trusted selection gesture qualify presentation only.
 // Background native refreshes may update the live card, but never open this dialog.
 const selectedCard=document.getElementById('selected-card'),selectedHome=selectedCard?.parentElement;
 if(rightSources.size&&selectedCard&&selectedHome?.closest('.workspace-retained-right')){
  const detailDialog=el('dialog',undefined,'workspace-selection-dialog'),detailHeader=el('header'),detailTitle=el('h2','Selected item'),detailBody=el('div');
  const detailClose=button('Close',()=>detailDialog.close());detailHeader.append(detailTitle,detailClose);detailDialog.append(detailHeader,detailBody);document.body.append(detailDialog);
  let selectionSerial=0,gestureSerial=0,detailTrigger=null,detailFallback=null,suppressDetailFocus=false;
  const selectionSnapshot=()=>{try{return window.BiggyWorkspaceSelection?.get?.()||null;}catch{return null;}};
  const detailObserver=new MutationObserver(()=>{
   selectionSerial++;
   if(detailDialog.open&&selectionSnapshot()?.kind==='workspace_task'){suppressDetailFocus=true;detailDialog.close();}
  });detailObserver.observe(selectedCard,{childList:true});
  detailDialog.addEventListener('keydown',event=>{if(event.key==='Escape')event.stopPropagation();});
  detailDialog.addEventListener('close',()=>{
   gestureSerial++;if(selectedCard.parentElement===detailBody)selectedHome.append(selectedCard);
   const trigger=detailTrigger?.isConnected?detailTrigger:detailFallback;detailTrigger=null;detailFallback=null;
   if(!suppressDetailFocus&&trigger?.isConnected)trigger.focus({preventScroll:true});suppressDetailFocus=false;
  });
  // Native Workspace focus retains its own original-parent closure. If it took the card
  // from this dialog before its observer ran, restore home when that native modal closes.
  const returnedCardObserver=new MutationObserver(()=>{if(!detailDialog.open&&selectedCard.parentElement===detailBody)selectedHome.append(selectedCard);});returnedCardObserver.observe(detailBody,{childList:true});
  const nativeSelectionGesture=event=>{
   if(event.isTrusted!==true||(event.type==='keydown'&&!['Enter',' '].includes(event.key)))return;
   const trigger=event.target?.closest?.('.cal-chip,.cal-block,.month-item.cal-item,#office-planner-list > li');
   if(!trigger||!original.contains(trigger)||trigger.closest('.workspace-retained-right')&&!trigger.closest('#office-planner-list'))return;
   const expected=trigger.closest('#office-planner-list')?['office_task']:['calendar_event','layer_game'];
   const before=selectionSerial,ticket=++gestureSerial,fallback=document.getElementById('nav-today')||trigger;
   setTimeout(()=>{
    const snapshot=selectionSnapshot();
    if(ticket!==gestureSerial||selectionSerial===before||!snapshot||!expected.includes(snapshot.kind)||!selectedCard.isConnected||selectedCard.parentElement!==selectedHome&&!detailDialog.open)return;
    detailTitle.textContent=snapshot.summary||snapshot.title||(snapshot.kind==='layer_game'?'Game details':'Selected item');
    if(!detailDialog.open){detailTrigger=trigger;detailFallback=fallback;detailBody.append(selectedCard);detailDialog.showModal();detailClose.focus({preventScroll:true});}
   },0);
  };
  original.addEventListener('click',nativeSelectionGesture,true);original.addEventListener('keydown',nativeSelectionGesture,true);
 }
 const workspaceMailTools=el('div',undefined,'workspace-mail-tools');let workspaceMailMounted=false;
 if(attached)import('/static/biggy-pa-mail.js?v=email-subscriptions-v2').then(module=>{if(!workspaceMailMounted){module.mountWorkspaceMail(workspaceMailTools);workspaceMailMounted=true;}}).catch(()=>{workspaceMailTools.textContent='Email tools are unavailable. Refresh Workspace to try again.';});
 function renderRightSource(column,target,rows){
  target.pane.replaceChildren(el('h2',target.title));if(column.id==='mail_message')target.pane.append(workspaceMailTools);
  const message=column.state==='loading'?'Checking…':column.state==='unavailable'?(column.id==='feed_item'?'Not connected.':'Unavailable. Use Refresh sources to try again.'):!column.rows.length?'No current items.':column.state==='partial'?'Some items may be unavailable.':'';
  if(message)target.pane.append(el('p',message,'workspace-source-status'));
  if(column.rows.length&&!rows.length&&column.state!=='unavailable')target.pane.append(el('p','No items match the current filters.','workspace-source-status'));
  if(column.total>rows.length)target.pane.append(el('p','Showing '+rows.length+' of '+column.total+' items.','workspace-source-status'));
  for(const row of rows){const entry=card(row);for(const control of entry.querySelectorAll('button')){const labels={'Briefing priority':'Priority','Defer in briefing':'Defer','Reopen briefing':'Reopen'};if(labels[control.textContent])control.textContent=labels[control.textContent];}target.pane.append(entry);}
 }
 // Preserve the native Ask element and handler; Daily lives only in the existing secondary toolbar.
 const ask=document.getElementById('ai-command-btn'),secondaryToolbar=document.getElementById('action-toolbar');
 if(attached&&ask&&document.querySelectorAll('#ai-command-btn').length===1){ask.textContent='Ask Biggy';const searchLabel=document.querySelector('label[for="command-input"]');if(searchLabel)searchLabel.textContent='Search tasks or ask Biggy';}
 if(attached&&secondaryToolbar&&document.querySelectorAll('#action-toolbar').length===1&&!document.getElementById('workspace-daily-open')){
  const dailyDialog=el('dialog',undefined,'workspace-daily-paper'),dailyToolbar=el('div',undefined,'daily-paper-toolbar'),paper=el('div',undefined,'daily-paper-sheet');
  dailyDialog.id='workspace-daily-dialog';dailyDialog.setAttribute('aria-labelledby','workspace-daily-title');
  const dailyClose=button('Close',()=>dailyDialog.close()),dailyButton=button('Daily',()=>{dailyDialog.showModal();dailyButton.setAttribute('aria-expanded','true');dailyClose.focus({preventScroll:true});void loadDaily();void loadOffice();});
  dailyButton.id='workspace-daily-open';dailyButton.className='secondary tb-direct workspace-daily-trigger';dailyButton.setAttribute('aria-controls',dailyDialog.id);dailyButton.setAttribute('aria-expanded','false');dailyToolbar.append(dailyClose);
  const titleRow=el('header',undefined,'daily-paper-title-row'),title=el('h1','DAILY PLANNER'),sun=el('span',undefined,'daily-paper-sun');title.id='workspace-daily-title';sun.setAttribute('aria-hidden','true');titleRow.append(title,sun);
  const dateRow=el('div',undefined,'daily-paper-date-row'),date=el('div',undefined,'daily-paper-date'),week=el('div',undefined,'daily-paper-week');const dailyDate=el('input');dailyDate.type='date';dailyDate.setAttribute('aria-label','Daily date');const localDate=day=>day.getFullYear()+'-'+String(day.getMonth()+1).padStart(2,'0')+'-'+String(day.getDate()).padStart(2,'0');dailyDate.value=localDate(new Date());date.append(el('span','DATE :'),dailyDate);week.setAttribute('aria-label','Days of the week');
  for(const [letter,name] of [['S','Sunday'],['M','Monday'],['T','Tuesday'],['W','Wednesday'],['T','Thursday'],['F','Friday'],['S','Saturday']]){const day=el('span',letter);day.setAttribute('aria-label',name);week.append(day);}dateRow.append(date,week);
  const body=el('div',undefined,'daily-paper-columns'),schedule=el('section',undefined,'daily-paper-schedule'),side=el('div',undefined,'daily-paper-side'),hours=el('div',undefined,'daily-paper-hours');schedule.append(el('h2',"TODAY’S SCHEDULE"),hours);
  const hourSlots=[];const hourLabel=hour=>String(hour%12||12),period=hour=>hour<12?'AM':'PM';
  for(let hour=6;hour<21;hour++){const line=el('div',undefined,'daily-paper-hour'),label=hourLabel(hour)+(period(hour)!==period(hour+1)?' '+period(hour):'')+'–'+hourLabel(hour+1)+' '+period(hour+1);const blank=el('div',undefined,'daily-paper-hour-blank');line.append(el('span',label,'daily-paper-hour-label'),blank);hours.append(line);hourSlots.push({hour,line,blank});}
  const priorities=el('section',undefined,'daily-paper-priorities'),goal=el('section',undefined,'daily-paper-goal');goal.append(el('h2',"TODAY’S GOAL"),el('div',undefined,'daily-paper-goal-box'));side.append(priorities,goal);body.append(schedule,side);
  const notes=el('section',undefined,'daily-paper-notes'),noteInput=el('textarea',undefined,'daily-paper-notes-box');noteInput.rows=4;noteInput.setAttribute('aria-label','New Note');noteInput.addEventListener('keydown',event=>{if(event.key!=='Escape')event.stopPropagation();});notes.append(el('h2','NOTES'),noteInput);paper.append(titleRow,dateRow,body,notes);dailyDialog.append(dailyToolbar,paper);document.body.append(dailyDialog);secondaryToolbar.append(dailyButton);
  const goalBox=goal.querySelector('.daily-paper-goal-box');goalBox.style.overflow='auto';
  mountDailyGoal({box:goalBox,section:goal,dateInput:dailyDate,dialog:dailyDialog});
  mountDailyWork({paper,dialog:dailyDialog,dateInput:dailyDate});
  const dailyStatus=el('p',undefined,'daily-paper-status'),allDayBand=el('div',undefined,'daily-paper-event-band'),outsideBand=el('div',undefined,'daily-paper-event-band');dailyStatus.setAttribute('role','status');dateRow.after(dailyStatus);hours.before(allDayBand);hours.after(outsideBand);
  let dailyContext=null,dailyReadGeneration=0,draft=null,operation=null,draftKey=null,draftStorageError=false,appointmentBusy=false;
  const entry=el('section',undefined,'daily-appointment-entry');entry.hidden=true;const entryTitle=el('h2','NEW APPOINTMENT'),entryStatus=el('p'),entryForm=el('form'),entryFields=el('fieldset'),fields={};entryStatus.setAttribute('role','status');entryFields.append(el('legend','Appointment details'));
  for(const [name,text,type,max] of [['summary','Title','text',500],['date','Date','date',10],['start_time','Start time','time',5],['end_date','End date','date',10],['end_time','End time','time',5],['location','Location','text',1000],['description','Notes','textarea',10000]]){const label=el('label',text),input=el(type==='textarea'?'textarea':'input');if(type!=='textarea')input.type=type;else input.rows=4;input.maxLength=max;input.required=!['location','description'].includes(name);input.setAttribute('aria-label',text);label.append(input);entryFields.append(label);fields[name]=input;input.addEventListener('keydown',event=>{if(event.key!=='Escape')event.stopPropagation();});input.addEventListener('input',()=>{if(operation&&['pending','uncertain'].includes(operation.state))return;draft=readDraft();persistDraft();});}
  const recurrenceLabel=el('label','Repeats'),recurrence=el('select'),recurrenceHelp=el('p','Monthly repeats on this day of the month; months without that date are skipped.');recurrence.setAttribute('aria-label','Repeats');for(const [value,text]of [['none','Does not repeat'],['daily','Daily'],['weekly','Weekly'],['monthly','Monthly']]){const option=el('option',text);option.value=value;recurrence.append(option);}recurrence.value='none';fields.recurrence=recurrence;recurrenceLabel.append(recurrence);entryFields.append(recurrenceLabel,recurrenceHelp);const retainRecurrence=()=>{if(operation&&['pending','uncertain'].includes(operation.state))return;draft=readDraft();persistDraft();};recurrence.addEventListener('input',retainRecurrence);recurrence.addEventListener('change',retainRecurrence);recurrence.addEventListener('keydown',event=>{if(event.key!=='Escape')event.stopPropagation();});
  const visualLabel=el('label','Workspace color (optional)'),visualEnable=el('input'),visualColor=el('input');visualEnable.type='checkbox';visualColor.type='color';visualColor.value='#34d399';visualColor.setAttribute('aria-label','Appointment Workspace color');visualLabel.prepend(visualEnable);visualLabel.append(visualColor);entryFields.append(visualLabel);
  const retryColor=button('Retry color only',saveAppointmentColor);retryColor.hidden=true;
  const destinationLabel=el('p','Calendar: Scheduled Chaos','daily-appointment-destination'),entryZone=el('p'),saveAppointment=el('button','Save appointment');saveAppointment.type='submit';const checkAppointment=button('Check saved result',()=>submitAppointment('check')),retryAppointment=button('Retry same appointment',()=>submitAppointment('retry')),back=button('Back to planner',()=>{entry.hidden=true;paper.hidden=false;noteInput.focus({preventScroll:true});}),discard=button('Discard draft',()=>{if(operation&&['pending','uncertain'].includes(operation.state))return;draft=null;operation=null;if(draftKey)sessionStorage.removeItem(draftKey);entry.hidden=true;paper.hidden=false;});
  entry.__biggyWorkspaceEntrySafety=()=>({dirty:!!draft&&operation?.state!=='saved',pending:appointmentBusy||!!operation&&['pending','uncertain'].includes(operation.state)});
  entryForm.append(entryFields,destinationLabel,entryZone,saveAppointment);entry.append(entryTitle,entryStatus,entryForm,checkAppointment,retryAppointment,retryColor,back,discard);dailyDialog.append(entry);
  const newAppointment=button('New appointment',()=>openAppointment(9)),refreshDaily=button('Refresh',()=>{void loadDaily();void loadOffice();});dailyToolbar.insertBefore(newAppointment,dailyClose);dailyToolbar.insertBefore(refreshDaily,dailyClose);
  function readDraft(){return {...Object.fromEntries(Object.entries(fields).map(([key,input])=>[key,input.value])),timezone:dailyContext?.timezone||'',visual:{color:visualEnable.checked?visualColor.value:null}};}
  function retainVisualDraft(){if(appointmentBusy||operation)return;draft=readDraft();persistDraft();}for(const control of [visualEnable,visualColor])for(const type of ['input','change'])control.addEventListener(type,retainVisualDraft);
  function persistDraft(){if(!draftKey)return false;try{sessionStorage.setItem(draftKey,JSON.stringify({schema:'biggy.daily.draft.v1',draft,operation}));draftStorageError=false;return true;}catch{draftStorageError=true;entryStatus.textContent='This screen could not retain the Save identity. Nothing new was sent.';updateEntry();return false;}}
  function restoreDraft(packet){const key='biggy.daily.appointment.v1:'+packet.binding_id+':'+packet.account_id;if(key===draftKey)return;draftKey=key;draft=null;operation=null;draftStorageError=false;try{const raw=sessionStorage.getItem(key);if(raw){if(raw.length>32768)throw Error('size');const value=JSON.parse(raw);if(value.schema!=='biggy.daily.draft.v1'||value.operation&&(!['pending','uncertain','saved'].includes(value.operation.state)||value.operation.request?.expected?.binding_id!==packet.binding_id||value.operation.request?.expected?.account_id!==packet.account_id))throw Error('identity');draft=value.draft;operation=value.operation;if(operation?.state==='pending')operation.state='uncertain';}}catch{draftStorageError=true;entryStatus.textContent='The retained appointment status could not be read. Save is paused.';}updateEntry();}
  function updateEntry(){retryColor.hidden=operation?.state!=='saved'||!operation.visual?.color||operation.visualState==='saved';retryColor.disabled=appointmentBusy;const locked=!!operation&&['pending','uncertain'].includes(operation.state);entryFields.disabled=locked||operation?.state==='saved'||appointmentBusy;saveAppointment.disabled=appointmentBusy||locked||draftStorageError||operation?.state==='saved'||!dailyContext?.destination?.available||dailyContext?.coverage?.complete!==true;checkAppointment.hidden=!locked;checkAppointment.disabled=appointmentBusy;retryAppointment.hidden=!locked||operation?.retryAllowed!==true;retryAppointment.disabled=appointmentBusy;discard.disabled=locked||draftStorageError||appointmentBusy;newAppointment.disabled=appointmentBusy;newAppointment.textContent=locked?'Appointment status':operation?.state==='saved'&&operation.visual?.color&&operation.visualState!=='saved'?'Color status':'New appointment';dailyDate.disabled=appointmentBusy||officeBusy;refreshDaily.disabled=appointmentBusy||officeBusy;}
  function openAppointment(hour){if(appointmentBusy||officeBusy)return;officeEntry.hidden=true;const colorPending=operation?.state==='saved'&&operation.visual?.color&&operation.visualState!=='saved';const retained=operation&&(['pending','uncertain'].includes(operation.state)||colorPending);if(!dailyContext&&!retained){dailyStatus.textContent='Check the calendars before creating an appointment.';return;}if(retained&&!draft)draft={...operation.request.appointment};const resuming=draft&&(operation?.state!=='saved'||colorPending)&&([draft.summary,draft.location,draft.description].some(value=>String(value||'').trim())||draft.recurrence&&draft.recurrence!=='none'||draft.visual?.color);if(!resuming&&!operation){draft=null;}if(!draft||operation?.state==='saved'&&!colorPending){draft={summary:'',date:dailyDate.value,start_time:String(hour).padStart(2,'0')+':00',end_date:dailyDate.value,end_time:String(hour+1).padStart(2,'0')+':00',location:'',description:'',recurrence:'none',timezone:dailyContext.timezone};operation=null;}visualEnable.checked=!!draft.visual?.color;visualColor.value=draft.visual?.color||'#34d399';for(const [key,input]of Object.entries(fields))input.value=draft[key]||(key==='recurrence'?'none':'');entryZone.textContent='Times use '+(draft.timezone||dailyContext?.timezone||'the retained appointment timezone');entryStatus.textContent=colorPending?'Appointment saved; color not saved. Use Retry color only.':operation?.state==='uncertain'?'Save status is uncertain. Check the saved result; nothing will be resent.':'Unsaved appointment'+(resuming?' — resuming '+draft.date+' at '+draft.start_time+'. Discard this draft to start another appointment.':'');paper.hidden=true;entry.hidden=false;persistDraft();updateEntry();fields.summary.focus({preventScroll:true});}
  function clearSchedule(){allDayBand.replaceChildren();outsideBand.replaceChildren();for(const slot of hourSlots)slot.blank.replaceChildren();}
  function renderDaily(packet){clearSchedule();const overlay=window.BiggyCalendarOverlay,rangeStart=new Date(packet.range.start),rangeEnd=new Date(packet.range.end),byId=new Map(packet.calendar_sources.map(source=>[source.id,source]));const normalized=packet.events.map(row=>overlay.normalizeEvent(row,byId.get(row.calendar_id))).filter(Boolean);const events=overlay.mergeEvents([normalized],packet.calendar_ids).filter(event=>event.start<rangeEnd&&event.end>rangeStart&&event.status!=='cancelled');
   const dayStart=new Date(packet.date+'T00:00:00'),shownStart=new Date(packet.date+'T06:00:00'),shownEnd=new Date(packet.date+'T21:00:00');for(const event of events){const item=el('p',event.allDay?event.summary:event.start.toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'})+' '+event.summary,'daily-paper-event');window.BiggyCalendarColors?.decorate(item,event,packet);if(event.allDay){allDayBand.append(item);continue;}if(event.start<shownStart||event.end>shownEnd)outsideBand.append(window.BiggyCalendarColors?.decorate(el('p',item.textContent,'daily-paper-event'),event,packet)||el('p',item.textContent,'daily-paper-event'));for(const slot of hourSlots){const start=new Date(packet.date+'T'+String(slot.hour).padStart(2,'0')+':00:00'),end=new Date(packet.date+'T'+String(slot.hour+1).padStart(2,'0')+':00:00');if(event.start<end&&event.end>start)slot.blank.append(window.BiggyCalendarColors?.decorate(el('p',item.textContent,'daily-paper-event'),event,packet)||el('p',item.textContent,'daily-paper-event'));}}
   if(allDayBand.children.length)allDayBand.prepend(el('h3','All day'));if(outsideBand.children.length)outsideBand.prepend(el('h3','Outside 6 AM–9 PM'));
   const complete=packet.coverage?.complete===true;for(const slot of hourSlots)if(!slot.blank.children.length&&complete&&packet.calendar_ids.length){slot.blank.append(button('Add appointment',()=>openAppointment(slot.hour)));}
   dailyStatus.textContent=packet.calendar_ids.length?(complete?'Checked '+new Date(packet.checked_at).toLocaleTimeString()+'. Times use '+packet.timezone+'. Calendar data may be cached for up to 30 seconds.':'Some calendars could not be checked. Empty hours are not confirmed available.'):'No calendars are selected.';for(let i=0;i<week.children.length;i++)week.children[i].classList.toggle('daily-paper-day-active',i===new Date(packet.date+'T12:00:00').getDay());updateEntry();
  }
  function qualifyDaily(packet,ids,day,zone,first=null){
   const start=new Date(day+'T00:00:00'),end=new Date(start);end.setDate(end.getDate()+1);
   if(packet?.schema!=='biggy.daily.calendar.v1'||!packet.binding_id||!packet.account_id||!packet.generation||packet.date!==day||packet.timezone!==zone||JSON.stringify(packet.calendar_ids)!==JSON.stringify(ids)||!Array.isArray(packet.calendar_sources)||!Array.isArray(packet.events)||typeof packet.coverage?.complete!=='boolean'||JSON.stringify(packet.coverage.requested)!==JSON.stringify(ids)||Date.parse(packet.range?.start)!==+start||Date.parse(packet.range?.end)!==+end||first&&(packet.binding_id!==first.binding_id||packet.account_id!==first.account_id||packet.generation!==first.generation))throw Error('Calendar account, choices or date changed. Refresh before continuing.');
   const known=new Set(packet.calendar_sources.map(source=>source.id));if(ids.some(id=>!known.has(id))||packet.events.some(event=>!ids.includes(event.calendar_id)))throw Error('Calendar source choices could not be qualified.');return packet;
  }
  async function loadDaily(){if(appointmentBusy)return false;const generation=++dailyReadGeneration,day=dailyDate.value;dailyContext=null;dailyStatus.textContent='Checking calendars…';clearSchedule();updateEntry();try{const zone=Intl.DateTimeFormat().resolvedOptions().timeZone;if(!zone)throw Error('A display timezone is required.');const query=ids=>'sources?'+new URLSearchParams({namespace:'calendar_event',daily_date:day,timezone:zone,calendar_ids:JSON.stringify(ids)});const first=qualifyDaily(await request(query([])),[],day,zone);if(generation!==dailyReadGeneration)return false;const overlay=window.BiggyCalendarOverlay;if(!overlay)throw Error('Calendar choices are unavailable. Refresh Workspace before continuing.');const ids=overlay.resolveSelection(overlay.readSelection(window.localStorage),first.calendar_sources);const packet=ids.length?qualifyDaily(await request(query(ids)),ids,day,zone,first):first;if(generation!==dailyReadGeneration||day!==dailyDate.value)return false;dailyContext=packet;restoreDraft(packet);void window.BiggyCalendarColors?.load().catch(()=>{});renderDaily(packet);return true;}catch(error){if(generation===dailyReadGeneration){dailyContext=null;clearSchedule();dailyStatus.textContent=error.message;updateEntry();}return false;}}
  const textDigest=async value=>[...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value)))].map(n=>n.toString(16).padStart(2,'0')).join('');
  async function submitAppointment(mode){if(appointmentBusy)return;let active=null,key=draftKey,savedDraft=draft;const capturedContext=dailyContext;
   const retain=()=>{try{sessionStorage.setItem(key,JSON.stringify({schema:'biggy.daily.draft.v1',draft:savedDraft,operation:active}));return true;}catch{if(key===draftKey)draftStorageError=true;throw Error('The appointment status could not be retained. Save is paused; do not resend.');}};
   try{if(mode==='save'&&saveAppointment.disabled)return;if(mode!=='save'&&(!operation||!['pending','uncertain'].includes(operation.state)))return;appointmentBusy=true;updateEntry();
    if(mode==='save'){savedDraft=readDraft();draft=savedDraft;if(!savedDraft.summary.trim())throw Error('Enter an appointment title.');const start=new Date(savedDraft.date+'T'+savedDraft.start_time),end=new Date(savedDraft.end_date+'T'+savedDraft.end_time);if(!Number.isFinite(+start)||!Number.isFinite(+end)||end<=start)throw Error('End time must be after start time.');const {visual,...providerDraft}=savedDraft;const operation_id=crypto.randomUUID(),expected={binding_id:capturedContext.binding_id,account_id:capturedContext.account_id,calendar_id:capturedContext.destination.id,generation:capturedContext.generation},requestBody={schema:'daily-appointment-create-v1',mode:'save',operation_id,expected,appointment:providerDraft};active={state:'pending',visual,request:requestBody,event_id:'bdda'+await textDigest(operation_id),request_hash:await hash({operation_id,appointment:providerDraft,expected:{binding_id:expected.binding_id,account_id:expected.account_id,calendar_id:expected.calendar_id}})};if(key!==draftKey||dailyContext!==capturedContext)throw Error('Calendar account changed. Nothing was submitted.');retain();operation=active;}else{active=operation;if(mode==='check'){active={...active,retryAllowed:false};retain();operation=active;}if(mode==='retry'){const expected=active.request.expected;if(active.retryAllowed!==true||!capturedContext||capturedContext.binding_id!==expected.binding_id||capturedContext.account_id!==expected.account_id||capturedContext.destination?.id!==expected.calendar_id||!capturedContext.destination.available||capturedContext.coverage?.complete!==true)throw Error('Refresh the same calendar account and Check the saved result before retrying.');active={...active,retryAllowed:false,state:'pending',request:{...active.request,expected:{...expected,generation:capturedContext.generation}}};retain();operation=active;}}
    entryStatus.textContent=mode==='save'?'Saving appointment…':'Checking the saved result…';const response=await fetch('/api/biggy/pa/calendar/create',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':window.parent.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify({...active.request,mode:mode==='retry'?'save':mode})});let receipt;try{receipt=await response.json();}catch{throw Error('Save status is uncertain. Check the saved result.');}if(!response.ok)throw Error('Save status is uncertain. Check the saved result.');if(receipt.schema==='biggy.daily.appointment-receipt.v1'&&receipt.status==='not_submitted'&&receipt.effect_started===false&&receipt.operation_id===active.request.operation_id){if(mode==='save'){active=null;retain();if(key===draftKey)operation=null;}entryStatus.textContent=receipt.error||'The appointment was not submitted. Correct the draft before saving.';return;}
    const expected=active.request.expected;if(receipt.schema!=='biggy.daily.appointment-receipt.v1'||receipt.operation_id!==active.request.operation_id||receipt.request_hash!==active.request_hash||receipt.binding_id!==expected.binding_id||receipt.account_id!==expected.account_id||receipt.calendar_id!==expected.calendar_id||receipt.event?.id!==active.event_id)throw Error('The saved result did not match this appointment. Its status is uncertain.');if(receipt.status!=='saved'){active.state='uncertain';active.retryAllowed=mode==='check'&&receipt.status==='not_found';retain();entryStatus.textContent=active.retryAllowed?'No saved appointment was found. You may explicitly Retry same appointment; its identity and fields remain unchanged.':'No saved appointment is confirmed yet. Its operation is retained; nothing was resent.';return;}active.state='saved';active.visualReceipt=receipt;retain();entryStatus.textContent='Saved to Scheduled Chaos.';appointmentBusy=false;if(active.visual?.color)await saveAppointmentColor();try{if(!await loadDaily())throw Error('Daily refresh is unavailable.');const refresh=window.BiggyWorkspaceCalendarRefresh?.refresh;if(typeof refresh!=='function')throw Error('Calendar refresh is unavailable.');await refresh();}catch{entryStatus.textContent='Saved to Scheduled Chaos. The calendar display could not refresh; do not save it again.';}
   }catch(error){if(active&&active.state==='pending'){active.state='uncertain';try{retain();}catch{/* Keep the current operation locked in memory. */}}entryStatus.textContent=error.message;}finally{appointmentBusy=false;updateEntry();}}
  async function saveAppointmentColor(){const active=operation;if(!active||active.state!=='saved'||!active.visual?.color||!active.visualReceipt)return;appointmentBusy=true;updateEntry();try{await window.BiggyCalendarColors.saveCreated(active.visualReceipt,active.visual.color,active.request.expected);if(operation!==active)return;active.visualState='saved';persistDraft();entryStatus.textContent='Saved to Scheduled Chaos. Workspace color saved.';}catch(error){if(operation===active){active.visualState='unconfirmed';persistDraft();entryStatus.textContent='Appointment saved; color not saved. Use Retry color only. '+error.message;}}finally{appointmentBusy=false;updateEntry();}}
  // Office Tasks have their own local source binding; Google availability never authorizes them.
  let officeContext=null,officeGeneration=0,officeBusy=false,officeDraft=null,officeOperation=null,officeKey=null,officeStorageError=false;
  const officeStatus=el('p',undefined,'daily-office-status'),officeRows=el('div',undefined,'daily-office-rows'),officeOpenStatus=button('Task status',()=>openOffice());officeStatus.setAttribute('role','status');priorities.replaceChildren(el('h2','OFFICE TASKS'),officeStatus,officeRows,officeOpenStatus);
  const officeEntry=el('section',undefined,'daily-office-entry'),officeForm=el('form'),officeFields=el('fieldset'),officeMessage=el('p'),officeInputs={};officeEntry.hidden=true;officeMessage.setAttribute('role','status');officeFields.append(el('legend','Office task details'));
  for(const [name,labelText,type,max]of [['title','Task','text',240],['due','Due date','date',10],['notes','Notes','textarea',5000],['project','Project','text',120],['estimate','Estimated minutes','number',3]]){const label=el('label',labelText),control=el(type==='textarea'?'textarea':'input');if(type!=='textarea')control.type=type;else control.rows=4;control.maxLength=max;control.required=['title','due','estimate'].includes(name);if(name==='estimate'){control.min=5;control.max=480;}control.setAttribute('aria-label','Office '+labelText);label.append(control);officeFields.append(label);officeInputs[name]=control;}
  for(const [name,labelText,options]of [['priority','Priority',[['high','High'],['normal','Normal'],['low','Low']]],['recurrence','Repeats',[['none','Does not repeat'],['daily','Daily'],['weekdays','Weekdays'],['weekly','Weekly'],['monthly','Monthly']]]]){const label=el('label',labelText),control=el('select');control.setAttribute('aria-label','Office '+labelText);for(const [value,text]of options){const option=el('option',text);option.value=value;control.append(option);}label.append(control);officeFields.append(label);officeInputs[name]=control;}
  const officeZone=el('p'),officeSave=el('button','Save Office task');officeSave.type='submit';const officeCheck=button('Check task result',()=>submitOffice('check')),officeRetry=button('Retry same task action',()=>submitOffice('retry')),officeBack=button('Back to planner',()=>{officeEntry.hidden=true;paper.hidden=false;}),officeDiscard=button('Discard task draft',()=>{if(officeBusy||officeOperation&&officeOperation.state!=='saved')return;officeDraft=null;officeOperation=null;if(officeKey)sessionStorage.removeItem(officeKey);officeEntry.hidden=true;paper.hidden=false;renderOffice();});officeForm.append(officeFields,officeZone,officeSave);officeEntry.append(el('h2','OFFICE TASK'),officeMessage,officeForm,officeCheck,officeRetry,officeBack,officeDiscard);dailyDialog.append(officeEntry);
  const officeLocked=()=>officeOperation&&officeOperation.state!=='saved';
  function officeDraftValue(){return {...Object.fromEntries(Object.entries(officeInputs).map(([key,node])=>[key,key==='estimate'?Number(node.value):node.value])),timezone:officeDraft?.timezone||Intl.DateTimeFormat().resolvedOptions().timeZone,status:'open',waiting_on:'',source:'',review_project_id:''};}
  function retainOffice(key=officeKey,draftValue=officeDraft,op=officeOperation){if(!key)throw Error('Office source is not qualified.');try{sessionStorage.setItem(key,JSON.stringify({schema:'biggy.daily.office-draft.v1',draft:draftValue,operation:op}));officeStorageError=false;}catch{officeStorageError=true;throw Error('Task status could not be retained. Nothing new will be sent.');}}
  function restoreOffice(packet){const key='biggy.daily.office.v1:'+packet.binding_id;if(key===officeKey)return;officeEntry.hidden=true;paper.hidden=false;for(const node of Object.values(officeInputs))node.value='';officeKey=key;officeDraft=null;officeOperation=null;officeStorageError=false;try{const raw=sessionStorage.getItem(key);if(raw){if(raw.length>32768)throw Error('size');const value=JSON.parse(raw);if(value.schema!=='biggy.daily.office-draft.v1'||value.operation&&(!['pending','uncertain','saved'].includes(value.operation.state)||value.operation.request?.expected?.binding_id!==packet.binding_id))throw Error('identity');officeDraft=value.draft;officeOperation=value.operation;if(officeOperation?.state==='pending')officeOperation.state='uncertain';}}catch{officeStorageError=true;officeStatus.textContent='Retained task status could not be read. Task changes are paused.';}}
  function updateOffice(){const locked=!!officeLocked();officeFields.disabled=officeBusy||locked;officeSave.disabled=officeBusy||locked||officeStorageError||!officeContext||officeOperation?.state==='saved';officeCheck.hidden=!locked;officeCheck.disabled=officeBusy;officeRetry.hidden=!locked||officeOperation?.retryAllowed!==true;officeRetry.disabled=officeBusy;officeDiscard.disabled=officeBusy||locked||officeStorageError;officeOpenStatus.hidden=!locked&&!officeStorageError;officeOpenStatus.disabled=officeBusy;dailyDate.disabled=appointmentBusy||officeBusy;refreshDaily.disabled=appointmentBusy||officeBusy;}
  function renderOffice(){officeRows.replaceChildren();if(!officeContext){updateOffice();return;}const rows=officeContext.tasks;for(const row of rows){const line=el('label',undefined,'daily-office-row'+(row.status==='done'?' daily-office-done':'')),check=el('input'),text=el('span',row.title);check.type='checkbox';check.checked=row.status==='done';check.disabled=check.checked||officeBusy||!!officeLocked()||officeStorageError;check.setAttribute('aria-label','Complete Office task '+row.title);check.addEventListener('change',()=>{check.checked=false;void beginOffice({action:'complete',id:row.id,version:row.version});});line.append(check,text);if(row.status==='waiting')line.append(el('small','Waiting'));officeRows.append(line);}if(!officeLocked()&&!officeStorageError){const line=el('div',undefined,'daily-office-row');line.append(button('Add Office task',()=>openOffice()));officeRows.append(line);}updateOffice();}
  async function officeRequest(path,bodyValue){const opts={credentials:'same-origin'};if(bodyValue){opts.method='POST';opts.headers={'Content-Type':'application/json','X-Hermes-CSRF-Token':window.parent.__HERMES_CONFIG__?.csrfToken||''};opts.body=JSON.stringify(bodyValue);}const response=await fetch('/api/biggy/pa/planner'+path,opts);let result;try{result=await response.json();}catch{throw Error('Office task response could not be read. Check the task result.');}if(!response.ok)throw Error(result.error||'Office tasks are unavailable.');return result;}
  async function loadOffice(){if(officeBusy)return false;const generation=++officeGeneration,day=dailyDate.value;officeContext=null;officeStatus.textContent='Checking Office tasks…';officeRows.replaceChildren();updateOffice();try{const packet=await officeRequest('?'+new URLSearchParams({daily_date:day}));if(generation!==officeGeneration||day!==dailyDate.value)return false;if(packet.schema!=='biggy.daily.office.v1'||!packet.binding_id||!packet.store_identity||packet.date!==day||packet.complete!==true||!['ready','uninitialized'].includes(packet.state)||!Array.isArray(packet.tasks)||packet.tasks.some(row=>row.due!==day||!row.id||!Number.isInteger(row.version)||!['open','waiting','done'].includes(row.status)))throw Error('Office task source could not be qualified.');officeContext=packet;restoreOffice(packet);officeStatus.textContent=officeStorageError?'Retained task status could not be read. Changes are paused.':packet.state==='uninitialized'?'No Office tasks have been created yet.':packet.tasks.length?'Due '+day:'No Office tasks due '+day;renderOffice();return true;}catch(error){if(generation===officeGeneration){officeStatus.textContent=error.message;officeContext=null;officeRows.replaceChildren();updateOffice();}return false;}}
  function openOffice(){if(officeBusy)return;if(!officeContext&&!officeLocked()){officeStatus.textContent='Refresh Office tasks before creating one.';return;}if(officeOperation?.request?.command.action==='complete'&&officeLocked()){paper.hidden=true;entry.hidden=true;officeEntry.hidden=false;officeMessage.textContent='Task completion is unconfirmed. Check its result; nothing will be resent.';updateOffice();officeCheck.focus({preventScroll:true});return;}if(!officeDraft||officeOperation?.state==='saved'){officeDraft={title:'',due:dailyDate.value,notes:'',project:'',estimate:30,priority:'normal',recurrence:'none',timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,status:'open',waiting_on:'',source:'',review_project_id:''};officeOperation=null;}for(const [name,node]of Object.entries(officeInputs))node.value=String(officeDraft[name]??'');officeZone.textContent='Task timezone: '+officeDraft.timezone;officeMessage.textContent=officeLocked()?'Task save is unconfirmed. Check its result.':'Unsaved Office task · due '+officeDraft.due;paper.hidden=true;entry.hidden=true;officeEntry.hidden=false;try{retainOffice();}catch(error){officeMessage.textContent=error.message;}updateOffice();officeInputs.title.focus({preventScroll:true});}
  async function beginOffice(command){if(officeBusy||officeLocked()||officeStorageError||!officeContext)return;officeBusy=true;updateOffice();const captured=officeContext,key=officeKey;try{const requestValue={schema:'daily-office-action-v1',operation_id:crypto.randomUUID(),expected:{binding_id:captured.binding_id,store_identity:captured.store_identity},command};if(new TextEncoder().encode(JSON.stringify(requestValue)).byteLength>16384)throw Error('This task is too large to send. Shorten its notes or other fields.');const active={state:'pending',request:requestValue,payload_hash:await hash(requestValue),retryAllowed:false};if(key!==officeKey||officeContext!==captured)throw Error('Office source changed. Nothing was sent.');retainOffice(key,officeDraft,active);officeOperation=active;officeBusy=false;await submitOffice('send');}catch(error){officeMessage.textContent=officeStatus.textContent=error.message;}finally{officeBusy=false;renderOffice();}}
  async function submitOffice(mode){if(officeBusy||!officeOperation||mode==='retry'&&officeOperation.retryAllowed!==true)return;officeBusy=true;let active={...officeOperation,retryAllowed:false},key=officeKey,savedDraft=officeDraft;const context=officeContext;const retain=()=>retainOffice(key,savedDraft,active);officeOperation=active;try{if(mode==='retry'&&(!context||context.binding_id!==active.request.expected.binding_id||context.store_identity!==(active.retryIdentity||active.request.expected.store_identity)))throw Error('Return to the original Office source, Refresh and Check before retrying.');retain();officeOperation=active;updateOffice();if(await hash(active.request)!==active.payload_hash)throw Error('The retained task identity does not match. Nothing was sent.');officeMessage.textContent=officeStatus.textContent=mode==='check'?'Checking task result…':'Saving Office task…';const expected=active.request.expected,result=mode==='check'?await officeRequest('?'+new URLSearchParams({operation_id:active.request.operation_id,payload_hash:active.payload_hash,binding_id:expected.binding_id,store_identity:expected.store_identity})):await officeRequest('',active.request);if(result.schema!=='biggy.daily.office-receipt.v1'||result.operation_id!==active.request.operation_id||result.payload_hash!==active.payload_hash||result.binding_id!==expected.binding_id)throw Error('The Office task result did not match this operation.');if(result.state==='not_found'&&mode==='check'&&result.store_identity===expected.store_identity){active.state='uncertain';active.retryAllowed=true;if(result.reserved===true){if(expected.store_identity!=='absent'||!/^([0-9a-f]{64})$/.test(result.actual_store_identity))throw Error('Office reservation identity could not be verified.');active.retryIdentity=result.actual_store_identity;}retain();officeMessage.textContent=officeStatus.textContent='No saved task action was found. Retry same task action is available; nothing was resent.';return;}if(result.state==='not_submitted'&&result.effect_started===false&&mode==='send'){active=null;retain();officeOperation=null;const message=result.error||'Task changed. Refresh before trying again.';officeBusy=false;await loadOffice();officeMessage.textContent=officeStatus.textContent=message;return;}if(result.state!=='saved'||!/^([0-9a-f]{64})$/.test(result.store_identity)||((active.retryIdentity||expected.store_identity)!=='absent'&&result.store_identity!==(active.retryIdentity||expected.store_identity))||!result.task?.id||!Number.isInteger(result.task.version)||active.request.command.action==='complete'&&(result.task.id!==active.request.command.id||result.task.status!=='done'||result.task.version!==active.request.command.version+1))throw Error('The Office task result is unconfirmed. Check it before continuing.');active.state='saved';retain();officeMessage.textContent=officeStatus.textContent=active.request.command.action==='complete'?'Office task complete.':'Office task saved.';officeBusy=false;await loadOffice();if(active.request.command.action==='create'){officeEntry.hidden=true;paper.hidden=false;}}catch(error){if(active){active.state='uncertain';active.retryAllowed=false;try{retain();}catch{/* Keep the operation locked in memory. */}}officeMessage.textContent=officeStatus.textContent=error.message;}finally{officeBusy=false;renderOffice();}}
  for(const node of Object.values(officeInputs)){node.addEventListener('keydown',event=>{if(event.key!=='Escape')event.stopPropagation();});const changed=()=>{if(officeLocked())return;officeDraft=officeDraftValue();try{retainOffice();}catch(error){officeMessage.textContent=error.message;}updateOffice();};node.addEventListener('input',changed);node.addEventListener('change',changed);}
  officeForm.addEventListener('submit',event=>{event.preventDefault();if(officeSave.disabled)return;officeDraft=officeDraftValue();if(!officeDraft.title.trim()||!/^\d{4}-\d{2}-\d{2}$/.test(officeDraft.due)||!Number.isInteger(officeDraft.estimate)||officeDraft.estimate<5||officeDraft.estimate>480){officeMessage.textContent='Enter a title, due date and estimate from 5 to 480 minutes.';return;}void beginOffice({action:'create',task:officeDraft});});
  dailyDate.addEventListener('change',loadOffice);
  entryForm.addEventListener('submit',event=>{event.preventDefault();void submitAppointment('save');});dailyDate.addEventListener('change',loadDaily);
  dailyDialog.addEventListener('keydown',event=>{if(event.key==='Escape')event.stopPropagation();});
  dailyDialog.addEventListener('close',()=>{dailyButton.setAttribute('aria-expanded','false');if(dailyButton.isConnected)dailyButton.focus({preventScroll:true});});
 }
 const calendarListDialog=el('dialog',undefined,'briefing-source-dialog workspace-calendar-items'),calendarListBody=el('div'),calendarListClose=button('Close',()=>calendarListDialog.close());
 calendarListDialog.append(el('h2','Calendar items'),calendarListClose,calendarListBody);document.body.append(calendarListDialog);calendarListDialog.addEventListener('keydown',event=>{if(event.key==='Escape')event.stopPropagation();});
 const calendarItemsButton=button('Calendar items',()=>{renderCalendarItems();calendarListDialog.showModal();});
 if(attached){const calendars=document.getElementById('calendars-section');if(calendars?.parentElement===left)calendars.append(calendarItemsButton);}
 calendarListDialog.addEventListener('close',()=>calendarItemsButton.focus({preventScroll:true}));
 function renderCalendarItems(){
  calendarListBody.replaceChildren();const column=columns.find(value=>value.id==='calendar_event');
  if(!column||column.state==='loading'){calendarListBody.append(el('p','Checking calendar items…'));return;}
  if(column.state==='unavailable'){calendarListBody.append(el('p','Calendar items are unavailable. Use Refresh sources to try again.'));return;}
  const rows=curatedRows(column).filter(visibleCuration);if(!rows.length)calendarListBody.append(el('p',column.rows.length?'No items match the current filters.':'No calendar items in the current intake.'));
  if(column.total>rows.length)calendarListBody.append(el('p','Showing '+rows.length+' of '+column.total+' items.'));
  for(const row of rows)calendarListBody.append(card(resolvedRows.get(keyOf(row))||row));
 }
 const selectionActions=el('section',undefined,'workspace-selection-actions');selectionActions.setAttribute('aria-label','Planner actions');
 let actionSnapshot=null,actionRow=null,actionNotice='',selectionActionsObserver=null,nativeCardSerial=0,calendarGestureSerial=0;
 function clearResolvedSelection(){resolvedRows.clear();selectionGeneration++;actionSnapshot=null;actionRow=null;selectionActions.remove();selectionActions.replaceChildren();}
 function sameNativeSelection(a,b){return !!a&&!!b&&a.kind===b.kind&&(a.kind==='calendar_event'?a.calendarId===b.calendarId&&a.eventId===b.eventId:a.id===b.id);}
 function attachSelectionActions(){
  const current=window.BiggyWorkspaceSelection?.get?.();if(!sameNativeSelection(actionSnapshot,current))return;
  const liveCard=document.getElementById('selected-card');if(!liveCard)return;selectionActionsObserver?.disconnect();
  try{selectionActions.replaceChildren(el('h3','Planner actions'));if(actionRow){const rendered=card(actionRow);for(const child of [...rendered.children])if(!child.matches('h3,.briefing-context,.briefing-badge'))selectionActions.append(child);}else selectionActions.append(el('p',actionNotice||'Checking saved calendar actions…'));if(selectionActions.parentElement!==liveCard)liveCard.append(selectionActions);}
  finally{selectionActionsObserver?.observe(liveCard,{childList:true});}
 }
 async function resolveSelectionActions(snapshot){
  const generation=++selectionGeneration,profile=bindingId;actionSnapshot=snapshot;actionRow=null;actionNotice='Checking saved calendar actions…';attachSelectionActions();
  if(snapshot.kind==='layer_game'){actionNotice='Use the game-specific details and actions above.';attachSelectionActions();return;}
  const namespace=snapshot.kind==='calendar_event'?'calendar_event':snapshot.kind==='workspace_task'?'workspace_task':snapshot.kind==='office_task'?'office_planner':null;
  if(!namespace){actionNotice='This item has no additional Planner actions.';attachSelectionActions();return;}
  try{
   if(!profile)throw Error('Sources are still loading. Use Refresh sources to try again.');
   const query=namespace==='calendar_event'?{namespace,calendar_id:snapshot.calendarId,event_id:snapshot.eventId}:{namespace,id:snapshot.id};
   const out=await request('sources?'+new URLSearchParams(query));if(generation!==selectionGeneration)return;
   if(bindingId!==profile||out.binding_id!==profile||!sameNativeSelection(snapshot,window.BiggyWorkspaceSelection?.get?.()))return;
   const source=out.sources.map(convert)[0];qualifySource(source);if(source.id!==namespace||source.rows.length!==1||source.rows[0]?.type!==namespace)throw Error('The selected source could not be qualified.');const row=source.rows[0];
   if(namespace==='calendar_event'){const pair=JSON.parse(row.id);if(!Array.isArray(pair)||pair.length!==2||pair[0]!==snapshot.calendarId||pair[1]!==snapshot.eventId)throw Error('The selected calendar identity changed.');}else if(row.id!==snapshot.id)throw Error('The selected task identity changed.');
   resolvedRows.set(keyOf(row),row);actionRow=row;actionNotice='';render();
  }catch(error){if(generation===selectionGeneration){actionNotice=error.message;attachSelectionActions();}}
 }
 // Only actual native selection gestures start a new resolution. Background renders
 // reattach the same qualified controls; they do not ask the model or change sources.
 if(attached){
  const liveCard=document.getElementById('selected-card');if(liveCard){selectionActionsObserver=new MutationObserver(()=>{nativeCardSerial++;if(!liveCard.contains(selectionActions))attachSelectionActions();});selectionActionsObserver.observe(liveCard,{childList:true});}
  const calendarActionGesture=event=>{
   if(event.isTrusted!==true||(event.type==='keydown'&&!['Enter',' '].includes(event.key)))return;
   if(event.target?.closest?.('.complete-btn,.resize-handle'))return;
   const target=event.target?.closest?.('.cal-chip,.cal-block,.month-item.cal-item,.month-item.task-item,.block[data-task-id],#office-planner-list > li');if(!target||!original.contains(target)||!target.closest('#time-canvas,#office-planner-list'))return;
   const serial=nativeCardSerial,ticket=++calendarGestureSerial;setTimeout(()=>{if(ticket!==calendarGestureSerial||serial===nativeCardSerial)return;const snapshot=window.BiggyWorkspaceSelection?.get?.();if(snapshot)void resolveSelectionActions(snapshot);},0);
  };original.addEventListener('click',calendarActionGesture,true);original.addEventListener('keydown',calendarActionGesture,true);
 }
 async function resolveSavedItem(item,generation){
  const profile=bindingId,namespace=item.ref.namespace;let query;if(!profile)throw Error('Use Refresh sources before checking this item.');
  if(namespace==='calendar_event'){const pair=JSON.parse(item.ref.id);if(!Array.isArray(pair)||pair.length!==2)throw Error('This saved calendar identity could not be checked.');query={namespace,calendar_id:pair[0],event_id:pair[1]};}else query={namespace,id:item.ref.id};
  const out=await request('sources?'+new URLSearchParams(query));if(generation!==loadGeneration||bindingId!==profile||out.binding_id!==profile)return;const source=out.sources.map(convert)[0];qualifySource(source);const row=source.rows[0];if(source.rows.length!==1||row.type!==namespace||row.id!==item.ref.id||row.account_id!==item.ref.account_id)throw Error('The saved source identity or account changed.');resolvedRows.set(keyOf(row),row);render();
 }
 async function restoreSelectedSources(generation){
  const wanted=[...items.values()].filter(item=>item.selected&&!current(item)&&['calendar_event','workspace_task','office_planner'].includes(item.ref.namespace)),queue=wanted.slice(0,20);
  await Promise.all(Array.from({length:Math.min(2,queue.length)},async()=>{while(queue.length&&generation===loadGeneration){const item=queue.shift();try{await resolveSavedItem(item,generation);}catch{/* Saved selections remain, with an explicit Check source control. */}}}));
  if(generation===loadGeneration&&wanted.length>20)notice.textContent='Some selected sources still need checking. Use Check source on an item.';
 }
 function curatedRows(column){return [...column.rows].sort((a,b)=>(items.get(keyOf(a))?.rank??50000)-(items.get(keyOf(b))?.rank??50000));}
 function visibleCuration(row){const item=items.get(keyOf(row)),same=item&&!drift(item,row);return !((same&&item.deferred_until&&Date.parse(item.deferred_until)>Date.now()&&!showDeferred)||(same&&item.briefing_handled&&!showHandled));}
 function compactControls(row){
  const controls=el('div',undefined,'workspace-task-actions'),item=items.get(keyOf(row)),changed=item&&drift(item,row);
  for(const type of ['click','keydown','dragstart'])controls.addEventListener(type,event=>{event.stopPropagation();if(type==='dragstart')event.preventDefault();});
  const open=button('Source',()=>openSource(row,open));controls.append(open,actionButton(item?.selected&&!changed?'Selected':'Select'+(changed?' current version':''),()=>mutate(row,'select')));
  const more=el('details'),actions=el('div',undefined,'briefing-card-actions');more.append(el('summary','Actions'),actions);
  actions.append(actionButton('Priority',()=>showAction(row,'rank')),actionButton('Defer',()=>showAction(row,'defer_briefing')),actionButton(item?.briefing_handled?'Reopen':'Handled',()=>mutate(row,item?.briefing_handled?'reopen_briefing':'mark_briefing_handled')));
  controls.append(more);if(item)controls.append(el('span',(item.rank<25000?'High':item.rank>=75000?'Low':'Normal')+(item.briefing_handled?' · handled':'')+(item.deferred_until?' · deferred':''),'briefing-coverage'));return controls;
 }
 function decorateTasks(){
  if(!attached)return;taskObserver.disconnect();
  try{
   const column=columns.find(value=>value.id==='workspace_task'),qualified=!!bindingId&&column&&column.state!=='unavailable';
   const rows=new Map((qualified?column.rows:[]).map(row=>[row.id,row]));
   const native=[...taskList.children].filter(node=>node.matches('li[data-task-id]'));
   for(const node of native){
    nativeTaskIds.add(node.dataset.taskId);const row=rows.get(node.dataset.taskId),item=row&&items.get(keyOf(row));
    const signature=JSON.stringify([row?.revision,item?.version,busy,!!pending,storageError,bindingId]);
    if(taskDecorations.get(node)!==signature){node.querySelector(':scope > .workspace-task-actions')?.remove();if(row)node.append(compactControls(row));taskDecorations.set(node,signature);}
    // Only our own filter marker is changed; native list membership and native hidden state are preserved.
    node.classList.toggle('workspace-curation-hidden',!!row&&!visibleCuration(row));
   }
   if(qualified){const ordered=[...native].sort((a,b)=>(items.get(keyOf(rows.get(a.dataset.taskId)||{type:'workspace_task',account_id:bindingId,id:a.dataset.taskId}))?.rank??50000)-(items.get(keyOf(rows.get(b.dataset.taskId)||{type:'workspace_task',account_id:bindingId,id:b.dataset.taskId}))?.rank??50000));if(ordered.some((node,index)=>node!==native[index]))for(const node of ordered)taskList.append(node);}
   sourceOnlyRows.replaceChildren();const extra=qualified?curatedRows(column).filter(row=>!nativeTaskIds.has(row.id)&&visibleCuration(row)):[];
   for(const row of extra){const entry=el('article',undefined,'workspace-source-task');entry.append(el('strong',row.caption),el('p',row.summary,'meta'),compactControls(row));sourceOnlyRows.append(entry);}
   sourceOnly.hidden=!extra.length;sourceOnlyTitle.textContent='Additional source tasks · '+extra.length;
   taskStatus.hidden=!!qualified&&column.state==='ready';
   taskStatus.textContent=!qualified?'Task actions are unavailable. Use Refresh sources to try again. Your captured tasks are still available.':column.state==='partial'?'Some tasks could not be loaded. Use Refresh sources to try again.':'';
  }finally{taskObserver.observe(taskList,{childList:true});}
 }
 async function request(path,body){
  const opts={credentials:'same-origin'};
  if(body){opts.method='POST';opts.headers={'Content-Type':'application/json','X-Hermes-CSRF-Token':window.parent.__HERMES_CONFIG__?.csrfToken||''};opts.body=JSON.stringify(body);}
  const response=await fetch('/api/biggy/pa/briefing/'+path,opts);let value;try{value=await response.json();}catch{throw Error('Briefing response could not be read. Check the saved result.');}
  if(!response.ok){const error=Error(value.error||'Briefing is unavailable.');error.status=response.status;throw error;}return value;
 }
 function convert(source){return {id:source.namespace,title:names[source.namespace],state:source.state,checkedAt:source.checked_at,coverage:source.coverage,reason:source.state==='unavailable'?'This source is not available in the briefing yet.':source.reason,total:source.total,rows:source.rows.map(row=>({...row,type:row.namespace,revision:row.observed_revision,sourceTime:row.source_time,observedAt:row.observed_at}))};}
 async function load(){
  if(busy)return;const priorSelection=actionSnapshot,priorBinding=bindingId;clearResolvedSelection();const generation=++loadGeneration;busy=true;refreshButton.disabled=true;
  let recovered=false;
  try{
   const results=await Promise.allSettled([request('sources'),request('curation')]);
   const coherent=results.every(result=>result.status==='fulfilled')&&typeof results[0].value.binding_id==='string'&&!!results[0].value.binding_id&&results[0].value.binding_id===results[1].value.binding_id;
   if(!coherent){columns=Object.keys(names).map(type=>({id:type,title:names[type],state:'unavailable',reason:'This profile could not be qualified. Use Refresh.',rows:[]}));clearResolvedSelection();bindingId=null;notice.textContent='The briefing profile could not be qualified. Saved decisions and pending actions are retained; changes are paused until Refresh succeeds.';return;}
   if(results[0].status==='fulfilled')columns=results[0].value.sources.map(convert);
   else columns=Object.keys(names).map(type=>({id:type,title:names[type],state:'unavailable',reason:'Source collection is unavailable. Try Refresh.',rows:[]}));
   if(results[1].status==='fulfilled'){const nextBinding=results[1].value.binding_id;if(typeof nextBinding!=='string'||!nextBinding)throw Error('Briefing profile could not be qualified.');if(bindingId!==nextBinding){clearResolvedSelection();bindingId=nextBinding;pending=restorePending();recovered=!!pending;}items=new Map(results[1].value.items.map(item=>[modelKey(item.ref),item]));history=results[1].value.history;historyMore=results[1].value.history_more;}
   notice.textContent=results.every(result=>result.status==='fulfilled')?'Choose items for Decisions, or curate them directly.':'Some information is unavailable. Existing selections and sources are preserved.';
  }finally{busy=false;refreshButton.disabled=false;render();}
  if(recovered)await checkPending();
  if(bindingId){await loadColumns(generation);await restoreSelectedSources(generation);if(generation===loadGeneration&&bindingId===priorBinding&&sameNativeSelection(priorSelection,window.BiggyWorkspaceSelection?.get?.()))await resolveSelectionActions(priorSelection);}
 }
 async function loadColumns(generation){
  await Promise.allSettled(columns.map(async column=>{
   try{const out=await request('sources?'+new URLSearchParams({namespace:column.id}));if(generation!==loadGeneration)return;if(out.binding_id!==bindingId)throw Error('Profile binding changed');const value=out.sources.map(convert)[0];columns=columns.map(current=>current.id===column.id?value:current);}
   catch{if(generation!==loadGeneration)return;columns=columns.map(current=>current.id===column.id?{...current,state:'unavailable',reason:'This source could not be checked.',rows:[]}:current);}
   render();
  }));
 }
 async function reloadCuration(){const out=await request('curation');if(out.binding_id!==bindingId)throw Error('The profile changed. Use Refresh.');items=new Map(out.items.map(item=>[modelKey(item.ref),item]));history=out.history;historyMore=out.history_more;render();}

 const allRows=()=>[...new Map([...columns.flatMap(column=>column.rows),...resolvedRows.values()].map(row=>[keyOf(row),row])).values()];
 function current(item){return allRows().find(row=>modelKey(item.ref)===keyOf(row));}
 function drift(item,row){return !row||item.ref.observed_revision!==row.revision;}
 function clock(value){if(!value||!Number.isFinite(Date.parse(value)))return 'Time unavailable';return new Intl.DateTimeFormat(undefined,{hour:'numeric',minute:'2-digit',timeZoneName:'short'}).format(new Date(value));}
 async function openSource(row,origin){
  const generation=++sourceGeneration,requested=reference(row),dialogBinding=bindingId;selectedFocus=origin;sourceTitle.textContent=row.caption;sourceBody.replaceChildren(el('p','Loading source…'));if(!sourceDialog.open)sourceDialog.showModal();
  try{
   const out=await request('source?'+new URLSearchParams(requested)),record=out.record;
   if(generation!==sourceGeneration||!sourceDialog.open)return;
   if(bindingId!==dialogBinding||out.binding_id!==dialogBinding||canonical(record.ref)!==canonical(requested))throw Error('The source identity or profile changed. Refresh before opening it.');
   sourceBody.replaceChildren(el('p',record.status,'briefing-badge'),el('p',record.body||'No source text.'),el('p',out.coverage,'briefing-coverage'));
   if(record.body_truncated)sourceBody.append(el('p','Source text is truncated.'));
   const details=el('details');details.append(el('summary','Source details'),el('pre',JSON.stringify({ref:record.ref,source_time:record.source_time,source_clock_encoding:record.source_clock_encoding,source_clock_meaning:record.source_clock_meaning,acquisition_checked_at:record.acquisition_checked_at,provider_fetch_clock:record.provider_fetch_clock,cache_ttl_seconds:record.cache_ttl_seconds,window:record.window,checked_at:out.checked_at},null,2)));sourceBody.append(details);
  }catch(error){if(generation===sourceGeneration&&sourceDialog.open)sourceBody.replaceChildren(el('p',error.message));}
 }
 function actionButton(text,fn){const n=button(text,fn);n.disabled=busy||!!pending||storageError||!bindingId;return n;}
 function card(row,decision=false,item=null){
  item=item||items.get(keyOf(row));const article=el('article'),changed=item&&drift(item,row),selected=item?.selected;
  article.append(el('p',badges[row.type]||'Saved reference','briefing-badge'),el('h3',row.caption),el('p',row.summary,'briefing-context'));
  if(item&&item.rank!==50000)article.append(el('p',(item.rank<25000?'High':item.rank>=75000?'Low':'Custom')+' briefing priority','briefing-badge'));
  if(changed)article.append(el('p','The source has changed. Other actions apply to the saved version; Select current version adopts this version.','briefing-coverage'));
  if(item?.briefing_handled)article.append(el('p',changed?'Previously handled version':'Handled in briefing','briefing-coverage'));
  if(item?.deferred_until)article.append(el('p','Deferred in briefing until '+new Date(item.deferred_until).toLocaleString(),'briefing-coverage'));
  const actions=el('div',undefined,'briefing-card-actions'),open=button('Open source',()=>openSource(row,open));actions.append(open);
  if(decision){actions.append(actionButton('Unselect',()=>mutate(row,'unselect')));if(selected&&!changed&&['biggy_note','project_review'].includes(row.type))actions.append(actionButton('Discuss selected item',()=>showDiscussion(row)));}
  else actions.append(actionButton(selected&&!changed?'Selected':'Select'+(changed?' current version':''),()=>mutate(row,'select')));
  const more=el('details',undefined,'briefing-more'),moreTitle=el('summary','More actions'),moreButtons=el('div',undefined,'briefing-card-actions');
  moreButtons.append(actionButton('Briefing priority',()=>showAction(row,'rank')),actionButton('Defer in briefing',()=>showAction(row,'defer_briefing')),actionButton(item?.briefing_handled?'Reopen briefing':'Mark handled',()=>mutate(row,item?.briefing_handled?'reopen_briefing':'mark_briefing_handled')));
  more.append(moreTitle,moreButtons);article.append(more);
  const details=el('details');details.append(el('summary','Source details'),el('pre',JSON.stringify({source:reference(row),source_time:row.sourceTime,source_clock_meaning:row.source_clock_meaning||'saved_updated',source_observed:row.observedAt,curation_version:item?.version??0},null,2)));article.append(actions,details);return article;
 }
 function render(){
  root.replaceChildren();if(attached)notesColumn.replaceChildren();let deferred=0,handled=0;
  for(const column of columns){qualifySource(column);const rightTarget=rightSources.get(column.id),moved=attached&&(['workspace_task','biggy_note'].includes(column.id)||!!rightTarget);const section=el('section',undefined,'briefing-column');section.append(el('h2',column.title),el('p',sourceSummary({...column,rows:moved||expandedSources.has(column.id)?column.rows:column.rows.slice(0,5)}),'briefing-coverage'));if(column.checkedAt)section.append(el('p','Checked '+clock(column.checkedAt),'briefing-clock'));
   const rows=[...column.rows].sort((a,b)=>(items.get(keyOf(a))?.rank??50000)-(items.get(keyOf(b))?.rank??50000));
   const visible=[];for(const row of rows){const item=items.get(keyOf(row)),same=item&&!drift(item,row);const isDeferred=same&&item.deferred_until&&Date.parse(item.deferred_until)>Date.now(),isHandled=same&&item.briefing_handled;if(isDeferred)deferred++;if(isHandled)handled++;if((isDeferred&&!showDeferred)||(isHandled&&!showHandled))continue;visible.push(row);}for(const row of (moved||expandedSources.has(column.id)?visible:visible.slice(0,5)))section.append(card(row));if(!moved&&visible.length>5)section.append(button(expandedSources.has(column.id)?'Show fewer':'Show all '+visible.length,()=>{expandedSources.has(column.id)?expandedSources.delete(column.id):expandedSources.add(column.id);render();}));if(rightTarget)renderRightSource(column,rightTarget,visible);else if(attached&&column.id==='biggy_note')notesColumn.append(section);
  }
  deferredButton.textContent=(showDeferred?'Hide':'Show')+' deferred ('+deferred+')';handledButton.textContent=(showHandled?'Hide':'Show')+' handled ('+handled+')';
  decisionRows.replaceChildren();const selected=[...items.values()].filter(item=>item.selected).sort((a,b)=>a.rank-b.rank);decisionTitle.textContent='Decisions · '+selected.length+' selected';
  for(const item of selected){const row=current(item);if(row)decisionRows.append(card(row,true,item));else{const missing=el('article');missing.append(el('h3',(badges[item.ref.namespace]||'Source')+' unavailable'),el('p','Your saved selection is retained. Refresh when the source is available.'));if(['calendar_event','workspace_task','office_planner'].includes(item.ref.namespace))missing.append(button('Check source',()=>resolveSavedItem(item,loadGeneration)));missing.append(actionButton('Unselect',()=>mutate({type:item.ref.namespace,account_id:item.ref.account_id,id:item.ref.id,revision:item.ref.observed_revision},'unselect')));decisionRows.append(missing);}}
  if(!selected.length)decisionRows.append(el('p','Select an item from the briefing.'));
  auditRows.replaceChildren();for(const event of history.slice(-20).reverse()){const row=allRows().find(row=>keyOf(row)===modelKey(event.ref));const value=event.after;const line=el('p',(row?.caption||badges[event.ref.namespace]||'Source')+' · '+event.action.replaceAll('_',' ')+' · '+clock(event.at));const details=el('details');details.append(el('summary','Decision details'),el('pre',JSON.stringify({ref:event.ref,after:value,curation_version:event.curation_version,operation_id:event.operation_id,at:event.at},null,2)));auditRows.append(line,details);}if(historyMore)auditRows.append(el('p','More history exists beyond this first 100-entry page.'));
  renderRecovery();decorateTasks();workspaceRefresh.disabled=busy;renderCalendarItems();attachSelectionActions();
 }
 function canonical(value){if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';if(value&&typeof value==='object')return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonical(value[key])).join(',')+'}';return JSON.stringify(value);}
 async function hash(value){const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(canonical(value)));return [...new Uint8Array(bytes)].map(v=>v.toString(16).padStart(2,'0')).join('');}
 async function mutate(row,action,value,captured=null){
  if(busy||pending||storageError||!bindingId)return;const old=items.get(keyOf(row)),ref=captured?.ref||(action==='select'?reference(row):(old?.ref||reference(row)));
  const body={operation_id:crypto.randomUUID(),action,ref,version:captured?.version??old?.version??0};if(action==='rank'||action==='defer_briefing')body.value=value;
  busy=true;render();
  try{pending={body,hash:await hash(body)};verifiedPending.add(pending);pendingBinding=bindingId;persistPending();}catch(error){pending=null;throw error;}finally{busy=false;render();}
  return await submitPending();
 }
 async function submitPending(){
  if(!pending||busy||pendingBinding!==bindingId)return false;busy=true;render();let saved=false;
  try{const active=pending;if(!verifiedPending.has(active)&&await hash(active.body)!==active.hash){storageError=true;throw Error('The retained action identity does not match. Writes are paused on this screen.');}verifiedPending.add(active);const receipt=await request('curation',active.body);if(pending!==active)return;validateReceipt(active,receipt);items.set(modelKey(receipt.item.ref),receipt.item);clearPending(active);notice.textContent='Briefing decision saved.';saved=true;}
  catch(error){notice.textContent=error.message;if(error.status===400||error.status===409)clearPending(pending);}
  finally{busy=false;render();}if(!pending){const message=notice.textContent;await reloadCuration();notice.textContent=message;}return saved;
 }
 async function checkPending(){
  if(!pending||busy||pendingBinding!==bindingId)return;busy=true;
  try{const active=pending;if(!verifiedPending.has(active)&&await hash(active.body)!==active.hash){storageError=true;throw Error('The retained action identity does not match. Writes are paused on this screen.');}verifiedPending.add(active);const out=await request('curation?'+new URLSearchParams({operation_id:active.body.operation_id,payload_hash:active.hash}));if(pending!==active)return;if(out.state==='retained'){validateReceipt(active,out.receipt,out.binding_id);items.set(modelKey(out.receipt.item.ref),out.receipt.item);clearPending(active);notice.textContent='Saved decision confirmed.';}else notice.textContent='The result is still unconfirmed. Check again or retry the same retained action.';}
  finally{busy=false;render();}
 }
 function validateReceipt(active,receipt,responseBinding=receipt?.binding_id){
  if(responseBinding!==bindingId||pendingBinding!==bindingId||receipt?.schema!=='biggy.briefing.curation-receipt.v1'||receipt.operation_id!==active.body.operation_id||receipt.payload_hash!==active.hash||receipt.item?.version!==active.body.version+1||canonical(receipt.item.ref)!==canonical(active.body.ref))throw Error('The saved receipt did not match this action. Its status remains unconfirmed.');
 }
 function storageKey(){return 'biggy.briefing.pending.v1:'+bindingId;}
 function restorePending(){
  try{const raw=sessionStorage.getItem(storageKey());if(!raw)return null;const value=JSON.parse(raw);
   const body=value?.body,ref=body?.ref;
   if(!value||Object.keys(value).sort().join(',')!=='body,hash'||!/^[a-f0-9]{64}$/.test(value.hash)||!body||typeof body.operation_id!=='string'||!/^[a-f0-9-]{36}$/.test(body.operation_id)||!['select','unselect','rank','defer_briefing','mark_briefing_handled','reopen_briefing'].includes(body.action)||!Number.isSafeInteger(body.version)||body.version<0||!ref||Object.keys(ref).sort().join(',')!=='account_id,id,namespace,observed_revision'||Object.values(ref).some(v=>typeof v!=='string'||!v||v.length>256)||raw.length>16384)throw Error('Invalid retained action');
   pendingBinding=bindingId;return value;
  }catch{storageError=true;notice.textContent='The retained save status could not be read. Review this screen before making more changes.';return null;}
 }
 function persistPending(){
  try{sessionStorage.setItem(storageKey(),JSON.stringify(pending));}
  catch{throw Error('This screen could not retain the save identity. Nothing was submitted.');}
 }
 function clearPending(expected){if(!expected||pending!==expected)return;sessionStorage.removeItem('biggy.briefing.pending.v1:'+pendingBinding);pending=null;pendingBinding=null;}
 const actionDialog=el('dialog',undefined,'briefing-source-dialog briefing-action-dialog'),actionHeading=el('h2','Briefing action'),actionStatus=el('p');actionStatus.setAttribute('role','status');
 const actionForm=el('form'),priorityLabel=el('label','Briefing priority'),priority=el('select'),deferLabel=el('label','Defer until'),deferInput=el('input');deferInput.type='datetime-local';
 for(const [label,value] of [['High',0],['Normal',50000],['Low',100000]]){const option=el('option',label);option.value=String(value);priority.append(option);}priorityLabel.append(priority);deferLabel.append(deferInput);
 const zone=Intl.DateTimeFormat().resolvedOptions().timeZone,zoneLabel=el('p','Times use '+zone+'. The source schedule is unchanged.','briefing-coverage');
 let actionCapture=null;
 function localInput(date){const pad=n=>String(n).padStart(2,'0');return date.getFullYear()+'-'+pad(date.getMonth()+1)+'-'+pad(date.getDate())+'T'+pad(date.getHours())+':'+pad(date.getMinutes());}
 const shortcuts=el('div',undefined,'briefing-card-actions');for(const [name,days] of [['Tomorrow',1],['Next week',7]])shortcuts.append(button(name,()=>{const date=new Date();date.setDate(date.getDate()+days);date.setHours(9,0,0,0);deferInput.value=localInput(date);}));
 const actionSave=el('button','Save briefing decision');actionSave.type='submit';
 const actionClose=button('Close',()=>actionDialog.close()),reloadAction=button('Reload saved decision',async()=>{if(busy||pending)return;if(!confirm('Discard this unsaved choice and load the current briefing decision?'))return;await load();if(actionCapture)fillAction(actionCapture.row,actionCapture.action);});
 actionForm.append(priorityLabel,deferLabel,zoneLabel,shortcuts,actionSave);actionDialog.append(actionHeading,actionStatus,actionForm,reloadAction,actionClose);document.body.append(actionDialog);
 actionDialog.addEventListener('keydown',event=>{if(event.key==='Escape')event.stopPropagation();});actionDialog.addEventListener('close',()=>refreshButton.focus({preventScroll:true}));
 function fillAction(row,action){const old=items.get(keyOf(row));actionCapture={row,action,ref:old?.ref||reference(row),version:old?.version??0};priority.value=String((old?.rank??50000)<25000?0:(old?.rank??50000)>=75000?100000:50000);const date=old?.deferred_until?new Date(old.deferred_until):new Date();if(!old?.deferred_until){date.setDate(date.getDate()+1);date.setHours(9,0,0,0);}deferInput.value=localInput(date);priorityLabel.hidden=action!=='rank';deferLabel.hidden=zoneLabel.hidden=shortcuts.hidden=action!=='defer_briefing';actionHeading.textContent=action==='rank'?'Briefing priority':'Defer in briefing';actionStatus.textContent=row.caption;}
 function showAction(row,action){if(busy||pending||storageError||!bindingId)return;fillAction(row,action);if(!actionDialog.open)actionDialog.showModal();}
 actionForm.onsubmit=async event=>{event.preventDefault();if(!actionCapture||busy||pending)return;const captured=actionCapture;let value;
  try{value=captured.action==='rank'?Number(priority.value):deferInput.value?new Date(deferInput.value).toISOString():null;actionForm.inert=true;reloadAction.disabled=true;actionSave.disabled=true;const saved=await mutate(captured.row,captured.action,value,captured);if(saved)actionDialog.close();else actionStatus.textContent=pending?'Save status is unconfirmed. Close this dialog and use Check saved result.':notice.textContent+' Use Reload saved decision to review the current value.';}
  catch(error){actionStatus.textContent=error.message;}
  finally{actionForm.inert=false;reloadAction.disabled=false;actionSave.disabled=false;}
 };
 const discussionDialog=el('dialog',undefined,'briefing-source-dialog briefing-discussion-dialog'),discussionTitle=el('h2','Discuss selected item'),discussionStatus=el('p'),discussionQuestion=el('textarea'),discussionAnswer=el('p'),discussionForm=el('form');
 discussionQuestion.maxLength=2000;discussionQuestion.rows=5;discussionQuestion.setAttribute('aria-label','Question for Biggy');discussionStatus.setAttribute('role','status');
 const discussionSend=el('button','Ask Biggy');discussionSend.type='submit';
 let discussionCapture=null,discussionGeneration=0,discussionBusy=false,discussionUncertain=false,discussionOperation=null;const discussionDrafts=new Map();
 const discussionClose=button('Close',()=>discussionDialog.close()),discussionRefresh=button('Check retained reply',async()=>{
  if(discussionBusy)return;const generation=discussionGeneration,session=window.parent.biggyWorkspaceParentSessionId?.();discussionBusy=true;discussionSend.disabled=discussionRefresh.disabled=true;
  try{const refresh=window.parent.biggyWorkspaceRefreshDiscussion;if(typeof refresh!=='function')throw Error('Open this Planner in Biggy to check the retained reply.');const result=await refresh({module:'workspace',scope_id:'briefing_sources',source:'briefing_sources',provenance:'owner_gui'});if(generation!==discussionGeneration)return;if(window.parent.biggyWorkspaceParentSessionId?.()!==session||bindingId!==discussionCapture?.binding)throw Error('Conversation or profile changed. The reply remains retained.');if(result.status!=='no_record'&&(result.session_id!==session||!['biggy_note','project_review'].includes(result.workspace_snapshot?.ref?.namespace)||result.workspace_snapshot.ref.account_id!==bindingId||((discussionOperation?.ref||discussionCapture?.ref)&&canonical(result.workspace_snapshot?.ref)!==canonical(discussionOperation?.ref||discussionCapture?.ref))||(discussionOperation&&result.request_id!==discussionOperation.request_id)))throw Error('The retained reply belongs to another selected source or question. Nothing was resent.');discussionAnswer.textContent=(result.question?'Earlier question: '+result.question+'\n\n':'')+(result.reply||'The reply is not complete yet.');if(result.reply&&result.pending!==true&&result.status!=='no_record'){discussionUncertain=false;discussionStatus.textContent='Retained reply found.';}}
  catch(error){if(generation===discussionGeneration)discussionStatus.textContent=error.message;}
  finally{discussionBusy=false;discussionRefresh.disabled=false;discussionSend.disabled=discussionUncertain||!discussionCapture?.ref;}
 });
 discussionForm.append(discussionQuestion,discussionSend);discussionDialog.append(discussionTitle,discussionStatus,discussionForm,discussionAnswer,discussionRefresh,discussionClose);document.body.append(discussionDialog);
 discussionDialog.addEventListener('keydown',event=>{if(event.key==='Escape')event.stopPropagation();});
 discussionDialog.addEventListener('close',()=>{if(discussionCapture?.row)discussionDrafts.set(keyOf(discussionCapture.row),discussionQuestion.value);discussionGeneration++;refreshButton.focus({preventScroll:true});});
 function showDiscussion(row){
  if(discussionUncertain&&discussionOperation&&canonical(reference(row))!==canonical(discussionOperation.ref)){notice.textContent='A previous source question is unresolved. Open that selected source and check its retained reply before asking another.';return;}
  const item=items.get(keyOf(row));if(!bindingId||busy||pending||!item?.selected||drift(item,row))return;
  discussionGeneration++;discussionCapture={row,binding:bindingId,ref:reference(row)};discussionQuestion.value=discussionDrafts.get(keyOf(row))||'';discussionTitle.textContent='Discuss '+row.caption;discussionStatus.textContent='Biggy receives this exact saved source version as data. Selection is not permission to change it.';discussionAnswer.textContent='';discussionSend.disabled=discussionBusy||discussionUncertain;discussionRefresh.disabled=discussionBusy;discussionDialog.showModal();
 }
 nav.append(button('Check source discussion',()=>{if(!bindingId)return;if(!discussionOperation){discussionCapture={binding:bindingId,ref:null};discussionQuestion.value='';}discussionGeneration++;discussionTitle.textContent='Retained source discussion';discussionStatus.textContent='Check the exact retained question in this Biggy conversation. Nothing is sent again.';discussionSend.disabled=true;if(!discussionDialog.open)discussionDialog.showModal();}));
 discussionForm.onsubmit=async event=>{
  event.preventDefault();if(discussionBusy||discussionUncertain||!discussionCapture?.ref)return;
  const capture=discussionCapture,generation=discussionGeneration,session=window.parent.biggyWorkspaceParentSessionId?.(),question=discussionQuestion.value.trim();if(!question)return;
  discussionDrafts.set(keyOf(capture.row),discussionQuestion.value);discussionBusy=true;discussionSend.disabled=discussionRefresh.disabled=true;discussionQuestion.readOnly=true;discussionStatus.textContent='Preparing the selected source…';
  try{
   const out=await request('source?'+new URLSearchParams(capture.ref));
   if(generation!==discussionGeneration||!discussionDialog.open)return;
   if(bindingId!==capture.binding||out.binding_id!==capture.binding||canonical(out.record?.ref)!==canonical(capture.ref)||out.discussion_snapshot?.schema!=='briefing-source-context-v1'||canonical(out.discussion_snapshot.ref)!==canonical(capture.ref))throw Error('The selected source or profile changed. Refresh and select its current version; your question is retained.');
   if(window.parent.biggyWorkspaceParentSessionId?.()!==session)throw Error('The Biggy conversation changed before submission. Your question is retained.');
   const discuss=window.parent.biggyWorkspaceDiscuss;if(typeof discuss!=='function')throw Error('Open this Planner in an idle Biggy conversation to discuss this item.');
   discussionUncertain=true;discussionOperation={ref:capture.ref,request_id:crypto.randomUUID(),question};discussionStatus.textContent='Asking Biggy…';const result=await discuss(question,out.discussion_snapshot,discussionOperation.request_id);
   if(generation!==discussionGeneration)return;
   if(bindingId!==capture.binding||result.current_scope!==true||window.parent.biggyWorkspaceParentSessionId?.()!==session)throw Error('The conversation or profile changed. The exact question and reply remain retained; check its history in the original conversation.');
   if(result.reply&&result.pending!==true&&(result.request_id!==discussionOperation.request_id||result.session_id!==session||canonical(result.workspace_snapshot)!==canonical(out.discussion_snapshot)))throw Error('The completed reply did not match this exact selected source and question. Its status remains retained.');
   discussionAnswer.textContent=result.pending===true?'The exact question is retained. Use Check retained reply; it has not been resent.':result.reply||'The exact question is retained. Use Check retained reply; it has not been resent.';
   if(result.reply&&result.pending!==true){discussionUncertain=false;discussionStatus.textContent='Reply received.';}else discussionStatus.textContent='The question is retained. Check its reply before another question.';
  }catch(error){if(generation===discussionGeneration){if(error.briefing_pre_submit===true){discussionUncertain=false;discussionOperation=null;}discussionStatus.textContent=error.message;}}
  finally{discussionBusy=false;discussionQuestion.readOnly=false;discussionSend.disabled=discussionUncertain||!discussionCapture?.ref;discussionRefresh.disabled=false;}
 };
 function renderRecovery(){recovery.replaceChildren();if(storageError)recovery.append(el('p','The retained save status could not be read; writes are paused on this screen.'));if(pending){recovery.append(el('p','A briefing save is unconfirmed. Its exact action is retained.'),button('Check saved result',checkPending),button('Retry same action',submitPending));}}
 document.body.classList.remove('biggy-briefing-active');load().catch(error=>notice.textContent=error.message);
}

// Health-only Workspace bootstrap: reserve its native button before the legacy
// parent frame-load binder runs; optional code cannot block Planner or Brief.
(function bootstrapNativeWorkspaceHealth(){
 if(!['/biggy-workspace/','/biggy-workspace','/biggy-workspace/index.html'].includes(location.pathname)||window.parent===window||window.frameElement?.dataset.testid!=='biggy-planner-workspace-frame')return;
 function bind(){
  const brief=document.getElementById('open-daily-brief');if(!brief)return false;
  if(document.getElementById('open-health-dashboard'))return true;
  const button=document.createElement('button');button.id='open-health-dashboard';button.type='button';button.className=brief.className;button.textContent='Health';button.disabled=true;brief.after(button);
  import('/static/biggy-health-workspace-entry.js?v=d0fce54d78c01d9ed352').then(module=>module.bindNativeWorkspaceHealth(button)).catch(()=>{button.disabled=true;button.title='Health could not load. Reopen Workspace to retry.';});return true;
 }
 if(!bind()){const observer=new MutationObserver(()=>{if(bind())observer.disconnect();});observer.observe(document.body,{childList:true,subtree:true});window.addEventListener('pagehide',()=>observer.disconnect(),{once:true});}
})();

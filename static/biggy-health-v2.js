const ENDPOINT='/api/biggy/health/phone/full-health';
const TABS=[
 ['overview','Overview'],['sleep','Sleep'],['recovery','Recovery'],['oxygen','Oxygen & CPAP'],
 ['activity','Activity & workouts'],['stress','Stress & context'],['heart','Heart health'],
 ['compare','Compare sources'],['devices','Ring & data status'],
];
const CORE=[
 ['sleep_score','Sleep','daily_sleep','sleep'],['readiness_score','Readiness','daily_readiness','recovery'],
 ['lowest_sleeping_hr','Lowest sleeping HR','sleep','recovery'],['hrv','HRV','sleep','recovery'],
 ['spo2','SpO₂','daily_spo2','oxygen'],['stress_high','Stress','daily_stress','stress'],
];
const METRICS={
 sleep_score:'Sleep score',readiness_score:'Readiness',sleep_duration:'Main sleep duration',
 lowest_sleeping_hr:'Lowest sleeping HR',average_sleeping_hr:'Average sleeping HR',hrv:'Average nightly HRV',
 respiration:'Sleeping respiration',temperature:'Temperature change',temperature_trend:'Temperature trend change',
 spo2:'Average Oura SpO₂',bdi:'Breathing disturbance index',stress_high:'High-stress time',recovery_high:'High-recovery time',
 steps:'Steps',active_calories:'Active calories',total_calories:'Total calories',vascular_age:'Estimated vascular age',
 pwv:'Estimated pulse wave velocity',
 // S26 (Samsung Health) daily series, 2026-11-22
 s26_sleep_duration:'S26 sleep',s26_sleep_score:'S26 sleep score',s26_energy_score:'S26 energy score',s26_steps:'S26 steps',
 s26_active_calories:'S26 active calories',s26_active_time:'S26 active time',s26_skin_temperature:'S26 skin temperature',
 s26_hr_avg:'S26 average heart rate',s26_hr_min:'S26 lowest heart rate',s26_spo2:'S26 blood oxygen',
 s26_bp_systolic:'S26 systolic blood pressure',s26_bp_diastolic:'S26 diastolic blood pressure',
};
const PHONE_GRAPHS={
 sleep:['s26_sleep_duration','s26_sleep_score'],recovery:['s26_energy_score','s26_hr_min','s26_hr_avg','s26_skin_temperature'],
 oxygen:['s26_spo2'],activity:['s26_steps','s26_active_calories','s26_active_time'],stress:[],
 heart:['s26_bp_systolic','s26_bp_diastolic','s26_hr_avg','s26_hr_min'],
};
const PHONE_TILES=[['s26_sleep_duration','S26 sleep','sleep'],['s26_energy_score','S26 energy score','recovery'],['s26_steps','S26 steps','activity'],
 ['s26_hr_avg','S26 heart rate','heart'],['s26_spo2','S26 blood oxygen','oxygen'],['s26_bp_systolic','S26 blood pressure','heart']];
function phoneBlock(doc,payload,section){
 // S26 section (2026-11-22): full width at the top of the tab; readings older than the range still show, dated.
 const series=payload.phone?.series??{},wanted=PHONE_GRAPHS[section]??[];
 const block=element(doc,'section',undefined,'health-chart health-v2-phone');block.style.gridColumn='1 / -1';
 block.append(element(doc,'h3','Phone (S26) · Samsung Health'));
 if(section==='stress'){block.append(element(doc,'p','Samsung Health does not share stress through its data feed, so stress here is Oura only.','health-muted'));return block;}
 const inRange=wanted.filter(name=>series[name]?.points?.length),older=wanted.filter(name=>!series[name]?.points?.length&&series[name]?.latest);
 if(!inRange.length&&!older.length){block.append(element(doc,'p','No S26 readings yet.','health-muted'));return block;}
 if(older.length){
  const tiles=element(doc,'div',undefined,'health-readings');
  const shown=new Set();
  for(const name of older){
   if(shown.has(name))continue;
   const latest=series[name].latest,card=element(doc,'section',undefined,'health-reading');
   let label=METRICS[name],value=displayValue(latest.value,series[name].unit);
   if(name==='s26_bp_systolic'||name==='s26_bp_diastolic'){
    const sys=series.s26_bp_systolic?.latest,dia=series.s26_bp_diastolic?.latest;shown.add('s26_bp_systolic');shown.add('s26_bp_diastolic');
    label='S26 blood pressure';value=`${sys?Math.round(sys.value):'?'}/${dia?Math.round(dia.value):'?'} mmHg`;
   }
   card.append(element(doc,'h3',label),element(doc,'div',value,'health-value'),
    element(doc,'small',`Latest reading ${latest.day} · none in the selected ${payload.range_days} days`,'health-muted'));
   tiles.append(card);
  }
  block.append(tiles);
 }
 if(inRange.length){const grid=element(doc,'div',undefined,'health-charts');for(const name of inRange)grid.append(trend(doc,name,series[name],payload.date));block.append(grid);}
 return block;
}

const GRAPHS={
 sleep:['sleep_score','sleep_duration','respiration'],
 recovery:['readiness_score','lowest_sleeping_hr','average_sleeping_hr','hrv','temperature','temperature_trend'],
 oxygen:['spo2','bdi','respiration'],
 activity:['steps','active_calories','total_calories'],
 stress:['stress_high','recovery_high'],
 heart:['vascular_age','pwv'],
};
const STATE={
 available:'Available',empty:'No readings in this period',partial:'Some data is missing',stale:'Older data',
 error:'Update failed',missing_scope:'Oura permission required',access_unverified:'Source access unverified',
 rate_limited:'Provider asked Biggy to wait',disconnected:'Connection needs attention',pending:'Checking source',
 source_not_configured:'Source connection unavailable',source_not_admitted:'Source connection unavailable',
 phone_update_pending:'Phone update pending',selected_phone_enrollment_pending:'Monitor BP waiting for first S26 reading',
 background_permission_required:'Android background permission required',health_connect_unavailable:'Phone source unavailable',
 health_connect_busy:'Phone is completing another check',local_deadline:'Phone check delayed',companion_pending:'Waiting for phone',
 accepted:'Checked',complete_empty:'Checked, no source readings',deferred:'Check delayed',observed:'Checked',
 export_required:'No new ECG export',unavailable:'Temporarily unavailable',source_required:'Source required',
};
const UNITS={
 score:'score / 100',efficiency:'%',average_breath:'breaths/min',average_hrv:'ms',average_heart_rate:'bpm',
 lowest_heart_rate:'bpm',bpm:'bpm',temperature_deviation:'°C',temperature_trend_deviation:'°C',
 average:'%',breathing_disturbance_index:'index',stress_high:'s',recovery_high:'s',
 total_sleep_duration:'s',deep_sleep_duration:'s',light_sleep_duration:'s',rem_sleep_duration:'s',
 awake_time:'s',time_in_bed:'s',latency:'s',duration_seconds:'s',period:'',distance:'m',
 equivalent_walking_distance:'m',target_meters:'m',meters_to_target:'m',calories:'kcal',active_calories:'kcal',
 total_calories:'kcal',level:'%',pulse_wave_velocity:'m/s',vascular_age:'years',interval:'s',
};
const SOURCE={
 sleep:'Oura sleep periods',daily_sleep:'Oura daily sleep',daily_readiness:'Oura readiness',
 daily_spo2:'Oura SpO₂',daily_stress:'Oura daily stress',daily_activity:'Oura activity',heartrate:'Oura heart-rate samples',
};
const NAMED={hrv:'HRV',bpm:'Heart rate',spo2_percentage:'SpO₂ summary',vo2_max:'VO₂ max',pulse_wave_velocity:'Pulse wave velocity',
 bed_time:'Bedtime',bedtime_start:'Bedtime',bedtime_end:'Wake time',day_summary:'Daily summary',
 time_in_bed:'Time in bed',period_start_at:'Start',period_end_at:'End',provider_at:'Provider clock',
 app_sleep_phase_5_min:'App 5-minute stage series',sleep_phase_30_sec:'30-second stage series',
 sleep_phase_5_min:'5-minute stage series',class_5_min:'5-minute activity classes',movement_30_sec:'30-second movement classes'};
const SKIP=new Set(['day','timestamp','timestamp_unix','bedtime_start','bedtime_end','start_datetime','end_datetime','sleep_phase_30_sec','sleep_phase_5_min','app_sleep_phase_5_min','ring_id']);
const readable=value=>NAMED[value]??String(value).replace(/_/g,' ').replace(/^./,c=>c.toUpperCase());
const validNumber=value=>typeof value==='number'&&Number.isFinite(value);
const localNumber=value=>new Intl.NumberFormat(undefined,{maximumFractionDigits:2}).format(value);
function clock(value){
 if(!value)return 'Unavailable';
 const time=new Date(value);
 return Number.isFinite(+time)?new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZone:'America/Chicago',timeZoneName:'short'}).format(time):String(value).replace('T',' ');
}
function element(doc,tag,text,cls){
 const node=doc.createElement(tag);
 if(text!==undefined)node.textContent=text;
 if(cls)node.className=cls;
 return node;
}
function svg(doc,tag,attrs){
 const node=doc.createElementNS('http://www.w3.org/2000/svg',tag);
 for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
 return node;
}
function displayValue(value,unit){
 if(value===null||value===undefined)return 'Unavailable';
 if(typeof value==='boolean')return value?'Yes':'No';
 if(validNumber(value)&&unit==='s'&&value>=60)return `${Math.floor(value/3600)}h ${Math.round(value%3600/60)}m`;  // durations read as hours and minutes
 if(validNumber(value))return localNumber(value)+(unit?' '+unit:'');
 return readable(value);
}
function table(doc,columns,rows,label){
 const wrap=element(doc,'div',undefined,'health-v2-table-scroll'),view=element(doc,'table');
 view.append(element(doc,'caption',label,'health-muted'));
 const header=element(doc,'tr'),head=element(doc,'thead'),body=element(doc,'tbody');
 for(const item of columns){const cell=element(doc,'th',item);cell.scope='col';header.append(cell);}
 head.append(header);
 for(const row of rows){const tr=element(doc,'tr');for(const cell of row)tr.append(element(doc,'td',String(cell??'Unavailable')));body.append(tr);}
 view.append(head,body);wrap.append(view);return wrap;
}
function details(doc,title){
 const view=element(doc,'details',undefined,'health-details');
 view.append(element(doc,'summary',title));
 return view;
}
function dayStamp(day){return Date.parse(day+'T00:00:00Z');}
function trend(doc,name,series,date,mini=false){
 const title=METRICS[name],wrap=element(doc,'section',undefined,mini?'health-v2-mini':'health-chart');
 if(!mini)wrap.append(element(doc,'h3',title));
 if(!series?.points?.length){
  if(!mini)wrap.append(element(doc,'p','No qualified readings in this range.','health-muted'));
  return wrap;
 }
 const points=series.points.filter(point=>validNumber(point.value)&&Number.isFinite(dayStamp(point.day)));
 if(!points.length)return wrap;
 const temperature=name==='temperature'||name==='temperature_trend';
 const plotted=points.map(point=>({...point,value:temperature?point.value*9/5:point.value}));
 const min=Math.min(...plotted.map(p=>p.value),...(temperature?[0]:[]));
 const max=Math.max(...plotted.map(p=>p.value),...(temperature?[0]:[]));
 const high=max===min?max+1:max,low=max===min?min-1:min;
 const height=mini?36:115,width=300,x0=mini?2:39,y0=mini?2:13,y1=mini?33:91;
 const end=dayStamp(date),count=mini?7:series.coverage.days,start=end-(count-1)*86400000;
 const toX=day=>x0+(width-x0-8)*(dayStamp(day)-start)/Math.max(1,end-start);
 const toY=value=>y1-(y1-y0)*(value-low)/(high-low);
 const chart=svg(doc,'svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':title+' over '+count+' provider days'});
 if(!mini){
  for(const value of [low,high]){
   chart.append(svg(doc,'line',{x1:x0,x2:width-8,y1:toY(value),y2:toY(value),class:'health-gridline'}));
   const axis=svg(doc,'text',{x:x0-5,y:toY(value)+4,'text-anchor':'end',class:'health-axis'});axis.textContent=localNumber(value);chart.append(axis);
  }
  const axis=svg(doc,'text',{x:x0,y:109,class:'health-axis'});axis.textContent=temperature?'°F change':series.unit;chart.append(axis);
 }
 let previous=null;
 for(const point of plotted.filter(p=>dayStamp(p.day)>=start)){
  const x=toX(point.day),y=toY(point.value);
  if(previous&&dayStamp(point.day)-dayStamp(previous.day)===86400000)
   chart.append(svg(doc,'line',{x1:toX(previous.day),x2:x,y1:toY(previous.value),y2:y,stroke:'var(--accent)','stroke-width':2}));
  chart.append(svg(doc,'circle',{cx:x,cy:y,r:mini?2.2:3,fill:'var(--accent)'}));
  previous=point;
 }
 wrap.append(chart);
 if(!mini){
  const coverage=series.coverage;
  wrap.append(element(doc,'p',`${coverage.valid} of ${coverage.days} days have readings.`,'health-chart-caption'));
  if(series.trend&&validNumber(series.trend.value))
   wrap.append(element(doc,'p','Period median '+displayValue(temperature?series.trend.value*9/5:series.trend.value,temperature?'°F change':series.unit),'health-chart-caption'));
  if(series.baseline&&validNumber(series.baseline.value))
   wrap.append(element(doc,'p','Prior 30-day baseline '+displayValue(temperature?series.baseline.value*9/5:series.baseline.value,temperature?'°F change':series.unit)+` · ${series.baseline.valid} valid days`,'health-chart-caption'));
  const detail=details(doc,'Readings and source clocks');
  detail.append(table(doc,['Provider day','Reading','Source','Retrieved'],plotted.map(p=>[p.day,displayValue(p.value,temperature?'°F change':series.unit),SOURCE[p.collection]??'Oura',clock(p.retrieved_at)]),title));
  wrap.append(detail);
 }
 return wrap;
}
function fieldsRows(fields,prefix='',depth=0){
 if(depth>4||!fields||typeof fields!=='object')return [];
 const rows=[];
 for(const [key,value] of Object.entries(fields)){
  if(SKIP.has(key))continue;
  const name=prefix+readable(key),unit=UNITS[key];
  if(value&&typeof value==='object'&&!Array.isArray(value)){
   if(Array.isArray(value.items)&&validNumber(value.interval)&&value.interval>0&&value.timestamp){
    rows.push([name,`${value.items.filter(validNumber).length} of ${value.items.length} samples · ${value.interval} s interval · starts ${clock(value.timestamp)}`]);
   }else rows.push(...fieldsRows(value,name+' · ',depth+1));
  }else if(Array.isArray(value)){
   if(value.every(v=>v===null||['string','number','boolean'].includes(typeof v)))
    rows.push([name,value.length?value.slice(0,25).map(v=>displayValue(v,unit)).join(', ')+(value.length>25?` · ${value.length} total`:''):'No entries']);
   else for(let i=0;i<Math.min(value.length,20);i++)rows.push(...fieldsRows(value[i],name+' '+(i+1)+' · ',depth+1));
  }else rows.push([name,typeof value==='string'&&/^\d{4}-\d{2}-\d{2}T/.test(value)?clock(value):displayValue(value,unit)]);
 }
 return rows;
}
function sampleTables(doc,fields){
 const fragment=doc.createDocumentFragment();
 for(const [key,source] of Object.entries(fields??{})){
  if(!source||!Array.isArray(source.items)||!validNumber(source.interval)||source.interval<=0||!source.timestamp)continue;
  const start=Date.parse(source.timestamp);
  if(!Number.isFinite(start))continue;
  const open=details(doc,readable(key)+' sampled readings');
  let page=0;
  const body=element(doc,'div'),prev=element(doc,'button','Previous'),next=element(doc,'button','Next'),status=element(doc,'span',undefined,'health-muted');
  const fill=()=>{
   const offset=page*100,values=source.items.slice(offset,offset+100);
   body.replaceChildren(table(doc,['Time','Reading'],values.map((v,i)=>[
    clock(new Date(start+(offset+i)*source.interval*1000).toISOString()),
    displayValue(v,key==='heart_rate'?'bpm':key==='hrv'?'ms':'')]),readable(key)));
   status.textContent=`${offset+1}–${offset+values.length} of ${source.items.length}`;
   prev.disabled=page===0;next.disabled=offset+100>=source.items.length;
  };
  prev.type=next.type='button';prev.onclick=()=>{page--;fill();};next.onclick=()=>{page++;fill();};
  const controls=element(doc,'div',undefined,'health-v2-toolbar');controls.append(prev,next,status);
  open.append(controls,body);if(source.items.length)fill();fragment.append(open);
 }
 return fragment;
}
function recordView(doc,lane,row,index){
 const name=row.fields.type??row.fields.activity??row.fields.level??row.fields.source??lane.label;
 const block=details(doc,readable(name)+(row.provider_day?' · '+row.provider_day:row.measurement_at?' · '+clock(row.measurement_at):''));
 block.dataset.healthV2Record=String(index);
 const clocks=[['Provider day',row.provider_day??'Unavailable'],['Measured',clock(row.measurement_at)],
  ['Period start',clock(row.period_start_at)],['Period end',clock(row.period_end_at)],['Retrieved',clock(row.retrieved_at)],['Published',clock(lane.published_at)]];
 const rows=fieldsRows(row.fields);
 if(row.derived?.duration_seconds!=null)rows.push(['Elapsed duration',displayValue(row.derived.duration_seconds,'s')]);
 if(row.derived?.efficiency_derived!=null)rows.push(['Derived efficiency',displayValue(row.derived.efficiency_derived,'%')]);
 if(row.derived?.stage_shares)for(const [stage,value] of Object.entries(row.derived.stage_shares))if(value!=null)rows.push([readable(stage)+' share',displayValue(value,'%')]);
 block.append(table(doc,['Field','Reading'],rows,readable(name)+' data'));
 if(row.derived?.stages)for(const [resolution,runs] of Object.entries(row.derived.stages)){
  if(!runs.length)continue;
  const stage=details(doc,resolution+' stage timeline'),track=element(doc,'div',undefined,'health-v2-stage-track');
  track.setAttribute('role','img');track.setAttribute('aria-label',resolution+' sleep stage timeline. Accessible readings below.');
  for(const run of runs){
   const segment=element(doc,'span');segment.dataset.stage=run.stage;segment.style.flexGrow=String(run.duration_s);
   segment.title=`${readable(run.stage)} · ${run.offset_s}–${run.offset_s+run.duration_s} s`;track.append(segment);
  }
  stage.append(track,table(doc,['Stage','Offset (s)','Duration (s)'],runs.map(r=>[readable(r.stage),r.offset_s,r.duration_s]),'Sleep stages'));block.append(stage);
 }
 block.append(sampleTables(doc,row.fields));
 const source=details(doc,'Source and timestamps');
 source.append(table(doc,['Clock','Value'],clocks,lane.label+' provenance'),
  element(doc,'p','Oura · '+row.collection+' · record '+row.document_id+' · revision '+row.revision.slice(0,12),'health-muted'));
 if(row.quality?.length)source.append(element(doc,'p','Some source clock or interval metadata needs review.','health-stale'));
 block.append(source);return block;
}
function laneCard(doc,name,lane,selection){
 const card=element(doc,'section',undefined,'health-chart');
 card.dataset.healthV2Lane=name;
 const head=element(doc,'div',undefined,'health-chart-head');
 head.append(element(doc,'h3',lane.label),element(doc,'span',STATE[lane.state]??'Source status unavailable','health-chart-coverage'));
 card.append(head);
 if(name==='daily_activity')card.append(element(doc,'p','Oura activity days start at 4:00 a.m. Equivalent distance is energy-based. Total calories include active calories.','health-muted'));
 if(name==='daily_spo2')card.append(element(doc,'p','Oura oxygen is an aggregate. The breathing disturbance index is a separate measure from CPAP events per hour.','health-muted'));
 if(name==='vO2_max')card.append(element(doc,'p','Estimate units and method await source verification.','health-muted'));
 if(name==='daily_cardiovascular_age')card.append(element(doc,'p','Oura estimates vascular age and derives pulse wave velocity from it.','health-muted'));
 if(name==='ring_battery_level')card.append(element(doc,'p','Last observed battery sample. Connection status comes from the source check.','health-muted'));
 const shown=lane.records.filter(row=>name!=='sleep'||selection==='all'||(selection==='main'?row.fields.type==='long_sleep':row.fields.type==='late_nap'||row.fields.type==='sleep'));
 if(!shown.length)card.append(element(doc,'p','No readings to show for the selected date or range.','health-muted'));
 shown.forEach((record,index)=>card.append(recordView(doc,lane,record,index)));
 if(lane.newest)card.append(element(doc,'p','Newest source observation '+(lane.newest.includes('T')?clock(lane.newest):lane.newest),'health-muted'));
 if(lane.retrieved_at)card.append(element(doc,'p','Last successful source check '+clock(lane.retrieved_at),'health-muted'));
 if(lane.complete===false&&shown.length)card.append(element(doc,'p','Source range has incomplete coverage.','health-muted'));
 return card;
}
export function mountFullHealth(root,{request,onSavedChange,onRefreshState}={}){
 const doc=root.ownerDocument;
 let active='overview',day=null,range=7,source='all',sleep='all',payload=null,pending=null,timer=null,disposed=false,profile=false,checked=null;
 const toolbar=element(doc,'div',undefined,'health-v2-toolbar'),tabs=element(doc,'nav',undefined,'health-categories'),
       status=element(doc,'p',undefined,'health-muted'),body=element(doc,'div');
 let permissionOpen=false;
 root.setAttribute('aria-label','Oura and connected health sources');
 status.setAttribute('role','status');
 const dateLabel=element(doc,'label','Provider day '),date=element(doc,'input');date.type='date';dateLabel.append(date);
 const ranges=element(doc,'div',undefined,'health-ranges'),filterLabel=element(doc,'label','Source '),filter=element(doc,'select');
 for(const [value,label] of [['all','All sources'],['oura','Oura'],['phone','Phone and Watch']]){
  const option=element(doc,'option',label);option.value=value;filter.append(option);
 }
 filterLabel.append(filter);
 const map=new Map();
 for(const [value,label] of TABS){
  const b=element(doc,'button',label);b.type='button';b.dataset.healthV2Tab=value;
  b.onclick=()=>{active=value;render();};tabs.append(b);map.set(value,b);
 }
 for(const days of [7,30,90]){
  const b=element(doc,'button',days+'D');b.type='button';b.dataset.healthV2Range=days;
  b.onclick=()=>{range=days;render();void refresh();};ranges.append(b);
 }
 toolbar.append(dateLabel,ranges,filterLabel);root.append(tabs,toolbar,status,body);
 date.onchange=()=>{day=date.value||null;void refresh();};
 filter.onchange=()=>{source=filter.value;render();};
 const focusKey=()=>doc.activeElement?.closest('[data-health-v2-tab],[data-health-v2-range]')??null;
 function render(){
  if(disposed)return;
  const focused=focusKey();
  for(const [key,node] of map)node.setAttribute('aria-pressed',String(active===key));
  for(const node of ranges.children)node.setAttribute('aria-pressed',String(Number(node.dataset.healthV2Range)===range));
  if(!payload){body.replaceChildren(element(doc,'p','Waiting for the connected Health sources.','health-muted'));return;}
  date.value=day??payload.date;
  const focusOpen=new Set([...body.querySelectorAll('details[open][data-health-v2-record]')].map(d=>
   (d.closest('[data-health-v2-lane]')?.dataset.healthV2Lane??'')+':'+d.dataset.healthV2Record));
  body.replaceChildren();
  const updates=payload.refresh?.states??{};
  const phonePending=['hc','cuff'].some(key=>updates[key]==='selected_phone_enrollment_pending');
  const parts=[['oura','Oura'],['hc','Phone HR and oxygen'],['cuff','Cuff'],['ecg','ECG']].filter(([key])=>updates[key]&&updates[key]!=='selected_phone_enrollment_pending').map(([key,label])=>label+' · '+(STATE[updates[key]]??'Checking'));
  if(phonePending)parts.push('Monitor BP waiting for first S26 reading · Saved readings shown');
  status.textContent=parts.join('  |  ');
  if(updates.hc==='background_permission_required'){
   body.append(element(doc,'p','On the Galaxy phone, open Health Connect → App permissions → Biggy Phone & Watch → Access data in the background. Previously granted measurement access still applies.','health-muted'));
  }
  if(source==='phone'){
   body.append(element(doc,'p','Phone and Watch source charts appear below. Blood pressure, oxygen, heart rate and ECG retain independent source clocks.','health-muted'));
   return;
  }
  const grid=element(doc,'div',undefined,'health-charts');
  if(active==='overview'){
   const tiles=element(doc,'div',undefined,'health-readings');
   for(const [metric,label,lane,target] of CORE){
    const card=element(doc,'section',undefined,'health-reading'),state=payload.collections[lane];
    const values=payload.series[metric],point=values?.points?.at(-1);
    const s26={spo2:'s26_spo2',lowest_sleeping_hr:'s26_hr_min'}[metric],phone=s26&&!point?payload.phone?.series?.[s26]:null,phonePoint=phone?.latest;
    if(phonePoint){
     card.append(element(doc,'h3',label),element(doc,'div',displayValue(phonePoint.value,phone.unit),'health-value'),
                 element(doc,'small',`S26 · ${phonePoint.day} · Oura: ${STATE[state?.state]??'unavailable'}`,'health-muted'));
     card.append(trend(doc,s26,phone,payload.date,true));
    }else{
    card.append(element(doc,'h3',label),element(doc,'div',point?displayValue(point.value,values.unit):'Unavailable','health-value'),
                element(doc,'small',point?`Oura · ${point.day} · ${STATE[state?.state]??'Checked'}`:(STATE[state?.state]??'Source unavailable'),'health-muted'));
    card.append(trend(doc,metric,values,payload.date,true));
    }
    const more=element(doc,'button','View details');more.type='button';more.setAttribute('aria-label','View '+label+' details');more.onclick=()=>{active=target;render();map.get(target)?.focus();};card.append(more);
    tiles.append(card);
   }
   body.append(tiles);
   const phoneTiles=element(doc,'div',undefined,'health-readings');
   for(const [metric,label,target] of PHONE_TILES){
    const values=payload.phone?.series?.[metric],point=values?.latest??values?.points?.at(-1),card=element(doc,'section',undefined,'health-reading');
    let shown=point?displayValue(point.value,values.unit):'No S26 reading yet';
    if(point&&metric==='s26_bp_systolic'){const dia=payload.phone.series.s26_bp_diastolic?.latest;shown=`${Math.round(point.value)}/${dia?Math.round(dia.value):'?'} mmHg`;}
    card.append(element(doc,'h3',label),element(doc,'div',shown,'health-value'),element(doc,'small',point?`S26 · ${point.day}`:'S26 · Samsung Health','health-muted'));
    if(values?.points?.length)card.append(trend(doc,metric,values,payload.date,true));
    const more=element(doc,'button','View details');more.type='button';more.onclick=()=>{active=target;render();map.get(target)?.focus();};card.append(more);
    phoneTiles.append(card);
   }
   body.append(element(doc,'h3','Phone (S26) · Samsung Health'),phoneTiles);
  }else if(active==='compare'){
   const compare=element(doc,'section',undefined,'health-chart');
   compare.append(element(doc,'h3','Compare independent sources'),element(doc,'p','A comparison needs compatible units and measurement context, plus matching timestamps or intervals. Oura, Samsung and CPAP values remain separate.'),
    element(doc,'p','Day-by-day values from each source, side by side. Each keeps its own measurement method; differences are not corrected.','health-muted'));
   const pairs=[['Sleep','sleep_duration','s26_sleep_duration','s'],['Sleep score','sleep_score','s26_sleep_score','score / 100'],['Steps','steps','s26_steps','steps'],['Active calories','active_calories','s26_active_calories','kcal']];
   const days=[...new Set(pairs.flatMap(([,o,p])=>[...(payload.series[o]?.points??[]),...(payload.phone?.series?.[p]?.points??[])].map(x=>x.day)))].sort().reverse();
   const cell=(series,day,unit)=>{const point=series?.points?.find(x=>x.day===day);return point?displayValue(point.value,unit):'—';};
   compare.append(table(doc,['Day',...pairs.flatMap(([label])=>['Oura '+label.toLowerCase(),'S26 '+label.toLowerCase()])],
    days.map(day=>[day,...pairs.flatMap(([,o,p,unit])=>[cell(payload.series[o],day,unit),cell(payload.phone?.series?.[p],day,unit)])]),'Oura and S26 by day'));
   grid.append(compare);
  }else{
   if(active==='sleep'){
    const label=element(doc,'label','Sleep periods '),select=element(doc,'select');
    for(const [value,title] of [['all','All periods'],['main','Main sleep'],['naps','Naps and other sleep']]){
     const option=element(doc,'option',title);option.value=value;select.append(option);
    }
    select.value=sleep;select.onchange=()=>{sleep=select.value;render();};label.append(select);body.append(label);
    const stats=payload.derived?.sleep_consistency;
    if(stats?.valid_nights>=2)body.append(table(doc,['Measure','Value'],[
     ['Nights',stats.valid_nights],['Bedtime variability',displayValue(stats.bedtime_variability_s,'s')],
     ['Wake variability',displayValue(stats.wake_variability_s,'s')],['Duration variability',displayValue(stats.duration_sd_s,'s')],
     ['Source offset changed',stats.offset_changes?'Yes':'No']],'Sleep consistency'));
   }
   for(const metric of GRAPHS[active]??[])grid.append(trend(doc,metric,payload.series[metric],payload.date));
   if(active!=='devices')grid.prepend(phoneBlock(doc,payload,active));  // S26 first, full width
   for(const name of payload.sections[active]??[])if(payload.collections[name])grid.append(laneCard(doc,name,payload.collections[name],sleep));
   if(active==='oxygen'){
    const cpap=element(doc,'section',undefined,'health-chart');
    cpap.append(element(doc,'h3','CPAP therapy'),
     element(doc,'p','Waiting for a qualified therapy source. Usage, machine events per hour, mask seal, removals and myAir score each need their own source.','health-muted'));
    grid.append(cpap);
   }
   if(active==='devices'){
    const sourceStatus=element(doc,'section',undefined,'health-chart');
    const phoneStatus=element(doc,'section',undefined,'health-chart');
    phoneStatus.append(element(doc,'h3','Phone (S26) and previous phone sources'),table(doc,['Source','Status','Last sync'],
     (payload.phone?.sources??[]).map(src=>[src.label,src.state==='archived'?'Previous phone (kept)':(STATE[src.state]??src.state),clock(src.last_sync_at)]),'Phone sources'));
    grid.append(phoneStatus);
    sourceStatus.append(element(doc,'h3','All Oura collection states'));
    const rows=Object.values(payload.collections).sort((a,b)=>a.label.localeCompare(b.label)).map(lane=>[
     lane.label,STATE[lane.state]??'Source status unavailable',
     lane.newest?(lane.newest.includes('T')?clock(lane.newest):lane.newest):'Unavailable',
     clock(lane.retrieved_at)]);
    sourceStatus.append(table(doc,['Collection','Status','Newest observation','Last successful check'],rows,'Oura data sources'));
    const missing=payload.oura_permissions?.missing_collections??[];
    if(missing.length){
     const permissions=details(doc,'Review Oura permissions');
     permissions.open=permissionOpen;
     permissions.addEventListener('toggle',()=>{permissionOpen=permissions.open;});
     permissions.append(element(doc,'p','More access is required for '+missing.map(name=>payload.collections[name].label).join(', ')+'.'),
      element(doc,'p','Open the address below in a browser on the computer running the Oura connection (HAL). Review the requested access and confirm only the sources you want to add. Return here and select Refresh.'));
     const url='http://localhost:8090/oura/auth/start?purpose=full-health';
     permissions.append(element(doc,'code',url));
     const copy=element(doc,'button','Copy permission address');copy.type='button';
     copy.onclick=async()=>{try{await doc.defaultView.navigator.clipboard.writeText(url);copy.textContent='Address copied';}
      catch(_){copy.textContent='Select the address above';}};
     permissions.append(copy);sourceStatus.append(permissions);
    }
    grid.append(sourceStatus);
    const account=details(doc,'Private Oura profile');
    account.addEventListener('toggle',()=>{if(account.open&&!profile){profile=true;void refresh();}});
    const lane=payload.collections.personal_info;
    account.append(element(doc,'p',STATE[lane?.state]??'Source unavailable','health-muted'));
    if(profile&&lane?.records?.length)account.append(laneCard(doc,'personal_info',lane,sleep));
    if(profile)account.open=true;grid.append(account);
   }
  }
  if(grid.children.length)body.append(grid);
  for(const detail of body.querySelectorAll('details[data-health-v2-record]'))if(focusOpen.has(
   (detail.closest('[data-health-v2-lane]')?.dataset.healthV2Lane??'')+':'+detail.dataset.healthV2Record))detail.open=true;
  if(focused?.isConnected)focused.focus({preventScroll:true});
 }
 function stop(){
  clearTimeout(timer);
  pending?.abort();
  pending=null;
 }
 function headers(){
  const result={Accept:'application/json'};
  try{
   const win=doc.defaultView,token=win.__HERMES_CONFIG__?.csrfToken||win.parent.__HERMES_CONFIG__?.csrfToken;
   if(token)result['X-Hermes-CSRF-Token']=token;
  }catch(_){}
  return result;
 }
 async function refresh(trigger=false){
  if(disposed||doc.visibilityState==='hidden')return;
  stop();
  const current=new AbortController();
  pending=current;
  const deadline=setTimeout(()=>current.abort(),6500),config={cache:'no-store',credentials:'same-origin',signal:current.signal,headers:headers()};
  try{
   if(trigger){
    const post=await request(ENDPOINT,{...config,method:'POST',headers:{...config.headers,'Content-Type':'application/json'},body:'{}'});
    if(post.status===401||post.status===403){payload=null;render();}
    if(!post.ok)throw Error('health source check unavailable');
   }
   const params=new URLSearchParams({days:range});
   if(day)params.set('day',day);
   if(profile)params.set('profile','1');
   let response=await request(ENDPOINT+'?'+params,config);
   if(response.status===403&&profile){profile=false;params.delete('profile');response=await request(ENDPOINT+'?'+params,config);}
   if(response.status===401||response.status===403){payload=null;render();}
   if(!response.ok)throw Error('health details unavailable');
   const next=await response.json();
   if(next.schema!=='biggy.health-full.v2'||!next.collections||!next.series||!next.sections)throw Error('health details contract');
   if(disposed||current.signal.aborted||pending!==current)return;
   payload=next;
   onRefreshState?.(next.refresh?.states??{});
   render();
   const states=next.refresh?.states??{};
   const receipt=JSON.stringify([next.refresh?.request_id,states.hc,states.cuff,states.ecg]);
   if(receipt!==checked&&[states.hc,states.cuff,states.ecg].some(s=>['accepted','available','complete_empty','partial'].includes(s))){
    checked=receipt;onSavedChange?.();
   }
   const stillChecking=Object.values(states).some(s=>['pending','companion_pending'].includes(s));
   timer=setTimeout(()=>void refresh(),stillChecking?9000:60000);
  }catch(_){
   if(!disposed&&pending===current)
    status.textContent=payload?'Update unavailable. Last saved Health details are still shown.':'Additional Health sources are unavailable.';
  }finally{
   clearTimeout(deadline);
   if(pending===current)pending=null;
  }
 }
 render();
 return {refresh, suspend:stop, dispose(){disposed=true;stop();root.replaceChildren();}};
}

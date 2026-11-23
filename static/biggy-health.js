import {mountFullHealth} from '/static/biggy-health-v2.js?v=980277ef4e26cdef42d1';
// GUI-owned Health child surface. Source data remains ephemeral; no storage or telemetry.
export const SCHEMA = 'biggy.health-display.v1';
// HAL data-colour stylesheet revision: e329f084d5e8c2079899.
const labels = {samsung_sdk_sleep_duration:'Samsung sleep',samsung_sdk_sleep_score:'Samsung sleep score',samsung_sdk_energy_score:'Samsung energy score',samsung_sdk_skin_temperature:'Skin temperature',samsung_sdk_steps:'Steps',samsung_sdk_active_calories:'Active calories',samsung_sdk_active_time:'Active time',sleep_lowest_hr:'Sleep lowest HR',sleep_average_hrv:'HRV',sleep_average_breath:'Breathing',temperature_deviation:'Temperature change',blood_pressure:'Blood pressure',current_hr:'Oura heart rate',phone_current_hr:'Phone heart rate',hrv:'HRV',
  total_sleep_duration:'Sleep duration',sleep_score:'Sleep score',readiness_score:'Readiness',stress_high:'High stress',recovery_high:'Restorative time',resilience_level:'Resilience'};
const stateLabels = {available:'Available',stale:'Stale',unavailable:'Unavailable',empty:'No values',not_exposed:'Unavailable',archived:'Previous phone'};
const isClock = v => typeof v === 'string' && /(?:Z|[+-]\d\d:\d\d)$/.test(v) && Number.isFinite(Date.parse(v));
const finite = v => typeof v === 'number' && Number.isFinite(v);
const stamp = value => isClock(value) ? new Date(value).toLocaleString(undefined,{year:'numeric',month:'short',day:'numeric',hour:'numeric',minute:'2-digit',timeZoneName:'short'}) : 'Unknown';
function el(doc, tag, text, cls) {const node=doc.createElement(tag);if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node;}
function paired(row) {return row?.metric==='blood_pressure' && row.unit==='mmHg'
  && finite(row.value?.systolic) && row.value.systolic>0 && row.value.systolic<=500
  && finite(row.value?.diastolic) && row.value.diastolic>0 && row.value.diastolic<=500
  && isClock(row.measured_at) && isClock(row.observed_at) && Date.parse(row.measured_at)<=Date.parse(row.observed_at)
  && row.derivation==='source' && typeof row.source_id==='string' && row.source_id.length>0;}
function validMetric(row) {
  if(!row || !['source','derived'].includes(row.derivation) || !isClock(row.observed_at)
    || !(row.measured_at===null || isClock(row.measured_at)) || !['available','stale'].includes(row.state))return false;
  if(row.metric==='blood_pressure')return paired(row);
  if(row.metric==='resilience_level')return row.unit===null && ['limited','adequate','solid','strong','exceptional'].includes(row.value);
  const range={sleep_lowest_hr:[1,300,'bpm'],sleep_average_hrv:[0,1000,'ms'],sleep_average_breath:[1,100,'breaths/min'],temperature_deviation:[-100,100,'°C'],current_hr:[1,300,'bpm'],hrv:[0,1000,'ms'],sleep_score:[0,100,'score / 100'],readiness_score:[0,100,'score / 100'],total_sleep_duration:[0,172800,'s']}[row.metric];
  return !!range && finite(row.value) && row.value>=range[0] && row.value<=range[1] && row.unit===range[2];
}
export function validateDisplay(data) {
  if(data?.schema!==SCHEMA || !isClock(data.generated_at) || !Array.isArray(data.sources)
    || data.sources.length>16 || !Array.isArray(data.observations) || data.observations.length>32
    || !Array.isArray(data.blood_pressure_trend) || data.blood_pressure_trend.length>100)return false;
  const ids=new Set();
  for(const source of data.sources){
    if(!source || typeof source.id!=='string' || ids.has(source.id) || typeof source.label!=='string'
      || !Object.hasOwn(stateLabels,source.state))return false;
    ids.add(source.id);
    if(!(source.observed_at===null || isClock(source.observed_at)) || !(source.last_sync_at===null || isClock(source.last_sync_at))
      || !(source.age_seconds===null || finite(source.age_seconds)&&source.age_seconds>=0)
      || !(source.stale_after_seconds===null || finite(source.stale_after_seconds)&&source.stale_after_seconds>0))return false;
    if(source.observed_at!==null && Date.parse(source.observed_at)>Date.parse(data.generated_at))return false;
  }
  return data.observations.every(row=>validMetric(row) && ids.has(row.source_id)
    && Date.parse(row.observed_at)<=Date.parse(data.generated_at)
    && (row.measured_at===null || Date.parse(row.measured_at)<=Date.parse(row.observed_at)))
    && data.blood_pressure_trend.every(row=>paired(row) && ids.has(row.source_id)
      && Date.parse(row.observed_at)<=Date.parse(data.generated_at));
}

const HISTORY_SCHEMA='biggy.health-history.v1';
const historyUnits={samsung_sdk_sleep_duration:'s',samsung_sdk_sleep_score:'score',samsung_sdk_energy_score:'score',samsung_sdk_skin_temperature:'°C',samsung_sdk_steps:'steps',samsung_sdk_active_calories:'kcal',samsung_sdk_active_time:'s',samsung_sdk_blood_pressure:'mmHg',samsung_sdk_oxygen_saturation:'%',phone_current_hr:'bpm',stress_high:'s',recovery_high:'s',oxygen_saturation:'%',current_hr:'bpm',hrv:'ms',blood_pressure:'mmHg',total_sleep_duration:'s',sleep_score:'score / 100',readiness_score:'score / 100'};
const DAY=86400000;
function pointClock(point,basis){return basis==='source_day'?Date.parse(point.day+'T12:00:00Z'):Date.parse(point.measured_at);}
function validHistory(history,sources,generatedAt){
 if(!history || history.schema!==HISTORY_SCHEMA || !Array.isArray(history.series) || history.series.length>48)return false;
 const ids=new Set(sources.map(source=>source.id)),seen=new Set(),now=Date.parse(generatedAt);
 return history.series.every(series=>{
  // Each phone source is its own lane, so a previous phone's lane sits beside the current one (2026-11-22).
  const key=phoneSyncMeta(series)?series.metric+'/'+series.source_id:series?.metric;
  if(!series || !Object.hasOwn(historyUnits,series.metric) || !ids.has(series.source_id)
    || series.unit!==historyUnits[series.metric] || !['measurement','source_day'].includes(series.time_basis)
    || !Array.isArray(series.points) || series.points.length>20000 || seen.has(key))return false;
  if(series.coverage_days!==undefined && (!Number.isInteger(series.coverage_days)||![7,30,90].includes(series.coverage_days)))return false;
  if(['blood_pressure','samsung_sdk_blood_pressure'].includes(series.metric) && series.time_basis!=='measurement')return false;
  if(series.metric.startsWith('samsung_sdk_')&&(series.time_basis!=='measurement'||!String(series.source_id).startsWith('phone_samsung_sdk_')))return false;
  if(series.sync_state!==undefined && (!phoneSyncMeta(series)||Date.parse(series.sync_observed_at)>now))return false;
  seen.add(key);const clocks=new Set();
  return series.points.every(point=>{
   if(!point || (series.time_basis==='measurement'?!isClock(point.measured_at):typeof point.day!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(point.day)))return false;
   const at=pointClock(point,series.time_basis);if(!Number.isFinite(at))return false;if(series.time_basis==='source_day' && (new Date(at).toISOString().slice(0,10)!==point.day || point.day>generatedAt.slice(0,10)))return false;if(!Number.isFinite(at) || at>now+(series.time_basis==='source_day'?DAY:0) || clocks.has(at))return false;clocks.add(at);
   if(series.metric.startsWith('samsung_sdk_')&&(!isClock(point.measurement_end_at)||Date.parse(point.measurement_end_at)<at||Date.parse(point.measurement_end_at)>now))return false;
   const value=point.value;
   if(['blood_pressure','samsung_sdk_blood_pressure'].includes(series.metric))return finite(value?.systolic)&&value.systolic>0&&value.systolic<=500&&finite(value?.diastolic)&&value.diastolic>0&&value.diastolic<=500;
   const limits={samsung_sdk_sleep_duration:[0,86400],samsung_sdk_sleep_score:[0,100],samsung_sdk_energy_score:[0,100],samsung_sdk_skin_temperature:[20,45],samsung_sdk_steps:[0,200000],samsung_sdk_active_calories:[0,20000],samsung_sdk_active_time:[0,86400],samsung_sdk_oxygen_saturation:[0,100],phone_current_hr:[1,300],stress_high:[0,86400],recovery_high:[0,86400],oxygen_saturation:[0,100],current_hr:[1,300],hrv:[0,1000],total_sleep_duration:[0,172800],sleep_score:[0,100],readiness_score:[0,100]}[series.metric];
   return finite(value) && value>=limits[0] && value<=limits[1];
  });
 });
}
export function selectHistory(data,days){
 // Optional additive contract: current deployed scalar responses never become points.
 if(![7,30,90].includes(days) || !validHistory(data.history,data.sources,data.generated_at))return [];
 const end=Date.parse(data.generated_at),start=end-days*DAY;
 return data.history.series.map(series=>({...series,points:series.points.filter(point=>{const at=pointClock(point,series.time_basis);return at>=start && at<=end+(series.time_basis==='source_day'?DAY:0);}).sort((a,b)=>pointClock(a,series.time_basis)-pointClock(b,series.time_basis))}));
}
function printedLocalValid(value){
 const match=typeof value==='string'&&/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);if(!match)return false;
 const [year,month,day,hour,minute]=match.slice(1).map(Number),leap=year%4===0&&(year%100!==0||year%400===0),days=[31,leap?29:28,31,30,31,30,31,31,30,31,30,31];
 return year>0&&month>=1&&month<=12&&day>=1&&day<=days[month-1]&&hour<24&&minute<60;
}
function bpObservationGroups(rows){
 const groups=new Map();for(const row of rows){const key=JSON.stringify([row.source_package,row.device_binding,row.displayed_source]);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(row);}
 return [...groups.entries()].sort(([a],[b])=>a<b?-1:a>b?1:0).map(([,group])=>[...group].sort((a,b)=>a.displayed_local_datetime<b.displayed_local_datetime?-1:a.displayed_local_datetime>b.displayed_local_datetime?1:a.observation_id<b.observation_id?-1:a.observation_id>b.observation_id?1:0));
}
function bpCalendarWindow(rows,generatedAt,days){
 if(![7,30,90].includes(days)||!isClock(generatedAt))return [];
 const ordinal=(year,month,day)=>{const a=Math.floor((14-month)/12),y=year+4800-a,m=month+12*a-3;return day+Math.floor((153*m+2)/5)+365*y+Math.floor(y/4)-Math.floor(y/100)+Math.floor(y/400)-32045;};
 const current=new Date(generatedAt),end=ordinal(current.getFullYear(),current.getMonth()+1,current.getDate()),start=end-days+1;
 return rows.filter(row=>{const [year,month,day]=row.displayed_local_datetime.slice(0,10).split('-').map(Number),date=ordinal(year,month,day);return date>=start&&date<=end;});
}
function appendBpObservationChart(doc,card,section,rows,state,generatedAt,ownRanges,onRange){
 const controls=el(doc,'div',undefined,'health-chart-controls'),select=el(doc,'select'),rangeButtons=[];select.setAttribute('aria-label','Saved BP chart style');
 if(![7,30,90].includes(state.days))state.days=7;
 if(ownRanges){const ranges=el(doc,'div',undefined,'health-ranges');ranges.setAttribute('role','group');ranges.setAttribute('aria-label','Saved BP period');for(const days of [7,30,90]){const button=el(doc,'button',days+'D');button.type='button';button.dataset.days=String(days);button.onclick=()=>{if(disposed)return;state.days=days;if(card.__healthRangeChanged)card.__healthRangeChanged(days);else render();};rangeButtons.push(button);ranges.append(button);}controls.append(ranges);}
 for(const [value,label]of [['line','Line'],['bar','Bars']]){const option=el(doc,'option',label);option.value=value;select.append(option);}if(!['line','bar'].includes(state.type))state.type='line';select.value=state.type;controls.append(select);section.append(controls);
 const legend=el(doc,'div',undefined,'health-legend');for(const [name,colour]of [['Systolic','#3b82f6'],['Diastolic','#d97706']]){const item=el(doc,'span',name);item.style.setProperty('--series-colour',colour);legend.append(item);}section.append(legend);
 const plots=el(doc,'div',undefined,'health-bp-observation-plots');section.append(plots);
 const priorDispose=card.__healthChartDispose;let disposed=false,generation=0,observers=[];
 card.__healthChartDispose=()=>{if(disposed)return;disposed=true;generation++;for(const observer of observers)observer.disconnect();select.onchange=null;card.__healthRangeChanged=null;for(const button of rangeButtons)button.onclick=null;priorDispose?.();};
 function render(){for(const observer of observers)observer.disconnect();observers=[];plots.replaceChildren();const own=++generation,visible=bpCalendarWindow(rows,generatedAt,state.days);for(const button of rangeButtons)button.setAttribute('aria-pressed',String(Number(button.dataset.days)===state.days));onRange(visible);
  if(!visible.length)plots.append(el(doc,'p','No readings in this period.','health-chart-empty'));
  for(const group of bpObservationGroups(visible)){const plot=el(doc,'div',undefined,'health-bp-observation-plot');const svg=svgNode(doc,'svg',{role:'img','aria-label':'Saved blood-pressure screen observations, ordinal observations, millimetres of mercury'});plot.append(svg);plots.append(plot);
   function draw(){if(disposed||own!==generation||!card.isConnected)return;const css=doc.defaultView.getComputedStyle(card),width=Math.max(240,card.clientWidth-parseFloat(css.paddingLeft)-parseFloat(css.paddingRight)),height=184,left=46,right=12,top=20,bottom=52,w=width-left-right,h=height-top-bottom;
    svg.setAttribute('viewBox',`0 0 ${width} ${height}`);svg.replaceChildren();const values=group.flatMap(row=>[row.value.systolic,row.value.diastolic]),low=state.type==='bar'?0:Math.max(0,Math.floor((Math.min(...values)-10)/10)*10),high=Math.ceil((Math.max(...values)+10)/10)*10;
    const x=index=>left+w*(index+.5)/group.length,y=value=>top+(high-value)*h/(high-low);
    for(let n=0;n<3;n++){const value=high-(high-low)*n/2,yy=top+n*h/2;svg.append(svgNode(doc,'line',{x1:left,x2:width-right,y1:yy,y2:yy,class:'health-gridline'}));const text=svgNode(doc,'text',{x:left-7,y:yy+4,'text-anchor':'end',class:'health-axis'});text.textContent=String(Math.round(value));svg.append(text);}
    const unit=svgNode(doc,'text',{x:left,y:12,class:'health-axis'});unit.textContent='mmHg';svg.append(unit);
    for(const [component,colour]of [['systolic','#3b82f6'],['diastolic','#d97706']]){
     if(state.type==='line'&&group.length>1)svg.append(svgNode(doc,'polyline',{points:group.map((row,index)=>`${x(index)},${y(row.value[component])}`).join(' '),fill:'none',stroke:colour,'stroke-width':2,'vector-effect':'non-scaling-stroke'}));
     group.forEach((row,index)=>{let mark;if(state.type==='bar'){const barWidth=Math.max(1,Math.min(26,w/group.length*.28)),barX=x(index)+(component==='systolic'?-barWidth:0);mark=svgNode(doc,'rect',{x:barX,y:y(row.value[component]),width:barWidth,height:top+h-y(row.value[component]),fill:colour,rx:2});}else mark=svgNode(doc,'circle',{cx:x(index),cy:y(row.value[component]),r:3,fill:colour});mark.dataset.component=component;const title=svgNode(doc,'title');title.textContent=`${component==='systolic'?'Systolic':'Diastolic'}: ${row.value[component]} mmHg · ${row.displayed_local_datetime.replace('T',' ')}`;mark.append(title);svg.append(mark);});
    }
    const labels=new Set(width<500?[0,group.length-1]:[0,Math.floor((group.length-1)/2),group.length-1]);group.forEach((row,index)=>{if(!labels.has(index))return;const [date,time]=row.displayed_local_datetime.split('T'),label=svgNode(doc,'text',{x:x(index),y:height-30,'text-anchor':'middle',class:'health-axis'});label.textContent=date;svg.append(label);const clock=svgNode(doc,'text',{x:x(index),y:height-13,'text-anchor':'middle',class:'health-axis'});clock.textContent=time;svg.append(clock);});
   }
   const observer=new doc.defaultView.ResizeObserver(draw);observer.observe(card);observers.push(observer);queueMicrotask(draw);
  }
 }
 select.onchange=()=>{if(!['line','bar'].includes(select.value)||disposed)return;state.type=select.value;render();};render();
 section.append(el(doc,'p','Evenly spaced observations, not elapsed time.','health-chart-caption'));
}

// Screen sightings remain outside the timestamped history contract.
export function bpSightings(data){
 if(data?.schema!=='biggy.health-private-records.v1'||!Array.isArray(data.rows)||data.rows.length>100)throw Error('private_records_contract');
 const rows=data.rows.filter(r=>r?.transport==='samsung_health_ui_observation'&&r.metric==='blood_pressure');
 if(rows.some(r=>r.unit!=='mmHg'||r.source_package!=='com.sec.android.app.shealth'||typeof r.device_binding!=='string'||!r.device_binding||r.measurement_at!==null||r.measurement_end_at!==null||r.timezone!==null||r.offset_minutes!==null||r.charts_eligible!==false||r.private_record_id!==null||r.revision!==null||r.record_identity!=='observation_sighting_only'||r.time_precision!=='minute'||!Number.isSafeInteger(r.same_display_fingerprint_sightings)||r.same_display_fingerprint_sightings<1||!isClock(r.ingested_at)||!/^([a-f0-9]{64})$/.test(r.observation_id)||!printedLocalValid(r.displayed_local_datetime)||!finite(r.value?.systolic)||!finite(r.value?.diastolic)||r.value.systolic<=0||r.value.systolic>500||r.value.diastolic<=0||r.value.diastolic>500||typeof r.displayed_source!=='string'||r.displayed_source.length>512))throw Error('private_sighting_contract');
 if(new Set(rows.map(row=>row.observation_id)).size!==rows.length)throw Error('private_sighting_identity_conflict');
 return rows;
}
function appendBpSightings(doc,card,snapshot,state={type:'line',days:7},generatedAt){
 if(!snapshot?.rows?.length){
  if(snapshot?.state==='unavailable')card.append(el(doc,'p','Saved BP screen observations are unavailable in this session. Use the existing authenticated Health session.','health-muted'));
  return;
 }
 const hasTrend=!!card.querySelector('svg');
 if(!hasTrend){card.querySelector('.health-chart-empty')?.remove();card.querySelector('.health-chart-coverage').textContent='Saved screen observations';const controls=card.querySelector('.health-chart-controls');if(controls)controls.hidden=true;}
 const section=el(doc,'section',undefined,'health-bp-observations');section.dataset.bpSightings='true';

 const graph=el(doc,'div',undefined,'health-bp-saved-graph');section.append(graph);
 const wrap=el(doc,'div',undefined,'health-table-wrap'),table=el(doc,'table',undefined,'health-bp-table');table.setAttribute('aria-label','Saved blood-pressure screen observations');
 const head=el(doc,'thead'),tr=el(doc,'tr');
 for(const title of ['Reading','Displayed local time','Source']){const th=el(doc,'th',title);th.scope='col';tr.append(th);}head.append(tr);table.append(head);
 const body=el(doc,'tbody');table.append(body);wrap.append(table);
 function renderReadings(rows){body.replaceChildren();for(const row of bpObservationGroups(rows).flat()){const line=el(doc,'tr'),reading=el(doc,'td'),date=el(doc,'td'),source=el(doc,'td');reading.append(el(doc,'strong',`${row.value.systolic} / ${row.value.diastolic}`),el(doc,'small','mmHg'));const [day,time]=row.displayed_local_datetime.split('T');date.append(el(doc,'span',day),el(doc,'small',time));source.append(el(doc,'span',row.displayed_source||'Device source unknown'));line.append(reading,date,source);body.append(line);}}
 appendBpObservationChart(doc,card,graph,snapshot.rows,state,generatedAt,!hasTrend,renderReadings);
 section.append(el(doc,'p','Saved screen observations · local times, timezone unknown.','health-provenance'));
 const details=el(doc,'details',undefined,'health-bp-details');details.append(el(doc,'summary','Readings & source details'),wrap,el(doc,'p',`${snapshot.rows.length} saved screen-observation rows · Samsung Health. Printed local times have no UTC offset. Repeated sightings may show the same record; these are not unique clinical records or UTC trend points.`));
 const sightings=el(doc,'ul');snapshot.rows.forEach((row,index)=>sightings.append(el(doc,'li',`Saved row ${index+1}: ${row.same_display_fingerprint_sightings} matching ${row.same_display_fingerprint_sightings===1?'sighting':'sightings'}`)));details.append(sightings);
 if(!hasTrend){const sourceNote=card.querySelector('.health-chart-source');if(sourceNote)details.append(sourceNote);}section.append(details);
 card.append(section);
}
function ecgRecordValid(record){
 return record&&/^[a-f0-9]{64}$/.test(record.id)&&record.label==='Samsung Health Monitor ECG'
  &&record.source_label==='Samsung Health Monitor CSV export'&&record.historical===true&&record.unit==='mV'&&record.lead==='I'
  &&record.sample_rate_hz===500&&Number.isSafeInteger(record.sample_count)&&record.sample_count>1&&record.sample_count<=1000000
  &&record.duration_seconds===(record.sample_count-1)/500
  &&record.view_path==='/api/biggy/health/phone/ecg/waveforms/'+record.id
  &&(record.time_basis==='timezone_unknown'?record.recorded_at===null&&typeof record.recorded_local==='string'&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?$/.test(record.recorded_local):record.time_basis==='offset_provided'&&isClock(record.recorded_at));
}
function ecgCard(doc,catalog,request,preference={}){
 const card=el(doc,'section',undefined,'health-chart health-ecg-card');card.dataset.metric='ecg';
 const head=el(doc,'div',undefined,'health-chart-head'),badge=el(doc,'span','Source unavailable','health-chart-coverage');head.append(el(doc,'h3','ECG'),badge);card.append(head);
 const recordings=Array.isArray(catalog?.recordings)&&catalog.recordings.length<=256&&catalog.recordings.every(ecgRecordValid)&&new Set(catalog.recordings.map(r=>r.id)).size===catalog.recordings.length?catalog.recordings:[];
 if(catalog?.state!=='available'||!recordings.length){const body=el(doc,'div',undefined,'health-report-empty');
  badge.textContent=catalog?.state==='empty'?'No saved recordings':'Source unavailable';
  body.append(el(doc,'p','No ECG readings available.'));card.append(el(doc,'p','Waveform recordings and PDF reports are separate sources. A PDF report is not sampled waveform data.','health-provenance'));card.append(body);return card;}
 badge.textContent='Historical';
 const controls=el(doc,'div',undefined,'health-chart-controls'),select=el(doc,'select'),info=el(doc,'p',undefined,'health-ecg-info'),status=el(doc,'p',undefined,'health-ecg-status'),paneStatus=el(doc,'p',undefined,'health-pane-status'),plot=el(doc,'div',undefined,'health-ecg-plot'),paging=el(doc,'div',undefined,'health-ecg-paging');select.setAttribute('aria-label','ECG recording');
 for(const record of recordings){const option=el(doc,'option',record.recorded_local?record.recorded_local.replace('T',' ').slice(0,16):stamp(record.recorded_at));  // exact-time recordings show in local time (2026-11-22)
option.value=record.id;select.append(option);}
 const latest=recordings.find(r=>r.id===catalog.latest_imported_id)??recordings[0];
 let selected=(preference.userChosen?recordings.find(r=>r.id===preference.id):null)??latest,start=selected.id===preference.id&&Number.isSafeInteger(preference.start)&&preference.start>=0&&preference.start<selected.sample_count?preference.start:0;
 const newest=el(doc,'button','Latest imported ECG');newest.type='button';
 newest.onclick=()=>{preference.userChosen=false;selected=latest;start=0;select.value=selected.id;void load();};
 select.value=selected.id;controls.append(select,newest);const legend=el(doc,'div',undefined,'health-legend');legend.append(el(doc,'span','ECG'),el(doc,'small','mV','health-plot-unit'));card.append(controls,legend,info,plot,status,paneStatus);
 const previous=el(doc,'button','Previous 10s'),next=el(doc,'button','Next 10s'),retry=el(doc,'button','Retry ECG');for(const button of[previous,next,retry])button.type='button';retry.hidden=true;paging.append(previous,next,retry);card.append(paging,el(doc,'p','Samsung Health Monitor CSV export · historical recording. Time on the chart is relative to the recording start; this is not a live monitor.','health-provenance'));
 let disposed=false,controller=null,generation=0,resize=null;
 card.__healthChartDispose=()=>{disposed=true;generation++;controller?.abort();resize?.disconnect();select.onchange=previous.onclick=next.onclick=retry.onclick=newest.onclick=null;};
 async function load(){
  controller?.abort();controller=new AbortController();const own=++generation,record=selected,offset=start,activeController=controller;preference.id=record.id;preference.start=offset;
  previous.disabled=next.disabled=true;retry.hidden=true;plot.replaceChildren();resize?.disconnect();status.textContent='Loading ECG waveform…';paneStatus.textContent='Loading…';
  info.textContent=(record.time_basis==='timezone_unknown'?record.recorded_local.replace('T',' ')+' · local time, timezone unknown':stamp(record.recorded_at))+` · Lead ${record.lead} · ${record.sample_rate_hz} Hz · ${record.duration_seconds.toFixed(1)} s`;
  const timer=setTimeout(()=>activeController.abort(),6000);
  try{const response=await request(record.view_path+'?start='+offset+'&count=5000',{method:'GET',credentials:'same-origin',cache:'no-store',redirect:'error',signal:controller.signal,headers:{Accept:'application/json'}});if(!response.ok)throw Error('ecg_unavailable');const data=await response.json();
   if(disposed||own!==generation)return;
   if(!ecgRecordValid(data.recording)||data.recording.id!==record.id||data.recording.sample_count!==record.sample_count||data.start_sample!==offset||data.sample_rate_hz!==500||data.unit!=='mV'||data.time_origin!=='relative_seconds'||!Array.isArray(data.samples)||data.samples.length!==Math.min(5000,record.sample_count-offset)||!data.samples.every(finite)||data.has_more!==(offset+data.samples.length<record.sample_count))throw Error('ecg_contract');
   const samples=data.samples,svg=svgNode(doc,'svg',{role:'img','aria-label':'Historical ECG waveform, relative seconds and millivolts'});plot.append(svg);
   function draw(){if(disposed||own!==generation||!card.isConnected)return;const style=doc.defaultView.getComputedStyle(card),width=Math.max(240,card.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)),height=164,left=46,right=12,top=12,bottom=30,w=width-left-right,h=height-top-bottom;
    svg.setAttribute('viewBox',`0 0 ${width} ${height}`);svg.replaceChildren();let low=Math.min(...samples),high=Math.max(...samples),padding=Math.max((high-low)*.12,.01);low-=padding;high+=padding;
    for(let n=0;n<3;n++){const y=top+n*h/2,value=high-(high-low)*n/2;svg.append(svgNode(doc,'line',{x1:left,x2:width-right,y1:y,y2:y,class:'health-gridline'}));const label=svgNode(doc,'text',{x:left-7,y:y+4,'text-anchor':'end',class:'health-axis'});label.textContent=value.toFixed(2);svg.append(label);}
    for(let n=0;n<3;n++){const label=svgNode(doc,'text',{x:left+n*w/2,y:height-7,'text-anchor':n===0?'start':n===2?'end':'middle',class:'health-axis'});label.textContent=((offset+(samples.length-1)*n/2)/500).toFixed(1)+' s';svg.append(label);}
    const points=samples.map((value,index)=>`${(left+index*w/Math.max(1,samples.length-1)).toFixed(2)},${(top+(high-value)*h/(high-low)).toFixed(2)}`).join(' ');svg.append(svgNode(doc,'polyline',{points,fill:'none',stroke:'#19a995','stroke-width':1.2,'vector-effect':'non-scaling-stroke'}));
   }
   resize=new doc.defaultView.ResizeObserver(draw);resize.observe(card);queueMicrotask(draw);
   status.textContent=`${(offset/500).toFixed(1)}–${((offset+samples.length-1)/500).toFixed(1)} s of ${record.duration_seconds.toFixed(1)} s · ${samples.length.toLocaleString()} samples · mV`;
   paneStatus.textContent='';previous.disabled=offset===0;next.disabled=!data.has_more;
  }catch(_){if(!disposed&&own===generation){plot.replaceChildren();status.textContent='ECG waveform unavailable. Your other Health sources are preserved.';paneStatus.textContent='ECG unavailable. Try again.';retry.hidden=false;}}
  finally{clearTimeout(timer);}
 }
 select.onchange=()=>{const chosen=recordings.find(r=>r.id===select.value);if(!chosen)return;preference.userChosen=true;selected=chosen;start=0;load();};previous.onclick=()=>{preference.userChosen=true;start=Math.max(0,start-5000);load();};next.onclick=()=>{if(start+5000>=selected.sample_count)return;preference.userChosen=true;start+=5000;load();};retry.onclick=()=>load();load();return card;
}

function svgNode(doc,tag,attrs={}){const node=doc.createElementNS('http://www.w3.org/2000/svg',tag);for(const [key,value]of Object.entries(attrs))node.setAttribute(key,String(value));return node;}
const SERIES_COLOURS=['#3b82f6','#d97706','#22c55e','#e11d48','#a855f7','#14b8a6'];
const metricCharts={
 blood_pressure:{title:'Blood Pressure',metrics:['samsung_sdk_blood_pressure','blood_pressure'],unit:'mmHg',colour:'#3b82f6',type:'bar',empty:'Phone blood-pressure records are not connected to Biggy.'},
 current_hr:{title:'Heart Rate',metrics:['current_hr','phone_current_hr'],unit:'bpm',colour:'#3b82f6',type:'line',empty:'Heart-rate history is not exposed by the connected feed.'},
 blood_oxygen:{title:'Blood Oxygen',metrics:['samsung_sdk_oxygen_saturation','oxygen_saturation'],unit:'%',colour:'#0f9d92',type:'line',empty:'No qualified Samsung Health Connect oxygen records are available. Read permission alone does not prove stored measurements.'},
 ecg:{title:'ECG',metrics:[],unit:'',colour:'#9067c6',type:'line',empty:'Unavailable: no supported ECG waveform source is connected. A report or PDF is not waveform samples.'},
 sleep_readiness:{title:'Sleep & Readiness',metrics:['sleep_score','readiness_score','samsung_sdk_sleep_score','samsung_sdk_energy_score'],unit:'score / 100',colour:'#3b82f6',type:'bar',empty:'Sleep and readiness history are not exposed by the connected feed.'},
 total_sleep_duration:{title:'Sleep duration',metrics:['total_sleep_duration','samsung_sdk_sleep_duration'],unit:'h',colour:'#3b82f6',type:'line',empty:'Sleep-duration history is not exposed by the connected feed.'},
 stress:{title:'Stress',metrics:['stress_high','recovery_high'],unit:'min',colour:'#9067c6',type:'bar',empty:'Stress history is not exposed by the connected feed.'},
 // S26 Samsung Health daily feeds (2026-11-22)
 steps:{title:'Steps',metrics:['samsung_sdk_steps'],unit:'steps',colour:'#22c55e',type:'bar',empty:'No S26 step totals synced yet.'},
 active_calories:{title:'Active calories',metrics:['samsung_sdk_active_calories'],unit:'kcal',colour:'#f97316',type:'bar',empty:'No S26 activity totals synced yet.'},
 active_time:{title:'Active time',metrics:['samsung_sdk_active_time'],unit:'min',colour:'#14b8a6',type:'bar',empty:'No S26 active time synced yet.'},
 skin_temperature:{title:'Skin temperature',metrics:['samsung_sdk_skin_temperature'],unit:'°C',colour:'#e11d48',type:'line',empty:'No S26 skin temperature synced yet.'}
};
function phoneSyncMeta(item){
 if(String(item?.source_id??'').startsWith('phone_cuff_hc_'))return item.metric==='blood_pressure'&&item.origin_package==='com.quhwa.health'&&item.source_type==='owner_reported_physical_bp_cuff'&&item.provenance_label==='1byone Health via Health Connect'&&[7,30,90].includes(item.coverage_days)&&item.time_basis==='measurement'&&Array.isArray(item.points)&&['complete','complete_empty','partial','conflict_omitted'].includes(item.sync_state)&&typeof item.complete==='boolean'&&isClock(item.sync_observed_at)&&['validated_source_record_metadata','no_qualified_records'].includes(item.qualification_state)&&typeof item.calibration_reference_for_watch==='boolean'&&item.calibration_event===null&&item.revision_basis==='health_connect_last_modified_epoch_ms'&&[item.original_offset_unknown_count,item.manual_entry_count,item.recording_method_unknown_count,item.clock_collision_record_count,item.metadata_omitted_count].every(n=>Number.isSafeInteger(n)&&n>=0&&n<=30000)&&(item.qualification_state==='validated_source_record_metadata'||item.points.length===0)&&(['complete','complete_empty'].includes(item.sync_state)?item.complete&&item.reader_state==='read_complete'&&(item.sync_state!=='complete_empty'||item.points.length===0):!item.complete);
 if(String(item?.source_id??'').startsWith('phone_samsung_sdk_'))return ['samsung_sdk_blood_pressure','samsung_sdk_oxygen_saturation','samsung_sdk_sleep_duration','samsung_sdk_sleep_score','samsung_sdk_energy_score','samsung_sdk_skin_temperature','samsung_sdk_steps','samsung_sdk_active_calories','samsung_sdk_active_time'].includes(item.metric)&&[7,30,90].includes(item.coverage_days)&&item.time_basis==='measurement'&&Array.isArray(item.points)&&['complete','complete_empty','partial','conflict_omitted'].includes(item.sync_state)&&typeof item.complete==='boolean'&&isClock(item.sync_observed_at)&&item.provenance_label==='Samsung Health Data SDK'&&(item.sync_state!=='complete_empty'||item.complete&&item.points.length===0&&item.reader_state==='read_complete');
 if(!String(item?.source_id??'').startsWith('phone_hc_')||!['blood_pressure','phone_current_hr','oxygen_saturation'].includes(item.metric)
  ||![7,30,90].includes(item.coverage_days)||item.time_basis!=='measurement'||!Array.isArray(item.points)
  ||!['complete','complete_empty','partial','conflict_omitted'].includes(item.sync_state)||typeof item.complete!=='boolean'
  ||!isClock(item.sync_observed_at)||!['Samsung Health via Health Connect','Phone Health Connect'].includes(item.provenance_label))return false;
 if(item.sync_state==='complete_empty')return item.complete&&item.points.length===0&&item.reader_state==='read_complete';
 if(item.sync_state==='complete')return item.complete&&item.reader_state==='read_complete';
 return !item.complete;
}
function legendName(item,metric){
 const prev=item.previous_phone===true;   // a previous phone's lane is named as such (2026-11-22)
 if(metric==='current_hr')return item.metric==='current_hr'?'Oura':prev?'Previous phone':'Phone';
 if(metric==='blood_oxygen')return (prev?'Previous phone · ':'')+item.provenance_label;
 return labels[item.metric]??metricCharts[metric].title;
}

export function chartSeriesFor(metric,series){
 if(metric==='ecg'||!Array.isArray(series))return [];
 if(metric==='blood_oxygen')return series.filter(item=>item?.unit==='%'&&phoneSyncMeta(item)&&item.charts_eligible!==false&&(
  item.metric==='oxygen_saturation'&&item.provenance_label==='Samsung Health via Health Connect'||
  item.metric==='samsung_sdk_oxygen_saturation'&&item.provenance_label==='Samsung Health Data SDK'));
 const spec=metricCharts[metric];
 return spec?series.filter(item=>spec.metrics.includes(item?.metric)&&item.charts_eligible!==false&&Array.isArray(item.points)&&(item.points.length||phoneSyncMeta(item))):[];
}
function bpReadingPopup(doc,card,item,point,opener){
 const dialog=el(doc,'dialog',undefined,'health-bp-reading-dialog'),head=el(doc,'div',undefined,'health-bp-reading-head');
 const title=el(doc,'h3','Blood Pressure'),close=el(doc,'button','Close');close.type='button';close.setAttribute('aria-label','Close blood pressure reading');head.append(title,close);dialog.append(head);dialog.setAttribute('aria-label','Blood pressure reading');
 const values=el(doc,'div',undefined,'health-bp-reading-values');
 for(const [label,value,unit]of [['Systolic',point.value.systolic,'mmHg'],['Diastolic',point.value.diastolic,'mmHg'],['Heart rate',null,'bpm']]){
  const section=el(doc,'div');section.append(el(doc,'span',label,'health-bp-reading-label'),el(doc,'strong',value===null?'Unavailable':String(value),value===null?'health-bp-reading-unavailable':'health-bp-reading-value'));if(value!==null)section.append(el(doc,'small',unit));values.append(section);
 }
 dialog.append(values);const time=el(doc,'time',new Date(point.measured_at).toLocaleString(undefined,{year:'numeric',month:'short',day:'numeric',hour:'numeric',minute:'2-digit',second:'2-digit',timeZoneName:'short'}),'health-bp-reading-time');time.dateTime=point.measured_at;dialog.append(time);
 dialog.append(el(doc,'p','Source: '+(String(item.source_id).startsWith('phone_cuff_hc_')?'1byone':'Samsung Health Data SDK'),'health-bp-reading-source'));
 let finished=false;const finish=(restore=true)=>{if(finished)return;finished=true;dialog.close();dialog.remove();if(restore&&card.isConnected)(opener.isConnected?opener:card).focus({preventScroll:true});};
 close.onclick=()=>finish();dialog.addEventListener('cancel',event=>{event.preventDefault();finish();});dialog.addEventListener('click',event=>{if(event.target!==dialog)return;const box=dialog.getBoundingClientRect();if(event.clientX<box.left||event.clientX>box.right||event.clientY<box.top||event.clientY>box.bottom)finish();});
 card.append(dialog);dialog.showModal();close.focus({preventScroll:true});return finish;
}

function chart(doc,metric,allSeries,state,generatedAt,onChange,phoneSessionUnavailable=false,observationRange=false){
 const spec=metricCharts[metric],scoped=allSeries.filter(item=>spec.metrics.includes(item.metric)).sort((a,b)=>spec.metrics.indexOf(a.metric)-spec.metrics.indexOf(b.metric));
 const bpSources=metric==='blood_pressure'?scoped.filter(item=>phoneSyncMeta(item)&&(String(item.source_id).startsWith('phone_samsung_sdk_')||String(item.source_id).startsWith('phone_cuff_hc_'))):[];
 const hrSources=metric==='current_hr'?scoped:[];
 const source=metric==='blood_pressure'?(bpSources.find(item=>item.source_id===state.sourceId)??bpSources.find(item=>item.points.length&&item.previous_phone!==true)??bpSources.find(item=>item.points.length)??bpSources[0]):metric==='current_hr'?(hrSources.find(item=>item.source_id===state.sourceId)??hrSources.find(item=>item.metric==='phone_current_hr'&&item.previous_phone!==true&&item.points.length)??hrSources.find(item=>item.metric==='current_hr'&&item.points.length)??hrSources.find(item=>item.points.length)??hrSources[0]):null;
 const series=['blood_pressure','current_hr'].includes(metric)?(source?[source]:[]):scoped,maxDays=series.length?Math.max(...(metric==='current_hr'?hrSources:series).map(item=>item.coverage_days??90)):0,isScore=metric==='sleep_readiness';
 if(metric==='current_hr'&&maxDays&&state.days>maxDays)state.days=maxDays;
 // Until the owner picks a range, open on the shortest range that actually has readings (2026-11-22).
 if(!state.picked&&series.some(item=>item.points.length)){
  const g=Date.parse(generatedAt),has=n=>series.some(item=>item.points.some(point=>pointClock(point,item.time_basis)>=g-n*DAY));
  if(!has(state.days)){const n=[30,90].find(n=>n<=maxDays&&has(n));if(n)state.days=n;}
 }
 const days=state.days,sourceDays=series.length>0&&series.every(item=>item.time_basis==='source_day'),generated=Date.parse(generatedAt),today=Date.parse(generatedAt.slice(0,10)+'T00:00:00Z'),end=sourceDays?today+DAY:generated,start=sourceDays?end-days*DAY:end-days*DAY;
 const selected=series.map(item=>({...item,points:item.points.filter(point=>{const at=pointClock(point,item.time_basis);return at>=start&&at<=(sourceDays?end-1:end);}).sort((a,b)=>pointClock(a,item.time_basis)-pointClock(b,item.time_basis))}));
 const card=el(doc,'section',undefined,'health-chart');card.dataset.metric=metric;card.id='health-category-'+metric;card.tabIndex=-1;card.dataset.days=String(days);card.dataset.scale=state.scale;card.dataset.format=state.format;card.dataset.chartType=state.type;if(metric==='blood_pressure')card.__healthRangeChanged=days=>onChange({days},`button[data-days="${days}"]`);
 const syncedEmpty=selected.length>0&&selected.every(item=>phoneSyncMeta(item)&&item.sync_state==='complete_empty');
 const incompleteEmpty=selected.length>0&&!selected.some(item=>item.points.length)&&selected.some(item=>phoneSyncMeta(item)&&!item.complete);
 const partialSync=selected.some(item=>phoneSyncMeta(item)&&!item.complete);
 const sessionGap=phoneSessionUnavailable&&!maxDays&&['blood_pressure','blood_oxygen','current_hr'].includes(metric);
 const badge=sessionGap?'Session unavailable':syncedEmpty?'Synced · no records':incompleteEmpty?'Sync incomplete':partialSync?'Partial sync · '+maxDays+'D':maxDays?`${maxDays}-day feed`:'Source not connected';
 const head=el(doc,'div',undefined,'health-chart-head');head.append(el(doc,'h3',spec.title),el(doc,'span',badge,'health-chart-coverage'));card.append(head);
 const controls=el(doc,'div',undefined,'health-chart-controls'),ranges=el(doc,'div',undefined,'health-ranges');ranges.setAttribute('role','group');ranges.setAttribute('aria-label',`${spec.title} period`);
 for(const n of [7,30,90]){const button=el(doc,'button',`${n}D`);button.type='button';button.dataset.days=String(n);button.disabled=!observationRange&&n>maxDays;if(button.disabled)button.title='Not exposed by this feed';button.setAttribute('aria-pressed',String(maxDays>0&&n===days));button.onclick=()=>onChange({days:n,picked:true},`button[data-days="${n}"]`);ranges.append(button);}controls.append(ranges);
 function select(name,label,values,current){const element=el(doc,'select');element.dataset.control=name;element.setAttribute('aria-label',`${spec.title} ${label}`);for(const [value,text]of values){const option=el(doc,'option',text);option.value=value;element.append(option);}element.value=current;element.disabled=!maxDays;element.onchange=()=>onChange({[name]:element.value},`select[data-control="${name}"]`);controls.append(element);}
 select('scale','scale',[['auto','Auto scale'],['zero',isScore?'0–100 scale':'From zero']],state.scale);
 select('type','chart style',metric==='current_hr'?[['line','Line'],['dots','Points']]:[['line','Line'],['bar','Bars']],state.type);
 if(metric==='total_sleep_duration')select('format','duration unit',[['hours','Hours'],['minutes','Minutes']],state.format);
 if(metric==='blood_pressure'&&bpSources.length>1)select('sourceId','source',bpSources.map(item=>[item.source_id,String(item.source_id).startsWith('phone_cuff_hc_')?'1byone':'Samsung Health Data SDK']),source?.source_id);
 if(metric==='current_hr'&&hrSources.length>1)select('sourceId','source',hrSources.map(item=>[item.source_id,legendName(item,metric)]),source?.source_id);
 card.append(controls);
 if(metric==='blood_pressure'&&source){const note=String(source.source_id).startsWith('phone_cuff_hc_')?`${source.provenance_label} · cuff source is owner reported; Watch calibration reference: ${source.calibration_reference_for_watch?'owner reported':'not selected'}. No calibration event is inferred. ${source.clock_note} Unknown original offsets: ${source.original_offset_unknown_count}; manual entries: ${source.manual_entry_count}; recording method unknown: ${source.recording_method_unknown_count}. Same-clock records withheld: ${source.clock_collision_record_count}; metadata omitted: ${source.metadata_omitted_count}.`:source.provenance_label;card.append(el(doc,'p',note,'health-chart-source'));}
 const points=selected.flatMap(item=>item.points),count=points.length;
 if(!count){
  let message=sessionGap?'Phone Health data is unavailable for this session. Use your existing authenticated Biggy window, then Workspace → Health.':maxDays?'No observations in this period.':spec.empty;
  if(syncedEmpty){const item=selected[0];message=`Last sync: no ${item.provenance_label} records in its ${item.coverage_days}-day window. ${stamp(item.sync_observed_at)}.`;}
  else if(incompleteEmpty)message='Last phone sync was incomplete. No qualified records are available in this view; this does not establish an empty source.';
  card.classList.add('health-chart-unavailable');card.append(el(doc,'p',message,'health-chart-empty'));return card;
 }
 const unit=metric==='total_sleep_duration'?(state.format==='minutes'?'min':'h'):spec.unit;
 const convert=value=>metric==='stress'||metric==='active_time'?value/60:metric==='total_sleep_duration'?value/(state.format==='minutes'?60:3600):value;
 const values=[];for(const item of selected)for(const point of item.points){if(metric==='blood_pressure')values.push(point.value.systolic,point.value.diastolic);else values.push(convert(point.value));}
 let low=Math.min(...values),high=Math.max(...values),pad=Math.max((high-low)*.14,isScore?2:metric==='total_sleep_duration'?(state.format==='minutes'?15:.25):2);
 low=state.scale==='zero'?0:Math.max(0,low-pad);high=isScore&&state.scale==='zero'?100:high+pad;if(high<=low)high=low+1;
 const rawStep=(high-low)/4,magnitude=10**Math.floor(Math.log10(rawStep)),step=isScore&&state.scale==='zero'?25:([1,2,2.5,5,10].find(value=>value*magnitude>=rawStep)??10)*magnitude;low=Math.max(0,Math.floor(low/step)*step);high=Math.ceil(high/step)*step;
 const legend=el(doc,'div',undefined,'health-legend');
 for(const [index,name]of(metric==='blood_pressure'?['Systolic','Diastolic']:['sleep_readiness','stress','current_hr','blood_oxygen','total_sleep_duration'].includes(metric)?selected.map(item=>legendName(item,metric)):[spec.title]).entries()){const line=el(doc,'span',name);const phoneHR=metric==='current_hr'&&name==='Phone';line.style.setProperty('--series-colour',phoneHR?'#d97706':index?SERIES_COLOURS[index%SERIES_COLOURS.length]:spec.colour);line.dataset.lineStyle=index||phoneHR?'dashed':'solid';legend.append(line);}legend.append(el(doc,'small',unit,'health-plot-unit'));card.append(legend);
 if(selected.some(item=>item.metric.startsWith('samsung_sdk_')))card.append(el(doc,'p',selected.filter(item=>item.metric.startsWith('samsung_sdk_')).map(item=>legendName(item,metric)).join(' · '),'health-muted'));
 const svg=svgNode(doc,'svg',{role:'img','aria-label':`${spec.title}, ${days} days, ${unit}`});card.append(svg);
 card.append(el(doc,'p',`${count.toLocaleString()} observations · ${unit} · ${days}-day view${maxDays<90?` · ${maxDays}-day source window`:''}`,'health-chart-caption'));
 if(metric==='total_sleep_duration')card.append(el(doc,'p','Daily Oura sleep totals · source dates; measurement timestamps unavailable. Missing dates remain gaps.','health-muted'));
 let stopped=false,popupClose=null;
 function draw(){
  if(stopped||!card.isConnected)return;
  const style=doc.defaultView.getComputedStyle(card),w=Math.max(240,card.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight)),h=164,left=46,right=12,top=12,bottom=30,pw=w-left-right,ph=h-top-bottom;
  svg.setAttribute('viewBox',`0 0 ${w} ${h}`);svg.replaceChildren();
  const x=at=>left+Math.max(0,Math.min(1,(at-start)/(end-start)))*pw,y=value=>top+(high-convert(value))/(high-low)*ph;
  const intervals=Math.round((high-low)/step);for(let i=0;i<=intervals;i++){const value=low+step*i,yy=top+(1-i/intervals)*ph;svg.append(svgNode(doc,'line',{x1:left,x2:w-right,y1:yy,y2:yy,class:'health-gridline'}));const label=svgNode(doc,'text',{x:left-8,y:yy+4,'text-anchor':'end',class:'health-axis'});label.textContent=Number(value.toFixed(metric==='total_sleep_duration'&&state.format==='hours'?1:0));svg.append(label);}
  const tickCount=w>=500?4:3;for(let i=0;i<tickCount;i++){const at=start+(end-start)*i/(tickCount-1),text=svgNode(doc,'text',{x:x(at),y:h-7,'text-anchor':i===0?'start':i===tickCount-1?'end':'middle',class:'health-axis'});text.textContent=new Date(sourceDays&&i===tickCount-1?at-1:at).toLocaleDateString(undefined,{month:'short',day:'numeric',timeZone:'UTC'});svg.append(text);}
  const plot=svg;
  for(const [seriesIndex,item]of selected.entries()){
   const components=metric==='blood_pressure'?['systolic','diastolic']:[null];
   for(const [componentIndex,component]of components.entries()){
    const colour=componentIndex||metric==='current_hr'&&item.metric==='phone_current_hr'?'#d97706':seriesIndex?SERIES_COLOURS[seriesIndex%SERIES_COLOURS.length]:spec.colour,name=component?(componentIndex?'Diastolic':'Systolic'):['sleep_readiness','stress','current_hr','blood_oxygen','total_sleep_duration'].includes(metric)?legendName(item,metric):spec.title,dashed=componentIndex>0||seriesIndex>0||metric==='current_hr'&&item.metric==='phone_current_hr';let segment=[],previous=null;
    const flush=()=>{if(segment.length>1&&state.type==='line')plot.append(svgNode(doc,'polyline',{points:segment.join(' '),fill:'none',stroke:colour,'stroke-width':2,'stroke-dasharray':dashed?'5 4':'none','vector-effect':'non-scaling-stroke'}));segment=[];};
    const deltas=item.points.slice(1).map((point,index)=>pointClock(point,item.time_basis)-pointClock(item.points[index],item.time_basis)).filter(value=>value>0).sort((a,b)=>a-b),median=deltas[Math.floor(deltas.length/2)]??DAY;
    const daily=['samsung_sdk_sleep_duration','samsung_sdk_sleep_score','samsung_sdk_energy_score','samsung_sdk_steps','samsung_sdk_active_calories','samsung_sdk_active_time','samsung_sdk_skin_temperature'].includes(item.metric);
    const gap=item.time_basis==='source_day'||daily?1.6*DAY:Math.min(6*3600000,Math.max(1800000,median*3)),markerEvery=Math.max(1,Math.ceil(item.points.length/48));
    item.points.forEach((point,index)=>{
     const at=pointClock(point,item.time_basis),value=component?point.value[component]:point.value,px=x(at),py=y(value);
     if(previous!==null&&at-previous>gap)flush();segment.push(`${px},${py}`);previous=at;
     let mark=null;
     if(state.type==='bar'){const slots=selected.length*(metric==='blood_pressure'?2:1),slot=metric==='blood_pressure'?seriesIndex*2+componentIndex:seriesIndex,width=Math.max(1,Math.min(32,pw/days*.65/slots)),barX=px+(slot-(slots-1)/2)*width;mark=svgNode(doc,'rect',{x:Math.max(left,barX-width/2),y:py,width:Math.min(width,w-right-Math.max(left,barX-width/2)),height:Math.max(1,top+ph-py),fill:colour,rx:2});}
     else if(state.type==='dots'||item.points.length<=60||index%markerEvery===0||index===item.points.length-1)mark=svgNode(doc,'circle',{cx:px,cy:py,r:item.points.length>60?2:3,fill:colour});
     if(mark){mark.setAttribute('class','health-source-point');const tip=svgNode(doc,'title');tip.textContent=`${name}: ${convert(value).toFixed(metric==='total_sleep_duration'&&state.format==='hours'?1:0)} ${unit} · ${item.time_basis==='source_day'?point.day:stamp(point.measured_at)+(item.metric.startsWith('samsung_sdk_')&&point.measurement_end_at!==point.measured_at?' → '+stamp(point.measurement_end_at):'')}`;mark.append(tip);if(metric==='blood_pressure'){mark.setAttribute('role','button');mark.setAttribute('tabindex','0');mark.setAttribute('aria-haspopup','dialog');mark.setAttribute('aria-label',`Blood pressure reading: ${point.value.systolic} over ${point.value.diastolic} mmHg, ${stamp(point.measured_at)}`);const open=()=>{popupClose?.(false);popupClose=bpReadingPopup(doc,card,item,point,mark);};mark.onclick=open;mark.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();open();}};}plot.append(mark);}
    });flush();
   }
  }
 }
 const observer=new doc.defaultView.ResizeObserver(draw);observer.observe(card);queueMicrotask(draw);card.__healthChartDispose=()=>{stopped=true;popupClose?.(false);observer.disconnect();};return card;
}

function temperatureChangeF(value){const rounded=Number((value*9/5).toFixed(1));return (rounded>0?'+':'')+rounded.toFixed(1);}
function ouraSummaryValue(data,metric){
 const current=data.observations.filter(row=>row.metric===metric&&row.source_id==='hal_oura_summary');
 if(current.length===1)return {value:current[0].value,unit:current[0].unit,row:current[0],basis:'current'};
 if(current.length||!validHistory(data.history,data.sources,data.generated_at))return null;
 const histories=data.history.series.filter(series=>series.metric===metric&&series.source_id==='oura_history'&&series.charts_eligible!==false);
 if(histories.length!==1||!histories[0].points.length)return null;
 const series=histories[0],point=series.points.reduce((latest,item)=>pointClock(item,series.time_basis)>pointClock(latest,series.time_basis)?item:latest);
 return {value:point.value,unit:series.unit,basis:'history',date:series.time_basis==='source_day'?point.day:point.measured_at.slice(0,10)};
}
function presentHealthCard(doc,card,slot){
 slot.replaceChildren(el(doc,'h3',metricCharts[card.dataset.metric].title));
 const badge=card.querySelector('.health-chart-coverage'),original=badge?.textContent??'';
 if(original)slot.append(el(doc,'p',original));
 if(badge){badge.textContent=card.dataset.metric==='ecg'&&original.includes('Historical')?'Historical':/session/i.test(original)?'Sign in':/incomplete|partial/i.test(original)?'Partial':/unavailable|not connected|no records|no saved/i.test(original)?'No readings':'';badge.hidden=!badge.textContent;}
 for(const selector of ['.health-chart-source','.health-chart-caption','.health-provenance','.health-ecg-info','.health-ecg-status'])for(const node of card.querySelectorAll(selector))slot.append(node);
 for(const node of [...card.children])if(node.className==='health-muted')slot.append(node);
 const readings=card.querySelector('.health-bp-details');if(readings){const summary=readings.querySelector('summary');if(summary)summary.textContent='Readings';for(const selector of ['p','ul','.health-chart-source'])for(const node of readings.querySelectorAll(selector))slot.append(node);}
 const empty=card.querySelector('.health-chart-empty');if(empty){slot.append(el(doc,'p',empty.textContent));empty.textContent=/session|authenticated/i.test(empty.textContent)?'Sign in to view phone readings.':'No readings available.';}
 for(const svg of card.querySelectorAll('svg'))svg.classList.add('health-pane-plot');
 card.classList.add('health-pane');
}

export function mountHealth(root, {request=(url,options)=>fetch(url,options), onBack=()=>{}}={}) {
 const doc=root.ownerDocument;let disposed=false,controller=null,pollTimer=null,queued=false,failed=false;
 let monitorController=null,monitorTimer=null;
 const phoneSetup={monitor:null,hc:null,cuff:null};
 const setupPending=lane=>phoneSetup[lane]==='selected_phone_enrollment_pending';
 let lastData=null,refreshedAt=0,chartStates=new Map(),detailsOpen=false,recordsView=null,bpSnapshot=null,ecgPreference={},bpObservationState={type:'line',days:7};
 root.classList.add('biggy-health');root.id='biggyHealthDashboard';root.setAttribute('aria-label','Health dashboard');
 const header=el(doc,'div',undefined,'health-top'),intro=el(doc,'div'),h1=el(doc,'h1','Health');intro.append(h1);
 const actions=el(doc,'div',undefined,'health-actions'),back=el(doc,'button','Back'),refresh=el(doc,'button','Refresh');back.setAttribute('aria-label','Back to Workspace');back.type=refresh.type='button';back.onclick=onBack;refresh.onclick=()=>{void load();void requestMonitor();void fullHealth.refresh(true);};actions.append(back,refresh);header.append(intro,actions);
 const categories=el(doc,'nav',undefined,'health-categories');categories.setAttribute('aria-label','Health categories');actions.prepend(categories);
 const status=el(doc,'div',undefined,'health-status');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
 const monitor=el(doc,'div',undefined,'health-status');monitor.dataset.monitorRefresh='';monitor.setAttribute('role','status');monitor.hidden=true;
 const fullPanel=el(doc,'section',undefined,'health-full-v2'),content=el(doc,'div'),recordsPanel=el(doc,'section');
 recordsPanel.hidden=true;root.append(header,status,monitor,recordsPanel,fullPanel,content);
 const fullHealth=mountFullHealth(fullPanel,{request,onRefreshState:states=>{phoneSetup.hc=states.hc??null;phoneSetup.cuff=states.cuff??null;updateStatus(!!controller);},onSavedChange:()=>{if(controller)queued=true;else void load();}});
 const dataMenu=el(doc,'details',undefined,'health-details'),dataSummary=el(doc,'summary','Health data'),dataButton=el(doc,'button','Backend data');dataButton.type='button';dataMenu.append(dataSummary,dataButton);actions.append(dataMenu);
 dataButton.onclick=async()=>{dataMenu.open=false;dataButton.disabled=true;try{const module=await import('/static/biggy-health-records.js?v=b0d7dc2f25f3db96');if(disposed)return;recordsView?.dispose();recordsPanel.hidden=false;recordsView=module.mountHealthRecords(recordsPanel,{request,onClose:()=>{recordsView?.dispose();recordsView=null;recordsPanel.hidden=true;dataSummary.focus();}});}catch{if(!disposed)status.textContent='Saved Health data is unavailable. Your charts were preserved.';}finally{if(!disposed)dataButton.disabled=false;}};
 function clearContent(){for(const card of content.querySelectorAll('.health-chart'))card.__healthChartDispose?.();content.replaceChildren();categories.replaceChildren();}
 function render(data){
  clearContent();const sourceMap=new Map(data.sources.map(source=>[source.id,source]));
  const elapsed=Math.max(0,Math.floor((Date.now()-refreshedAt)/1000));
  const stale=row=>row?.state==='stale'||sourceMap.get(row?.source_id)?.state==='stale'||((sourceMap.get(row?.source_id)?.age_seconds??0)+elapsed>(sourceMap.get(row?.source_id)?.stale_after_seconds??Infinity));
  const currentHead=el(doc,'div',undefined,'health-section-head');currentHead.append(el(doc,'h2','Oura'));content.append(currentHead);
  const summary=el(doc,'div',undefined,'health-readings health-oura-primary');
  for(const [metric,title]of [['readiness_score','Readiness'],['sleep_score','Sleep score'],['current_hr','Current heart rate'],['total_sleep_duration','Sleep duration'],['resilience_level','Resilience']]){
   const item=ouraSummaryValue(data,metric),tile=el(doc,'section',undefined,'health-reading');tile.dataset.metric=metric;tile.append(el(doc,'h3',title));
   let value=item?String(item.value):'No data',unit=item?.unit;
   if(item&&metric==='total_sleep_duration'){value=`${Math.floor(item.value/3600)}h ${Math.floor(item.value%3600/60)}m`;unit=null;}
   if(item&&metric==='resilience_level')value=value.charAt(0).toUpperCase()+value.slice(1);
   const number=el(doc,'div',value,'health-value');if(unit)number.append(el(doc,'span',unit==='score / 100'?'/100':unit,'health-unit'));tile.append(number);
   const note=item?.basis==='history'?'Last available · '+item.date:item?.row&&stale(item.row)?'Stale':item?.row?.measured_at?stamp(item.row.measured_at):'';
   const subtitle=el(doc,'small',note,item?.row&&stale(item.row)?'health-stale':'health-muted');subtitle.hidden=!note;tile.append(subtitle);if(!item)tile.classList.add('health-reading-empty');summary.append(tile);
  }content.append(summary);
  const secondary=el(doc,'div',undefined,'health-readings health-oura-secondary');secondary.setAttribute('aria-label','Additional Oura metrics');
  for(const [metric,title]of [['body_clock','Body Clock'],['sleep_debt','Sleep Debt'],['sleep_lowest_hr','Sleep lowest HR'],['temperature_deviation','Temperature'],['sleep_average_hrv','HRV'],['sleep_average_breath','Breathing']]){
   const item=ouraSummaryValue(data,metric==='sleep_debt'?'total_sleep_duration':metric),tile=el(doc,'section',undefined,'health-reading');tile.dataset.metric=metric;if(metric==='sleep_debt')tile.dataset.sourceMetric='total_sleep_duration';tile.append(el(doc,'h3',title));if(!item)tile.classList.add('health-reading-empty');
   if(metric==='sleep_debt'){
    const pair=el(doc,'div',undefined,'health-dual-metric'),total=el(doc,'div',undefined,'health-dual-part'),debt=el(doc,'div',undefined,'health-dual-part');
    total.append(el(doc,'span','Total','health-dual-label'),el(doc,'div',item?`${Math.floor(item.value/3600)}h ${Math.floor(item.value%3600/60)}m`:'No data','health-value'));debt.append(el(doc,'span','Debt','health-dual-label'),el(doc,'div','No data','health-value health-dual-missing'));pair.append(total,debt);tile.append(pair);
   }else if(metric==='temperature_deviation'){
    const pair=el(doc,'div',undefined,'health-dual-metric'),current=el(doc,'div',undefined,'health-dual-part'),change=el(doc,'div',undefined,'health-dual-part');
    current.append(el(doc,'span','Current Temp','health-dual-label'),el(doc,'div','No data','health-value health-dual-missing'));
    const number=el(doc,'div',item?temperatureChangeF(item.value):'No data','health-value');if(item)number.append(el(doc,'span','°F','health-unit'));change.append(el(doc,'span','Change','health-dual-label'),number);pair.append(current,change);tile.append(pair);
   }else{const number=el(doc,'div',item?String(item.value):'No data','health-value');if(item?.unit)number.append(el(doc,'span',item.unit,'health-unit'));tile.append(number);}
   if(item){const note=item.basis==='history'?'Last available · '+item.date:item.row?[item.row.source_day,stale(item.row)?'Stale':null].filter(Boolean).join(' · '):'';const qualification=el(doc,'small',note,item.row&&stale(item.row)?'health-stale':'health-muted');qualification.hidden=!note;tile.append(qualification);}secondary.append(tile);
  }content.append(secondary);
  const anyHistory=validHistory(data.history,data.sources,data.generated_at)&&data.history.series.some(series=>series.points.length>=1);

  const paneTechnical=el(doc,'div',undefined,'health-pane-technical'),technicalSlots=new Map();
  function presentPane(metric,card){let slot=technicalSlots.get(metric);if(!slot){slot=el(doc,'section');technicalSlots.set(metric,slot);paneTechnical.append(slot);}presentHealthCard(doc,card,slot);}
  function addCategory(metric,card){
   card.id='health-category-'+metric;card.tabIndex=-1;presentPane(metric,card);
   const button=el(doc,'button',metricCharts[metric].title);button.type='button';button.dataset.category=metric;button.setAttribute('aria-controls',card.id);
   button.onclick=()=>{const target=content.querySelector('#health-category-'+metric);target?.scrollIntoView?.({block:'start',behavior:'smooth'});target?.focus({preventScroll:true});};categories.append(button);
  }
  const grid=el(doc,'div',undefined,'health-charts');
  for(const metric of ['blood_pressure','current_hr','blood_oxygen','ecg','sleep_readiness','total_sleep_duration','stress','steps','active_calories','active_time','skin_temperature']){
   if(metric==='ecg'){const report=ecgCard(doc,data.ecg,request,ecgPreference);addCategory(metric,report);grid.append(report);continue;}
   // S26-only panes appear once the phone has synced readings for them (2026-11-22).
   if(['steps','active_calories','active_time','skin_temperature'].includes(metric)&&!chartSeriesFor(metric,anyHistory?data.history.series:[]).some(item=>item.points.length))continue;
   const spec=metricCharts[metric];const available=chartSeriesFor(metric,anyHistory?data.history.series:[]);
   const cap=available.length?(metric==='current_hr'?Math.max:Math.min)(...available.map(item=>item.coverage_days??data.history.window_days??90)):0;
   if(!chartStates.has(metric))chartStates.set(metric,{days:7,scale:metric==='sleep_readiness'?'zero':'auto',format:metric==='total_sleep_duration'?'hours':'source',type:spec.type});
   const state=chartStates.get(metric);if(metric==='blood_pressure'&&bpSnapshot?.rows?.length)state.days=bpObservationState.days;else if(cap&&state.days>cap)state.days=cap;
   let currentCard;
   const create=()=>chart(doc,metric,available,state,data.generated_at,(change,focus)=>{Object.assign(state,change);if(metric==='blood_pressure'&&change.days)bpObservationState.days=change.days;const replacement=create();currentCard.__healthChartDispose?.();currentCard.replaceWith(replacement);currentCard=replacement;if(metric==='blood_pressure')appendBpSightings(doc,currentCard,bpSnapshot,bpObservationState,data.generated_at);presentPane(metric,currentCard);currentCard.querySelector(focus)?.focus({preventScroll:true});},bpSnapshot?.state==='session_unavailable',metric==='blood_pressure'&&!!bpSnapshot?.rows?.length);
   currentCard=create();if(metric==='blood_pressure')appendBpSightings(doc,currentCard,bpSnapshot,bpObservationState,data.generated_at);addCategory(metric,currentCard);grid.append(currentCard);
  }content.append(grid);
  const details=el(doc,'details',undefined,'health-details');details.open=detailsOpen;details.addEventListener('toggle',()=>{detailsOpen=details.open;});details.append(el(doc,'summary','Technical details'));
  const body=el(doc,'div',undefined,'health-diagnostics');body.append(paneTechnical);
  for(const source of data.sources){const section=el(doc,'section');section.append(el(doc,'h3',source.label));
   section.append(el(doc,'p',`${stateLabels[source.state]} · Cache sync ${stamp(source.last_sync_at)} · Observed ${stamp(source.observed_at)} · Age ${source.age_seconds===null?'unknown':source.age_seconds+elapsed+'s'} · TTL ${source.stale_after_seconds??'unknown'}s`));
   if(source.reason)section.append(el(doc,'p',source.reason.replaceAll('_',' ')));body.append(section);
  }
  if(data.history)for(const series of data.history.series??[]){const meta=el(doc,'section');meta.append(el(doc,'h3',labels[series.metric]??series.metric),el(doc,'p',`${series.provenance_label??series.source_id} · ${series.coverage_days??data.history.window_days??'unknown'}D source window · ${series.points?.length??0} observations · ${series.unit} · ${series.time_basis}`));for(const [key,value]of Object.entries(series))if(!['points','metric','source_id','unit','coverage_days','time_basis','provenance_label'].includes(key))meta.append(el(doc,'p',key+': '+String(value)));body.append(meta);}
  if(bpSnapshot?.rows?.length){const note=el(doc,'section');note.append(el(doc,'h3','Saved BP observations'),el(doc,'p','Evenly spaced observations, not elapsed time. Local printed times have no timezone; sightings are not unique clinical records or UTC trend points. Saved BP7D/30D/90D windows use the viewer-local calendar date of the aware dashboard generated_at clock, inclusive of today; only visible chart/Readings are filtered. No UTC measurement instant is assigned, and current API row bounds do not certify full90-day coverage.'));bpSnapshot.rows.forEach((row,index)=>note.append(el(doc,'p',`Saved row ${index+1}: ${row.displayed_source} · ${row.displayed_local_datetime} · ${row.same_display_fingerprint_sightings} matching sightings`)));body.append(note);}
  const ouraDetails=el(doc,'section');ouraDetails.append(el(doc,'h3','Oura summary qualification'));for(const metric of ['readiness_score','sleep_score','current_hr','total_sleep_duration','resilience_level']){const item=ouraSummaryValue(data,metric);ouraDetails.append(el(doc,'p',`${labels[metric]??metric}: ${item?.basis==='history'?'Last available Oura history observation · '+item.date:item?'Admitted current summary (retain source stale status)':'No admitted value'}`));}ouraDetails.append(el(doc,'p','Body Clock and Sleep Debt are not supplied by the public Oura API. Sleep Debt Total reuses the admitted Oura total_sleep_duration (or explicitly dated last available same-metric Oura history); Debt remains No data and is not derived from an assumed sleep target. Sleep lowest HR is the API sleep minimum from 30-second samples, not the app resting minimum from aggregated 5-minute samples. Temperature display follows Rick’s stated Imperial/°F setting, not an automatic Oura-account preference sync. The source deviation remains °C; displayed change is Δ°C × 9/5 (no +32). No absolute Current Temp source is admitted, so Current Temp is No data. A baseline, readiness contributor score or temperature deviation is not an absolute body-temperature reading.'));for(const row of data.observations.filter(row=>['sleep_lowest_hr','temperature_deviation','sleep_average_hrv','sleep_average_breath'].includes(row.metric)))ouraDetails.append(el(doc,'p',`${labels[row.metric]} · ${row.source_field} · source day ${row.source_day} · sleep period ended ${row.period_end_at??'not supplied'} · measurement instant not supplied · cache observed ${row.observed_at}`));body.append(ouraDetails);
  const clocks=el(doc,'section');clocks.append(el(doc,'h3','Measurement time & units'));
  for(const row of data.observations)clocks.append(el(doc,'p',`${labels[row.metric]} · ${sourceMap.get(row.source_id)?.label||row.source_id} · Measured ${stamp(row.measured_at)} · ${row.derivation}${row.metric==='total_sleep_duration'?' · Display converted from source seconds':''}`));
  clocks.append(el(doc,'p','A cache sync is not a measurement time. Missing values are not zero. Saved BP screen sightings retain their printed local times and are excluded from UTC trends. Unexposed source fields remain unavailable.'));
  body.append(clocks);const historyNote=el(doc,'section');historyNote.append(el(doc,'h3','History coverage'),el(doc,'p',anyHistory?'Only timestamped or source-dated observations are charted. Missing dates stay gaps.':'The connected Oura cache is a current summary. No qualified historical series is exposed; no trend points were inferred from it.'));
  if(anyHistory && data.history.complete===false)historyNote.append(el(doc,'p','Coverage is incomplete; some periods or metrics are missing.'));
  if(data.history && !validHistory(data.history,data.sources,data.generated_at))historyNote.append(el(doc,'p','Historical source rejected: invalid, duplicate, mixed or unqualified observations.'));body.append(historyNote);details.append(body);content.append(details);
 }
 function preserveFocus(){
  const active=doc.activeElement;
  if(categories.contains(active)){
   const category=active.dataset.category;
   return ()=>[...categories.children].find(node=>node.dataset.category===category)?.focus({preventScroll:true});
  }
  const card=active?.closest('.health-chart');
  if(!card?.id||!content.contains(card))return ()=>{};
  const path=[];
  for(let node=active;node!==card;node=node.parentElement)path.unshift([...node.parentElement.children].indexOf(node));
  return ()=>{
   const replacement=path.reduce((node,index)=>node?.children[index],doc.getElementById(card.id));
   if(replacement?.tagName===active.tagName&&replacement.getAttribute('aria-label')===active.getAttribute('aria-label'))replacement.focus({preventScroll:true});
  };
 }
 function retainOura(next){
  if(!lastData)return next;
  const retained=new Set();
  const sources=next.sources.map(source=>{
   if(source.state!=='unavailable'||!['hal_oura_summary','oura_history'].includes(source.id))return source;
   const previous=lastData.sources.find(item=>item.id===source.id&&item.observed_at);
   if(!previous)return source;
   const seconds=Math.floor((Date.parse(next.generated_at)-Date.parse(previous.observed_at))/1000);
   if(!Number.isFinite(seconds)||seconds<0)return source;
   retained.add(source.id);
   return {...previous,age_seconds:seconds,state:'stale',reason:'last_available_after_update_failure'};
  });
  if(!retained.size)return next;
  const observations=next.observations.filter(row=>!retained.has(row.source_id));
  for(const row of lastData.observations)if(retained.has(row.source_id))observations.push({...row,state:'stale'});
  let history=next.history;
  if(retained.has('oura_history')&&lastData.history){
   const previous=lastData.history.series.filter(series=>series.source_id==='oura_history');
   const current=(history?.series??[]).filter(series=>series.source_id!=='oura_history');
   history={...lastData.history,...history,complete:false,series:[...previous,...current]};
  }
  return {...next,sources,observations,history};
 }
 function visible(){return doc.visibilityState!=='hidden';}
 function age(){return Math.max(0,Math.floor((Date.now()-refreshedAt)/1000));}
 function sourceStale(source,elapsed){
  return source?.state==='stale'||(source?.age_seconds??0)+elapsed>(source?.stale_after_seconds??Infinity);
 }
 function updateStatus(updating=false){
  const messages=[];
  if(updating)messages.push(lastData?'Checking for new readings…':'Loading Health…');
  else if(failed)messages.push(lastData?'Could not check for new readings. Showing last available data.':'Health unavailable. Refresh to retry.');
  if(lastData){
   const elapsed=age();
   const oura=lastData.sources.find(source=>source.id==='hal_oura_summary');
   const history=lastData.sources.find(source=>source.id==='oura_history');
   if(oura?.state==='unavailable')messages.push('Oura readings are unavailable.');
   else if(sourceStale(oura,elapsed))messages.push('Oura summary is out of date.');
   if(history?.state==='unavailable')messages.push('Oura history is unavailable.');
   else if(sourceStale(history,elapsed))messages.push('Oura history is out of date.');
   for(const [metric,label] of [['phone_current_hr','Phone heart rate'],['oxygen_saturation','Phone blood oxygen']]){
    // Skip a previous phone's retained lane (2026-11-22): staleness is judged on the current phone only.
    const lane=lastData.history?.series?.find(item=>item.metric===metric&&item.provenance_label==='Samsung Health via Health Connect'&&!lastData.sources.find(s=>s.id===item.source_id)?.archived);
    const source=lane&&lastData.sources.find(item=>item.id===lane.source_id);
    if(phoneSetup.hc!==null&&!setupPending('hc')&&lane&&source&&sourceStale(source,elapsed))messages.push(label+' has an older phone sync.');
   }
   if(bpSnapshot?.state==='session_unavailable')messages.push('Sign in to view phone readings.');
   else{
    for(const [prefix,label] of [['phone_samsung_sdk_','Samsung BP'],['phone_cuff_hc_','1byone cuff']]){
     const sources=lastData.sources.filter(source=>source.id.startsWith(prefix));
     const setupLane=prefix==='phone_cuff_hc_'?'cuff':'monitor';
     if(phoneSetup[setupLane]===null||setupPending(setupLane))continue;
     if(sources.some(source=>sourceStale(source,elapsed)))messages.push(label+' has an older phone sync.');
     else if(sources.some(source=>source.state==='unavailable'))messages.push(label+' readings are unavailable.');
    }
   }
  }
  const message=messages.join(' ');
  if(status.textContent!==message)status.textContent=message;
  status.hidden=!message;
  if(failed)status.dataset.state='error';else delete status.dataset.state;
 }
 function markAge(){
  if(disposed||!visible()||!lastData)return;
  const elapsed=age();
  for(const tile of root.querySelectorAll('.health-reading')){
   const row=lastData.observations.find(item=>item.metric===(tile.dataset.sourceMetric??tile.dataset.metric));
   const source=lastData.sources.find(item=>item.id===row?.source_id),small=tile.querySelector('small');
   if(row&&small&&(row.state==='stale'||sourceStale(source,elapsed))){
    small.textContent=(row.source_day?row.source_day+' · ':'')+'Stale';
    small.className='health-stale';
    small.hidden=false;
   }
  }
  updateStatus(!!controller);
 }
 async function readSavedBp(options){
  try{
   const response=await request('/api/biggy/health/phone/records?offset=0',options);
   if(response.ok)return {state:'available',rows:bpSightings(await response.json())};
   if(response.status===401||response.status===403)return {state:'session_unavailable',rows:[]};
  }catch(_){}
  return {state:'unavailable',rows:[]};
 }
 function schedule(){
  clearTimeout(pollTimer);
  if(!disposed&&visible())pollTimer=setTimeout(load,60000);
 }
 async function load(){
  if(disposed||!visible()||controller)return;
  clearTimeout(pollTimer);
  const current=new AbortController();
  controller=current;
  root.setAttribute('aria-busy','true');
  refresh.setAttribute('aria-disabled','true');
  updateStatus(true);
  const timeout=setTimeout(()=>current.abort(),6000);
  const options={credentials:'same-origin',cache:'no-store',signal:current.signal,headers:{Accept:'application/json'}};
  try{
   const response=await request('/api/biggy/health/display',options);
   if(current.signal.aborted||disposed||!visible())return;
   if(response.status===401||response.status===403){
    lastData=null;bpSnapshot=null;clearContent();throw Error('authorization');
   }
   if(!response.ok)throw Error('fetch');
   const data=await response.json();
   if(!validateDisplay(data))throw Error('contract');
   const saved=await readSavedBp(options);
   if(current.signal.aborted||disposed||!visible())return;
   // Keep an open reading dialog usable while automatic refreshes run.
   if(root.querySelector('dialog[open]'))return;
   const restoreFocus=preserveFocus();
   const reconciled=retainOura(data);
   if(saved.state!=='unavailable'||!bpSnapshot||bpSnapshot.state==='session_unavailable')bpSnapshot=saved;
   lastData=reconciled;
   refreshedAt=Date.now();
   failed=false;
   render(reconciled);
   restoreFocus();
  }catch(_){
   if(!disposed&&visible()&&(!current.signal.aborted||!queued))failed=true;
  }finally{
   clearTimeout(timeout);
   const timedOut=current.signal.aborted&&!queued&&visible();
   current.abort();
   controller=null;
   if(!disposed){
    if(timedOut)failed=true;
    root.setAttribute('aria-busy','false');
    refresh.removeAttribute('aria-disabled');
    markAge();
    updateStatus();
    if(queued&&visible()){queued=false;void load();}
    else schedule();
   }
  }
 }
 function monitorMessage(message){
  monitor.textContent=message;
  monitor.hidden=!message;
 }
 function stopMonitor(){
  clearTimeout(monitorTimer);
  monitorController?.abort();
  monitorController=null;
 }
 async function monitorRequest(method,requestId=null){
  if(disposed||!visible()||monitorController)return;
  const current=new AbortController();
  monitorController=current;
  const timeout=setTimeout(()=>current.abort(),5000);
  const headers={Accept:'application/json'};
  const options={method,credentials:'same-origin',cache:'no-store',signal:current.signal,headers};
  if(method==='POST'){
   options.body='{}';
   headers['Content-Type']='application/json';
   try{
    const win=doc.defaultView,token=win.__HERMES_CONFIG__?.csrfToken||win.parent.__HERMES_CONFIG__?.csrfToken;
    if(token)headers['X-Hermes-CSRF-Token']=token;
   }catch(_){}
  }
  try{
   const response=await request('/api/biggy/health/phone/monitor-refresh',options);
   if(response.status===409){
    const failure=await response.json();
    if(failure.error_code==='selected_phone_enrollment_pending'){
     if(!current.signal.aborted&&!disposed&&visible()){phoneSetup.monitor='selected_phone_enrollment_pending';monitorMessage('Samsung Health Monitor blood pressure is waiting for its first S26 reading. Saved readings are shown.');updateStatus(!!controller);}
     return;
    }
   }
   if(!response.ok)throw Error('phone_refresh_unavailable');
   const receipt=await response.json();
   if(current.signal.aborted||disposed||!visible())return;
   if(typeof receipt.request_id!=='string'||(requestId&&requestId!==receipt.request_id))throw Error('phone_refresh_receipt_changed');
   phoneSetup.monitor=receipt.state;updateStatus(!!controller);
   if(receipt.state==='local_pending'||receipt.state==='companion_pending'){
    monitorMessage(receipt.state==='local_pending'?'Checking for new phone readings…':'Waiting for the phone to check for new readings…');
    monitorTimer=setTimeout(()=>void monitorRequest('GET',receipt.request_id),10000);
   }else if(receipt.state==='accepted'){
    monitorMessage('Phone readings checked.');
    if(controller)queued=true;else void load();
   }else if(receipt.state==='deferred'){
    monitorMessage('Phone check deferred. Showing the latest saved readings.');
   }else{
    monitorMessage('Phone check unavailable. Showing the latest saved readings.');
   }
  }catch(_){
   if(!disposed&&visible()&&monitorController===current){phoneSetup.monitor='unavailable';monitorMessage('Phone check unavailable. Showing the latest saved readings.');updateStatus(!!controller);}
  }finally{
   clearTimeout(timeout);
   if(monitorController===current)monitorController=null;
  }
 }
 function requestMonitor(){
  if(monitorController)return;
  clearTimeout(monitorTimer);
  return monitorRequest('POST');
 }
 function visibilityChanged(){
  clearTimeout(pollTimer);
  if(!visible()){
   queued=false;
   controller?.abort();
   stopMonitor();
   fullHealth.suspend();
  }else{
   if(controller)queued=true;else void load();
   void requestMonitor();
   void fullHealth.refresh(true);
  }
 }
 const ageTimer=setInterval(markAge,30000);
 doc.addEventListener('visibilitychange',visibilityChanged);
 void load();
 void requestMonitor();
 void fullHealth.refresh(true);
 return {dispose(){
  disposed=true;controller?.abort();stopMonitor();fullHealth.dispose();recordsView?.dispose();dataButton.onclick=null;
  clearTimeout(pollTimer);clearInterval(ageTimer);
  doc.removeEventListener('visibilitychange',visibilityChanged);
  back.onclick=null;refresh.onclick=null;clearContent();root.replaceChildren();
 }};
}

export function bindWorkspaceHealth(frame, {panel,isCurrent,prepare=()=>true,request}={}) {
  const child=frame.contentDocument,doc=panel.ownerDocument,win=doc.defaultView;
  const brief=child.getElementById('open-daily-brief');if(!brief || !isCurrent())return null;
  const existing=child.getElementById('open-health-dashboard');if(existing)return null;
  const button=el(child,'button','Health',brief.className);button.type='button';button.id='open-health-dashboard';
  button.setAttribute('aria-controls','biggyHealthDashboard');button.setAttribute('aria-expanded','false');brief.after(button);
  let current=null,disposed=false,pendingBack=false;
  const style=el(doc,'link'),styleURL=new URL('./biggy-health.css',import.meta.url);styleURL.search=new URL(import.meta.url).search;style.rel='stylesheet';style.href=styleURL.href;doc.head.append(style);
  function close({fromHistory=false,restoreFocus=true}={}){
    if(!current)return;const prior=current;current=null;prior.view.dispose();prior.root.remove();
    frame.style.display=prior.display;prior.title.textContent=prior.titleText;prior.exit.textContent=prior.exitText;
    for(const [node,name,value] of [[prior.exit,'aria-label',prior.exitLabel],[panel,'aria-label',prior.panelLabel]]){if(value===null)node.removeAttribute(name);else node.setAttribute(name,value);}
    button.setAttribute('aria-expanded','false');if(restoreFocus && isCurrent())button.focus({preventScroll:true});
    if(!fromHistory && win.history.state?.biggyHealth===prior.marker){pendingBack=true;win.history.back();}
  }
  function open(){
    if(disposed || current || pendingBack || !isCurrent() || !prepare())return false;
    const title=panel.querySelector('.biggy-planner-workspace-bar b'),exit=panel.querySelector('#biggyPlannerCloseWorkspace');if(!title || !exit)return false;
    const marker='health-'+win.crypto.randomUUID(),root=el(doc,'div');
    const prior={display:frame.style.display,title,titleText:title.textContent,exit,exitText:exit.textContent,exitLabel:exit.getAttribute('aria-label'),panelLabel:panel.getAttribute('aria-label'),marker,root};
    frame.style.display='none';title.textContent='Health';exit.textContent='Close Health';exit.setAttribute('aria-label','Close Health');panel.setAttribute('aria-label','Health dashboard');
    panel.append(root);button.setAttribute('aria-expanded','true');current=prior;
    win.history.pushState({...win.history.state,biggyHealth:marker},'',win.location.href);
    prior.view=mountHealth(root,{request,onBack:()=>close()});exit.focus({preventScroll:true});return true;
  }
  function click(event){if(!isCurrent())return;event.preventDefault();event.stopImmediatePropagation();open();}
  function pop(){pendingBack=false;if(current && win.history.state?.biggyHealth!==current.marker)close({fromHistory:true});}
  button.addEventListener('click',click);win.addEventListener('popstate',pop);
  return {open,close,get isOpen(){return !!current;},dispose(){if(disposed)return;disposed=true;
    if(current && win.history.state?.biggyHealth===current.marker){const state={...win.history.state};delete state.biggyHealth;win.history.replaceState(state,'',win.location.href);}
    close({fromHistory:true,restoreFocus:false});button.removeEventListener('click',click);button.remove();style.remove();win.removeEventListener('popstate',pop);}};
}

// Original read-only briefing projection. It never mutates source records.
export const TYPES=new Set(['workspace_task','office_planner','biggy_note','project_review','calendar_event','mail_message','feed_item']);
export const keyOf=row=>JSON.stringify([row.type,row.account_id,row.id]);
const validClock=value=>value===null||value===undefined||(typeof value==='string'&&value.trim()!==''&&Number.isFinite(Date.parse(value)));
const validRevision=value=>value===null||value===undefined||(typeof value==='string'&&value.length>0&&value.length<=256)||(typeof value==='number'&&Number.isSafeInteger(value)&&value>=0);
export function qualifySource(source){
 if(!source||typeof source!=='object'||typeof source.id!=='string'||!['ready','partial','unavailable','loading'].includes(source.state)||!Array.isArray(source.rows)||!validClock(source.checkedAt))throw Error('Invalid source projection');
 const seen=new Set();
 for(const row of source.rows){
  if(!TYPES.has(row.type)||typeof row.id!=='string'||!row.id||typeof row.account_id!=='string'||!row.account_id.trim()||row.account_id.length>256||typeof row.caption!=='string'||!row.caption.trim()||!validRevision(row.revision)||!validClock(row.sourceTime)||!validClock(row.observedAt)||!validClock(row.fetchedAt)||(row.revision==null&&row.sourceTime==null))throw Error('Unqualified bullet identity/revision/clock');
  const key=keyOf(row);if(seen.has(key))throw Error('Duplicate source identity');seen.add(key);
 }
 return source;
}
export function selectBullet(selected,row){
 const copy=new Map(selected);copy.set(keyOf(row),structuredClone(row));return copy;
}
export function reconcileSelection(selected,rows){
 const latest=new Map(rows.map(row=>[keyOf(row),row]));
 return new Map([...selected].map(([key,row])=>{const fresh=latest.get(key);return [key,{...row,changed:!fresh||fresh.revision!==row.revision||fresh.sourceTime!==row.sourceTime}];}));
}
export function sourceSummary(source){
 qualifySource(source);
 if(source.state==='unavailable')return source.reason||'Source unavailable';
 if(source.state==='loading')return 'Checking source…';
 if(!source.rows.length)return (source.state==='ready'?'No matching items in this view.':'No qualified items; coverage is partial.')+(source.coverage?' · '+source.coverage:'');
 return `${source.rows.length} shown${source.total>source.rows.length?` of ${source.total}`:''} · ${source.coverage||'coverage unspecified'}`;
}

// Staged composition only. Existing Biggy Settings lifecycle calls this explicitly.
import {createMonitorColumn,mountWorkerMonitor} from './pane.js?v=20261030.12';
const instances=new WeakMap();
export function attachWorkerProjectMonitor({document,profile,readSnapshot,subscribe,now,onNavigate}){
 const controls=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 const previous=instances.get(document);
 if(profile!=='biggy'||!controls||typeof readSnapshot!=='function'){previous?.dispose();return {state:typeof readSnapshot==='function'?'not-mounted':'source-held',dispose(){}};}
 if(previous && previous.readSnapshot===readSnapshot){if(previous.monitor.button.parentNode!==controls)controls.append(previous.monitor.button);previous.adoptExisting();return previous;}
 previous?.dispose();
 const column=createMonitorColumn(document);
 function adoptExisting(){for(const [id,key] of [['biggyCoreMonitor','round-trip'],['fleetNatsStatusPanel','nats']]){const node=document.getElementById(id);if(node)column.adopt(key,node);}}
 adoptExisting();const monitor=mountWorkerMonitor({document,controls,column,readSnapshot,subscribe,now,onNavigate});
 const main=document.querySelector('main.main');const observer=main?new document.defaultView.MutationObserver(()=>{if(!main.classList.contains('showing-settings'))monitor.hide(false);}):null;
 observer?.observe(main,{attributes:true,attributeFilter:['class']});
 const instance={state:'staged',readSnapshot,monitor,column,adoptExisting,dispose(){observer?.disconnect();monitor.dispose();column.dispose();instances.delete(document);}};instances.set(document,instance);return instance;
}

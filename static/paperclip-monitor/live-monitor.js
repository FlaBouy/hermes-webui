import {attachWorkerProjectMonitor} from './settings-integration.js?v=20261108.resources-stack-2';
import {createPaperclipWorkspace,PAPERCLIP_ISSUE_REQUEST} from './workspace.js?v=20261109-attention-nav-1';
import {createMonitorReader} from './source-reader.js?v=20261030.12';
const listeners=new Set();let timer=null,instance=null,workspace=null;
let sessionCache;try{sessionCache=window.sessionStorage;}catch{}
const reader=createMonitorReader({fetch:(...args)=>window.fetch(...args),storage:sessionCache});const read=reader.read;
function subscribe(fn){listeners.add(fn);if(!timer)timer=setInterval(async()=>{const value=await read();for(const l of listeners)l(value);},15000);return()=>{listeners.delete(fn);if(!listeners.size){clearInterval(timer);timer=null;}};}
const activeProfile=()=>typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');
const getWorkspace=()=>workspace||=createPaperclipWorkspace({document,window});
const PAPERCLIP_HOME='/paperclip/BIGGY/projects/10323fca-096c-4040-86fd-ff9e86b2fcb0';
document.addEventListener(PAPERCLIP_ISSUE_REQUEST,event=>{
  const {taskId,identifier,returnFocus,mode}=event.detail||{};
  if(activeProfile()!=='biggy'||!document.getElementById('mainChat'))return;
  const pane=getWorkspace();
  const opened=mode==='home'?pane.open(PAPERCLIP_HOME,{exactIssue:true,returnFocus}):mode==='history'?pane.openHistory(returnFocus):pane.openIssue(taskId,identifier,returnFocus);
  if(opened)event.preventDefault();
});
document.addEventListener('biggy:paperclip-tools-request',event=>{
  const {mode,returnFocus}=event.detail||{};
  const path=({apps:'/paperclip/BIGGY/apps',skills:'/paperclip/BIGGY/skills',issues:'/paperclip/BIGGY/issues',artifacts:'/paperclip/BIGGY/artifacts'})[mode];
  if(!path||activeProfile()!=='biggy'||!document.getElementById('mainChat'))return;
  if(getWorkspace().open(path,{exactIssue:true,returnFocus}))event.preventDefault();
});
function mount(){if(activeProfile()!=='biggy'){workspace?.suspend();instance?.dispose();instance=null;const button=document.getElementById('biggySettingsPaperclipOpen');if(button)button.hidden=true;return;}const existingButton=document.getElementById('biggySettingsPaperclipOpen');if(existingButton)existingButton.hidden=false;if(!document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row'))return;getWorkspace();instance=attachWorkerProjectMonitor({document,profile:'biggy',readSnapshot:read,subscribe,now:reader.now,onNavigate:path=>workspace.open(path)});instance.adoptExisting();const controls=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');if(!document.getElementById('biggySettingsPaperclipOpen')){const b=document.createElement('button');b.id='biggySettingsPaperclipOpen';b.type='button';b.className='biggy-settings-session-control';b.textContent='Paperclip';b.title='Open Paperclip projects and issues using existing Biggy authentication';b.onclick=()=>workspace.open(PAPERCLIP_HOME,{exactIssue:true});controls.append(b);}}
const css=document.createElement('link');css.rel='stylesheet';css.href='/static/paperclip-monitor/monitor.css?v=20261030.10';document.head.append(css);
let queued=false;new MutationObserver(()=>{if(!queued){queued=true;setTimeout(()=>{queued=false;mount();},200);}}).observe(document.body,{childList:true,subtree:true});mount();

/* Settings > Session Controls: Appearance button (Rick 2026-11-27 05:55: "Add the appearance button to the Session
   Controls"). The Appearance section (theme, skin) had no button on the Biggy screen. The button opens it in the
   Settings view, and pressed again goes back to Conversation, the section Settings opens on. Same class and row as
   the other Session Controls buttons. */
(()=>{'use strict';
let button=null,queued=false;
const showing=()=>typeof _currentSettingsSection!=='undefined'&&_currentSettingsSection==='appearance';
function sync(){if(button)button.setAttribute('aria-pressed',showing()?'true':'false');}
function toggle(){if(typeof switchSettingsSection!=='function')return;
 switchSettingsSection(showing()?'conversation':'appearance',{fromSidebarItem:true});sync();}
function mount(){const profile=typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');
 const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 if(profile!=='biggy'||!row){if(button&&!button.hidden)button.hidden=true;return;}
 if(!button){button=document.createElement('button');button.type='button';button.id='biggySettingsAppearance';
  button.className='biggy-settings-session-control';button.textContent='Appearance';button.addEventListener('click',toggle);}
 if(button.hidden)button.hidden=false;if(button.parentElement!==row)row.append(button);sync();}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();},100);}
const observer=new MutationObserver(schedule);observer.observe(document.documentElement,{childList:true,subtree:true});
window.addEventListener('pagehide',()=>observer.disconnect());
window.addEventListener('pageshow',()=>{observer.observe(document.documentElement,{childList:true,subtree:true});schedule();});mount();
})();

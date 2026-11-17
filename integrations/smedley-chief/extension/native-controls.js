/* Public DOM only. One canonical Chief identity and Call resolver; never clicks. */
(() => {
 'use strict';
 const VERSION='chief.public-controls.v1',BUILD='20261017.1',REVISION='20261102.start1',ROOM='212320ea54408196a7cdc61cb03f148a';
 if(globalThis.__chiefPublicControls?.build===BUILD&&globalThis.__chiefPublicControls?.revision===REVISION)return;
 const visible=n=>!!n&&n.isConnected!==false&&n.getClientRects().length>0&&n.getAttribute('aria-hidden')!=='true';
 const enabled=n=>visible(n)&&!n.disabled&&n.getAttribute('aria-disabled')!=='true';
 const nodes=(scope,selector)=>[...scope.querySelectorAll(selector)].filter(visible);
 function resolve(document){
  const dialogs=nodes(document,'[role="dialog"]');
  if(dialogs.length>1)return {qualified:false,reason:'foreign_or_ambiguous_dialog'};
  const call=activeControls(document);
  const launchers=nodes(document,'button[aria-label="Open Master Chief’s profile"]');
  // The current public profile is a region; accept only its direct exact heading.
  const regions=nodes(document,'[role="region"]').filter(region=>[...region.children].some(n=>n.matches('[role="heading"],h1,h2,h3')&&n.textContent.trim()==='Your dot’s profile'));
  if(dialogs.length&&regions.length)return {qualified:false,reason:'foreign_or_ambiguous_dialog'};
  if(regions.length>1)return {qualified:false,reason:'foreign_or_ambiguous_dialog'};
  if(!dialogs.length&&!regions.length)return {qualified:launchers.length===1,reason:launchers.length===1?'profile_closed':'profile_identity_unavailable',profile:null,start:null,launcher:launchers.length===1&&!call.controls_present&&enabled(launchers[0])?launchers[0]:null};
  const profile=dialogs[0]||regions[0],headings=nodes(profile,'[role="heading"],h1,h2,h3');
  const names=nodes(profile,'button[aria-haspopup="dialog"]').filter(n=>n.textContent.trim()==='Master Chief');
  if(!headings.some(n=>n.textContent.trim()==='Your dot’s profile')||names.length!==1)return {qualified:false,reason:'foreign_or_ambiguous_dialog'};
  const starts=nodes(profile,'button[aria-label="Start call"]'),pause=nodes(profile,'button[aria-label="Pause Master Chief"]'),resume=nodes(profile,'button[aria-label="Resume Master Chief"]');
  const active=activeControls(document);
  if(starts.length>1||pause.length>1||resume.length>1||pause.length&&resume.length)return {qualified:false,reason:'ambiguous_profile_controls'};
  // Current Chief exposes Start without Pause. Resume still denotes a paused profile.
  const idle=starts.length===1&&resume.length===0&&!active.controls_present;
  // Exact heading and single Master Chief identity already proved above.
  // Missing Call controls must keep Call unavailable, not erase profile identity.
  if(!idle&&!(starts.length===0&&pause.length===0&&resume.length===0&&active.active))return {qualified:true,reason:'profile_controls_unavailable',profile,start:null,launcher:null};
  return {qualified:true,reason:active.active?'native_call_active':idle?'profile_idle':'profile_controls_unavailable',profile,start:idle&&enabled(starts[0])?starts[0]:null,launcher:null};
 }
 function activeControls(document){
  const regions=nodes(document,'[role="region"][aria-label="Call controls"]');
  const hangups=regions.length===1?nodes(regions[0],'button[aria-label="Hang up"]').filter(enabled):[];
  const mute=regions.length===1?nodes(regions[0],'button[aria-label="Mute microphone"],button[aria-label="Unmute microphone"]').filter(enabled):[];
  return {active:regions.length===1&&hangups.length===1&&mute.length===1,controls_present:regions.length>0,hangup:hangups.length===1?hangups[0]:null};
 }
 function probe(document){
  const location=document.location;
  if(location?.origin!=='https://chatgpt.com'||location.pathname+location.search+location.hash!=='/dots/c429d819-93b9-47f9-bdf6-113edfd3c94e~6abd4bcf4fc88198b3e8d3c9564085bc')return {schema:VERSION,qualified:false,reason:'wrong_target'};
  const all=nodes(document,'article.message-row[data-message-id]');
  const rows=all.filter(n=>(n.getAttribute('data-message-id')||'').startsWith(ROOM+'~'));
  if(!rows.length||all.length!==rows.length)return {schema:VERSION,qualified:false,reason:'room_identity_unavailable'};
  const identity=resolve(document),controls=activeControls(document);
  const composers=nodes(document,'[contenteditable="true"][role="textbox"][aria-label="Message"]');
  return {schema:VERSION,qualified:identity.qualified,reason:identity.reason,room:ROOM,
   draft_present:composers.length!==1||!!composers[0].textContent.trim(),
   active:controls.active,controls_present:controls.controls_present,
   launch_ready:identity.qualified&&!controls.controls_present&&!!(identity.start||identity.launcher)};
 }
 const value=Object.freeze({version:VERSION,build:BUILD,revision:REVISION,resolve,activeControls,probe,visible,enabled});
 globalThis.__chiefPublicControls=value;
 if(typeof module!=='undefined')module.exports=value;
})();

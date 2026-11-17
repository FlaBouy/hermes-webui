'use strict';
(()=>{
 const $=id=>document.getElementById(id),root=$('video-intake');if(!root)return;
 const base=document.querySelector('meta[name=content-base]').content,binding=document.querySelector('meta[name=content-binding]').content;
 const writable=document.querySelector('meta[name=content-writes]').content!=='0',key='content-video:'+binding;
 const chunkSize=1024*1024,maxSize=2*1024*1024*1024,types={mp4:'video/mp4',mov:'video/quicktime',webm:'video/webm'};
 let file=null,current=null,epoch=0,xhr=null,working=false,playable=false,blob=null,uncertain=false;
 let catalog=[],catalogReady=false,dirty=false,invalidating=false;
 const targetIds=['video-destination','video-account','video-group','video-category'];
 const targetKeys=['destination','account_id','group_url','category_id'];
 const target=()=>Object.fromEntries(targetKeys.map((k,i)=>[k,$(targetIds[i]).value]));
 const same=(a,b)=>!!a&&!!b&&targetKeys.every(k=>a[k]===b[k])&&Object.keys(a).length===targetKeys.length&&Object.keys(b).length===targetKeys.length;
 function supported(){const t=target(),site=catalog.find(x=>x.id===t.destination);return !!site?.video_intake_supported&&site.accounts.some(x=>x.id===t.account_id)&&site.groups.some(x=>x.url===t.group_url)&&site.categories.some(x=>x.id===t.category_id);}
 function exactAccepted(){const a=current?.approvals?.at(-1);return !dirty&&!invalidating&&current?.state==='accepted_local'&&a?.package.asset_sha256===current.sha256&&a.package.title===$('video-title').value&&a.package.body===$('video-body').value&&same(a.package.target,target());}
 function options(id,rows,value,placeholder,key='id'){const el=$(id);el.replaceChildren(new Option(placeholder,''));for(const row of rows)el.add(new Option(row.label,row[key]));if(value&&!rows.some(x=>x[key]===value))el.add(new Option('Unavailable saved selection: '+value,value));el.value=value||'';}
 function destinations(saved={}){options('video-destination',catalog,saved.destination,'Choose a publishing site');const site=catalog.find(x=>x.id===$('video-destination').value);options('video-account',site?.accounts||[],saved.account_id,'Choose an account');options('video-group',site?.groups||[],saved.group_url,'Choose a group','url');options('video-category',site?.categories||[],saved.category_id,'Choose a category');targetStatus();}
 function targetStatus(){const site=catalog.find(x=>x.id===target().destination);$('video-target-status').textContent=!catalogReady?'Destination choices unavailable; local files and text are retained.':!site?'Choose a site, account, group and category explicitly.':!site.video_intake_supported?site.video_reason:!supported()?'Choose every destination field before accepting this video.':site.video_reason;for(const id of targetIds)$(id).disabled=working||invalidating||!catalogReady||(id!=='video-destination'&&!site?.video_intake_supported);}
 const uuid=()=>crypto.randomUUID?crypto.randomUUID():operationId();
 function note(text){$('video-status').textContent=text;}
 function remember(){try{localStorage.setItem(key,JSON.stringify({upload:current,title:$('video-title').value,body:$('video-body').value,target:target(),dirty}));}catch{throw Error('Could not retain this video request; transfer stopped.');}}
 function invalidate(){ $('video-confirm').checked=false;$('video-approval').textContent='';sync(); }
 async function materialChange(){dirty=true;invalidate();remember();if(current?.state!=='accepted_local'||invalidating)return;invalidating=true;sync();const id=current.id,version=current.version;try{const v=await api('invalidate',{upload_id:id,version});if(current?.id===id)showState(v);}catch(error){uncertain=true;note(error.message+' Acceptance is invalid until its saved state is checked.');}finally{invalidating=false;remember();sync();}}
 for(const id of targetIds)$(id).onchange=()=>{if(id==='video-destination')destinations({destination:$(id).value});targetStatus();materialChange();};
 function sync(){window.dispatchEvent(new CustomEvent('content-video-state',{detail:{upload:current,busy:working||invalidating,uncertain,approved_current:exactAccepted(),target:target()}})); targetStatus();for(const id of ['video-title','video-body'])$(id).disabled=working||invalidating; $('video-save').disabled=!writable||working||!file||uncertain||!!current?.id;$('video-cancel').disabled=!writable||!working&&current?.state!=='uploading';$('video-check').hidden=!current?.id;$('video-finish').hidden=!current||!(current.state==='finalizing'||current.state==='uploading'&&current.received_bytes===current.expected_bytes);$('video-finish').disabled=!writable||working||uncertain;const last=current?.approvals?.at(-1);$('video-folder-save').hidden=!last||current.daily_bones_export?.state==='saved'||last.package.title!==$('video-title').value||last.package.body!==$('video-body').value||!same(last.package.target,target())||dirty;$('video-folder-save').disabled=!writable||working||uncertain;$('video-accept').disabled=!writable||working||invalidating||uncertain||!supported()||!playable||!['saved_local','accepted_local'].includes(current?.state)||!$('video-title').value.trim()||!$('video-body').value.trim()||!$('video-confirm').checked; }
 async function api(name,values,progress){
  return await new Promise((resolve,reject)=>{
   const req=new XMLHttpRequest();xhr=req;req.open('POST',base+'/tool');req.withCredentials=true;req.timeout=120000;req.setRequestHeader('Content-Type','application/json');req.setRequestHeader('X-Hermes-CSRF-Token',document.querySelector('meta[name=csrf-token]').content);
   if(progress)req.upload.onprogress=e=>{if(e.lengthComputable)progress(e.loaded/e.total);};
   req.onload=()=>{if(xhr===req)xhr=null;let v;try{v=JSON.parse(req.responseText);}catch{return reject(Error('Result could not be read. Check its saved state; no automatic retry.'));}if(req.status<200||req.status>=300)return reject(Error(v.error||'Video action refused.'));resolve(v);};
   req.onerror=req.ontimeout=req.onabort=()=>{if(xhr===req)xhr=null;reject(Error('Transfer result is uncertain. Check the saved result before continuing.'));};
   req.send(JSON.stringify({tool:'content.video.'+name,operation_id:uuid(),binding_id:binding,values}));
  });
 }
 function showState(v){if(v.binding_id&&v.binding_id!==binding)throw Error('Workspace changed. Reopen Content.');current=v;remember();$('video-file-label').textContent=v.filename+' · '+v.expected_bytes.toLocaleString()+' bytes';$('video-progress').hidden=false;$('video-progress').max=v.expected_bytes;$('video-progress').value=v.received_bytes;const last=v.approvals?.at(-1);if(last)$('video-approval').textContent=last.package.title===$('video-title').value&&last.package.body===$('video-body').value&&same(last.package.target,target())&&!dirty&&v.state==='accepted_local'?'This saved video and text were accepted locally. No external upload or Post.':'The saved acceptance covers different text. Review these edits before accepting again.';sync();}
 function preview(url){if(blob){URL.revokeObjectURL(blob);blob=null;}playable=false;$('video-preview').src=url;$('video-preview').hidden=false;sync();}
 function choose(picked){
  if(!picked)return;
  if(working||uncertain||current?.state==='uploading'){note('Check or cancel the current transfer before replacing it. Your selected file is kept.');return;}
  const ext=picked.name.split('.').pop().toLowerCase(),type=types[ext];
  if(!type||picked.type&&picked.type!==type||picked.size<=0||picked.size>maxSize){note('Choose MP4, MOV or WebM, no larger than 2 GiB. No transfer started.');return;}
  if(current?.state==='accepted_local')materialChange();
  epoch++;file=picked;current=null;uncertain=false;invalidate();preview(URL.createObjectURL(picked));blob=$('video-preview').src;$('video-file-label').textContent=picked.name+' · '+picked.size.toLocaleString()+' bytes';$('video-progress').hidden=true;remember();note('Selected locally. Review the video, add its text, then save.');sync();
 }
 $('video-file').onchange=e=>choose(e.target.files[0]);
 $('video-drop').ondragover=e=>e.preventDefault();$('video-drop').ondrop=e=>{e.preventDefault();if(e.dataTransfer.files.length!==1){note('Choose one presentation video at a time.');return;}choose(e.dataTransfer.files[0]);};
 $('video-drop').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('video-file').click();}};
 $('video-preview').onloadedmetadata=()=>{playable=$('video-preview').videoWidth>0&&!Number.isNaN($('video-preview').duration)&&$('video-preview').duration>0;$('video-preview-status').textContent=playable?'Video preview loaded.':'The browser could not verify playable video.';sync();};
 $('video-preview').onerror=()=>{playable=false;$('video-preview-status').textContent='This browser cannot play this video. The file is retained; export a browser-playable MP4 before accepting.';sync();};
 for(const id of ['video-title','video-body'])$(id).oninput=materialChange;$('video-confirm').onchange=sync;
 $('video-save').onclick=async()=>{
  if(working||!file||uncertain||current?.id)return;const token=epoch,selected=file,id=uuid();working=true;invalidate();
  // Retain the exact request BEFORE any network call. No loop resumes on reload.
  current={id,filename:selected.name,expected_bytes:selected.size,received_bytes:0,state:'starting'};
  try{remember();sync();
   const mime=types[selected.name.split('.').pop().toLowerCase()];showState(await api('start',{upload_id:id,filename:selected.name,size:selected.size,mime}));
   for(let offset=0,index=0;offset<selected.size;offset+=chunkSize,index++){
    if(token!==epoch)throw Error('Transfer cancelled. Check its saved state.');
    const raw=new Uint8Array(await selected.slice(offset,Math.min(offset+chunkSize,selected.size)).arrayBuffer());let binary='';for(let i=0;i<raw.length;i+=32768)binary+=String.fromCharCode(...raw.subarray(i,i+32768));
    const digest=crypto.subtle?Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',raw))).map(v=>v.toString(16).padStart(2,'0')).join(''):null;
    const v=await api('chunk',{upload_id:id,index,data_base64:btoa(binary),sha256:digest},ratio=>{if(token===epoch){$('video-progress').value=offset+raw.length*ratio;note('Saving locally · '+Math.floor(100*(offset+raw.length*ratio)/selected.size)+'%');}});
    if(token!==epoch)throw Error('Transfer cancelled. Check its saved state.');showState(v);
   }
   note('Verifying the complete saved video…');const v=await api('finalize',{upload_id:id});if(token!==epoch)throw Error('Transfer state changed; check its result.');showState(v);preview(v.preview_url);note('Saved locally. SHA256 '+v.sha256+'. Review this video and text before accepting.');
  }catch(error){if(token===epoch){uncertain=true;note(error.message+' No transfer was retried.');remember();}}
  finally{if(token===epoch){working=false;sync();}}
 };
 $('video-cancel').onclick=async()=>{
  if(!current?.id)return;epoch++;working=false;const id=current.id;if(xhr)xhr.abort();sync();
  try{showState(await api('cancel',{upload_id:id}));uncertain=false;file=null;note('Transfer cancelled. Partial bytes are retained; select a new file explicitly.');}
  catch(error){uncertain=true;note(error.message);}finally{sync();}
 };
 $('video-check').onclick=async()=>{
  if(!current?.id||working)return;working=true;sync();try{const v=await api('status',{upload_id:current.id});uncertain=false;if(v.state==='not_found'){current=null;file=null;remember();note('No retained transfer was found. Choose a file explicitly.');return;}showState(v);$('video-confirm').checked=false;if(v.preview_url)preview(v.preview_url);note(v.state==='uploading'?'Partial upload retained. Cancel it before selecting a new transfer; it will not resume automatically.':v.state==='cancelled'?'Cancelled transfer retained. Select a new video explicitly.':'Saved result: '+v.state+'. No external upload or Post.');}catch(error){uncertain=true;note(error.message);}finally{working=false;sync();}
 };
 $('video-accept').onclick=async()=>{
  if($('video-accept').disabled)return;working=true;sync();const token=epoch,values={title:$('video-title').value,body:$('video-body').value,target:target()};
  try{
   const review=await api('review',{upload_id:current.id,version:current.version,fields:values});
   if(token!==epoch||values.title!==$('video-title').value||values.body!==$('video-body').value||!same(values.target,target())||!$('video-confirm').checked)throw Error('The video or text changed. Review again; nothing accepted.');
   const v=await api('approve',{upload_id:current.id,version:current.version,fields:values,review_hash:review.review_hash,confirmed:true});if(token!==epoch)throw Error('Check the retained acceptance result.');dirty=false;showState(v);$('video-approval').textContent=v.daily_bones_export?.state==='saved'?'Exact video and text accepted locally and verified in Daily Bones. Nothing uploaded externally or posted.':'Accepted locally; Daily Bones copy was not confirmed. '+(v.daily_bones_export?.reason||'Check its saved result.');$('video-confirm').checked=false;
  }catch(error){uncertain=true;note(error.message+' Check the saved result before another action.');}finally{working=false;sync();}
 };
 $('video-finish').onclick=async()=>{if(working||uncertain||$('video-finish').hidden||!current?.id)return;working=true;sync();try{note('Verifying already saved chunks. No upload is repeated.');const v=await api('finalize',{upload_id:current.id});showState(v);preview(v.preview_url);note('Saved locally. SHA256 '+v.sha256+'. Review this video and text before accepting.');}catch(error){uncertain=true;note(error.message+' Check the existing result; no transfer was replayed.');}finally{working=false;sync();}};
 $('video-folder-save').onclick=async()=>{if(working||uncertain||!current?.approvals?.length)return;working=true;sync();try{const v=await api('folder_save',{upload_id:current.id,approval_id:current.approvals.at(-1).approval_id});showState(v);note(v.daily_bones_export?.state==='saved'?'Accepted video and text verified in Daily Bones. No external upload or Post.':'Folder save was not confirmed: '+(v.daily_bones_export?.reason||'Check saved result.'));}catch(error){uncertain=true;note(error.message);}finally{working=false;sync();}};
 try{const saved=JSON.parse(localStorage.getItem(key)||'null');if(saved){current=saved.upload;$('video-title').value=saved.title||'';$('video-body').value=saved.body||'';dirty=saved.dirty===true;destinations(saved.target||{});if(current?.id){$('video-file-label').textContent=current.filename+' · saved request';uncertain=true;note('A video request is retained. Check its saved result; it will not resume or publish automatically.');}}}catch{note('Saved video details could not be read. Select a file explicitly.');}
 const retainedTarget=target();api('destinations',{}).then(v=>{catalog=v.destinations;catalogReady=true;destinations(retainedTarget);sync();}).catch(error=>{note(error.message);sync();});
 sync();
})();

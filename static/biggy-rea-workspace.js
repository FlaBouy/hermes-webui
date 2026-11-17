/* REA task workspace; target-derived content is always inert text. */
(function(){
'use strict';
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
const button=(text,action)=>{const n=el('button',text);n.type='button';n.addEventListener('click',action);return n;};
const uuid=()=>{if(crypto.randomUUID)return crypto.randomUUID();const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;return Array.from(bytes,(n,i)=>([4,6,8,10].includes(i)?'-':'')+n.toString(16).padStart(2,'0')).join('');};
const ACTIVE=new Set(['authorizing','running','cancelling']);
const TASKS=[
 ['Android','Understand an Android app','Inspect an APK, manifest and permissions; follow classes, methods and references.','inspect_android_package'],
 ['Websites','Understand a website','Inspect pages, scripts, network observations and screenshots.','inspect_web_page'],
 ['JavaScript and Electron','Understand JavaScript or Electron','Inspect application modules, IPC, source maps and runtime evidence.','analyze_javascript_application'],
 ['Native binaries','Explore native code','Inspect symbols, assembly, pseudocode and native call relationships.','open_binary'],
 ['Managed code','Explore managed code','Inspect .NET metadata, members and native boundaries.','inspect_managed_artifact'],
 ['Packages and formats','Inspect files and resources','Explore packages, databases, WebAssembly, Go, Rust and binary resources.','inspect_artifact'],
 ['Network captures','Read a network capture','Inspect recorded traffic and packet fields.','inspect_web_network_capture'],
 ['Evidence and reconstruction','Plan an original recreation','Trace observed features and identify reconstruction gaps using retained evidence.','project_android_application_graph'],
 ['Runtime observation','Observe a selected runtime','Use an explicitly selected process or device with its configured provider.','list_javascript_runtime_targets'],
];
function resolve(schema,root){
 if(!schema||typeof schema!=='object')return {};
 const seen=new Set();let value={...schema};
 while(value.$ref){const ref=value.$ref;if(seen.has(ref)||!ref.startsWith('#/'))return {...value,allOf:[{unresolved_reference:ref}]};seen.add(ref);let target=root;for(const key of ref.slice(2).split('/'))target=target?.[key.replace(/~1/g,'/').replace(/~0/g,'~')];if(!target)return {...value,allOf:[{unresolved_reference:ref}]};const siblings=Object.fromEntries(Object.entries(value).filter(([key])=>key!=='$ref'));value={...target,...siblings};}
 return value;
}
const displayName=name=>({class_name:'Class name',method_name:'Method name',overload_index:'Overload',query:'Class-name filter',path:'Artifact path',include_strings:'Include strings',detail:'Detail level',provider_id:'Analysis provider',url:'URL'}[name]||name.replace(/_/g,' ').replace(/^./,c=>c.toUpperCase()));
function matchSeed(schema,root,value,depth=0){
 if(depth>20)return true;schema=resolve(schema,root);
 if(schema.const!==undefined&&schema.const!==value)return false;if(schema.enum&&!schema.enum.some(v=>v===value))return false;
 const type=value===null?'null':Array.isArray(value)?'array':typeof value;if(schema.type&&!([].concat(schema.type).includes(type)||(schema.type==='integer'&&Number.isInteger(value))))return false;
 const union=schema.oneOf||schema.anyOf;if(union&&!union.some(s=>matchSeed(s,root,value,depth+1)))return false;
 if(value&&type==='object'){for(const key of schema.required||[])if(!Object.hasOwn(value,key))return false;for(const [key,item]of Object.entries(value))if(schema.properties?.[key]&&!matchSeed(schema.properties[key],root,item,depth+1))return false;}
 return true;
}
// Returns a control and a typed value reader. Objects/arrays remain typed recursively.
function field(schema,root,name,required=false,depth=0,seed,context={}){
 schema=resolve(schema,root);if(seed===undefined&&Object.hasOwn(schema,'default')&&!context.omitDefaults?.has(context.path))seed=schema.default;
 if(!required){const box=el('div',undefined,'rea-field'),toggle=el('input'),label=el('label','Include '+displayName(name));toggle.type='checkbox';toggle.checked=seed!==undefined||schema.default!==undefined&&!context.omitDefaults?.has(context.path);toggle.setAttribute('aria-label','Include '+name);label.prepend(toggle);const child=field(schema,root,name,true,depth,seed,context),holder=el('fieldset',undefined,'rea-optional-field');holder.append(child.node);holder.hidden=!toggle.checked;holder.disabled=!toggle.checked;toggle.addEventListener('change',()=>{holder.hidden=!toggle.checked;holder.disabled=!toggle.checked;});box.append(label,holder);return {node:box,read:()=>toggle.checked?child.read():undefined};}
 if(Array.isArray(schema.type)){schema={...schema,anyOf:schema.type.map(type=>({...schema,type,anyOf:undefined}))};}
 if(context.render&&schema.type==='string'&&context.roles?.[context.path])return context.render(schema,name,required,seed,context);
 const box=el('div',undefined,'rea-field'),label=el('label',displayName(name)+(required?' *':''));
 box.append(label);let reader;
 if(depth>7){const input=el('textarea');input.setAttribute('aria-label',name+' structured data');input.placeholder='Advanced structured value (JSON)';if(seed!==undefined)input.value=JSON.stringify(seed);label.append(input);return {node:box,read:()=>input.value?JSON.parse(input.value):undefined};}
 const union=schema.oneOf||schema.anyOf;
 const complex=schema.allOf||schema.not||schema.if||schema.prefixItems||(!schema.type&&!schema.properties&&!schema.enum&&!union&&schema.const===undefined);
 if(complex){const input=el('textarea');input.setAttribute('aria-label',name+' structured data');input.placeholder='Advanced structured value (JSON)';if(seed!==undefined)input.value=JSON.stringify(seed,null,2);label.append(input);box.append(el('small','Structured input: enter a valid JSON value matching this operation schema.'));return {node:box,read:()=>{if(!input.value.trim())return undefined;return JSON.parse(input.value);}};}
 if(union){
  const choices=union.map(s=>resolve(s,root));const pick=el('select');pick.setAttribute('aria-label',name+' type');
  choices.forEach((s,i)=>{const o=el('option',s.title||s.const||s.type||('Option '+(i+1)));o.value=String(i);pick.append(o);});
  const matched=seed===undefined?-1:choices.findIndex(s=>matchSeed(s,root,seed));if(matched>=0)pick.value=String(matched);
  const holder=el('div');let child;const draw=()=>{child=field(choices[Number(pick.value)],root,name,required,depth+1,seed,context);holder.replaceChildren(child.node);};
  pick.addEventListener('change',draw);draw();box.append(pick,holder);reader=()=>child.read();
 }else if(schema.const!==undefined){box.append(el('span',String(schema.const)));reader=()=>schema.const;
 }else if(schema.enum){const input=el('select');if(!required){const blank=el('option','Choose…');blank.value='';input.append(blank);}
  schema.enum.forEach((value,i)=>{const item=el('option',schema['x-option-labels']?.[value]||String(value));item.value=String(i+1);input.append(item);if(seed===value)input.value=item.value;});
  label.append(input);reader=()=>input.value?schema.enum[Number(input.value)-1]:undefined;
 }else if(schema.type==='object'||schema.properties){
  const fields=[],maps=[];const container=el('fieldset');
  for(const [key,childSchema]of Object.entries(schema.properties||{})){const child=field(childSchema,root,key,(schema.required||[]).includes(key),depth+1,seed?.[key],{...context,path:context.path?context.path+'.'+key:key});fields.push([key,child]);container.append(child.node);}
  box.append(container);
  if(schema.additionalProperties===true||(schema.additionalProperties&&typeof schema.additionalProperties==='object')){
   const rows=el('div');const addMap=(entryName='',entryValue)=>{const row=el('div'),key=el('input'),child=field(schema.additionalProperties===true?{}:schema.additionalProperties,root,'Entry value',true,depth+1,entryValue,{...context,path:context.path?context.path+'.*':'*'});key.value=entryName;key.placeholder='Entry name';key.setAttribute('aria-label',name+' entry name');const entry={key,child};maps.push(entry);row.append(key,child.node,button('Remove entry',()=>{maps.splice(maps.indexOf(entry),1);row.remove();}));rows.append(row);};box.append(rows,button('Add named entry',()=>addMap()));for(const [key,value]of Object.entries(seed||{}))if(!Object.hasOwn(schema.properties||{},key))addMap(key,value);
  }
  reader=()=>{const value=Object.fromEntries(fields.map(([key,child])=>[key,child.read()]).filter(([,v])=>v!==undefined));for(const entry of maps){const key=entry.key.value;if(!key||Object.hasOwn(value,key)||['__proto__','constructor','prototype'].includes(key))throw Error('Choose a unique valid entry name.');value[key]=entry.child.read();}return value;};
 }else if(schema.type==='array'){
  const rows=el('div'),children=[];const append=value=>{const row=el('div',undefined,'rea-array-row'),child=field(schema.prefixItems?.[children.length]||schema.items||{},root,name+' item',true,depth+1,value,{...context,path:(context.path||'')+'[]'});children.push(child);row.append(child.node,button('Remove',()=>{const index=children.indexOf(child);children.splice(index,1);row.remove();}));rows.append(row);};
  (Array.isArray(seed)?seed:[]).forEach(append);box.append(rows,button('Add '+name,()=>append(undefined)));reader=()=>children.map(child=>child.read());
 }else if(schema.type==='boolean'){
  const input=el('input');input.type='checkbox';input.checked=seed===true;label.append(input);reader=()=>input.checked;
 }else if(schema.type==='null'){box.append(el('span','None'));reader=()=>null;
 }else{
  const multiline=schema.type==='string'&&/source|script|code|manifest|evidence|description|comment/.test(name);
  const input=el(multiline?'textarea':'input');input.setAttribute('aria-label',name);input.required=required&&(schema.type!=='string'||(schema.minLength||0)>0);
  if(!multiline)input.type=['integer','number'].includes(schema.type)?'number':'text';
  if(schema.minimum!==undefined)input.min=String(schema.minimum);if(schema.maximum!==undefined)input.max=String(schema.maximum);
  if(schema.type==='integer')input.step='1';if(schema.type==='number')input.step='any';if(schema.minLength)input.minLength=schema.minLength;if(schema.maxLength)input.maxLength=Math.min(schema.maxLength,524288);
  if(seed!==undefined)input.value=String(seed);else if(schema.default!==undefined)input.value=String(schema.default);
  
  label.append(input);reader=()=>{if(input.value===''){if(required&&schema.type==='string')return '';return undefined;}if(['integer','number'].includes(schema.type)){const value=Number(input.value);if(!Number.isFinite(value)||(schema.type==='integer'&&!Number.isInteger(value)))throw Error(name+' requires a valid '+schema.type);return value;}return input.value;};
 }
 if(schema.description)box.append(el('small',schema.description));return {node:box,read:reader};
}
function tree(value,label='Result',depth=0){
 if(value===null||typeof value!=='object'){const text=String(value??'None');return el(text.includes('\n')?'pre':'p',(label?label+': ':'')+text);}
 const details=el('details');details.append(el('summary',label+(Array.isArray(value)?' · '+value.length+' items':'')));
 const rows=Array.isArray(value)?value.map((v,i)=>[String(i+1),v]):Object.entries(value);const body=el('div');let count=0;details.append(body);
 function more(){const end=Math.min(count+100,rows.length);for(;count<end;count++){const [key,item]=rows[count];body.append(tree(item,key.replace(/_/g,' '),depth+1));}if(count<rows.length)body.append(button('Show next '+Math.min(100,rows.length-count)+' of '+rows.length, event=>{event?.currentTarget?.remove();more();}));}
 let loaded=false;details.addEventListener('toggle',()=>{if(details.open&&!loaded){loaded=true;more();}});if(depth<1){details.open=true;loaded=true;more();}return details;
}
function mount(root,{api,sessionId,openWebsite,openSoftware,subscribeSessionChange}={}){
 if(!root||!api||!sessionId)throw Error('REA workspace is not ready.');
 root.classList.add('rea-workspace');root.inert=false;const sid=sessionId();let disposed=false,generation=0,timer=null,catalog=null,selected=null,inputs=null,job=null,targets=[],history=[],busy=false,carry={},historyCursor=null,historyLoading=false,resultEpoch=0,historyEpoch=0,formEpoch=0,primaryMember=null;
 const options={timeoutMs:15000,retries:0,timeoutToast:false,redirect401:false};
 const status=el('p','Loading REA…','rea-status');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
 const header=el('div',undefined,'rea-toolbar'),modeTitle=el('h2','REA · Choose an analysis type');header.append(modeTitle);if(openWebsite)header.append(button('Website analysis',openWebsite));
 const closeSession=button('Close analysis session',async()=>{if(busy)return;try{busy=true;resultEpoch++;historyEpoch++;closeSession.disabled=true;run.disabled=true;saved.disabled=true;loadOlder.disabled=true;exportButton.disabled=true;await post('close-session',{});const [fresh,savedHistory,current]=await Promise.all([get('catalog'),get('history'),job?get('result','request_id='+encodeURIComponent(job.request_id)):Promise.resolve(null)]);if(!scopeValid())return;catalog=fresh;history=history.map(item=>({...item,session_live:false}));mergeHistory(savedHistory.jobs);historyCursor=savedHistory.next_cursor||null;busy=false;carry={};inputs=null;browse();if(selected)choose(selected.name);drawSaved(job?.request_id);if(current){job=current;drawJob(current);}status.textContent='Session closed. Saved results remain available; previous live handles are historical.';}catch(error){fail(error);}finally{if(scopeValid()){busy=false;saved.disabled=false;loadOlder.disabled=historyLoading;closeSession.disabled=false;run.disabled=!selected||!canRun(selected)||(needsArtifact(selected)&&!select.value);}}});
 header.append(closeSession);const taskMenu=el('details',undefined,'rea-task-menu');taskMenu.append(el('summary','Analysis types'));taskMenu.open=true;const landing=el('div',undefined,'rea-task-grid');taskMenu.append(landing);
 const targetBox=el('section',undefined,'rea-target'),path=el('input'),select=el('select'),part=el('select'),targetNote=el('p');path.placeholder='Absolute path to an APK, split-APK folder or other artifact';path.setAttribute('aria-label','Artifact to import');part.setAttribute('aria-label','APK part to inspect');part.hidden=true;
 const importButton=button('Import artifact',async()=>{try{importButton.disabled=true;const value=await post('import',{path:path.value});if(!scopeValid())return;carry={};inputs=null;targets=targets.filter(t=>t.target_id!==value.target_id);targets.push(value);drawTargets(value.target_id);if(selected)choose(selected.name);status.textContent='Imported '+value.name+' · immutable analysis copy retained.';}catch(error){fail(error);}finally{if(scopeValid())importButton.disabled=busy;}});
 select.setAttribute('aria-label','Selected imported artifact');targetBox.append(el('h3','1 · Select your artifact'),path,importButton,select,part,targetNote);const targetDetails=el('details',undefined,'rea-target-details');targetDetails.append(el('summary','Artifact identity and retained parts'));targetBox.append(targetDetails);const primaryMembers=el('details',undefined,'rea-primary-members');primaryMembers.append(el('summary','Choose a file inside this artifact'));const primaryMembersBody=el('div');primaryMembers.append(primaryMembersBody);targetBox.append(primaryMembers);primaryMembers.hidden=true;primaryMembers.addEventListener('toggle',()=>{if(primaryMembers.open&&!primaryMembersBody.children.length)primaryMembersBody.append(memberPicker({role:'input-file-or-directory',primary:true,onPick:pick=>{primaryMember=pick.relative_path?pick:null;primaryMembers.open=false;if(selected)choose(selected.name);}}));});targetNote.className='rea-target-note';path.className='rea-import-path';importButton.className='rea-import-button';select.className='rea-import-selection';
 const workflowButtons=new Map();const workflow=el('nav',undefined,'rea-workflow');workflow.setAttribute('aria-label','Android analysis steps');
 [['Package and permissions','inspect_android_package'],['Classes','search_android_classes'],['Class members','inspect_android_class'],['Method source','inspect_android_method'],['References','trace_android_references'],['Resources','decode_android_resources']].forEach(([title,name])=>{const item=button(title,()=>choose(name));workflowButtons.set(name,item);workflow.append(item);});
 const advanced=el('details',undefined,'rea-advanced');advanced.append(el('summary','Browse all REA operations'));
 const search=el('input');search.placeholder='Search tools, formats or providers';search.type='search';search.setAttribute('aria-label','Search REA operations');
 const group=el('select');group.setAttribute('aria-label','REA category');const list=el('div',undefined,'rea-tool-list');advanced.append(search,group,list);
 const analysis=el('section',undefined,'rea-analysis'),title=el('h3','2 · Choose what to inspect'),description=el('p'),readiness=el('p'),form=el('form'),fields=el('div'),effectLabel=el('label'),effectCheck=el('input');effectCheck.type='checkbox';effectLabel.append(effectCheck,document.createTextNode(' I have reviewed the listed changes and selected this target.'));
 const effects=el('details');effects.append(el('summary','Operation effects'));const effectText=el('p');effects.append(effectText);
 const run=el('button','Run selected analysis');run.type='submit';run.disabled=true;const cancel=button('Cancel operation',async()=>{if(!job)return;try{resultEpoch++;job=await post('cancel',{request_id:job.request_id});drawJob(job);}catch(error){fail(error);}});cancel.disabled=true;
 const actions=el('div',undefined,'rea-actions');actions.append(run,cancel);form.append(fields,effects,effectLabel,actions);analysis.append(title,description,readiness,form);
 const results=el('section',undefined,'rea-results'),resultTitle=el('h3','3 · Findings and saved evidence'),resultBody=el('div'),saved=el('select'),exportButton=button('Export saved result',()=>{
  if(!job?.result)return;const blob=new Blob([JSON.stringify(job,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),anchor=el('a');anchor.href=url;anchor.download='rea-'+job.operation+'-'+job.request_id+'.json';anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 });exportButton.disabled=true;saved.setAttribute('aria-label','Saved analysis');saved.addEventListener('change',()=>{if(!busy)fetchSaved(saved.value);});
 const loadOlder=button('Load older analyses',loadOlderHistory);loadOlder.hidden=true;results.append(resultTitle,saved,exportButton,loadOlder,resultBody);
 const legacy=el('details');legacy.append(el('summary','Existing analyses and reports'));if(openWebsite)legacy.append(button('Website reports',openWebsite));if(openSoftware)legacy.append(button('Software reports',openSoftware));
 root.replaceChildren(header,status,taskMenu,targetBox,workflow,advanced,analysis,results,legacy);targetBox.hidden=true;workflow.hidden=true;analysis.hidden=true;closeSession.disabled=!sid;
 const scopeValid=()=>!disposed&&sessionId()===sid;
 const query=extra=>'?session_id='+encodeURIComponent(sid)+(extra?'&'+extra:'');
 async function get(name,extra){if(!scopeValid())throw Error('Conversation changed. Reopen REA.');return api('/api/biggy/rea/workspace/'+name+query(extra),options);}
 async function post(name,data){if(!scopeValid())throw Error('Conversation changed. Reopen REA.');return api('/api/biggy/rea/workspace/'+name,{...options,method:'POST',body:JSON.stringify({session_id:sid,...data})});}
 function fail(error){if(scopeValid()){const text=String(error?.message||error||'').trim();status.textContent=!text||['None','null','undefined'].includes(text)?'Artifact tools could not load. Website analysis remains available above.':text+' Website analysis remains available above.';}}
 function showTarget(){primaryMember=null;formEpoch++;primaryMembers.open=false;primaryMembersBody.replaceChildren();const target=targets.find(t=>t.target_id===select.value);part.replaceChildren();targetDetails.replaceChildren(el('summary','Artifact identity and retained parts'));if(target)targetDetails.append(tree(target,'Retained artifact')); primaryMembers.hidden=!['app','directory'].includes(target?.kind);part.hidden=target?.kind!=='apk-set';if(target?.kind==='apk-set'){for(const item of target.files){const option=el('option',item.name);option.value=item.name;part.append(option);}part.value='base.apk';targetNote.textContent=target.files.length+' APK parts retained. Inspect each part separately; base.apk alone excludes split resources and native code.';}else targetNote.textContent=target?'Immutable analysis copy retained. Identity and evidence are available below.':'';}
 function drawTargets(selectedId){select.replaceChildren(el('option','No local artifact selected'));select.firstChild.value='';for(const target of targets){const option=el('option',target.name+(target.kind==='apk-set'?' · '+target.files.length+' APK parts':''));option.value=target.target_id;select.append(option);}if(selectedId)select.value=selectedId;showTarget();}
 select.addEventListener('change',()=>{carry={};inputs=null;showTarget();if(selected)choose(selected.name);});part.addEventListener('change',()=>{carry={};inputs=null;if(selected)choose(selected.name);});
 function memberPicker({role,primary=false,onPick,label='primary artifact',stamp=formEpoch}){
  const box=el('div',undefined,'rea-member-picker'),source=el('select'),filter=el('input'),note=el('p'),rows=el('div',undefined,'rea-member-list'),more=button('Load more members',()=>load(false));
  const relative=role==='relative-member',selectionAtStart=select.value;let token=0,cursor=null,loading=false,debounce=null;
  const valid=()=>scopeValid()&&!busy&&formEpoch===stamp&&select.value===selectionAtStart;
  source.setAttribute('aria-label','Imported source for '+label);filter.type='search';filter.maxLength=200;filter.placeholder='Find a retained member by name';filter.setAttribute('aria-label','Filter imported members for '+label);note.setAttribute('aria-live','polite');more.hidden=true;
  const allowed=targets.filter(t=>!primary&&!relative||t.target_id===select.value);for(const target of allowed){const option=el('option',target.name);option.value=target.target_id;source.append(option);}if(allowed.some(t=>t.target_id===select.value))source.value=select.value;
  box.append(source,filter,button('Reload members',()=>load(true)),note,rows,more,el('small','Members stay attached to this immutable artifact and its sibling files. Only imported snapshots are listed.'));
  const accepts=kind=>role==='input-directory'?kind==='directory':role==='input-file'||relative&&selected?.name!=='analyze_javascript_application'?kind==='file':true;
  function choose(target,member){if(!valid())return;const current=targets.find(t=>t.target_id===target.target_id);if(!current||current.sha256!==target.sha256)return;const alias=relative?(member?.relative_path||'.'):member?(target.target_id===select.value?'@member:'+member.relative_path:'@target:'+target.target_id+'#'+member.relative_path):(target.target_id===select.value?'@target':'@target:'+target.target_id);onPick({value:alias,target_id:target.target_id,target_sha256:target.sha256,relative_path:member?.relative_path||null,kind:member?.kind||target.kind});}
  function rootButton(target){const collection=['app','directory','apk-set'].includes(target.kind);if(relative&&selected?.name!=='analyze_javascript_application'||collection&&!accepts('directory')||!collection&&!accepts('file'))return;rows.append(button('Use artifact: '+target.name,()=>choose(target,null)));}
  async function load(reset){
   if(!valid()||!source.value||loading&&!reset)return;const id=source.value,target=targets.find(t=>t.target_id===id),query=filter.value.trim(),request=++token;loading=true;more.disabled=true;if(reset){cursor=null;rows.replaceChildren();more.hidden=true;}note.textContent='Reading retained members…';
   if(!['app','directory','apk-set'].includes(target?.kind)){if(valid()&&request===token){rows.replaceChildren();rootButton(target);note.textContent='Imported standalone artifact.';loading=false;filter.disabled=true;}return;}
   filter.disabled=false;
   try{const page=await get('members','target_id='+encodeURIComponent(id)+'&query='+encodeURIComponent(query)+(cursor?'&cursor='+encodeURIComponent(cursor):''));if(!valid()||request!==token||source.value!==id||filter.value.trim()!==query)return;
    if(page.target_id!==id||page.target_sha256!==target.sha256||page.target_kind!==target.kind||page.query!==query||!Array.isArray(page.members)||page.members.length>100)throw Error('Artifact identity changed. Reload the imported target before choosing a member.');
    if(reset&&!query)rootButton(target);for(const member of page.members){const name=member.relative_path;if(typeof name!=='string'||!name||name.startsWith('/')||name.includes('\\')||name.includes('\0')||name.split('/').includes('..')||!accepts(member.kind))continue;rows.append(button('Use '+name,()=>choose(target,member)));}
    cursor=page.next_cursor||null;more.hidden=!cursor;note.textContent=page.total+' retained '+(page.total===1?'member':'members')+(query?' matching this name':'')+' · '+target.name;
   }catch(error){if(valid()&&request===token){if(reset)rows.replaceChildren();note.textContent=String(error.message||error);}}
   finally{if(request===token){loading=false;if(valid())more.disabled=false;}}
  }
  source.addEventListener('change',()=>{filter.value='';load(true);});filter.addEventListener('input',()=>{clearTimeout(debounce);token++;rows.replaceChildren();more.hidden=true;debounce=setTimeout(()=>load(true),150);});load(true);return box;
 }
 function renderInputRole(schema,name,required,seed,context){
  const role=context.roles[context.path],box=el('div',undefined,'rea-field'),label=el('label',displayName(name)+(required?' *':'')),input=el('input');input.type='text';input.setAttribute('aria-label',context.path);input.required=required&&(schema.minLength||0)>0;if(schema.maxLength)input.maxLength=Math.min(schema.maxLength,524288);if(seed!==undefined)input.value=String(seed);label.append(input);box.append(label);
  if(role.startsWith('input-')||role==='relative-member'){
   input.placeholder=role==='relative-member'?'Choose an exact relative member':'Choose an imported artifact or member';const picker=el('details');picker.append(el('summary','Choose imported '+(role==='relative-member'?'member':role==='input-directory'?'directory':'input')));const body=el('div');picker.append(body);picker.addEventListener('toggle',()=>{if(picker.open&&!body.children.length){const primary=['path','input_path','artifact_path','assembly_path','package_path','apk_path','local_path'].includes(context.path)&&!['load_frida_script','instrument_with_frida'].includes(selected.name);body.append(memberPicker({role,primary,label:context.path,stamp:context.epoch,onPick:pick=>{if(context.epoch!==formEpoch||!scopeValid()||busy)return;input.value=pick.value;picker.open=false;}}));}});box.append(picker,el('small',role==='relative-member'?(selected.name==='inspect_keyed_archive'?'For a bundle, choose the archive/plist member. Omission uses the active standalone archive.':'Exact member name relative to the selected immutable artifact.'):'Use the chooser to retain exact artifact identity and sibling context. Additional inputs can come from another owned snapshot.'));
  }else{const hint={'output-file':'Export filename within this conversation; imported input files are never export destinations.','output-directory':'Export directory name within this conversation.','runtime-identity':'Trusted dispatcher identity assertion; omit unless explicitly checking the configured server.','engine-unit':'Opaque engine unit identifier; keep its exact value.','device-path':'Absolute path on the selected remote device, not a host file.','device-program':'Program name on the explicitly selected device.'}[role]||'';input.placeholder=hint;box.append(el('small',hint));}
  if(schema.description)box.append(el('small',schema.description));return {node:box,read:()=>input.value===''&&!required?undefined:input.value};
 }
 function primaryAlias(){return primaryMember?.relative_path&&primaryMember.target_id===select.value?'@member:'+primaryMember.relative_path:part.hidden?'@target':'@part:'+part.value;}
 function needsArtifact(tool){return Object.entries(tool?.input_roles||{}).some(([path,role])=>!path.includes('.')&&!path.endsWith('[]')&&(tool.input_schema.required||[]).includes(path)&&(role.startsWith('input-')||role==='relative-member'));}
 function canRun(tool){return tool?.readiness?.status==='ready';}
 function browse(){if(!catalog)return;list.replaceChildren();const text=search.value.trim().toLowerCase();for(const tool of catalog.tools.filter(t=>(!group.value||t.group===group.value)&&(!text||(t.title+' '+t.description+' '+t.name).toLowerCase().includes(text)))){
  const item=button(tool.title,()=>choose(tool.name));item.append(el('small',tool.readiness.status==='ready'?'Ready':tool.readiness.requires_active_target||tool.readiness.availability_reason==='target_required'?'Open target first':tool.readiness.status==='unavailable'?'Needs provider':'Not yet verified'));list.append(item);
 }}
 search.addEventListener('input',browse);group.addEventListener('change',browse);
 function choose(name,selection){if(busy||!catalog)return;formEpoch++;primaryMembers.open=false;primaryMembersBody.replaceChildren();taskMenu.open=false;try{if(inputs){const previous=inputs.read();carry={...carry,...Object.fromEntries(['class_name','method_name','overload_index','query'].filter(key=>previous[key]!==undefined).map(key=>[key,previous[key]]))};}}catch{}if(selection)carry={...carry,...selection};selected=catalog.tools.find(t=>t.name===name);if(!selected){status.textContent='Operation is not in this installed release.';return;}
  modeTitle.textContent='REA · '+selected.group;targetBox.hidden=!needsArtifact(selected);workflow.hidden=selected.group!=='Android';analysis.hidden=false;
  for(const [name,item]of workflowButtons)item.setAttribute('aria-current',name===selected.name?'step':'false');title.textContent='2 · '+selected.title;description.textContent=selected.description.split(/(?<=\.)\s/)[0];readiness.textContent=selected.readiness.detail;
  const seed={...carry};const roles=selected.input_roles||{};const primaryPathRole=roles.path;const primaryRequired=(selected.input_schema.required||[]).includes('path')&&primaryPathRole?.startsWith('input-');if(primaryRequired&&select.value)seed.path=primaryAlias();
  const guided=selected.group==='Android'||selected.name==='open_binary';const schema={...selected.input_schema,properties:{...selected.input_schema.properties}};if(selected.name==='open_binary'){schema.properties.provider_id={type:'string',enum:['auto',...(catalog.providers||[]).filter(p=>p.available).map(p=>p.id)],'x-option-labels':Object.fromEntries([['auto','Automatic selection'],...(catalog.providers||[]).map(p=>[p.id,p.title])]),description:'Automatic selection uses a configured compatible native-analysis provider.'};seed.provider_id='auto';}if(guided&&primaryRequired&&schema.properties.path){delete schema.properties.path;schema.required=(schema.required||[]).filter(key=>key!=='path');}inputs=field(schema,selected.input_schema,'Inputs',true,0,seed,{roles,path:'',render:renderInputRole,epoch:formEpoch,omitDefaults:new Set(selected.name==='inspect_keyed_archive'?['path']:[])});const reader=inputs.read;inputs.read=()=>{const value={...reader(),...(guided&&select.value&&primaryRequired?{path:primaryAlias()}:{})};if(selected.name==='open_binary'&&value.provider_id==='auto')delete value.provider_id;return value;};fields.replaceChildren(inputs.node);inputs.node.firstChild.hidden=true;if(!guided){const schemaDetails=el('details');schemaDetails.append(el('summary','Input schema and exact technical keys'),tree(selected.input_schema,'Input schema'));fields.append(schemaDetails);}if(guided&&primaryRequired)fields.prepend(el('p',select.value?'Target: '+select.selectedOptions[0].textContent+(primaryMember?' / '+primaryMember.relative_path:part.hidden?'':' / '+part.value):'Import and select an artifact above before running this analysis.','rea-selected-target'));
  const activeEffects=Object.entries(selected.effects).filter(([key,value])=>value&&key!=='idempotent').map(([key])=>key.replace(/([A-Z])/g,' $1').toLowerCase());
  effectText.textContent=activeEffects.join(' · ')||'No declared external changes.';effectCheck.checked=false;
  effectCheck.required=['mutatesTarget','changesUiState','mayDiscardData','executesForeignCode','mutatesDevice'].some(key=>selected.effects[key]);effectLabel.hidden=!effectCheck.required;
  run.disabled=!canRun(selected)||(needsArtifact(selected)&&!select.value);status.textContent=canRun(selected)?'Ready to inspect the selected target.':selected.readiness.detail;
 }
 function evidenceFrom(result){
  if(result?.structuredContent)return result.structuredContent;
  for(const block of result?.content||[]){if(block.type==='text'){try{const value=JSON.parse(block.text);if(value&&typeof value==='object')return value;}catch{}}}return null;
 }
 function resultAction(data,name,args){
  if(busy)return;const targetId=data.target?.target_id||data.target_id;const target=targets.find(t=>t.target_id===targetId);if(!target){status.textContent='This saved analysis target is unavailable. Import/select its exact artifact before continuing.';return;}
  select.value=target.target_id;showTarget();const analyzedPath=data.arguments?.path||data.input?.path;const partName=typeof analyzedPath==='string'?(analyzedPath.startsWith('@part:')?analyzedPath.slice(6):analyzedPath.split('/').at(-1)):null;if(!part.hidden&&target.files.some(f=>f.name===partName))part.value=partName;else if(['app','directory'].includes(target.kind)&&typeof analyzedPath==='string'){const relative=analyzedPath.startsWith('@member:')?analyzedPath.slice(8):analyzedPath.startsWith('@target:')?analyzedPath.split('#')[1]:target.files?.find(f=>f.path===analyzedPath)?.name;if(relative&&target.files.some(f=>f.name===relative))primaryMember={target_id:target.target_id,target_sha256:target.sha256,relative_path:relative};}
  carry={};inputs=null;choose(name,args);analysis.scrollIntoView({block:'nearest'});
 }
 function renderAndroid(data,value){
  if(!value||typeof value!=='object')return;
  const nav=el('div',undefined,'rea-result-navigation');nav.append(el('h4','Continue from these findings'));
  const go=(label,name,args)=>button(label,()=>resultAction(data,name,args));
  if(data.operation==='inspect_android_package'){nav.append(go('Browse classes','search_android_classes',{query:''}),go('Decode resources','decode_android_resources',{}));}
  if(data.operation==='search_android_classes'&&Array.isArray(value.matches)){
   if(!value.matches.length)nav.append(el('p','No classes match this search. Try a different class-name fragment.'));
   const filter=el('input'),items=el('div',undefined,'rea-class-results');filter.type='search';filter.placeholder='Filter classes in this saved result';filter.setAttribute('aria-label','Filter saved class results');const draw=()=>{items.replaceChildren();const names=value.matches.filter(name=>typeof name==='string'&&name.toLowerCase().includes(filter.value.toLowerCase()));let count=0;const more=()=>{const end=Math.min(count+100,names.length);for(;count<end;count++){const name=names[count];items.append(go('Inspect '+name,'inspect_android_class',{class_name:name}));}if(count<names.length){const next=button('Show more classes',()=>{next.remove();more();});items.append(next);}};more();};filter.addEventListener('input',draw);draw();nav.append(filter,items);
  }
  if(data.operation==='inspect_android_class'){
   nav.append(go('References to this class','trace_android_references',{class_name:value.class_name}));
   for(const method of value.methods||[])if(typeof method.name==='string'&&Number.isInteger(method.overload_index)){
    const args={class_name:value.class_name,method_name:method.name,overload_index:method.overload_index};const row=el('div',undefined,'rea-method-row');row.append(go('Read '+(method.reported_signature||method.name+' #'+method.overload_index),'inspect_android_method',args),go('References #'+method.overload_index+' '+method.name,'trace_android_references',args),el('small',method.dex_descriptor||''));nav.append(row);
   }
   for(const name of value.inner_classes||[])if(typeof name==='string')nav.append(go('Inspect '+name,'inspect_android_class',{class_name:name}));
  }
  if(data.operation==='inspect_android_method'&&value.method){
   nav.append(go('References to this method','trace_android_references',{class_name:value.class_name,method_name:value.method.name,overload_index:value.method.overload_index}));
   if(value.source){const source=el('div',undefined,'rea-source');source.append(el('h4',(value.representation||'Method')+' source'),el('p',value.source.status==='partial'?'Partial source — retained output is truncated.':'Source coverage: '+value.source.status),el('pre',value.source.text||'No source body available.'));resultBody.append(source);}
  }
  if(data.operation==='trace_android_references')for(const ref of value.references||[])if(typeof ref.containing_class==='string')nav.append(go('Inspect '+ref.containing_class,'inspect_android_class',{class_name:ref.containing_class}));
  if(nav.children.length>1)resultBody.append(nav);
 }
 function drawJob(data){if(!scopeValid())return;busy=ACTIVE.has(data.status);if(!busy)clearTimeout(timer);run.disabled=busy||!selected||!canRun(selected)||(needsArtifact(selected)&&!select.value);cancel.disabled=!busy;closeSession.disabled=busy;select.disabled=busy;part.disabled=busy;path.disabled=busy;saved.disabled=busy;loadOlder.disabled=busy||historyLoading;importButton.disabled=busy;exportButton.disabled=!data.result;
  status.textContent=data.error||({completed:'Analysis saved.',failed:'Analysis failed; available evidence is retained.',running:'Analysis in progress…',authorizing:'Authorizing this exact operation…',cancelling:'Cancelling owned analysis…',cancelled:'Analysis cancelled.',interrupted:'Previous process ended; nothing was replayed.'}[data.status]||data.status);
  resultBody.replaceChildren();if(data.result){
   const evidence=evidenceFrom(data.result);const content=evidence?.normalized_result||evidence||data.result.content;const findings=content?.summary||content;
   renderAndroid(data,findings);resultBody.append(tree(content,'Findings'));if(evidence?.limitations?.length)resultBody.append(tree(evidence.limitations,'Coverage and limitations')); 
   const technical=el('details');technical.append(el('summary','Technical evidence and provenance'),tree({operation:data.operation,target:data.target,rea_session_id:data.rea_session_id,session_live:data.session_live,result:data.result},'Retained evidence'));resultBody.append(technical);
  }
  mergeHistory([data]);drawSaved(data.request_id);
 }
 function metadata(data){const row={};for(const key of ['request_id','operation','status','created_at','error','session_live'])if(data[key]!==undefined)row[key]=data[key];row.result_available=data.result_available??!!data.result;if(data.target)row.target={target_id:data.target.target_id,name:data.target.name,kind:data.target.kind};return row;}
 function mergeHistory(rows){for(const item of rows){const index=history.findIndex(j=>j.request_id===item.request_id);const row=metadata(item);if(index>=0)history[index]=row;else history.push(row);}history.sort((a,b)=>(b.created_at||0)-(a.created_at||0));}
 function drawSaved(id=saved.value||job?.request_id){saved.replaceChildren();for(const item of history){const option=el('option',(catalog?.tools.find(t=>t.name===item.operation)?.title||item.operation)+' · '+item.status);option.value=item.request_id;saved.append(option);}if(id&&history.some(j=>j.request_id===id))saved.value=id;loadOlder.hidden=!historyCursor;loadOlder.disabled=busy||historyLoading;}
 async function fetchSaved(id){
  if(!id||busy||!scopeValid())return;const token=++resultEpoch,epoch=generation;exportButton.disabled=true;status.textContent='Loading selected analysis…';
  try{const data=await get('result','request_id='+encodeURIComponent(id));if(!scopeValid()||token!==resultEpoch||epoch!==generation||busy||saved.value!==id)return;job=data;drawJob(data);if(ACTIVE.has(data.status))timer=setTimeout(()=>poll(id,epoch),300);
  }catch(error){if(scopeValid()&&token===resultEpoch&&epoch===generation&&!busy){drawSaved(job?.request_id);exportButton.disabled=!job?.result;fail(error);}}
 }
 async function loadOlderHistory(){
  if(!historyCursor||historyLoading||busy||!scopeValid())return;const cursor=historyCursor,token=historyEpoch,epoch=generation;historyLoading=true;loadOlder.disabled=true;
  try{const page=await get('history','cursor='+encodeURIComponent(cursor));if(!scopeValid()||token!==historyEpoch||epoch!==generation||busy)return;mergeHistory(page.jobs);historyCursor=page.next_cursor||null;drawSaved();
  }catch(error){if(token===historyEpoch&&epoch===generation)fail(error);}finally{historyLoading=false;if(scopeValid())loadOlder.disabled=busy;}
 }
 async function refreshReadiness(){try{const fresh=await get('catalog');if(!scopeValid())return;catalog=fresh;browse();if(selected){selected=catalog.tools.find(t=>t.name===selected.name);readiness.textContent=selected.readiness.detail;run.disabled=busy||!canRun(selected)||(needsArtifact(selected)&&!select.value);}}catch(error){fail(error);}}
 async function poll(id,epoch){try{const data=await get('result','request_id='+encodeURIComponent(id));if(!scopeValid()||epoch!==generation)return;job=data;drawJob(data);if(ACTIVE.has(data.status))timer=setTimeout(()=>poll(id,epoch),1000);else await refreshReadiness();}catch(error){if(epoch===generation)fail(error);}}
 form.addEventListener('submit',async event=>{event.preventDefault();if(busy||!selected||!scopeValid())return;const epoch=++generation;try{
  if(!form.reportValidity())return;resultEpoch++;busy=true;loadOlder.disabled=true;exportButton.disabled=true;closeSession.disabled=true;path.disabled=true;run.disabled=true;select.disabled=true;part.disabled=true;importButton.disabled=true;saved.disabled=true;const data=await post('execute',{request_id:uuid(),operation:selected.name,arguments:inputs.read(),target_id:select.value||null,effects_confirmed:effectCheck.checked});
  if(!scopeValid()||epoch!==generation)return;job=data;drawJob(data);if(ACTIVE.has(data.status))timer=setTimeout(()=>poll(data.request_id,epoch),300);else await refreshReadiness();
 }catch(error){if(!scopeValid())return;busy=false;loadOlder.disabled=historyLoading;exportButton.disabled=!job?.result;closeSession.disabled=false;path.disabled=false;select.disabled=false;part.disabled=false;importButton.disabled=false;saved.disabled=false;fail(error);run.disabled=!canRun(selected);}});
 const unsubscribe=subscribeSessionChange?.(()=>{if(sessionId()!==sid){generation++;resultEpoch++;historyEpoch++;clearTimeout(timer);for(const section of [targetBox,workflow,advanced,analysis,results])section.inert=true;for(const [category,card]of taskCards)if(category!=='Websites')card.disabled=true;status.textContent='Artifact conversation changed. Reopen artifact tools, or choose Website analysis above.';}});
 const taskCards=new Map();
 TASKS.forEach(([category,heading,text,name])=>{const card=button('',()=>{if(category==='Websites'&&openWebsite){openWebsite();return;}if(!catalog)return;group.value=category;browse();choose(name);});card.disabled=category==='Websites'?!openWebsite:true;card.append(el('b',heading),el('span',text),el('small',category==='Websites'?'Open independent website analysis':sid?'Waiting for the installed tools catalog':'Select a Biggy conversation to use artifact tools'));taskCards.set(category,card);landing.append(card);});
 const epoch=++generation;
 if(!sid){status.textContent='Choose Website analysis above. Artifact and runtime tools require a selected Biggy conversation.';return {dispose(){disposed=true;generation++;clearTimeout(timer);unsubscribe?.();root.replaceChildren();}};}
 Promise.all([get('catalog'),get('targets'),get('history')]).then(([c,t,h])=>{if(!scopeValid()||epoch!==generation)return;catalog=c;advanced.querySelector('summary').textContent='Browse all '+c.tools.length+' REA operations';targets=t.targets;history=[];mergeHistory(h.jobs);historyCursor=h.next_cursor||null;drawSaved();
  group.append(el('option','All categories'));group.firstChild.value='';for(const value of [...new Set(c.tools.map(t=>t.group))]){const option=el('option',value);option.value=value;group.append(option);}
  for(const [category,card]of taskCards){if(category!=='Websites'){card.disabled=false;card.querySelector('small').textContent='Choose to inspect available operations and provider readiness';}}
  drawTargets(targets.at(-1)?.target_id);browse();taskMenu.open=true;status.textContent='Choose an analysis type. Website analysis opens independently; artifact tools use this Biggy conversation.';
 }).catch(fail);
 return {dispose(){disposed=true;generation++;resultEpoch++;historyEpoch++;clearTimeout(timer);unsubscribe?.();root.replaceChildren();}};
}
window.BiggyREAWorkspace={mount,field,resolve,tree};
})();

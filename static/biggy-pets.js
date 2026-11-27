/* Local multi-object companion manager: no model, microphone, or external calls. */
(() => {
  'use strict';
  if (window.BiggyPets) return;
  const KEY='biggy:pets:v2', LEGACY_KEY='biggy:pets:v1', ID=/^[a-z0-9][a-z0-9_-]{0,63}$/, INSTANCE_ID=/^[a-z0-9][a-z0-9_-]{0,95}$/;
  const ORB_OBJECT_ID='__argus_orb__';
  const BRAIN_ID='neural-brain';
  const BRAIN_LAYERS=[
    ['brain','Brain','Neural_Brain.png','c8ae29c8b972d92b9338d3a350e119bd3c87d640c61aaddbb91a3ce14ee93654'],
    ['tags','Node Tags','Neural_Node_Tags.png','62065340e79ddb8602e4371f04cbb3bbfba3b5eb4d561bbca739e0ad48ff29ac'],
    ['arrows','Rotation Arrows','Neural_Rotation_Arrows.png','39119d759f3d33190acdf3364b4511ba168fc6661233faed4777fe2072caf54b']
  ];
  const brainPet={id:BRAIN_ID,displayName:'Neural Brain',registeredLayers:true};
  // Pathway layer: a separate local script that draws on the registered Brain canvas. No model or network calls.
  const PATHWAYS_URL='/static/neural-brain/neural-pathways.js?v=3b3d08866c5f4590';
  const ASKS_URL='/static/neural-brain/neural-asks.js?v=caedf9fd358949ed';
  // Visual phone follows Biggy's phone tools (independent of any Animator object).
  (function(){if(window.BiggyPhoneView||document.querySelector('script[data-biggy-phone-view]'))return;const script=document.createElement('script');script.src='/static/biggy-phone-view.js?v=e9e5cd79bc5b9f5d';script.dataset.biggyPhoneView='1';document.head.appendChild(script);})();
  const ARTIFACTS_URL='/static/brain-artifact-adapter.js?v=6213affab84f6986';
  let artifactsLoad=null,artifactsClient=null,artifactsReady=false;
  const loadArtifacts=()=>artifactsLoad||(artifactsLoad=new Promise((resolve,reject)=>{if(window.BiggyBrainArtifacts){resolve(window.BiggyBrainArtifacts);return;}const script=document.createElement('script');script.src=ARTIFACTS_URL;script.onload=()=>window.BiggyBrainArtifacts?resolve(window.BiggyBrainArtifacts):reject(Error('artifact adapter'));script.onerror=()=>{script.remove();artifactsLoad=null;reject(Error('artifact adapter'));};document.head.appendChild(script);}));
  function artifactVisibility(ready){
    if(ready===artifactsReady)return;artifactsReady=ready;
    if(!ready){artifactsClient?.lifecycle('hide');return;}
    loadArtifacts().then(api=>{if(destroyed||!artifactsReady)return;if(!artifactsClient)artifactsClient=api.create(window.BiggyNeuralBrain);artifactsClient.lifecycle('restore');return artifactsClient.query();}).then(ok=>{if(pathwayStatus&&artifactsReady){pathwayStatus.dataset.sticky='1';pathwayStatus.textContent=ok?'Real verified task artifact evidence loaded.':'Task artifact source unavailable.';}}).catch(()=>{if(pathwayStatus&&artifactsReady){pathwayStatus.dataset.sticky='1';pathwayStatus.textContent='Task artifact source unavailable.';}});
  }
  let asksLoad=null;
  const loadAsks=()=>asksLoad||(asksLoad=new Promise((resolve,reject)=>{if(window.BiggyNeuralAsks){resolve(window.BiggyNeuralAsks);return;}const script=document.createElement('script');script.src=ASKS_URL;script.onload=()=>{if(window.BiggyNeuralAsks)resolve(window.BiggyNeuralAsks);else{asksLoad=null;reject(Error('asks'));}};script.onerror=()=>{script.remove();asksLoad=null;reject(Error('asks'));};document.head.appendChild(script);}));
  let pathwaysLoad=null;
  const loadPathways=()=>pathwaysLoad||(pathwaysLoad=new Promise((resolve,reject)=>{if(window.BiggyNeuralPathways){resolve(window.BiggyNeuralPathways);return;}const script=document.createElement('script');script.src=PATHWAYS_URL;script.onload=()=>{if(window.BiggyNeuralPathways)resolve(window.BiggyNeuralPathways);else{pathwaysLoad=null;reject(Error('pathways'));}};script.onerror=()=>{script.remove();pathwaysLoad=null;reject(Error('pathways'));};document.head.appendChild(script);}));
  const normalizePathway=value=>({speed:Math.min(1500,Math.max(150,Number(value?.speed)||530)),brightness:Math.min(200,Math.max(30,Number(value?.brightness)||100)),hold:Math.min(15,Math.max(.5,Number(value?.hold)||3)),box:value?.box!==false,routes:value?.routes===true,rest:value?.rest!==false,restCount:Math.round(Math.min(18,Math.max(1,Number(value?.restCount)||7))),restSpeed:Math.min(400,Math.max(20,Number(value?.restSpeed)||85)),asks:value?.asks!==false});
  const normalizeLayers=value=>({brain:value?.brain!==false,tags:value?.tags===true,arrows:value?.arrows===true,pathways:value?.pathways!==false});
  const clampSize=value=>Math.min(448,Math.max(64,Number(value)||128));
  const clampOrbSize=value=>Math.min(140,Math.max(60,Number(value)||100));
  const validPosition=value=>value&&Number.isFinite(value.x)&&Number.isFinite(value.y)&&value.x>=0&&value.x<=1&&value.y>=0&&value.y<=1;
  const node=(tag,attrs={},text='')=>{const result=document.createElement(tag);Object.entries(attrs).forEach(([key,value])=>result.setAttribute(key,value));result.textContent=text;return result;};
  const readJson=key=>{try{return JSON.parse(localStorage.getItem(key)||'null');}catch(_){return null;}};
  const newId=catalogId=>`${catalogId}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2,8)}`;
  const animationDefault=id=>({speed:id==='biggy'?50:100,pause:id==='biggy'?8:0,random:id==='biggy'});
  const normalizeAnimation=(value,id)=>{const fallback=animationDefault(id);return{speed:Math.max(25,Math.min(150,Number(value?.speed)||fallback.speed)),pause:Math.max(0,Math.min(20,Number.isFinite(value?.pause)?value.pause:fallback.pause)),random:typeof value?.random==='boolean'?value.random:fallback.random};};
  const normalizeInstance=value=>!value||typeof value!=='object'||!ID.test(value.catalogId||'')||!INSTANCE_ID.test(value.instanceId||'')?null:{instanceId:value.instanceId,catalogId:value.catalogId,enabled:value.enabled===true,size:clampSize(value.size),position:validPosition(value.position)?value.position:null,animation:normalizeAnimation(value.animation,value.catalogId),...(value.catalogId===BRAIN_ID?{layers:normalizeLayers(value.layers),pathway:normalizePathway(value.pathway)}:{})};
  function initialState(){
    const saved=readJson(KEY);
    if(saved&&Array.isArray(saved.instances)){
      const instances=saved.instances.map(normalizeInstance).filter(Boolean);
      const orb={size:clampOrbSize(saved.orb?.size),position:validPosition(saved.orb?.position)?saved.orb.position:null};
      return{catalogId:ID.test(saved.catalogId||'')?saved.catalogId:'',selectedInstanceId:saved.selectedInstanceId===ORB_OBJECT_ID||instances.some(item=>item.instanceId===saved.selectedInstanceId)?saved.selectedInstanceId:ORB_OBJECT_ID,instances,orb};
    }
    const old=readJson(LEGACY_KEY);if(!old||!ID.test(old.id||''))return{catalogId:'',selectedInstanceId:ORB_OBJECT_ID,instances:[],orb:{size:100,position:null}};
    const position=validPosition(old.positions?.[old.id])?old.positions[old.id]:(validPosition(old.position)?old.position:null);
    const instance=normalizeInstance({instanceId:newId(old.id),catalogId:old.id,enabled:old.enabled===true,size:old.sizes?.[old.id]||old.size||(old.id==='biggy'?256:128),position,animation:old.animations?.[old.id]});
    return{catalogId:old.id,selectedInstanceId:instance.instanceId,instances:[instance],orb:{size:100,position:null}};
  }
  const state=initialState(), runtimes=new Map(), reduced=window.matchMedia('(prefers-reduced-motion: reduce)');
  let root,button,panel,catalogSelect,addButton,instanceSelect,toggle,removeButton,range,output,speed,speedOutput,pause,pauseOutput,random,resetPosition,status,showAllButton,hideAllButton,observer,visibilityObserver,brainControls,orbGeometryObserver,pathwayControls,pathwayTopic,pathwaySpeed,pathwaySpeedOutput,pathwayBright,pathwayBrightOutput,pathwayHold,pathwayHoldOutput,pathwayRoutes,pathwayBox,pathwayStatus,pathwayRest,pathwayRestCount,pathwayRestCountOutput,pathwayRestSpeed,pathwayRestSpeedOutput,pathwayAsks,asksBound=false;
  let aniButtons={};
  let pets=[],loading=false,destroyed=false,catalogRequest=0,catalogAbort,drag=null,orbDrag=null,boundOrb=null,orbPointerDown=null;
  const persist=()=>{try{localStorage.setItem(KEY,JSON.stringify(state));}catch(_){}};
  const selectedInstance=()=>state.instances.find(item=>item.instanceId===state.selectedInstanceId);
  const petFor=instance=>pets.find(pet=>pet.id===instance?.catalogId);
  const widthFor=(instance,pet)=>instance.size*(pet?.frameWidth||192)/(pet?.frameHeight||208);
  const displayLabel=instance=>{const pet=petFor(instance),same=state.instances.filter(item=>item.catalogId===instance.catalogId);return`${pet?.displayName||instance.catalogId}${same.length>1?` ${same.indexOf(instance)+1}`:''}`;};
  function stop(runtime){if(runtime){clearTimeout(runtime.timer);runtime.timer=0;}}
  function animate(instance,runtime){
    stop(runtime);if(!runtime.loaded||!instance.enabled||document.hidden||reduced.matches)return;
    const pet=petFor(instance);if(!pet||pet.registeredLayers)return;const settings=normalizeAnimation(instance.animation,instance.catalogId);
    const delay=()=>pet.frameDurations[runtime.frame]*100/settings.speed+(runtime.frame===0?settings.pause*1000*(settings.random?.5+Math.random():1):0);
    const tick=()=>{runtime.frame=(runtime.frame+1)%pet.idleFrames;runtime.stage.style.backgroundPosition=`${pet.columns>1?runtime.frame/(pet.columns-1)*100:0}% 0%`;runtime.timer=setTimeout(tick,delay());};
    runtime.timer=setTimeout(tick,delay());
  }
  function defaultCoordinates(instance,pet){
    const prompt=(document.getElementById('msg')||document.getElementById('composerBox')||button).getBoundingClientRect();
    const lane=document.getElementById('biggyArgusConversationLane'),laneBox=lane?.getBoundingClientRect(),dialog=pet?.defaultAnchor==='dialog-right';
    const visible=dialog&&laneBox?.width&&laneBox?.height&&getComputedStyle(lane).visibility!=='hidden';
    const offset=Math.max(0,state.instances.filter(item=>item.catalogId===instance.catalogId).indexOf(instance))*20;
    return{x:(dialog?(visible?laneBox.right:prompt.right)+12:prompt.left+12)+offset,y:((visible?laneBox.bottom:prompt.top-8)-instance.size)-offset};
  }
  function positionBrain(runtime){
    const svg=document.getElementById('j-orb')?.shadowRoot?.querySelector('svg');
    const matrix=svg?.getScreenCTM();if(!matrix)return;
    // Native Orb outer ring: center (596,404), radius255 in its existing SVG.
    // Reference ring diameter205px; delivered stem attachment is (858,604).
    const anchor=new DOMPoint(596,149).matrixTransform(matrix);
    // Keep the delivered nonzero-alpha bounds (439..1252,162..662) visible.
    const scale=Math.max(.01,Math.min(Math.hypot(matrix.a,matrix.b)*510/205,(anchor.x-8)/419,(innerWidth-8-anchor.x)/394,(anchor.y-8)/442));
    Object.assign(runtime.stage.style,{width:`${1717*scale}px`,height:`${916*scale}px`,left:`${anchor.x-858*scale}px`,top:`${anchor.y-604*scale}px`});
    // Brain artwork ends at x=1153 of its canvas. Leave a gap, the panel's 70px right offset and its border.
    document.documentElement.style.setProperty('--biggy-brain-clear',`${Math.max(320,Math.floor(innerWidth-(anchor.x+(1165-858)*scale)-86))}px`);
  }
  function positionOne(instance,runtime,avoidPanel=false){
    if(!runtime)return;
    if(petFor(instance)?.registeredLayers){positionBrain(runtime);return;}
    const pet=petFor(instance);if(!pet||!runtime)return;const width=widthFor(instance,pet),maxX=Math.max(8,innerWidth-width-8),maxY=Math.max(8,innerHeight-instance.size-8),fallback=defaultCoordinates(instance,pet);
    runtime.stage.style.width=`${width}px`;runtime.stage.style.height=`${instance.size}px`;
    const x=instance.position?8+instance.position.x*(maxX-8):fallback.x,y=instance.position?8+instance.position.y*(maxY-8):fallback.y;
    runtime.stage.style.left=`${Math.max(8,Math.min(maxX,x))}px`;runtime.stage.style.top=`${Math.max(8,Math.min(maxY,y))}px`;runtime.stage.style.bottom='auto';
    if(!avoidPanel||panel.hidden||drag)return;const popup=panel.getBoundingClientRect(),box=runtime.stage.getBoundingClientRect();
    if(box.right<=popup.left||box.left>=popup.right||box.bottom<=popup.top||box.top>=popup.bottom)return;
    if(popup.right+width+20<=innerWidth)runtime.stage.style.left=`${popup.right+12}px`;else if(popup.left>=width+20)runtime.stage.style.left=`${popup.left-width-12}px`;else runtime.stage.style.top=`${Math.max(8,popup.top-instance.size-10)}px`;
  }
  function positionOrb(){const dock=document.getElementById('biggyArgusReactor');if(!dock)return;state.orb=state.orb||{size:100,position:null};dock.style.setProperty('--argus-object-width',`${560*clampOrbSize(state.orb.size)/100}px`);if(!state.orb.position){delete dock.dataset.objectPositioned;dock.style.removeProperty('transform');if(typeof window.scheduleBiggySharedCenterline==='function')window.scheduleBiggySharedCenterline();return;}const parent=dock.offsetParent;if(!parent)return;const parentRect=parent.getBoundingClientRect(),width=dock.offsetWidth,height=dock.offsetHeight,maxX=Math.max(8,innerWidth-width-8),maxY=Math.max(8,innerHeight-height-8),x=8+state.orb.position.x*Math.max(1,maxX-8),y=8+state.orb.position.y*Math.max(1,maxY-8);dock.dataset.objectPositioned='1';dock.style.transform='none';dock.style.left=`${x-parentRect.left}px`;dock.style.top=`${y-parentRect.top}px`;dock.style.bottom='auto';}
  function positionAll(){if(!panel)return;panel.style.right='56px';panel.style.bottom='12px';positionOrb();state.instances.forEach(instance=>positionOne(instance,runtimes.get(instance.instanceId),instance.instanceId===state.selectedInstanceId));}
  function rememberPosition(instance,x,y){const width=widthFor(instance,petFor(instance));instance.position={x:Math.max(0,Math.min(1,(x-8)/Math.max(1,innerWidth-width-16))),y:Math.max(0,Math.min(1,(y-8)/Math.max(1,innerHeight-instance.size-16)))};}
  function endDrag(cancel=false){if(!drag)return;const current=drag,instance=state.instances.find(item=>item.instanceId===current.instanceId),runtime=runtimes.get(current.instanceId);drag=null;if(cancel&&instance)instance.position=current.previous;if(runtime?.stage.hasPointerCapture(current.id))runtime.stage.releasePointerCapture(current.id);runtime?.stage.classList.remove('is-dragging');persist();positionAll();}
  function selectInstance(id){if(id!==ORB_OBJECT_ID&&!state.instances.some(item=>item.instanceId===id))return;state.selectedInstanceId=id;if(instanceSelect)instanceSelect.value=id;persist();renderControls();positionAll();}
  function rememberOrbPosition(x,y){const dock=document.getElementById('biggyArgusReactor');if(!dock)return;const width=dock.offsetWidth,height=dock.offsetHeight;state.orb.position={x:Math.max(0,Math.min(1,(x-8)/Math.max(1,innerWidth-width-16))),y:Math.max(0,Math.min(1,(y-8)/Math.max(1,innerHeight-height-16)))};}
  function bindOrb(){const orb=document.getElementById('j-orb');if(boundOrb&&boundOrb!==orb){if(orbDrag)endOrb({pointerId:orbDrag.id},true);boundOrb.removeEventListener('pointerdown',orbPointerDown);delete boundOrb.dataset.objectManagerBound;boundOrb=null;orbPointerDown=null;}if(!orb||orb.dataset.objectManagerBound==='1')return;orb.dataset.objectManagerBound='1';boundOrb=orb;orbPointerDown=event=>{if(state.selectedInstanceId!==ORB_OBJECT_ID||event.button!==0||!event.isPrimary||event.composedPath().some(node=>node?.classList?.contains('menu-button')))return;const dock=document.getElementById('biggyArgusReactor'),rect=dock?.getBoundingClientRect();if(!dock||!rect)return;orbDrag={id:event.pointerId,dx:event.clientX-rect.left,dy:event.clientY-rect.top,previous:state.orb.position};dock.setPointerCapture?.(event.pointerId);dock.classList.add('is-object-dragging');event.preventDefault();};orb.addEventListener('pointerdown',orbPointerDown);}
  function moveOrb(event){if(!orbDrag||event.pointerId!==orbDrag.id)return;rememberOrbPosition(event.clientX-orbDrag.dx,event.clientY-orbDrag.dy);positionOrb();event.preventDefault();}
  function endOrb(event,cancel=false){if(!orbDrag||event.pointerId!==orbDrag.id)return;const dock=document.getElementById('biggyArgusReactor');if(cancel)state.orb.position=orbDrag.previous;orbDrag=null;dock?.classList.remove('is-object-dragging');persist();positionOrb();}
  const finishOrb=event=>endOrb(event),cancelOrb=event=>endOrb(event,true);
  function startDrag(instance,runtime,event){if(event.button!==0||!event.isPrimary)return;selectInstance(instance.instanceId);const rect=runtime.stage.getBoundingClientRect();drag={instanceId:instance.instanceId,id:event.pointerId,dx:event.clientX-rect.left,dy:event.clientY-rect.top,previous:instance.position};rememberPosition(instance,rect.left,rect.top);setOpen(false);runtime.stage.setPointerCapture(event.pointerId);runtime.stage.classList.add('is-dragging');runtime.stage.focus({preventScroll:true});event.preventDefault();}
  function moveDrag(event){if(!drag||event.pointerId!==drag.id)return;const instance=state.instances.find(item=>item.instanceId===drag.instanceId);if(!instance)return;rememberPosition(instance,event.clientX-drag.dx,event.clientY-drag.dy);positionAll();event.preventDefault();}
  function moveKeys(instance,runtime,event){if(event.key==='Escape'&&drag?.instanceId===instance.instanceId){endDrag(true);event.preventDefault();return;}const steps={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]},step=steps[event.key];if(!step)return;selectInstance(instance.instanceId);const rect=runtime.stage.getBoundingClientRect(),pixels=event.shiftKey?24:8;rememberPosition(instance,rect.left+step[0]*pixels,rect.top+step[1]*pixels);persist();positionAll();event.preventDefault();event.stopPropagation();}
  function makeBrainRuntime(instance){
    const stage=node('div',{'data-instance-id':instance.instanceId,'data-brain-layers':'',role:'img','aria-label':'Neural Brain decorative layers'});
    Object.assign(stage.style,{position:'fixed',zIndex:'3',pointerEvents:'none'});stage.hidden=true;
    const images=BRAIN_LAYERS.map(([key,label,file,hash])=>{const image=node('img',{'data-brain-layer':key,alt:'',draggable:'false',src:`/static/neural-brain/${file}?v=${hash.slice(0,16)}`});Object.assign(image.style,{position:'absolute',inset:'0',width:'100%',height:'100%',pointerEvents:'none'});stage.appendChild(image);return image;});
    document.body.appendChild(stage);const runtime={stage,images,timer:0,frame:0,loaded:false,serial:0,spriteUrl:'registered-brain-v1'};runtimes.set(instance.instanceId,runtime);
    loadPathways().then(engine=>{if(destroyed||runtimes.get(instance.instanceId)!==runtime)return;runtime.pathways=engine.attach(stage,()=>instance.pathway);runtime.pathways.setVisible(instance.layers.pathways!==false);runtime.pathways.showRoutes(instance.pathway?.routes===true);render();loadAsks().then(asks=>{if(destroyed)return;asks.setEnabled(instance.pathway?.asks!==false&&instance.enabled&&instance.layers.pathways!==false);if(!asksBound){asksBound=true;asks.onResult(result=>{if(pathwayStatus&&result?.matched){pathwayStatus.dataset.sticky='1';pathwayStatus.textContent=result.kind==='found'?`Phone ask: ${result.name}, card ${result.shown?'shown':'not shown'}.`:(result.kind==='category'||result.kind==='trip')?(result.waiting?`${result.label} ask: waiting for the answer.`:result.timedOut?`${result.label} ask: no answer arrived.`:`${result.label} answer ${result.shown?'shown':'not shown'}.`):`Phone ask: ${result.name||'that person'} is not in the test Rolodex.`;}});}renderControls();}).catch(()=>{});}).catch(()=>{if(!destroyed&&pathwayStatus)pathwayStatus.textContent='Pathway layer unavailable.';});
    Promise.all(images.map(async image=>{await image.decode();if(image.naturalWidth!==1717||image.naturalHeight!==916)throw Error('registered canvas');})).then(()=>{if(!destroyed&&runtimes.get(instance.instanceId)===runtime){runtime.loaded=true;render();}}).catch(()=>{if(!destroyed&&runtimes.get(instance.instanceId)===runtime){runtime.loaded=false;status.textContent='Neural Brain layer unavailable.';render();}});return runtime;
  }
  function makeRuntime(instance){
    if(instance.catalogId===BRAIN_ID)return makeBrainRuntime(instance);
    const stage=node('div',{class:'biggy-pet-sprite',role:'img',tabindex:'0','data-instance-id':instance.instanceId,'aria-description':'Drag to move. Use arrow keys to adjust position; Shift moves faster.',title:'Drag to move object'});stage.hidden=true;document.body.appendChild(stage);
    const runtime={stage,timer:0,frame:0,loaded:false,serial:0,spriteUrl:''};runtimes.set(instance.instanceId,runtime);
    stage.addEventListener('pointerdown',event=>startDrag(instance,runtime,event));stage.addEventListener('pointermove',moveDrag);
    stage.addEventListener('pointerup',event=>{if(drag?.instanceId===instance.instanceId&&drag.id===event.pointerId)endDrag();});
    stage.addEventListener('pointercancel',event=>{if(drag?.instanceId===instance.instanceId&&drag.id===event.pointerId)endDrag(true);});
    stage.addEventListener('lostpointercapture',event=>{if(drag?.instanceId===instance.instanceId&&drag.id===event.pointerId)endDrag(true);});stage.addEventListener('keydown',event=>moveKeys(instance,runtime,event));return runtime;
  }
  function removeRuntime(id){const runtime=runtimes.get(id);stop(runtime);runtime?.pathways?.destroy();runtime?.stage.remove();runtimes.delete(id);}
  async function loadSprite(instance){
    const runtime=runtimes.get(instance.instanceId)||makeRuntime(instance),pet=petFor(instance),serial=++runtime.serial;runtime.loaded=false;runtime.frame=0;stop(runtime);runtime.stage.style.backgroundImage='none';if(!pet){render();return;}
    const img=new Image();img.src=pet.spriteUrl;
    try{await img.decode();if(destroyed||serial!==runtime.serial||!state.instances.includes(instance))return;if(img.naturalWidth!==pet.columns*pet.frameWidth||img.naturalHeight!==pet.rows*pet.frameHeight)throw new Error('grid');runtime.stage.style.backgroundImage=`url("${pet.spriteUrl}")`;runtime.stage.style.backgroundSize=`${pet.columns*100}% ${pet.rows*100}%`;runtime.stage.style.backgroundPosition='0% 0%';runtime.spriteUrl=pet.spriteUrl;runtime.loaded=true;status.textContent='Local objects ready. No voice or AI calls.';}
    catch(_){if(destroyed||serial!==runtime.serial)return;runtime.loaded=false;status.textContent=`${displayLabel(instance)} sprite is unavailable or does not match its manifest.`;}render();
  }
  function syncRuntimes(){const ids=new Set(state.instances.map(item=>item.instanceId));[...runtimes.keys()].filter(id=>!ids.has(id)).forEach(removeRuntime);state.instances.forEach(instance=>{const runtime=runtimes.get(instance.instanceId)||makeRuntime(instance),pet=petFor(instance);if(pet&&!pet.registeredLayers&&runtime.spriteUrl!==pet.spriteUrl){runtime.spriteUrl=pet.spriteUrl;loadSprite(instance);}});}
  function addObject(){const pet=pets.find(item=>item.id===catalogSelect.value);if(!pet)return;if(pet.registeredLayers){const existing=state.instances.find(item=>item.catalogId===BRAIN_ID);if(existing){selectInstance(existing.instanceId);return;}}const instance={instanceId:newId(pet.id),catalogId:pet.id,enabled:true,size:pet.id==='biggy'?256:128,position:null,animation:animationDefault(pet.id),...(pet.registeredLayers?{layers:normalizeLayers(),pathway:normalizePathway()}:{})};state.instances.push(instance);state.catalogId=pet.id;state.selectedInstanceId=instance.instanceId;persist();render();}
  function removeSelected(){const instance=selectedInstance();if(!instance)return;if(drag?.instanceId===instance.instanceId)endDrag(true);state.instances=state.instances.filter(item=>item!==instance);removeRuntime(instance.instanceId);state.selectedInstanceId=state.instances[0]?.instanceId||'';persist();render();}
  function renderControls(){
    if(!panel)return;const isOrb=state.selectedInstanceId===ORB_OBJECT_ID,instance=selectedInstance(),pet=petFor(instance);instanceSelect.replaceChildren(node('option',{value:ORB_OBJECT_ID},'A.R.G.U.S. Orb — always on'));state.instances.forEach(item=>instanceSelect.appendChild(node('option',{value:item.instanceId},`${displayLabel(item)} — ${item.enabled?'on':'off'}`)));instanceSelect.disabled=false;instanceSelect.value=isOrb?ORB_OBJECT_ID:state.selectedInstanceId;
    [toggle,removeButton,range,speed,pause,random,resetPosition].forEach(control=>{control.disabled=!instance;});toggle.textContent=instance?.enabled?'Hide selected':'Show selected';toggle.setAttribute('aria-pressed',String(instance?.enabled===true));
    if(isOrb){range.disabled=false;range.min='60';range.max='140';range.step='5';range.value=String(clampOrbSize(state.orb?.size));output.textContent=`${clampOrbSize(state.orb?.size)}%`;toggle.disabled=true;toggle.textContent='Always on';toggle.setAttribute('aria-pressed','true');removeButton.disabled=true;speed.disabled=true;pause.disabled=true;random.disabled=true;resetPosition.disabled=false;resetPosition.textContent='Center Orb';speedOutput.textContent='STATE DRIVEN';pauseOutput.textContent='—';random.checked=false;}else if(instance){range.min='64';range.max='448';range.step='8';range.value=String(instance.size);output.textContent=`${instance.size}px`;const settings=normalizeAnimation(instance.animation,instance.catalogId);speed.value=String(settings.speed);speedOutput.textContent=`${settings.speed}%`;pause.value=String(settings.pause);pauseOutput.textContent=`${settings.pause}s`;random.checked=settings.random;resetPosition.textContent=pet?.defaultAnchor==='dialog-right'?'Place right of dialog':'Place above Message Biggy';}else{output.textContent='—';speedOutput.textContent='—';pauseOutput.textContent='—';random.checked=false;}
    brainControls.hidden=!pet?.registeredLayers;pathwayControls.hidden=!pet?.registeredLayers;
    if(pet?.registeredLayers){
      if(!pathwayTopic.options.length&&window.BiggyNeuralPathways){const all=window.BiggyNeuralPathways.list(),majors=all.filter(item=>item.hub),fill=(title,items)=>{if(!items.length)return;const group=node('optgroup',{label:`${title} (${items.length})`});items.forEach(item=>group.appendChild(node('option',{value:item.id},item.label)));pathwayTopic.appendChild(group);};fill('Categories',all.filter(item=>item.category));majors.forEach(major=>fill(`${major.label}: clusters and nodes`,all.filter(item=>!item.category&&item.parent===major.id)));}
      const tune=normalizePathway(instance.pathway);instance.pathway=tune;pathwaySpeed.value=String(tune.speed);pathwaySpeedOutput.textContent=`${tune.speed}`;pathwayBright.value=String(tune.brightness);pathwayBrightOutput.textContent=`${tune.brightness}%`;pathwayHold.value=String(tune.hold);pathwayHoldOutput.textContent=`${tune.hold}s`;pathwayRoutes.checked=tune.routes;pathwayBox.checked=tune.box;pathwayRest.checked=tune.rest;pathwayRestCount.value=String(tune.restCount);pathwayRestCountOutput.textContent=`${tune.restCount}`;pathwayRestSpeed.value=String(tune.restSpeed);pathwayRestSpeedOutput.textContent=`${tune.restSpeed}`;pathwayRestCount.disabled=!tune.rest;pathwayRestSpeed.disabled=!tune.rest;pathwayAsks.checked=tune.asks;window.BiggyNeuralAsks?.enabled()!==(tune.asks&&instance.enabled&&instance.layers.pathways!==false)&&window.BiggyNeuralAsks?.setEnabled(tune.asks&&instance.enabled&&instance.layers.pathways!==false);
      const ready=!!runtimes.get(instance.instanceId)?.pathways&&instance.enabled&&instance.layers.pathways!==false;pathwayControls.querySelectorAll('button,select').forEach(control=>{control.disabled=!ready;});
      if(!pathwayStatus.dataset.sticky)pathwayStatus.textContent=ready?'Test only. A lit node is the one you pick; no model or memory is involved.':(instance.enabled?'Turn on Pathways to test.':'Show the Neural Brain to test.');
      [range,speed,pause,random,resetPosition].forEach(control=>{control.disabled=true;});
      output.textContent='Orb registered';speedOutput.textContent='STATIC';pauseOutput.textContent='—';
      brainControls.querySelectorAll('input').forEach(control=>{control.checked=instance.layers[control.dataset.layer];});
    }
    showAllButton.disabled=!state.instances.length;hideAllButton.disabled=!state.instances.length;
  }
  function render(){
    if(!root)return;bindOrb();syncRuntimes();renderControls();const visible=1+state.instances.filter(instance=>instance.enabled&&runtimes.get(instance.instanceId)?.loaded).length;button.classList.toggle('is-active',visible>0);button.setAttribute('aria-label',`Animated object controls: ${visible} visible`);
    runtimes.forEach((runtime,id)=>{const instance=state.instances.find(item=>item.instanceId===id),pet=petFor(instance);runtime.stage.hidden=!instance?.enabled||!runtime.loaded||!pet;runtime.stage.setAttribute('aria-label',instance?displayLabel(instance):'Object');runtime.stage.classList.toggle('is-selected',id===state.selectedInstanceId);if(instance){if(runtime.images)runtime.images.forEach((image,index)=>{image.hidden=!instance.layers[BRAIN_LAYERS[index][0]];});if(runtime.pathways)runtime.pathways.setVisible(instance.layers.pathways!==false);animate(instance,runtime);}});positionAll();artifactVisibility(!document.hidden&&!!brainLayer()&&state.instances.some(item=>item.catalogId===BRAIN_ID&&item.enabled&&runtimes.get(item.instanceId)?.loaded));
  }
  async function refresh(){
    if(loading)return;const serial=++catalogRequest,controller=new AbortController();catalogAbort=controller;const timeout=setTimeout(()=>controller.abort(),5000);loading=true;status.textContent='Loading local objects…';
    try{const response=await fetch('/api/biggy/pets',{cache:'no-store',signal:controller.signal});if(!response.ok)throw new Error('catalog');const payload=await response.json();if(destroyed||serial!==catalogRequest)return;pets=(Array.isArray(payload.pets)?payload.pets:[]).filter(pet=>ID.test(pet.id)&&Number.isInteger(pet.columns)&&pet.columns>=1&&pet.columns<=32&&Number.isInteger(pet.rows)&&pet.rows>=1&&pet.rows<=11&&Number.isInteger(pet.idleFrames)&&pet.idleFrames>=1&&pet.idleFrames<=pet.columns&&[pet.frameWidth,pet.frameHeight].every(n=>Number.isInteger(n)&&n>=1&&n<=2048)&&Array.isArray(pet.frameDurations)&&pet.frameDurations.length===pet.idleFrames&&pet.frameDurations.every(n=>Number.isInteger(n)&&n>=40&&n<=10000)&&new RegExp(`^/api/biggy/pets/${pet.id}/sprite\\?v=[a-f0-9]+$`).test(pet.spriteUrl));pets.push(brainPet);catalogSelect.replaceChildren();pets.forEach(pet=>catalogSelect.appendChild(node('option',{value:pet.id},pet.displayName)));if(!pets.length)catalogSelect.appendChild(node('option',{},'No compatible objects'));if(!pets.some(pet=>pet.id===state.catalogId))state.catalogId=pets[0]?.id||'';catalogSelect.value=state.catalogId;catalogSelect.disabled=!pets.length;addButton.disabled=!pets.length;runtimes.forEach(runtime=>{runtime.spriteUrl='';});syncRuntimes();status.textContent=pets.length?'Local objects ready. No voice or AI calls.':'Add a compatible local object, then refresh.';persist();render();}
    catch(_){if(destroyed||serial!==catalogRequest)return;pets=[brainPet];catalogSelect.replaceChildren(node('option',{value:BRAIN_ID},brainPet.displayName));catalogSelect.disabled=false;addButton.disabled=false;state.catalogId=BRAIN_ID;catalogSelect.value=BRAIN_ID;runtimes.forEach((runtime,id)=>{if(!runtime.images){stop(runtime);runtime.loaded=false;}});status.textContent='Local catalog unavailable. Registered Neural Brain is available.';render();}
    finally{clearTimeout(timeout);if(serial===catalogRequest){loading=false;if(!destroyed)render();}}
  }
  function setOpen(open){panel.hidden=!open;button.setAttribute('aria-expanded',String(open));positionAll();if(open)(instanceSelect.disabled?catalogSelect:instanceSelect).focus();}
  function outside(event){if(root&&!root.contains(event.target)&&!panel.contains(event.target))setOpen(false);}
  function keydown(event){if(event.key==='Escape'&&panel&&!panel.hidden){setOpen(false);button.focus();}}
  function mount(deck){
    const rail=document.getElementById('biggyCategoryRail');if(!deck||!rail)return;if(root){if(root.parentElement!==rail)rail.appendChild(root);bindOrb();render();return;}destroyed=false;root=node('div',{id:'biggyPets',class:'biggy-pets'});button=node('button',{type:'button',class:'biggy-pets-button','aria-expanded':'false','aria-controls':'biggyPetPanel'},'ANI');panel=node('section',{id:'biggyPetPanel',class:'biggy-pet-panel biggy-pets','aria-label':'Animated object controls'});panel.hidden=true;
    catalogSelect=node('select',{id:'biggyPetCatalogSelect','aria-label':'Available object'});addButton=node('button',{type:'button'},'Add object');const addRow=node('div',{class:'biggy-pet-actions'});addRow.append(catalogSelect,addButton);
    instanceSelect=node('select',{id:'biggyPetInstanceSelect','aria-label':'On-screen object'});const actions=node('div',{class:'biggy-pet-actions'});toggle=node('button',{type:'button','aria-pressed':'false'},'Show selected');removeButton=node('button',{type:'button'},'Remove selected');actions.append(toggle,removeButton);
    const allActions=node('div',{class:'biggy-pet-actions'});showAllButton=node('button',{type:'button'},'Show all');hideAllButton=node('button',{type:'button'},'Hide all');allActions.append(showAllButton,hideAllButton);const reload=node('button',{type:'button',class:'biggy-pet-reset','aria-label':'Refresh local objects'},'Refresh local objects');resetPosition=node('button',{type:'button',class:'biggy-pet-reset'},'Place above Message Biggy');
    range=node('input',{id:'biggyPetSize',type:'range',min:'64',max:'448',step:'8','aria-label':'Object size'});output=node('output',{for:'biggyPetSize'});speed=node('input',{id:'biggyPetSpeed',type:'range',min:'25',max:'150',step:'5','aria-label':'Animation speed'});speedOutput=node('output',{for:'biggyPetSpeed'});pause=node('input',{id:'biggyPetPause',type:'range',min:'0',max:'20',step:'1','aria-label':'Pause between animations'});pauseOutput=node('output',{for:'biggyPetPause'});random=node('input',{id:'biggyPetRandom',type:'checkbox'});const randomLabel=node('label',{for:'biggyPetRandom',class:'biggy-pet-random'});randomLabel.append(random,document.createTextNode(' Random timing'));status=node('p',{role:'status'});
    brainControls=node('div',{'aria-label':'Neural Brain layers'});brainControls.hidden=true;
    BRAIN_LAYERS.forEach(([key,label])=>{const input=node('input',{type:'checkbox','data-layer':key,'aria-label':label});const row=node('label');row.append(input,document.createTextNode(` ${label}`));brainControls.appendChild(row);input.addEventListener('change',()=>{const instance=selectedInstance();if(instance?.catalogId!==BRAIN_ID)return;instance.layers[key]=input.checked;persist();render();});});
    {const input=node('input',{type:'checkbox','data-layer':'pathways','aria-label':'Pathways'});const row=node('label');row.append(input,document.createTextNode(' Pathways'));brainControls.appendChild(row);input.addEventListener('change',()=>{const instance=selectedInstance();if(instance?.catalogId!==BRAIN_ID)return;instance.layers.pathways=input.checked;persist();render();});}
    pathwayControls=node('div',{'aria-label':'Neural pathway test'});pathwayControls.hidden=true;
    {
      const brainInstance=()=>state.instances.find(item=>item.catalogId===BRAIN_ID);
      const layer=()=>{const instance=brainInstance();return instance?.enabled?runtimes.get(instance.instanceId)?.pathways:null;};
      const say=text=>{pathwayStatus.dataset.sticky='1';pathwayStatus.textContent=text;};
      const fire=(id,options)=>{if(id==='tasks'){artifactsClient?.lifecycle('restore');artifactsClient?.query().catch(()=>{});return;}const engine=layer(),item=window.BiggyNeuralPathways?.list().find(entry=>entry.id===id);if(!engine||!engine.activate(id,options)){say('Pathway layer is not ready.');return;}say(`${options?.wait?`Thinking ${options.wait}s, then lighting`:'Lighting'} ${item?.label||id}.`);};
      pathwayTopic=node('select',{id:'biggyBrainTopic','aria-label':'Pathway topic'});
      const lightButton=node('button',{type:'button'},'Light'),randomButton=node('button',{type:'button'},'Random'),thinkButton=node('button',{type:'button'},'Think 3s + light'),clearButton=node('button',{type:'button'},'Clear'),tripButton=node('button',{type:'button',class:'biggy-pet-reset'},'Trip chain (sample)');
      const rowA=node('div',{class:'biggy-pet-actions'}),rowB=node('div',{class:'biggy-pet-actions'});rowA.append(lightButton,randomButton);rowB.append(thinkButton,clearButton);
      aniButtons={light:lightButton,random:randomButton,think:thinkButton,clear:clearButton,trip:tripButton};
      pathwaySpeed=node('input',{id:'biggyBrainSpeed',type:'range',min:'150',max:'1500',step:'10','aria-label':'Pulse speed'});pathwaySpeedOutput=node('output',{for:'biggyBrainSpeed'});
      pathwayBright=node('input',{id:'biggyBrainBright',type:'range',min:'30',max:'200',step:'5','aria-label':'Pulse brightness'});pathwayBrightOutput=node('output',{for:'biggyBrainBright'});
      pathwayHold=node('input',{id:'biggyBrainHold',type:'range',min:'0.5',max:'15',step:'0.5','aria-label':'Seconds the node stays lit'});pathwayHoldOutput=node('output',{for:'biggyBrainHold'});
      pathwayRoutes=node('input',{id:'biggyBrainRoutes',type:'checkbox'});const routesLabel=node('label',{for:'biggyBrainRoutes',class:'biggy-pet-random'});routesLabel.append(pathwayRoutes,document.createTextNode(' Show traced routes'));
      pathwayBox=node('input',{id:'biggyBrainBox',type:'checkbox'});const boxLabel=node('label',{for:'biggyBrainBox',class:'biggy-pet-random'});boxLabel.append(pathwayBox,document.createTextNode(' Answer box'));
      pathwayRest=node('input',{id:'biggyBrainRest',type:'checkbox'});const restLabel=node('label',{for:'biggyBrainRest',class:'biggy-pet-random'});restLabel.append(pathwayRest,document.createTextNode(' Rest activity'));
      pathwayRestCount=node('input',{id:'biggyBrainRestCount',type:'range',min:'1',max:'18',step:'1','aria-label':'Number of rest traces'});pathwayRestCountOutput=node('output',{for:'biggyBrainRestCount'});
      pathwayRestSpeed=node('input',{id:'biggyBrainRestSpeed',type:'range',min:'20',max:'400',step:'5','aria-label':'Rest trace speed'});pathwayRestSpeedOutput=node('output',{for:'biggyBrainRestSpeed'});
      pathwayAsks=node('input',{id:'biggyBrainAsks',type:'checkbox'});const asksLabel=node('label',{for:'biggyBrainAsks',class:'biggy-pet-random'});asksLabel.append(pathwayAsks,document.createTextNode(' Answer wiring'));
      pathwayStatus=node('p',{role:'status'});
      pathwayControls.append(node('label',{for:'biggyBrainTopic'},'PATHWAY TEST'),pathwayTopic,rowA,rowB,tripButton,node('label',{for:'biggyBrainSpeed'},'PULSE SPEED'),pathwaySpeed,pathwaySpeedOutput,node('label',{for:'biggyBrainBright'},'PULSE BRIGHTNESS'),pathwayBright,pathwayBrightOutput,node('label',{for:'biggyBrainHold'},'NODE STAYS LIT'),pathwayHold,pathwayHoldOutput,routesLabel,boxLabel,restLabel,node('label',{for:'biggyBrainRestCount'},'REST TRACES'),pathwayRestCount,pathwayRestCountOutput,node('label',{for:'biggyBrainRestSpeed'},'REST SPEED'),pathwayRestSpeed,pathwayRestSpeedOutput,asksLabel,pathwayStatus);
      lightButton.addEventListener('click',()=>fire(pathwayTopic.value));
      randomButton.addEventListener('click',()=>{const all=window.BiggyNeuralPathways?.list()||[];if(!all.length)return;const pick=all[Math.floor(Math.random()*all.length)];pathwayTopic.value=pick.id;fire(pick.id);});
      thinkButton.addEventListener('click',()=>fire(pathwayTopic.value,{wait:3}));
      clearButton.addEventListener('click',()=>{layer()?.deactivate();say('Cleared.');});
      tripButton.addEventListener('click',()=>{const engine=layer();if(!engine||!engine.activate('routing',{wait:1.5,sticky:true,title:'Trip',note:'Map routing → Fuel · Meals · Lodging',text:'Sample: 193 miles, about 3 h 10 min. Fuel at the halfway point, lunch near the stadium, one night nearby.',also:['fuel','meals','lodging']})){say('Pathway layer is not ready.');return;}say('Sample trip chain. Clear or HOME removes it.');});
      const tune=()=>{const instance=brainInstance();if(!instance)return;instance.pathway=normalizePathway({speed:pathwaySpeed.value,brightness:pathwayBright.value,hold:pathwayHold.value,box:pathwayBox.checked,routes:pathwayRoutes.checked,rest:pathwayRest.checked,restCount:pathwayRestCount.value,restSpeed:pathwayRestSpeed.value,asks:pathwayAsks.checked});persist();layer()?.showRoutes(instance.pathway.routes);layer()?.refresh();renderControls();};
      [pathwaySpeed,pathwayBright,pathwayHold,pathwayRestCount,pathwayRestSpeed].forEach(control=>control.addEventListener('input',tune));[pathwayRoutes,pathwayBox,pathwayRest,pathwayAsks].forEach(control=>control.addEventListener('change',tune));
    }
    panel.append(node('label' ,{for:'biggyPetCatalogSelect'},'ADD OBJECT'),addRow,node('label',{for:'biggyPetInstanceSelect'},'ON-SCREEN OBJECTS'),instanceSelect,actions,allActions,brainControls,pathwayControls,node('label',{for:'biggyPetSize'},'SELECTED SIZE'),range,output,resetPosition,node('label',{for:'biggyPetSpeed'},'ANIMATION SPEED'),speed,speedOutput,node('label',{for:'biggyPetPause'},'PAUSE BETWEEN ANIMATIONS'),pause,pauseOutput,randomLabel,node('p',{},'Each object keeps its own size, position, visibility and timing. Drag or use arrow keys to place the selected object.'),reload,status);
    root.append(button);rail.appendChild(root);document.body.appendChild(panel);button.addEventListener('click',()=>setOpen(panel.hidden));catalogSelect.addEventListener('change',()=>{state.catalogId=catalogSelect.value;persist();});addButton.addEventListener('click',addObject);instanceSelect.addEventListener('change',()=>selectInstance(instanceSelect.value));toggle.addEventListener('click',()=>{const instance=selectedInstance();if(!instance)return;instance.enabled=!instance.enabled;persist();render();});removeButton.addEventListener('click',removeSelected);showAllButton.addEventListener('click',()=>{state.instances.forEach(item=>{item.enabled=true;});persist();render();});hideAllButton.addEventListener('click',()=>{state.instances.forEach(item=>{item.enabled=false;});persist();render();});reload.addEventListener('click',refresh);resetPosition.addEventListener('click',()=>{if(state.selectedInstanceId===ORB_OBJECT_ID){state.orb.position=null;persist();positionAll();return;}const instance=selectedInstance();if(!instance)return;instance.position=null;persist();positionAll();});range.addEventListener('input',()=>{if(state.selectedInstanceId===ORB_OBJECT_ID){state.orb.size=clampOrbSize(range.value);persist();render();return;}const instance=selectedInstance();if(!instance)return;instance.size=clampSize(range.value);persist();render();});const updateAnimation=()=>{const instance=selectedInstance();if(!instance)return;instance.animation={speed:Number(speed.value),pause:Number(pause.value),random:random.checked};persist();render();};speed.addEventListener('input',updateAnimation);pause.addEventListener('input',updateAnimation);random.addEventListener('change',updateAnimation);
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',keydown);document.addEventListener('visibilitychange',render);window.addEventListener('pointermove',moveOrb);window.addEventListener('pointerup',finishOrb);window.addEventListener('pointercancel',cancelOrb);window.addEventListener('resize',positionAll);reduced.addEventListener('change',render);observer=new ResizeObserver(positionAll);observer.observe(deck);const dock=document.getElementById('biggyArgusReactor');if(dock){observer.observe(dock);orbGeometryObserver=new MutationObserver(()=>runtimes.forEach(runtime=>{if(runtime.images)positionBrain(runtime);}));orbGeometryObserver.observe(dock,{attributes:true,attributeFilter:['style']});}const lane=document.getElementById('biggyArgusConversationLane');if(lane)observer.observe(lane);visibilityObserver=new MutationObserver(()=>{if(!document.getElementById('mainChat')?.classList.contains('biggy-pa-rail-open'))setOpen(false);positionAll();});const main=document.getElementById('mainChat');if(main)visibilityObserver.observe(main,{attributes:true,attributeFilter:['class']});bindOrb();refresh();
  }
  function unmount(){artifactsReady=false;artifactsClient?.lifecycle('teardown');artifactsClient=null;endDrag(true);if(orbDrag)endOrb({pointerId:orbDrag.id},true);if(boundOrb){boundOrb.removeEventListener('pointerdown',orbPointerDown);delete boundOrb.dataset.objectManagerBound;}boundOrb=null;orbPointerDown=null;orbDrag=null;destroyed=true;catalogRequest+=1;catalogAbort?.abort();loading=false;runtimes.forEach(runtime=>{stop(runtime);runtime.pathways?.destroy();runtime.stage.remove();});runtimes.clear();window.BiggyNeuralAsks?.setEnabled(false);observer?.disconnect();visibilityObserver?.disconnect();orbGeometryObserver?.disconnect();document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',keydown);document.removeEventListener('visibilitychange',render);window.removeEventListener('pointermove',moveOrb);window.removeEventListener('pointerup',finishOrb);window.removeEventListener('pointercancel',cancelOrb);window.removeEventListener('resize',positionAll);reduced.removeEventListener('change',render);root?.remove();panel?.remove();root=null;}
  const brainLayer=()=>{const instance=state.instances.find(item=>item.catalogId===BRAIN_ID);return instance?.enabled&&instance.layers.pathways!==false?runtimes.get(instance.instanceId)?.pathways:null;};
  window.BiggyNeuralBrain={
    pathways:()=>window.BiggyNeuralPathways?.list()||[],
    activate:(id,options)=>brainLayer()?.activate(id,options)===true,
    thinking:on=>brainLayer()?.thinking(on)===true,
    deactivate:()=>{brainLayer()?.deactivate();},
    anchor:id=>brainLayer()?.anchor(id)||null,
    stats:()=>brainLayer()?.stats()||null
  };
  // 2026-11-27 (Rick: ANI training): Biggy runs ANI's own controls by name. Each action presses the same control Rick
  // would and is answered only from what ANI then shows; nothing here bypasses the panel's own handlers.
  const aniWait=ms=>new Promise(done=>setTimeout(done,ms));
  const until=async(test,ms=4000)=>{const end=Date.now()+ms;while(Date.now()<end&&!test())await aniWait(80);return test();};
  const norm=value=>String(value||'').toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
  const findPet=name=>{const n=norm(name);if(!n)return null;return pets.find(pet=>norm(pet.displayName)===n||norm(pet.id)===n)||pets.find(pet=>norm(pet.displayName).includes(n)||n.includes(norm(pet.displayName)));};
  const shownOnScreen=instance=>{const runtime=instance&&runtimes.get(instance.instanceId);return !!runtime&&instance.enabled&&runtime.loaded&&!runtime.stage.hidden;};
  const ofPet=pet=>state.instances.filter(item=>item.catalogId===pet.id);
  const findTopic=name=>{const all=window.BiggyNeuralPathways?.list()||[],n=norm(name);if(!n)return null;return all.find(item=>norm(item.label)===n||norm(item.id)===n)||all.find(item=>item.category&&(norm(item.label).includes(n)||n.includes(norm(item.label))))||all.find(item=>norm(item.label).includes(n));};
  const brainUp=()=>{const instance=state.instances.find(item=>item.catalogId===BRAIN_ID);return shownOnScreen(instance)&&instance.layers.pathways!==false&&!!runtimes.get(instance.instanceId)?.pathways?instance:null;};
  async function control(name,args={}){
    if(!panel)return{ok:false,error:'ANI is not on this screen'};
    if(!pets.length||loading){await refresh();await until(()=>!loading,5000);}
    const names=()=>pets.map(pet=>pet.displayName).join(', ');
    if(name==='list')return{ok:true,say:`Objects ANI can load: ${names()}. On screen: ${state.instances.filter(shownOnScreen).map(displayLabel).join(', ')||'only the Orb'}.`};
    if(name==='add'||name==='remove'||name==='show'||name==='hide'){
      if((name==='show'||name==='hide')&&norm(args.object)==='all'){
        (name==='show'?showAllButton:hideAllButton).click();
        const want=name==='show';return await until(()=>state.instances.every(item=>shownOnScreen(item)===want),5000)?{ok:true,object:'all'}:{ok:false,error:'not every object changed'};
      }
      const pet=findPet(args.object);if(!pet)return{ok:false,error:`there is no object called ${args.object||'that'}; ANI can load ${names()}`};
      if(name==='add'){
        catalogSelect.value=pet.id;catalogSelect.dispatchEvent(new Event('change'));
        const had=ofPet(pet).length;if(!(pet.registeredLayers&&had))addButton.click();
        const instance=ofPet(pet).at(-1);if(instance){selectInstance(instance.instanceId);if(!instance.enabled)toggle.click();}
        return await until(()=>shownOnScreen(ofPet(pet).at(-1)),8000)?{ok:true,object:pet.displayName}:{ok:false,error:`${pet.displayName} did not appear`};
      }
      const items=ofPet(pet);if(!items.length)return name==='add'?{ok:false}:{ok:true,object:pet.displayName,note:'not on screen'};
      for(const instance of items){
        selectInstance(instance.instanceId);
        if(name==='remove')removeButton.click();
        else if(instance.enabled!==(name==='show'))toggle.click();
      }
      const done=name==='remove'?()=>!ofPet(pet).length&&items.every(item=>!runtimes.has(item.instanceId)):()=>ofPet(pet).every(item=>shownOnScreen(item)===(name==='show'));
      return await until(done,6000)?{ok:true,object:pet.displayName}:{ok:false,error:`${pet.displayName} did not ${name==='remove'?'unload':'change'}`};
    }
    if(name==='layer'){
      const instance=state.instances.find(item=>item.catalogId===BRAIN_ID);if(!instance)return{ok:false,error:'the Neural Brain is not loaded'};
      const key={brain:'brain',node_tags:'tags',tags:'tags',rotation_arrows:'arrows',arrows:'arrows',pathways:'pathways'}[args.layer];if(!key)return{ok:false,error:'there is no such Neural Brain layer'};
      selectInstance(instance.instanceId);const box=brainControls.querySelector(`input[data-layer="${key}"]`);if(!box)return{ok:false,error:'that layer control is not showing'};
      const on=args.on===true;if(box.checked!==on){box.checked=on;box.dispatchEvent(new Event('change'));}
      return await until(()=>instance.layers[key]===on,3000)?{ok:true,layer:key,on}:{ok:false,error:'the layer did not change'};
    }
    if(['light','think','random','clear','trip'].includes(name)){
      const brain=brainUp();if(!brain)return{ok:false,error:'the Neural Brain must be showing with Pathways on'};
      selectInstance(brain.instanceId);await until(()=>!aniButtons.light?.disabled,3000);
      let label='';
      if(name==='light'||name==='think'){const topic=findTopic(args.topic);if(!topic)return{ok:false,error:`the brain has no node called ${args.topic||'that'}`};pathwayTopic.value=topic.id;label=topic.label;}
      delete pathwayStatus.dataset.sticky;pathwayStatus.textContent='';aniButtons[name].click();
      const expect={light:/^Lighting /,think:/^Thinking /,random:/^Lighting /,clear:/^Cleared\./,trip:/^Sample trip chain/}[name];
      const ok=await until(()=>expect.test(pathwayStatus.textContent),3000);
      if(name==='random')label=(pathwayStatus.textContent.match(/^Lighting (.*)\.$/)||[])[1]||'';
      return ok?{ok:true,topic:label}:{ok:false,error:pathwayStatus.textContent||'the pathway did not light'};
    }
    return{ok:false,error:'not an ANI control'};
  }
  // 2026-11-27: open/close for voice (ANI at the foot of the right rail); control for Biggy's ani_control tool.
  window.BiggyPets={mount,unmount,setOpen:open=>{if(panel)setOpen(open===true);},shown:()=>!!panel&&!panel.hidden,control};
})();

/* Original BiggyCalc presentation. Integrator supplies the existing Biggy pane shell. */
(function(){'use strict';

const make=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
const KEYS=[
 [['Cond Size','Cond Type'],['#THW #THHW',''],['#XHH #XHHW',''],['#THHN #THWN',''],['VD%','1/x']],
 [['HP motor','Starter'],['DEFuse','SEFuse'],['Inverse Time','InsTrip'],['O-Load','M-Type'],['Length','Wire Res']],
 [['HPth','Eff%'],['kilo-','milli-'],['Ground','EqGrnd'],['Par Size','D/R Size'],['Wire Size','125%']],
 [['Watts','PF%'],['VA','R'],['Volts','Vdc'],['Amps','Idc'],['Clear','√X']],
 [['Set',''],['7','75°'],['8','Ind/Sync/DC'],['9','90°'],['÷','Prefs']],
 [['Store','Par Res'],['4','Cu/Al'],['5','Free Air'],['6','60°'],['×','Clear All']],
 [['Rcl','M-R/C'],['1','1Ø'],['2','Amb°'],['3','3Ø'],['−','+/−']],
 [['%','X²'],['0','M+'],['•','kWh → BTU'],['=','BTU → kWh'],['+','π']]
];
const MODES={power:['Power',['volts','amps','va','watts','hp','pf','eff']],dc:['DC / Resistance',['vdc','idc','ohms']],wire:['Wire / Drop',['amps','volts','length','vd','ambient','conductors','parallel']],conduit:['Conduit',[]],motor:['Motor',['motor','volts','amps']],ground:['Ground',['ocpd']]};
function mount(root,{sessionId=()=>'',ownerId=()=>'',storage=null,subscribeSessionChange=null}={}){
 const E=window.BiggyCalcEngine;if(window.BiggyCalcElectrical)E.registerTables(window.BiggyCalcElectrical);
 if(!root||!E)throw Error('PhaseWorks is unavailable.');let disposed=false,mode='power',state=E.initial(),unsubscribe=null;
 const paneId=crypto.randomUUID();let revision=0,lastFresh=-1,pendingInput=false;const operations=new Set();
 const scope=()=>[String(ownerId()||''),String(sessionId()||'')],started=scope();
 const storageKey=started.every(Boolean)?'biggycalc:v1:'+started.map(encodeURIComponent).join(':'):null;
 const store=storage||null;let notice='';
 try{const raw=storageKey&&store?.getItem(storageKey+':resume');if(raw)state=E.restore(raw);}catch(_){notice='Saved state could not be restored. A fresh calculation is ready.';}
 const container=make('section',undefined,'biggycalc');container.tabIndex=0;container.setAttribute('aria-label','PhaseWorks electrical engineering calculator');
 const tools=make('div',undefined,'biggycalc-tools');const title=make('h2','PhaseWorks'),sub=make('span','Electrical Engineering Calculator','biggycalc-muted');
 const save=button('Save'),restore=button('Restore'),exportButton=button('Export'),reset=button('Clear calculation');const fileTools=make('div',undefined,'biggycalc-file-tools');fileTools.append(save,restore,exportButton,reset);tools.append(title,sub,fileTools);
 const layout=make('div',undefined,'biggycalc-layout'),calculator=make('section',undefined,'biggycalc-calculator'),display=make('div',undefined,'biggycalc-display');
 display.setAttribute('role','status');display.setAttribute('aria-live','polite');display.setAttribute('aria-atomic','true');
 const label=make('div',undefined,'biggycalc-display-label'),numeric=make('div',undefined,'biggycalc-number'),ann=make('div',undefined,'biggycalc-annunciators'),detail=make('p',undefined,'biggycalc-detail');display.append(label,numeric,detail,ann);
 const keys=make('div',undefined,'biggycalc-keys');keys.setAttribute('aria-label','Calculator keypad');const keyButtons=[];
 KEYS.flat().forEach(([primary,secondary])=>{const b=button('');b.className='biggycalc-key';b.dataset.key=primary;b.setAttribute('aria-label',primary+(secondary?', secondary '+secondary:''));if(/^\d$/.test(primary)||primary==='•')b.classList.add('biggycalc-digit');if(primary==='Set')b.classList.add('biggycalc-set');if(primary==='Par Size')b.title='Parallel ampacity sizing only; voltage drop and maximum length remain single-path calculations.';if(primary==='0')b.title='Set+0 adds directly to memory as an original PhaseWorks convenience; Store+0 follows the supplied manual.';const p=make('span',primary),small=make('small',secondary||'\u00a0');b.append(small,p);b.addEventListener('click',()=>dispatch({type:'KEY',key:primary}));keys.append(b);keyButtons.push(b);});
 const keyTools=make('div',undefined,'biggycalc-key-tools');const back=button('⌫ Backspace'),clearAll=button('Reset all entries'),help=make('small','Keyboard works while this calculator is focused.','biggycalc-muted');keyTools.append(back,clearAll,help);back.addEventListener('click',()=>dispatch({type:'KEY',key:'Backspace'}));clearAll.addEventListener('click',()=>dispatch({type:'RESET',kind:'all'}));const displayShell=make('div',undefined,'biggycalc-display-shell');displayShell.append(display);calculator.append(displayShell,keys,keyTools);
 const workspace=make('section',undefined,'biggycalc-workspace'),tabs=make('div',undefined,'biggycalc-tabs');tabs.setAttribute('aria-label','Calculation categories');const content=make('div',undefined,'biggycalc-mode');
 for(const[id,[name]]of Object.entries(MODES)){const b=button(name);b.dataset.mode=id;b.addEventListener('click',()=>{mode=id;revision++;pendingInput=false;drawMode();});tabs.append(b);}
 const settings=make('details',undefined,'biggycalc-settings');settings.append(make('summary','Settings & conversions'));const settingGrid=make('div',undefined,'biggycalc-setting-grid');
 function selectSetting(key,title,options){const shortTitle={edition:'Edition',lengthUnit:'Length',temperatureUnit:'Temp units',motorType:'Motor'}[key]||title;const l=make('label',shortTitle),select=make('select');select.dataset.setting=key;select.setAttribute('aria-label',title);for(const[value,text]of options){const o=make('option',text);o.value=String(value);select.append(o);}select.addEventListener('change',()=>dispatch({type:'SETTING',key,value:typeof E.DEFAULTS[key]==='number'?Number(select.value):typeof E.DEFAULTS[key]==='boolean'?select.value==='true':select.value}));l.append(select);settingGrid.append(l);}
 selectSetting('phase','Phase',[[1,'Single phase'],[3,'Three phase']]);selectSetting('material','Conductor', [['Cu','Copper'],['Al','Aluminum']]);selectSetting('temperature','Rating',[[60,'60°C'],[75,'75°C'],[90,'90°C']]);selectSetting('edition','Code edition',E.YEARS.map(y=>[y,String(y)]));selectSetting('lengthUnit','Length convention',[['ft','Feet'],['m','Meters']]);selectSetting('temperatureUnit','Temperature convention',[['C','Celsius'],['F','Fahrenheit']]);selectSetting('motorType','Motor type',[['induction','Induction'],['synchronous','Synchronous'],['dc','DC']]);selectSetting('freeAir','Installation',[[false,'Raceway / cable'],[true,'Free air']]);settings.append(settingGrid);
 const conversion=make('div',undefined,'biggycalc-conversion'),conversionLabel=make('label','Convert display'),pairs=make('select');pairs.setAttribute('aria-label','Conversion');for(const pair of ['ft:m','m:ft','C:F','F:C','hp:W','W:hp','kWh:BTU','BTU:kWh']){const o=make('option',pair.replace(':',' → '));o.value=pair;pairs.append(o);}const convert=button('Convert');conversionLabel.append(pairs);convert.addEventListener('click',()=>{const[from,to]=pairs.value.split(':');dispatch({type:'CONVERT',from,to});});conversion.append(conversionLabel,convert);settings.append(conversion);
 const history=make('details',undefined,'biggycalc-history');history.append(make('summary','Calculation history'));const historyList=make('ol');history.append(historyList);
 const status=make('p',undefined,'biggycalc-status');status.setAttribute('role','status');status.setAttribute('aria-live','polite');const reference=make('details',undefined,'biggycalc-reference');reference.append(make('summary','About & reference details'),make('p','Original PhaseWorks code. Reference tables for the selected 1996–2023 edition were recovered statically from the supplied Android calculator 10.5.5 (build 46) and checked against its bundled examples. Original-app runtime equivalence and independent electrical-code compliance have not been established. The reviewed table-selection paths are available; complete historical edition behavior and cross-edition state equivalence remain unverified. Changing editions resets conduit selection to a fresh edition state.'),make('p','Energy conversion preserves the source-app legacy factor: 0.0002928 kWh per BTU. Formula results use 746 watts per horsepower. Saved calculations are local to this browser and owner conversation. Set+0 is an original direct-memory convenience, not a verified native source-app key sequence. Parallel sets apply only to ampacity sizing, not voltage-drop or parallel resistance calculations.'),make('p','Source calculation-core SHA-256: '+(window.BiggyCalcElectrical?.data.input_sha256||'Unavailable')));const codeReferences=make('details',undefined,'biggycalc-code-references');codeReferences.append(make('summary','Code References'));const codeBody=make('div',undefined,'biggycalc-code-body');codeReferences.append(codeBody);const displayMenus=make('aside',undefined,'biggycalc-options-rail');displayMenus.setAttribute('aria-label','Calculator information and settings');const disclosures=[settings,history,reference,codeReferences];for(const [i,node]of disclosures.entries()){const summary=node.querySelector('summary'),full=summary.textContent;summary.textContent=['Settings','History','About','Code References'][i];summary.setAttribute('aria-label',full);summary.title=full;}displayMenus.append(...disclosures);const editor=make('div',undefined,'biggycalc-editor');editor.append(tabs,content);workspace.append(editor,displayMenus);layout.append(calculator,workspace);container.append(tools,layout,status);root.replaceChildren(container);
 function syncRailWidth(){if(disposed)return;const boxes=[...tabs.children].map(n=>n.getBoundingClientRect()),origin=tabs.getBoundingClientRect();if(!origin.width)return;const oneRow=boxes.every(b=>Math.abs(b.top-boxes[0].top)<1),width=oneRow?Math.max(...boxes.map(b=>b.right))-origin.left:origin.width;container.style.setProperty('--biggycalc-rail-width',width+'px');container.style.setProperty('--biggycalc-header-width',(calculator.getBoundingClientRect().width+20+width)+'px');}
 const railObserver=typeof ResizeObserver==='function'?new ResizeObserver(syncRailWidth):null;railObserver?.observe(tabs);railObserver?.observe(calculator);window.addEventListener('resize',syncRailWidth);syncRailWidth();
 function menuKey(event){if(event.key==='Escape'){const open=disclosures.find(node=>node.open);if(open){event.preventDefault();event.stopPropagation();open.open=false;open.querySelector('summary').focus();}}}
 container.addEventListener('keydown',menuKey,true);
 function button(text){const b=make('button',text);b.type='button';return b;}
 function validScope(){const now=scope();if(now[0]!==started[0]||now[1]!==started[1]){notice='Conversation changed. Reopen PhaseWorks for this conversation.';container.querySelectorAll('button,input,select').forEach(n=>n.disabled=true);status.textContent=notice;return false;}return !disposed;}
 function persist(){if(!storageKey||!store)return;try{store.setItem(storageKey+':resume',E.serialize(state));}catch(_){notice='Browser storage is unavailable. The current calculation still works.';}}
 function dispatch(action){if(!validScope())return;const openSettings=action.type==='KEY'&&action.key==='÷'&&state.secondary;state=E.reduce(state,action);revision++;lastFresh=!state.error&&action.type==='CALCULATE'?revision:-1;notice='';persist();draw();if(openSettings)settings.open=true;}
 function fieldRow(field){const spec=E.SPECS[field],row=make('div',undefined,'biggycalc-field'),l=make('label',spec[1]+' ('+(field==='length'?state.settings.lengthUnit:field==='ambient'?'°'+state.settings.temperatureUnit:spec[0])+')'),input=make('input');input.type='text';input.inputMode='decimal';input.autocomplete='off';input.setAttribute('aria-label',spec[1]);input.dataset.field=field;const reg=state.registers[field];input.value=reg?String(field==='length'&&state.settings.lengthUnit==='m'?reg.value*.3048:field==='ambient'&&state.settings.temperatureUnit==='F'?reg.value*9/5+32:reg.value):'';input.addEventListener('input',()=>{pendingInput=true;});l.append(input);const enter=button('Enter'),solve=button('Solve');enter.setAttribute('aria-label','Enter '+spec[1]);solve.setAttribute('aria-label','Solve '+spec[1]);const origin=make('small',reg?.origin||'','biggycalc-muted');
 const commit=()=>dispatch({type:'ENTER',field,value:input.value});enter.addEventListener('click',commit);input.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();commit();}});solve.addEventListener('click',()=>dispatch({type:'CALCULATE',field}));if(['ambient','conductors','parallel','motor','ocpd'].includes(field))solve.hidden=true;row.append(l,enter,solve,origin);return row;}
 function drawCodeReferences(){
 const provider=window.BiggyCalcElectrical?.dataForEdition(state.settings.edition),citations=provider?.citations||{};codeBody.replaceChildren();
 codeBody.append(make('p','Selected edition: '+state.settings.edition+' · Current result: '+(state.error?'No valid result for the failed operation':state.display.label)));
 if(!state.error&&state.display.detail)codeBody.append(make('p','Result detail: '+state.display.detail.split(' · '+state.settings.edition+' app-reference data')[0]));
 if(state.error)codeBody.append(make('p','Current operation failed: '+state.error));
 const label=state.display.label;
 const key=/^(Wire size|Corrected ampacity|Ampacity reference|Derated wire size)$/.test(label)?(state.settings.freeAir?'wire_freeair':'wire_raceway'):/^(Conductor adjustment|Derating reference|Derated input current)$/.test(label)?'derating':/^(Copper grounding electrode|Aluminum grounding electrode|Grounding reference)$/.test(label)?'grounding_electrode':/^(Copper equipment grounding|Aluminum equipment grounding|Equipment grounding reference)$/.test(label)?'equipment_ground':/^(Motor protective current|Protection reference)$/.test(label)?'protection':null;
 const active=make('div',undefined,'biggycalc-active-code-reference');
 if(!state.error&&state.display.origin==='calculated'&&key&&citations[key]){
 active.append(make('p','Observed source-app citation for this result: '+citations[key]));
 if(state.settings.edition===2023&&['wire_raceway','wire_freeair'].includes(key)){const link=make('a','2023 reference location confirmed: Table '+(key==='wire_raceway'?'310.16 (raceway, cable, or earth)':'310.17 (single insulated conductors in free air)'));link.href='https://content.nfpa.org/-/media/project/storefront/catalog/files/research/research-foundation/reports/electrical/rf_electrical_conductors.pdf?rev=580909633c3643878d186bb08a52226c';link.target='_blank';link.rel='noopener noreferrer';active.append(link,make('p','NFPA Research Foundation, August 2023, pages 2–3 and 11. Reference location only; calculated values and compliance have not been independently validated.'));}
 }else{const formula=state.display.origin==='calculated'&&['Voltage','Current','Apparent power','Real power','Theoretical horsepower','Power factor','Efficiency','DC voltage','DC current','Resistance','Arithmetic'].includes(label);active.append(make('p',state.error?'No code reference for the failed operation.':label==='Ready'?'Calculate an item to see its code references.':formula?'Formula calculation; no code citation is attached.':'No active code citation is attached to this result.'));}
 codeBody.append(active);
 if(!state.error&&state.display.origin==='calculated'&&key&&citations[key])codeBody.append(make('p','Source-app reference; may be stale or wrong. Verify against the published '+state.settings.edition+' NEC.','biggycalc-muted'));
 }
 function drawMode(){if(disposed)return;content.replaceChildren();drawCodeReferences();const[name,fields]=MODES[mode];content.append(make('h3',name));tabs.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));
 if(['wire','conduit','motor','ground'].includes(mode)){const note=make('p',E.tablesReady()?'Use the stated edition and table coverage shown with each result.':'Electrical table validation is in progress. Formula calculations remain available.','biggycalc-coverage');content.append(note);}
 for(const field of fields)content.append(fieldRow(field));
 if(['wire','conduit','ground'].includes(mode)&&window.BiggyCalcElectrical){const l=make('label','Selected conductor'),g=make('select');g.setAttribute('aria-label','Selected conductor gauge');g.append(Object.assign(make('option','Select a gauge'),{value:''}));for(const item of window.BiggyCalcElectrical.data.gauges){const o=make('option',window.BiggyCalcElectrical.gaugeName(item));o.value=item.label;g.append(o);}g.value=state.electrical.wireGauge||'';g.addEventListener('change',()=>dispatch({type:'SELECT_GAUGE',gauge:g.value}));l.append(g);content.append(l);}
 if(mode==='conduit'&&window.BiggyCalcElectrical){const l=make('label','Conduit type'),c=make('select');c.setAttribute('aria-label','Conduit type');for(const item of window.BiggyCalcElectrical.dataForEdition(state.settings.edition).conduits){const o=make('option',item.type);o.value=item.type_index;c.append(o);}c.value=String(state.electrical.conduitType);c.addEventListener('change',()=>dispatch({type:'SELECT_CONDUIT',index:Number(c.value)}));l.append(c);content.append(l);}
 const actions=mode==='wire'?[['wire','Size conductor'],['wire125','Size at 125%'],['parallelWire','Parallel size'],['drop','Actual voltage drop'],['maxLength','Maximum length']]:mode==='conduit'?[['thhn','Add THHN / THWN'],['thw','Add THW / THHW'],['xhhw','Add XHH / XHHW'],['conduit','Size conduit'],['clearConduit','Clear wire groups']]:mode==='motor'?[['motorCurrent','Motor full-load current'],['motorHorsepower','Motor horsepower from current'],['dualFuse','Dual-element fuse'],['singleFuse','Single-element fuse'],['inverseTime','Inverse-time breaker'],['instantTrip','Instantaneous-trip breaker'],['overload','Overload'],['starter','Starter']]:mode==='ground'?[['groundElectrode','Grounding electrode'],['equipmentGround','Equipment grounding']]:[];
 const buttons=make('div',undefined,'biggycalc-table-actions');for(const[action,text]of actions){const b=button(text);b.addEventListener('click',()=>dispatch({type:'TABLE',action}));buttons.append(b);}if(actions.length)content.append(buttons);
 if(mode==='wire')content.append(make('p','Parallel sets apply only to ampacity sizing. Voltage drop, drop-limited sizing and maximum length use one conductor path at total current; no parallel-circuit resistance model is applied.','biggycalc-muted'));
 if(mode==='conduit'){content.append(make('p','Use Wire Size to select a gauge, type a wire count, then choose an insulation key. Up to 10 wire groups.','biggycalc-muted'));const list=make('ul');for(const g of state.conduit)list.append(make('li',g.count+' × '+g.gauge+' '+g.insulation.toUpperCase()));content.append(list);}
 if(mode==='ground')content.append(make('p','Grounding electrode uses the selected service-conductor gauge/material. Equipment grounding uses the overcurrent protection rating. Press again to cycle copper, aluminum, area and table reference.','biggycalc-muted'));
 if(mode==='power')content.append(make('p','Enter known quantities, then solve an unknown. Power factor and efficiency default to 100%.','biggycalc-muted'));
 if(mode==='dc'){const parallel=button('Add display as parallel resistance');parallel.addEventListener('click',()=>{dispatch({type:'KEY',key:'Set'});dispatch({type:'KEY',key:'Store'});});content.append(parallel);}
 }
 function draw(){if(disposed)return;pendingInput=false;label.textContent=state.error?'Calculation error':state.display.label;numeric.textContent=state.display.text||E.format(state.display.value);numeric.append(make('span',state.display.unit));ann.textContent=(state.secondary?'SET · ':'')+state.settings.phase+'Ø · '+state.settings.material+' · '+state.settings.temperature+'°C · '+state.settings.edition+' · '+state.display.origin+(state.memory[0]?' · M':'');detail.textContent=state.error||(state.display.detail||'').split(/ · \d{4} app-reference data/)[0];display.dataset.error=String(!!state.error);status.textContent=notice;for(const select of settings.querySelectorAll('[data-setting]'))select.value=String(state.settings[select.dataset.setting]);keyButtons.find(b=>b.dataset.key==='Set').setAttribute('aria-pressed',String(state.secondary));historyList.replaceChildren();for(const r of state.history)historyList.append(make('li',r.label+': '+E.format(r.value)+' '+r.unit+(r.detail?' · '+r.detail:'')));save.disabled=restore.disabled=!storageKey||!store;drawMode();}
 save.addEventListener('click',()=>{if(!validScope()||!storageKey||!store)return;try{store.setItem(storageKey+':saved',E.serialize(state));notice='Calculation saved in this browser for this conversation.';}catch(_){notice='Save failed; browser storage is unavailable.';}status.textContent=notice;});
 restore.addEventListener('click',()=>{if(!validScope()||!storageKey||!store)return;try{const raw=store.getItem(storageKey+':saved');if(!raw)throw Error('No saved calculation in this conversation.');state=E.restore(raw);revision++;lastFresh=-1;notice='Saved calculation restored.';persist();draw();}catch(error){status.textContent=error.message;}});
 exportButton.addEventListener('click',()=>{if(!validScope())return;let url=null;try{const data=window.BiggyCalcElectrical?.data;const payload={schema:'biggycalc.export.v1',calculation:JSON.parse(E.serialize(state)),reference:{app:'Supplied Android calculator 10.5.5 (46)',sourceLibrarySHA256:data?.input_sha256||null,datasetSHA256:data?.dataset_sha256||null,scope:'Static app-reference paths; original runtime equivalence and independent electrical-code compliance unverified.'}};url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}));const a=make('a');a.href=url;a.download='phaseworks-calculation.json';container.append(a);a.click();a.remove();}catch(_){status.textContent='Export failed. The current calculation is preserved.';}finally{if(url)URL.revokeObjectURL(url);}});
 reset.addEventListener('click',()=>dispatch({type:'RESET',kind:'temporary'}));
 function onKey(event){if(disposed||event.defaultPrevented||event.ctrlKey||event.metaKey||event.altKey||event.isComposing)return;if(event.target.closest('input,select,textarea,[contenteditable="true"]'))return;if((event.key==='Enter'||event.key===' ')&&event.target.closest('button,summary'))return;const aliases={'Enter':'=','Escape':'Clear','Delete':'Clear','Backspace':'Backspace','*':'×','/':'÷','-':'−','.':'•'};const k=aliases[event.key]||(/^[0-9+%]$/.test(event.key)?event.key:null);if(!k)return;event.preventDefault();event.stopPropagation();dispatch({type:'KEY',key:k});}
 container.addEventListener('keydown',onKey);if(typeof subscribeSessionChange==='function')unsubscribe=subscribeSessionChange(()=>validScope());draw();

 // One frozen bridge on the actual mounted pane. All calculations use E.reduce.
 const pwFields={power:['volts','amps','va','watts','hp','pf','eff'],dc:['vdc','idc','ohms'],wire:['amps','volts','length','vd','ambient','conductors','parallel'],motor:['motor','volts','amps']};
 const pwSolve={power:pwFields.power,dc:pwFields.dc,wire:['amps','volts','length','vd'],motor:['volts','amps']};
 const pwSettings={phase:[1,3],material:['Cu','Al'],temperature:[60,75,90],edition:E.YEARS,lengthUnit:['ft','m'],temperatureUnit:['C','F'],motorType:['induction','synchronous','dc'],freeAir:[false,true]};
 const rev=()=>paneId+':'+revision;
 function governed(args,owner,admitted){
  const allowed=['phaseworks_read','phaseworks_set_inputs','phaseworks_set_settings','phaseworks_calculate'];
  const fail=reason=>{throw Error(reason);};
  const exact=(o,keys)=>o&&typeof o==='object'&&!Array.isArray(o)&&Object.keys(o).sort().join(',')===keys.sort().join(',');
  const current=()=>validScope()&&root.isConnected!==false&&typeof admitted==='function'&&admitted()===true&&owner?.session_id===started[1];
  if(!current())fail('phaseworks_scope_changed');
  if(!args||!allowed.includes(args.action)||JSON.stringify(args).length>4096||!(/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/).test(args.operation_id||''))fail('phaseworks_arguments_invalid');
  const read=args.action==='phaseworks_read',inputs=args.action==='phaseworks_set_inputs',settings=args.action==='phaseworks_set_settings';
  const keys=['action','operation_id',...(!read?['expected_revision']:[]),...(inputs?['category','inputs']:settings?['settings']:!read?['category','field']:[])];
  if(!exact(args,keys))fail('phaseworks_arguments_invalid');
  if(operations.has(args.operation_id))fail('phaseworks_duplicate_operation');
  if(operations.size>=512)fail('phaseworks_operation_limit_reopen');
  if(!read&&args.expected_revision!==rev())fail('phaseworks_state_changed');
  if(pendingInput||state.editing||state.secondary||state.memoryMode||state.arithmetic.op)fail('phaseworks_pending_entry');
  const before=rev(),notices=[];let next=state;
  if(inputs){
   const fields=pwFields[args.category];if(!fields||!Array.isArray(args.inputs)||!args.inputs.length||args.inputs.length>fields.length)fail('phaseworks_inputs_invalid');
   const seen=new Set();
   for(const input of args.inputs){
    if(!exact(input,['field','value','unit'])||!fields.includes(input.field)||seen.has(input.field)||typeof input.value!=='string'||input.value.length>128||!(/^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$/).test(input.value)||!Number.isFinite(Number(input.value))||Math.abs(Number(input.value))>1e100||(Number(input.value)===0&&/[1-9]/.test(input.value.toLowerCase().split('e')[0])))fail('phaseworks_input_invalid');
    seen.add(input.field);const unit=input.field==='length'?state.settings.lengthUnit:input.field==='ambient'?'°'+state.settings.temperatureUnit:E.SPECS[input.field][0];
    if(input.unit!==unit)fail('phaseworks_input_unit_mismatch');
    next=E.reduce(next,{type:'ENTER',field:input.field,value:Number(input.value)});if(next.error)fail('phaseworks_input_refused: '+next.error);
   }
  }else if(settings){
   if(!args.settings||Array.isArray(args.settings)||typeof args.settings!=='object'||!Object.keys(args.settings).length||Object.keys(args.settings).length>8)fail('phaseworks_settings_invalid');
   for(const [key,value]of Object.entries(args.settings)){
    if(!Object.hasOwn(pwSettings,key)||!pwSettings[key].includes(value))fail('phaseworks_setting_invalid');
    next=E.reduce(next,{type:'SETTING',key,value});if(next.error)fail('phaseworks_setting_refused');
   }
   if(Object.hasOwn(args.settings,'edition'))notices.push('Edition changed; conduit selection was reset.');
  }else if(!read){
   if(!pwSolve[args.category]?.includes(args.field))fail('phaseworks_calculation_invalid');
   next=E.reduce(next,{type:'CALCULATE',field:args.field});
  }
  // No await between the last custody/revision check and one owner-state commit.
  if(!current()||before!==rev())fail('phaseworks_concurrent_change');
  operations.add(args.operation_id);
  if(!read){state=next;revision++;lastFresh=!inputs&&!settings&&!state.error?revision:-1;if(args.category)mode=args.category;notice='';persist();draw();}
  const d=state.display;
  const status=state.error?'failed':lastFresh===revision&&d.origin==='calculated'?'fresh':d.origin==='calculated'?'stale':'partial';
  const receipt={schema:'phaseworks.receipt.v1',action:args.action,operation_id:args.operation_id,
   session_id:owner.session_id,generation:owner.generation,request_id:owner.request_id,client_id:owner.client_id,
   before_revision:before,revision:rev(),category:mode,status,error:state.error||'',
   display:{value:String(d.value),label:d.label,unit:d.unit,origin:d.origin,text:d.text||E.format(d.value),detail:d.detail||''},
   registers:Object.fromEntries(Object.entries(state.registers).map(([k,r])=>[k,{...r,value:String(r.value)}])),settings:Object.fromEntries(Object.keys(pwSettings).map(k=>[k,state.settings[k]])),
   assumptions:Object.fromEntries(['ambient','vd','parallel','conductors'].map(k=>[k,String(state.settings[k])])),
   selection:{wire_gauge:state.electrical.wireGauge,gauge_origin:state.electrical.gaugeOrigin,conduit_type:state.electrical.conduitType},
   reference:{engine_version:E.VERSION,engine_sha256:'21468030818df3890b687cc69016e876b40651d3ea0f786050d35da22279efed',electrical_sha256:'1ad60255d240c5f3c171396c9287774b0f5a4a325852e6e47799150480ea16a6',dataset_sha256:window.BiggyCalcElectrical?.data?.dataset_sha256||null},notices};
  if(JSON.stringify(receipt).length>16384)fail('phaseworks_receipt_too_large');
  return receipt;
 }
 return Object.freeze({governed,dispose(){if(disposed)return;disposed=true;unsubscribe?.();railObserver?.disconnect();window.removeEventListener('resize',syncRailWidth);container.removeEventListener('keydown',menuKey,true);container.removeEventListener('keydown',onKey);root.replaceChildren();},snapshot(){return JSON.parse(JSON.stringify(state));},dispatch});
}
window.BiggyCalc=Object.freeze({mount,KEYS});
})();

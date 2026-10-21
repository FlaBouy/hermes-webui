/* BiggyCalc: original deterministic calculation engine. No network/model/native calls. */
(function(root,factory){'use strict';const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.BiggyCalcEngine=api;})(typeof globalThis!=='undefined'?globalThis:this,function(){
'use strict';
const VERSION=1, HP_WATTS=746, BTU_PER_KWH=1/0.0002928;
const YEARS=[1996,1999,2002,2005,2008,2011,2014,2017,2020,2023];
const SPECS=Object.freeze({volts:['V','Voltage'],amps:['A','Current'],va:['VA','Apparent power'],watts:['W','Real power'],hp:['hp','Theoretical horsepower'],pf:['%','Power factor'],eff:['%','Efficiency'],vdc:['V DC','DC voltage'],idc:['A DC','DC current'],ohms:['Ω','Resistance'],length:['ft','One-way length'],vd:['%','Voltage drop limit'],ambient:['°C','Ambient temperature'],parallel:['sets','Parallel sets (ampacity only)'],conductors:['wires','Current-carrying conductors'],wire:['','Wire size'],motor:['hp','Motor horsepower'],ocpd:['A','Overcurrent protection rating']});
const DEFAULTS=Object.freeze({phase:3,material:'Cu',temperature:75,ambient:30,vd:3,parallel:1,conductors:3,edition:2023,lengthUnit:'ft',temperatureUnit:'C',motorType:'induction',freeAir:false});
let tableProvider=null;
const clone=x=>JSON.parse(JSON.stringify(x));
function number(x){if(typeof x!=='number'&&typeof x!=='string')throw Error('Enter a number.');if(typeof x==='string'&&!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(x.trim()))throw Error('Enter a number.');const n=Number(x);if(!Number.isFinite(n)||Math.abs(n)>1e100)throw Error('Result is outside the supported numeric range.');return Object.is(n,-0)?0:n;}
function positive(n,label,zero=false){n=number(n);if(zero?n<0:n<=0)throw Error(label+(zero?' cannot be negative.':' must be greater than zero.'));return n;}
function fmt(n){if(!Number.isFinite(n))return 'Error';if(n===0)return '0';if(Math.abs(n)>=1e12||Math.abs(n)<1e-6)return n.toExponential(8).replace(/0+e/,'e');return Number(n.toFixed(8)).toLocaleString('en-US',{maximumFractionDigits:8});}
function initial(){return {version:VERSION,entry:'0',editing:false,scale:1,display:{value:0,label:'Ready',unit:'',origin:'entered'},error:null,secondary:false,memoryMode:null,lastKey:null,arithmetic:{left:null,op:null,repeatOp:null,repeatRight:null},settings:{...DEFAULTS},registers:{},memory:Array(10).fill(0),history:[],sequence:0,conduit:[],electrical:{wireGauge:null,gaugeOrigin:null,wireCycle:0,conduitType:0,conduitSize:null,conduitCycle:0,groundCycle:0,equipmentGroundCycle:0,overloadPercent:115,vdCycle:0,insulationCycle:0,lastInsulation:null,conduitOrigin:null,motorProfile:0,motorProfileMode:false,protectionCycles:{},fuseMode:'dualFuse',breakerMode:'inverseTime',overloadCycle:0,deratingCycle:0,deratingBaseAmps:null,groundMode:'electrode',load125:false,derate:false}};}
function visible(s){return s.editing?number(s.entry):s.display.value;}
function display(s,value,label,unit='',origin='calculated',detail=null){value=number(value);s.entry=String(value);s.editing=false;s.display={value,label,unit,origin};if(detail)s.display.detail=detail;s.error=null;return value;}
function invalidate(s){if(s.electrical){s.electrical.wireCycle=0;s.electrical.vdCycle=0;s.electrical.conduitCycle=0;s.electrical.insulationCycle=0;s.electrical.overloadCycle=0;s.electrical.protectionCycles={};s.electrical.deratingCycle=0;s.electrical.motorProfileMode=false;s.electrical.groundCycle=0;s.electrical.equipmentGroundCycle=0;if(s.electrical.gaugeOrigin==='calculated')s.electrical.gaugeOrigin=null;}for(const [key,reg]of Object.entries(s.registers))if(reg.origin==='calculated')delete s.registers[key];}
function remember(s,key,val,origin){s.registers[key]={value:val,origin,unit:SPECS[key][0],sequence:++s.sequence};}
function history(s,label,value,unit,detail){s.history.unshift({label,value,unit,detail:detail||'',sequence:s.sequence});s.history=s.history.slice(0,40);}
function enter(s,key,value){if(!SPECS[key])throw Error('Unknown electrical quantity.');value=number(value);const shown=value;if(key==='length'&&s.settings.lengthUnit==='m')value/=0.3048;if(key==='ambient'&&s.settings.temperatureUnit==='F')value=(value-32)*5/9;
 if(['pf','eff'].includes(key)){positive(value,SPECS[key][1]);if(value>100)throw Error(SPECS[key][1]+' must be 100% or less.');}
 else if(key==='ambient'){if(value < -100 || value > 250)throw Error('Ambient temperature is outside the supported range.');}
 else positive(value,SPECS[key][1],!['volts','vdc','ohms','length','parallel','conductors','wire','vd','motor'].includes(key));
 if(['parallel','conductors'].includes(key)&&(!Number.isInteger(value)||value>10000))throw Error('Enter a positive whole count up to 10,000.');
 const scale=s.scale||1;invalidate(s);s.electrical.motorProfileMode=false;remember(s,key,value,'entered');display(s,shown,SPECS[key][1],(scale===1000?'k':scale===0.001?'m':'')+(key==='length'?s.settings.lengthUnit:key==='ambient'?'°'+s.settings.temperatureUnit:SPECS[key][0]),'entered');if(scale!==1)s.display.text=fmt(value/scale);s.scale=1;return value;
}
function get(s,key,fallback){const r=s.registers[key];return r?r.value:fallback;}
function power(s,target){const r=s.registers,p=get(s,'pf',100)/100,e=get(s,'eff',100)/100,f=s.settings.phase===3?Math.sqrt(3):1,V=get(s,'volts'),I=get(s,'amps');
 const powers=['watts','va','hp'].filter(k=>k!==target&&r[k]).sort((a,b)=>r[b].sequence-r[a].sequence);
 function apparent(){const k=powers[0];if(!k)throw Error('Enter apparent power, real power or theoretical horsepower first.');return k==='va'?get(s,k):k==='watts'?get(s,k)/p:get(s,k)*HP_WATTS/(p*e);}
 let result;
 if(target==='amps')result=apparent()/(positive(V,'Voltage')*f);
 else if(target==='volts')result=apparent()/(positive(I,'Current')*f);
 else if(target==='pf'){const W=get(s,'watts'),VA=get(s,'va');if(W===undefined)throw Error('Enter real power first.');const base=VA!==undefined?positive(VA,'Apparent power'):positive(V,'Voltage')*positive(I,'Current')*f;result=W/base*100;}
 else if(target==='eff'){const H=get(s,'hp'),W=get(s,'watts');if(H===undefined||W===undefined)throw Error('Enter theoretical horsepower and real power first.');result=H*HP_WATTS/positive(W,'Real power')*100;}
 else {const a=V!==undefined&&I!==undefined?V*I*f:apparent();result=target==='va'?a:target==='watts'?a*p:a*p*e/HP_WATTS;}
 if(['pf','eff'].includes(target)&&(result<=0||result>100+1e-10))throw Error(SPECS[target][1]+' is outside 0–100%.');
 return result;
}
function calculate(s,key){if(!SPECS[key])throw Error('Unknown electrical quantity.');let val,detail,unit=SPECS[key][0],storedValue;
 if(['volts','amps','va','watts','hp','pf','eff'].includes(key))val=power(s,key);
 else if(['vdc','idc','ohms'].includes(key)){const V=get(s,'vdc'),I=get(s,'idc'),R=get(s,'ohms');if(key==='vdc'){if(I===undefined||R===undefined)throw Error('Enter DC current and resistance first.');val=I*R;}if(key==='idc'){if(V===undefined)throw Error('Enter DC voltage first.');val=V/positive(R,'Resistance');}if(key==='ohms'){if(V===undefined)throw Error('Enter DC voltage first.');val=V/positive(I,'DC current');}}
 else if(tableProvider){const result=tableProvider.calculate(key,clone(s));val=result.value;detail=result.detail;unit=result.unit||unit;storedValue=result.storedValue;}
 else throw Error('This calculation needs validated electrical tables; no sizing result is available yet.');
 val=number(val);remember(s,key,storedValue===undefined?val:storedValue,'calculated');display(s,val,SPECS[key][1],unit,'calculated',detail);history(s,SPECS[key][1],val,unit,detail);return val;
}
function arithmetic(a,op,b){a=number(a);b=number(b);if(op==='/'){if(b===0)throw Error('Cannot divide by zero.');return number(a/b);}return number(op==='+'?a+b:op==='-'?a-b:a*b);}
function setSetting(s,key,value){if(!Object.hasOwn(DEFAULTS,key))throw Error('Unknown preference.');const valid=key==='phase'?[1,3].includes(value):key==='material'?['Cu','Al'].includes(value):key==='temperature'?[60,75,90].includes(value):key==='edition'?YEARS.includes(value):key==='lengthUnit'?['ft','m'].includes(value):key==='temperatureUnit'?['C','F'].includes(value):key==='motorType'?['induction','synchronous','dc'].includes(value):key==='freeAir'?typeof value==='boolean':typeof value==='number'&&Number.isFinite(value)&&value>=0;
 if(!valid)throw Error('Invalid '+key+' preference.');s.settings[key]=value;invalidate(s);if(key==='edition'){s.electrical.conduitType=0;s.electrical.conduitSize=null;s.electrical.conduitOrigin=null;s.electrical.conduitCycle=0;}if(s.display.origin==='calculated')display(s,0,'Settings changed — solve again','','entered');s.secondary=false;
}
function reset(s,kind){const prefs={...s.settings},mem=[...s.memory],hist=s.history,sequence=s.sequence,old={...s};Object.assign(s,initial());s.settings=prefs;s.history=hist;s.sequence=sequence;if(kind==='temporary')s.memory=mem;if(kind==='all')s.settings={...DEFAULTS,edition:prefs.edition,lengthUnit:prefs.lengthUnit,temperatureUnit:prefs.temperatureUnit};if(kind==='entry'){Object.assign(s,old);s.entry='0';s.editing=false;s.display={value:0,label:'Entry cleared',unit:'',origin:'entered'};s.error=null;s.memoryMode=null;s.secondary=false;} }
function unary(s,op){if(!['sqrt','square','reciprocal','negate','pi'].includes(op))throw Error('Unknown unary operation.');const v=visible(s);const n=op==='sqrt'?(v<0?NaN:Math.sqrt(v)):op==='square'?v*v:op==='reciprocal'?(v===0?NaN:1/v):op==='negate'?-v:Math.PI;if(!Number.isFinite(n))throw Error(op==='sqrt'?'Square root needs a non-negative value.':'Cannot divide by zero.');display(s,n,op==='pi'?'Pi':op,'','calculated');}
function key(s,k){const wasSecondary=s.secondary;const prior=s.lastKey;s.lastKey=k;
 if(k==='Set'){s.secondary=!s.secondary;return;}
 if(wasSecondary){s.secondary=false;const choices={'1':['phase',1],'3':['phase',3],'6':['temperature',60],'7':['temperature',75],'9':['temperature',90],'4':['material',s.settings.material==='Cu'?'Al':'Cu'],'5':['freeAir',!s.settings.freeAir],'8':['motorType',s.settings.motorType==='induction'?'synchronous':s.settings.motorType==='synchronous'?'dc':'induction']};if(choices[k]){const recalc=s.electrical.gaugeOrigin==='calculated'&&s.display.label==='Wire size';setSetting(s,...choices[k]);if(recalc&&tableProvider)tableAction(s,'wire');else display(s,visible(s),'Preference updated');return;}
 const secondary={Volts:'vdc',Amps:'idc',VA:'ohms',Watts:'pf',HPth:'eff','2':'ambient','Wire Size':'wire','Par Size':'conductors'};
 if(secondary[k]){const field=secondary[k];if(field==='wire')return tableAction(s,'wire125');if(field==='conductors')return tableAction(s,'deratedWire');if(field==='ambient'&&!s.editing){const ambient=get(s,'ambient',s.settings.ambient);display(s,s.settings.temperatureUnit==='F'?ambient*9/5+32:ambient,'Ambient temperature','°'+s.settings.temperatureUnit,'entered');return;}if(s.editing)enter(s,field,visible(s));else calculate(s,field);return;}
 /* Original BiggyCalc convenience; native ordinary Set+0 dispatch is unproven. */if(k==='0'){s.memory[0]=number(s.memory[0]+visible(s));display(s,s.memory[0],'Memory total','','entered');return;}if(k==='Clear'){unary(s,'sqrt');return;}if(k==='×'){reset(s,'all');return;}if(k==='−'){unary(s,'negate');return;}if(k==='%'){unary(s,'square');return;}if(k==='+'){unary(s,'pi');return;}if(k==='VD%'){unary(s,'reciprocal');return;}if(k==='kilo-'){display(s,visible(s)/1000,'Milli multiplier');s.scale=0.001;s.editing=true;return;}if(k==='Rcl'){s.memory[0]=0;s.memoryMode=null;return;}if(k==='Store'){const a=get(s,'ohms');if(a===undefined)enter(s,'ohms',visible(s));else {const b=positive(visible(s),'Parallel resistance');const result=1/(1/positive(a,'Resistance')+1/b);enter(s,'ohms',result);s.display.origin='calculated';}return;}if(k==='÷'){s.display.label='Preferences are available in Settings';return;}if(k==='•'){display(s,visible(s)*BTU_PER_KWH,'Energy','BTU');return;}if(k==='='){display(s,visible(s)/BTU_PER_KWH,'Energy','kWh');return;}
 const special={'Cond Size':'conduitType','Length':'resistance','Ground':'equipmentGround','HP motor':'starter','DEFuse':'singleFuse','Inverse Time':'instantTrip','O-Load':'motorProfile'};if(special[k])return tableAction(s,special[k]);throw Error('No secondary action for this key.');}
 if(/^\d$/.test(k)||k==='•'||k==='.'){if(s.memoryMode){if(k==='•'||k==='.')throw Error('Choose memory register 0–9.');const ix=Number(k);if(s.memoryMode==='store'){s.memory[ix]=ix===0?number(s.memory[0]+visible(s)):visible(s);display(s,s.memory[ix],ix===0?'Memory total':'Memory register '+ix,'','entered');}else display(s,s.memory[ix],ix===0?'Memory total':'Memory register '+ix,'','entered');s.memoryMode=null;return;}
 const digit=k==='•'?'.':k;if(!s.editing){s.entry=digit==='.'?'0.':digit;s.scale=1;s.editing=true;s.error=null;s.arithmetic.repeatOp=null;s.arithmetic.repeatRight=null;}else if(digit!=='.'||!s.entry.includes('.')){if(s.entry.replace(/[-.]/g,'').length>=15&&digit!=='.')throw Error('Entry limit is 15 digits.');s.entry=s.entry+digit;}s.display={value:number(s.entry),label:'Entry',unit:'',origin:'entered'};return;}
 if(k==='Backspace'){s.entry=s.editing?s.entry.slice(0,-1):String(s.display.value).slice(0,-1);if(!s.entry||s.entry==='-')s.entry='0';s.editing=true;s.display={value:number(s.entry),label:'Entry',unit:'',origin:'entered'};return;}
 if(k==='Clear'){reset(s,prior==='Clear'?'temporary':'entry');s.lastKey='Clear';return;}
 if(k==='Store'||k==='Rcl'){if(k==='Rcl'&&s.memoryMode==='recall'){s.memory[0]=0;s.memoryMode=null;return;}s.memoryMode=k==='Store'?'store':'recall';s.display.label=k==='Store'?'Store: choose register 0–9':'Recall: choose register 0–9';return;}
 const ops={'+':'+','−':'-','-':'-','×':'*','*':'*','÷':'/','/':'/'};if(ops[k]){const a=s.arithmetic,v=visible(s);if(a.op&&s.editing)display(s,arithmetic(a.left,a.op,v),'Subtotal');a.left=s.display.value;a.op=ops[k];a.repeatOp=null;a.repeatRight=null;s.editing=false;s.display.label='Enter second value';return;}
 if(k==='='){const a=s.arithmetic;if(a.op){const right=visible(s);display(s,arithmetic(a.left,a.op,right),'Result');a.repeatOp=a.op;a.repeatRight=right;a.left=null;a.op=null;}else if(a.repeatOp)display(s,arithmetic(visible(s),a.repeatOp,a.repeatRight),'Result');history(s,'Arithmetic',visible(s),'');return;}
 if(k==='%'){const a=s.arithmetic,v=visible(s);display(s,a.op&&['+','-'].includes(a.op)?a.left*v/100:v/100,'Percent');s.editing=true;return;}
 if(k==='kilo-'){display(s,visible(s)*1000,'Kilo multiplier');s.scale=1000;s.editing=true;return;}
 const fields={Watts:'watts',VA:'va',Volts:'volts',Amps:'amps',HPth:'hp',Length:'length','VD%':'vd','HP motor':'motor'};if(fields[k]){const field=fields[k];if(field==='vd'&&!s.editing)return tableAction(s,'voltageDrop');if(field==='motor'&&!s.editing)return tableAction(s,'motorHorsepower');if(field==='amps'&&!s.editing&&s.registers.motor)return tableAction(s,'motorCurrent');if(s.editing)enter(s,field,visible(s));else if(s.registers[field]?.origin==='entered'&&['length','vd','motor'].includes(field)){const r=s.registers[field];display(s,field==='length'&&s.settings.lengthUnit==='m'?r.value*.3048:r.value,SPECS[field][1],field==='length'?s.settings.lengthUnit:r.unit,'entered');}else calculate(s,field);return;}
 const tables={'Cond Size':'conduit','#THW #THHW':'thw','#XHH #XHHW':'xhhw','#THHN #THWN':'thhn','DEFuse':'dualFuse','Inverse Time':'inverseTime','O-Load':'overload','Ground':'ground','Par Size':'parallelWire','Wire Size':'wire'};if(k==='DEFuse')return tableAction(s,s.electrical.fuseMode);if(k==='Inverse Time')return tableAction(s,s.electrical.breakerMode);if(k==='O-Load'&&s.electrical.motorProfileMode)return tableAction(s,'motorProfileNext');if(tables[k])return tableAction(s,tables[k]);throw Error('Unknown calculator key.');
}
function tableAction(s,action){if(!tableProvider)throw Error('Validated electrical tables are not available for this calculation yet.');const r=tableProvider.action(action,clone(s),s.editing?visible(s):null);if(r.registers){invalidate(s);for(const [k,v]of Object.entries(r.registers))remember(s,k,v,'entered');}if(r.settings)for(const[k,v]of Object.entries(r.settings))setSetting(s,k,v);if(r.calculatedRegisters)for(const[k,v]of Object.entries(r.calculatedRegisters))remember(s,k,v,'calculated');if(r.conduit)s.conduit=r.conduit;if(r.electrical)s.electrical=r.electrical;display(s,r.value,r.label,r.unit||'','calculated',r.detail);if(r.text)s.display.text=r.text;history(s,r.label,r.value,r.unit||'',r.detail);}
function reduce(current,action){const s=clone(current);try{if(!action||typeof action.type!=='string')throw Error('Invalid calculator action.');if(action.type==='KEY')key(s,String(action.key));else if(action.type==='ENTER')enter(s,action.field,action.value);else if(action.type==='CALCULATE')calculate(s,action.field);else if(action.type==='SETTING')setSetting(s,action.key,action.value);else if(action.type==='RESET')reset(s,action.kind||'temporary');else if(action.type==='UNARY')unary(s,action.op);else if(action.type==='CONVERT'){const v=visible(s),factors={'ft:m':0.3048,'m:ft':1/0.3048,'kWh:BTU':BTU_PER_KWH,'BTU:kWh':1/BTU_PER_KWH,'hp:W':HP_WATTS,'W:hp':1/HP_WATTS};const pair=action.from+':'+action.to;const result=pair==='C:F'?v*9/5+32:pair==='F:C'?(v-32)*5/9:factors[pair]===undefined?NaN:v*factors[pair];display(s,result,'Converted '+action.from+' → '+action.to,action.to);}
 else if(action.type==='SELECT_GAUGE'){if(typeof action.gauge!=='string'||action.gauge.length>10)throw Error('Invalid gauge.');s.electrical.wireGauge=action.gauge;s.electrical.gaugeOrigin='entered';s.electrical.wireCycle=0;s.electrical.vdCycle=0;s.electrical.conduitCycle=0;s.electrical.insulationCycle=0;s.electrical.overloadCycle=0;s.electrical.protectionCycles={};s.electrical.deratingCycle=0;s.electrical.motorProfileMode=false;s.electrical.groundCycle=0;s.electrical.equipmentGroundCycle=0;}else if(action.type==='SELECT_CONDUIT'){if(!Number.isInteger(action.index)||action.index<0||action.index>12)throw Error('Invalid conduit type.');s.electrical.conduitType=action.index;s.electrical.conduitSize=null;s.electrical.conduitCycle=0;}else if(action.type==='TABLE')tableAction(s,action.action);else throw Error('Unknown calculator action.');s.error=null;}catch(error){const clean=clone(current);clean.error=String(error.message||error);clean.secondary=false;clean.memoryMode=null;return clean;}return s;}
function serialize(s){return JSON.stringify({schema:'biggycalc.state',version:VERSION,reference:tableProvider?.data?.dataset_sha256||null,state:s});}
function restore(raw){
 if(typeof raw!=='string'||raw.length>200000)throw Error('Saved calculation is invalid.');
 const envelope=JSON.parse(raw);
 if(envelope?.schema!=='biggycalc.state'||envelope.version!==VERSION)throw Error('Unsupported saved calculation version.');
 if(envelope.reference!==(tableProvider?.data?.dataset_sha256||null))throw Error('Saved calculation uses different reference tables.');
 const storedNumber=v=>{if(typeof v!=='number')throw Error('Invalid saved numeric value.');return number(v);};
 const s=envelope.state,b=initial();
 if(!s||s.version!==VERSION)throw Error('Invalid state.');
 for(const key of Object.keys(b.settings))setSetting(b,key,s.settings?.[key]);
 if(!Array.isArray(s.memory)||s.memory.length!==10)throw Error('Invalid memory registers.');
 b.memory=s.memory.map(storedNumber);
 if(!s.registers||typeof s.registers!=='object'||Array.isArray(s.registers))throw Error('Invalid electrical registers.');
 for(const [key,r]of Object.entries(s.registers)){
  if(!SPECS[key]||!['entered','calculated'].includes(r?.origin)||!Number.isSafeInteger(r.sequence)||r.sequence<0||r.unit!==SPECS[key][0])throw Error('Invalid electrical register.');
  enter(initial(),key,r.value);
  b.registers[key]={value:storedNumber(r.value),origin:r.origin,sequence:r.sequence,unit:SPECS[key][0]};
 }
 if(!Number.isSafeInteger(s.sequence)||s.sequence<0)throw Error('Invalid sequence.');
 b.sequence=s.sequence;
 if(Object.values(b.registers).some(r=>r.sequence>b.sequence))throw Error('Invalid register sequence.');
 if(typeof s.entry!=='string'||s.entry.length>150)throw Error('Invalid numeric entry.');
 number(s.entry);b.entry=s.entry;
 if(typeof s.editing!=='boolean'||![1,1000,.001].includes(s.scale))throw Error('Invalid entry state.');
 b.editing=s.editing;b.scale=s.scale;
 const short=(v,max)=>typeof v==='string'&&v.length<=max;
 if(!short(s.display?.label,200)||!short(s.display.unit,30)||!['entered','calculated'].includes(s.display.origin))throw Error('Invalid display.');
 b.display={value:storedNumber(s.display.value),label:s.display.label,unit:s.display.unit,origin:s.display.origin};if(number(b.entry)!==b.display.value)throw Error('Entry and display disagree.');
 for(const key of ['text','detail'])if(s.display[key]!==undefined){if(!short(s.display[key],key==='text'?100:2000))throw Error('Invalid display text.');b.display[key]=s.display[key];}
 if(!s.arithmetic||!['+','-','*','/',null].includes(s.arithmetic.op)||!['+','-','*','/',null].includes(s.arithmetic.repeatOp))throw Error('Invalid arithmetic state.');
 b.arithmetic={left:s.arithmetic.left===null?null:storedNumber(s.arithmetic.left),op:s.arithmetic.op,repeatOp:s.arithmetic.repeatOp,repeatRight:s.arithmetic.repeatRight===null?null:storedNumber(s.arithmetic.repeatRight)};
 if(b.arithmetic.op&&b.arithmetic.left===null||b.arithmetic.repeatOp&&b.arithmetic.repeatRight===null||b.arithmetic.op===null&&b.arithmetic.left!==null||b.arithmetic.repeatOp===null&&b.arithmetic.repeatRight!==null||b.arithmetic.op!==null&&b.arithmetic.repeatOp!==null)throw Error('Incomplete arithmetic state.');
 if(!Array.isArray(s.conduit)||s.conduit.length>10)throw Error('Invalid conduit groups.');
 b.conduit=s.conduit.map(g=>{if(!g||!['thw','xhhw','thhn'].includes(g.insulation)||!short(g.gauge,10)||!Number.isInteger(g.count)||g.count<1||g.count>10000)throw Error('Invalid conduit group.');return {gauge:g.gauge,count:g.count,insulation:g.insulation};});
 const t=s.electrical;
 if(!t||typeof t!=='object'||Array.isArray(t)||Object.keys(t).some(k=>!Object.hasOwn(b.electrical,k)))throw Error('Invalid electrical state.');
 const enums={wireGauge:[null,...['18','16','14','12','10','8','6','4','3','2','1','0','00','000','0000','250','300','350','400','500','600','700','750','800','900','1000','1250','1500','1750','2000']],gaugeOrigin:[null,'entered','calculated'],conduitOrigin:[null,'entered','calculated'],lastInsulation:[null,'thw','thhn','xhhw'],groundMode:['electrode','equipment'],fuseMode:['dualFuse','singleFuse'],breakerMode:['inverseTime','instantTrip']};
 const maxima={wireCycle:3,conduitType:12,conduitSize:12,conduitCycle:4,groundCycle:3,equipmentGroundCycle:2,vdCycle:1,insulationCycle:1,motorProfile:3,overloadCycle:1,deratingCycle:3};
 for(const key of Object.keys(b.electrical)){
  const v=t[key];
  if(enums[key]){if(!enums[key].includes(v))throw Error('Invalid '+key);b.electrical[key]=v;}
  else if(key==='conduitSize'&&v===null)b.electrical[key]=null;
  else if(maxima[key]!==undefined){if(!Number.isInteger(v)||v<0||v>maxima[key])throw Error('Invalid '+key);b.electrical[key]=v;}
  else if(typeof b.electrical[key]==='boolean'){if(typeof v!=='boolean')throw Error('Invalid '+key);b.electrical[key]=v;}
  else if(key==='overloadPercent'){if(![115,125].includes(v))throw Error('Invalid overload percentage.');b.electrical[key]=v;}
  else if(key==='deratingBaseAmps'){if(v!==null)positive(v,'Derating base current');b.electrical[key]=v;}
  else if(key==='protectionCycles'){
   if(!v||typeof v!=='object'||Array.isArray(v))throw Error('Invalid protection cycle.');
   for(const [name,cycle]of Object.entries(v)){if(!['dualFuse','singleFuse','inverseTime','instantTrip'].includes(name)||!Number.isInteger(cycle)||cycle<0||cycle>2)throw Error('Invalid protection cycle.');b.electrical.protectionCycles[name]=cycle;}
  }
  else throw Error('Unrecognized electrical state field.');
 }
 if(!Array.isArray(s.history)||s.history.length>40)throw Error('Invalid history.');
 b.history=s.history.map(r=>{if(!short(r.label,200)||!short(r.unit,30)||!short(r.detail,2000)||!Number.isSafeInteger(r.sequence)||r.sequence<0||r.sequence>b.sequence)throw Error('Invalid history record.');return {label:r.label,value:storedNumber(r.value),unit:r.unit,detail:r.detail,sequence:r.sequence};});
 if(typeof s.secondary!=='boolean'||![null,'store','recall'].includes(s.memoryMode)||s.lastKey!==null&&!short(s.lastKey,50)||s.error!==null&&!short(s.error,2000))throw Error('Invalid keypad state.');
 if(s.error!==null&&(s.secondary||s.memoryMode!==null))throw Error('Invalid error/entry state.');b.secondary=s.secondary;b.memoryMode=s.memoryMode;b.lastKey=s.lastKey;b.error=s.error;
 return b;
}
function registerTables(provider){if(!provider||typeof provider.calculate!=='function'||typeof provider.action!=='function')throw Error('Invalid table provider.');tableProvider=provider;}
return Object.freeze({VERSION,HP_WATTS,BTU_PER_KWH,YEARS,SPECS,DEFAULTS,initial,reduce,serialize,restore,format:fmt,registerTables,tablesReady:()=>!!tableProvider});
});

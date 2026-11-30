/* Biggy Photometrics v1: original direct-illuminance, point-source model.
   Zonal cavities: a fixture that names a zone (zoneId) lights only that zone; a fixture with no zone lights every zone.
   A zone may carry a floor elevation; its z is the absolute height of the calculation plane. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.BiggyPhotometricsEngine = api;
})(typeof window !== 'undefined' ? window : null, function () {
  'use strict';
  const SCHEMA = 'biggy-photometrics-v1';
  const LIMITS = Object.freeze({ fixtures:512, photometries:16, zones:64, points:40000, operations:4000000, iesBytes:1048576, iesSamples:100000, projectBytes:4194304 });
  const DEG = Math.PI / 180;
  const FT = 0.3048;
  const FC = 1 / (FT * FT);
  const assumptions = Object.freeze(['Direct illuminance only; no reflections, daylight, glare or obstructions.', 'Point-source, far-field photometry; near-field accuracy is not established.', 'Generic beam distributions are mathematical estimates, not manufacturer photometry.', 'Grid statistics are arithmetic sample statistics, not area-integrated illuminance.']);
  function fail(message) { throw new Error(message); }
  function number(value, name, min, max) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < min || value > max) fail(name + ' must be a finite number between ' + min + ' and ' + max + '.');
    return value;
  }
  function integer(value, name, min, max) { number(value,name,min,max); if (!Number.isInteger(value)) fail(name+' must be an integer.'); return value; }
  function label(value, fallback) { if (value === undefined) return fallback; if (typeof value !== 'string' || value.length > 200) fail('Names and identifiers must be text of at most 200 characters.'); return value; }
  function array(value, name, min, max) { if (!Array.isArray(value) || value.length < min || value.length > max) fail(name+' has an invalid number of entries.'); return value; }
  function record(value, name) { if (!value || typeof value !== 'object' || Array.isArray(value)) fail(name+' must be an object.'); return value; }
  function bytes(text) { return typeof TextEncoder !== 'undefined' ? new TextEncoder().encode(text).length : unescape(encodeURIComponent(text)).length; }
  const feetToMeters = n => number(n,'Length',-1e9,1e9)*FT;
  const metersToFeet = n => number(n,'Length',-1e9,1e9)/FT;
  const luxToFc = n => number(n,'Illuminance',0,1e300)/FC;
  const fcToLux = n => number(n,'Illuminance',0,1e300)*FC;
  function angles(values, name, min, max) {
    array(values,name,1,721);
    return values.map((n,i) => { number(n,name,min,max); if (i && n <= values[i-1]) fail(name+' must be strictly increasing.'); return n; });
  }
  function normalizePhotometry(raw) {
    record(raw,'Photometry');
    const p = {id:label(raw.id,'p1'),kind:raw.kind,name:label(raw.name,raw.kind==='ies'?'IES luminaire':'Generic beam')};
    if (p.kind === 'generic') {
      p.lumens=number(raw.lumens,'Lumens',0,1e8); p.beamAngle=number(raw.beamAngle,'Beam angle',1,179);
    } else if (p.kind === 'ies') {
      p.verticalAngles=angles(raw.verticalAngles,'Vertical angles',0,180);
      p.horizontalAngles=angles(raw.horizontalAngles,'Horizontal angles',0,360);
      const v=p.verticalAngles,h=p.horizontalAngles;
      if (v.length<2 || !([0,90].includes(v[0])) || !([90,180].includes(v[v.length-1])) || v[0]>=v[v.length-1]) fail('Unsupported vertical angle coverage; use 0–90, 0–180 or 90–180 degrees.');
      if(h[0]!==0 || !(h.length===1 || [90,180,360].includes(h[h.length-1]))) fail('Unsupported Type C horizontal symmetry; use 0 only or 0–90/180/360 degrees.');
      if(v.length*h.length>LIMITS.iesSamples) fail('IES sample budget exceeded.');
      array(raw.candela,'Candela rows',h.length,h.length);
      p.candela=raw.candela.map(row => {array(row,'Candela columns',v.length,v.length);return row.map(n=>number(n,'Candela',0,1e12));});
      if(h[h.length-1]===360) for(let j=0;j<v.length;j++) if(Math.abs(p.candela[0][j]-p.candela[h.length-1][j])>Math.max(1e-6,1e-5*Math.max(p.candela[0][j],p.candela[h.length-1][j]))) fail('IES 0/360-degree seam candela values disagree.');
      if(raw.metadata!==undefined) {
        record(raw.metadata,'IES metadata');
        p.metadata={};
        for(const key of ['version','manufacturer','catalog','test','sourceName']) if(raw.metadata[key]!==undefined) p.metadata[key]=label(raw.metadata[key],'');
        for(const key of ['lamps','lumensPerLamp','candelaMultiplier','ballastFactor','inputWatts','unitsType']) if(raw.metadata[key]!==undefined) p.metadata[key]=number(raw.metadata[key],key,-1,1e12);
        p.metadata.absolutePhotometry=raw.metadata.absolutePhotometry===true;
      }
    } else fail('Unsupported photometry kind.');
    return p;
  }
  function parseIES(text, options) {
    if(typeof text!=='string'||bytes(text)>LIMITS.iesBytes) fail('IES must be text no larger than 1 MiB.');
    const lines=text.replace(/^\uFEFF/,'').replace(/\r/g,'').split('\n');
    const version=lines[0].trim();
    if(!['IESNA:LM-63-1995','IESNA:LM-63-2002'].includes(version)) fail('Unsupported IES version: this release supports LM-63-1995 and LM-63-2002 only.');
    const tilt=lines.findIndex(line=>/^TILT\s*=/i.test(line.trim()));
    if(tilt<0||!/^TILT\s*=\s*NONE$/i.test(lines[tilt].trim())) fail('Unsupported IES tilt: TILT=NONE is required.');
    const tokens=lines.slice(tilt+1).join(' ').trim().split(/[\s,]+/);
    if(tokens.length>LIMITS.iesSamples+1500) fail('IES sample budget exceeded.');
    const data=tokens.map(token=> {if(!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(token)) fail('Malformed IES numeric token.'); const n=Number(token);if(!Number.isFinite(n)) fail('Nonfinite IES value.');return n;});
    if(data.length<13) fail('Incomplete IES header.');
    const [lamps,lumensPerLamp,multiplier,nv,nh,type,units,width,length,height,ballast,reserved,watts]=data;
    integer(lamps,'Lamp count',1,10000);
    if(lumensPerLamp!==-1) number(lumensPerLamp,'Lumens per lamp',0.000001,1e10);
    number(multiplier,'Candela multiplier',Number.MIN_VALUE,1e6);
    integer(nv,'Vertical count',2,721);integer(nh,'Horizontal count',1,721);
    if(type!==1) fail('Unsupported photometric type: Type C (1) is required.');
    if(units!==1&&units!==2) fail('Invalid IES units type.');
    for(const n of [width,length,height]) number(n,'Luminous opening dimension',-1e5,1e5);
    number(ballast,'Ballast factor',Number.MIN_VALUE,100); number(watts,'Input watts',0,1e9);
    if(reserved!==1) fail('Unsupported IES future-use factor: LM-63-1995/2002 requires 1.');
    if(nv*nh>LIMITS.iesSamples) fail('IES sample budget exceeded.');
    if(data.length!==13+nv+nh+nv*nh) fail('IES angle/candela count does not match the header.');
    const v=data.slice(13,13+nv),h=data.slice(13+nv,13+nv+nh),candela=[];
    let pos=13+nv+nh;
    for(let i=0;i<nh;i++) candela.push(data.slice(pos+i*nv,pos+(i+1)*nv).map(n=>number(n,'Raw candela',0,1e12)*multiplier*ballast));
    const tags={}; for(const line of lines.slice(1,tilt)) {const m=line.match(/^\[([^\]]+)\]\s*(.*)$/);if(m) tags[m[1].toUpperCase()]=m[2].slice(0,200);}
    return normalizePhotometry({kind:'ies',name:options&&options.name||tags.LUMCAT||tags.LUMINAIRE||'Imported IES',verticalAngles:v,horizontalAngles:h,candela,metadata:{version,manufacturer:tags.MANUFAC||'',catalog:tags.LUMCAT||'',test:tags.TEST||'',lamps,lumensPerLamp,candelaMultiplier:multiplier,ballastFactor:ballast,inputWatts:watts,unitsType:units,absolutePhotometry:lumensPerLamp===-1}});
  }
  function validateProject(raw) {
    record(raw,'Project'); if(raw.schema!==SCHEMA) fail('Unsupported project schema.');
    if(!['ft','m'].includes(raw.displayUnits)) fail('Display units must be ft or m.');
    const p={schema:SCHEMA,name:label(raw.name,'Photometrics project'),displayUnits:raw.displayUnits};
    p.photometries=array(raw.photometries,'Photometries',1,LIMITS.photometries).map(normalizePhotometry);
    const ids=new Set(); for(const phot of p.photometries){if(!phot.id||ids.has(phot.id))fail('Photometry identifiers must be unique and nonempty.');ids.add(phot.id);}
    const fixtureIds=new Set();
    p.fixtures=array(raw.fixtures,'Fixtures',0,LIMITS.fixtures).map((f,i)=>{
      record(f,'Fixture');const a={id:label(f.id,'f'+(i+1)),photometryId:f.photometryId,x:number(f.x,'Fixture x',-1e5,1e5),y:number(f.y,'Fixture y',-1e5,1e5),z:number(f.z,'Fixture z',-1e4,1e4),yaw:number(f.yaw===undefined?0:f.yaw,'Yaw',-36000,36000),tilt:number(f.tilt===undefined?0:f.tilt,'Tilt',0,180),multiplier:number(f.multiplier===undefined?1:f.multiplier,'Fixture multiplier',0,100)};if(f.zoneId!==undefined)a.zoneId=label(f.zoneId,'');
      if(!ids.has(a.photometryId))fail('Fixture references missing photometry.');if(!a.id||fixtureIds.has(a.id))fail('Fixture identifiers must be unique and nonempty.');fixtureIds.add(a.id);return a;
    });
    const zoneIds=new Set();let total=0,ops=0;
    p.zones=array(raw.zones,'Zones',1,LIMITS.zones).map((z,i)=>{
      record(z,'Zone');const a={id:label(z.id,'z'+(i+1)),name:label(z.name,'Zone '+(i+1)),x:number(z.x,'Zone x',-1e5,1e5),y:number(z.y,'Zone y',-1e5,1e5),width:number(z.width,'Zone width',0.001,1e4),length:number(z.length,'Zone length',0.001,1e4),z:number(z.z,'Zone height',-1e4,1e4),spacing:number(z.spacing,'Grid spacing',0.001,1e4)};if(z.floor!==undefined){a.floor=number(z.floor,'Zone floor elevation',-1e4,1e4);if(a.floor>a.z)fail('A work plane cannot be below its zone floor.');}
      if(!a.id||zoneIds.has(a.id))fail('Zone identifiers must be unique and nonempty.');zoneIds.add(a.id);
      const count=(Math.ceil(a.width/a.spacing)+1)*(Math.ceil(a.length/a.spacing)+1);total+=count;
      if(total>LIMITS.points)fail('Calculation grid exceeds '+LIMITS.points+' points. Increase grid spacing.');
      for(const f of p.fixtures) if(f.zoneId===undefined||f.zoneId===a.id){ops+=count;if(f.z<=a.z+0.001) fail('Every fixture must be at least 1 mm above the calculation plane it lights.');}return a;
    });
    for(const f of p.fixtures)if(f.zoneId!==undefined&&!zoneIds.has(f.zoneId))fail('Fixture references a missing zone.');
    if(ops>LIMITS.operations)fail('Calculation budget exceeded. Increase grid spacing or reduce fixtures.');
    if(raw.room!==undefined){record(raw.room,'Room');p.room={length:number(raw.room.length,'Room length',0.001,1e4),width:number(raw.room.width,'Room width',0.001,1e4),height:number(raw.room.height,'Room height',0.001,1e4)};}
    return p;
  }
  function createQuickProject(options) {
    record(options,'Quick settings');const u=options.units===undefined?'ft':options.units;if(!['ft','m'].includes(u))fail('Quick units must be ft or m.');const scale=u==='ft'?FT:1;
    const length=number(options.length,'Room length',0.01,10000)*scale,width=number(options.width,'Room width',0.01,10000)*scale,height=number(options.mountingHeight,'Mounting height',0.01,10000)*scale,plane=number(options.workplaneHeight===undefined?0:options.workplaneHeight,'Work plane height',0,10000)*scale;
    const rows=integer(options.rows,'Rows',1,LIMITS.fixtures);
    const count=options.count===undefined?rows*integer(options.columns,'Columns',1,LIMITS.fixtures):integer(options.count,'Fixture count',rows,LIMITS.fixtures);
    if(count>LIMITS.fixtures)fail('Quick layout exceeds fixture limit.');
    const fixtures=[];for(let r=0;r<rows;r++){const columns=Math.floor(count/rows)+(r<count%rows?1:0);for(let c=0;c<columns;c++)fixtures.push({id:'f'+(fixtures.length+1),photometryId:'p1',x:(c+0.5)*width/columns,y:(r+0.5)*length/rows,z:height,yaw:0,tilt:0,multiplier:1});}
    return validateProject({schema:SCHEMA,name:options.name||'Luminous project',displayUnits:u,photometries:[{id:'p1',kind:'generic',name:'Generic beam estimate',lumens:options.lumens,beamAngle:options.beamAngle}],fixtures,zones:[{id:'z1',name:'Room work plane',x:0,y:0,width,length,z:plane,spacing:(options.gridSpacing===undefined?(u==='ft'?1:0.3):options.gridSpacing)*scale}],room:{length,width,height}});
  }
  function bracket(list,value){let lo=0,hi=list.length-1;if(value<=list[0])return[0,0,0];if(value>=list[hi])return[hi,hi,0];while(hi-lo>1){const m=(lo+hi)>>1;if(list[m]<=value)lo=m;else hi=m;}return[lo,hi,(value-list[lo])/(list[hi]-list[lo])];}
  function candelaAt(p,theta,phi){
    if(p.kind==='generic'){if(theta>90)return 0;const n=Math.log(0.5)/Math.log(Math.cos(p.beamAngle*DEG/2));return p.lumens*(n+1)/(2*Math.PI)*Math.pow(Math.max(0,Math.cos(theta*DEG)),n);}
    const v=p.verticalAngles,h=p.horizontalAngles;if(theta<v[0]||theta>v[v.length-1])return 0;
    phi=((phi%360)+360)%360;const end=h[h.length-1];if(end===90){if(phi>180)phi=360-phi;if(phi>90)phi=180-phi;}else if(end===180&&phi>180)phi=360-phi;
    const [a,b,t]=bracket(v,theta),[c,d,u]=bracket(h,phi);
    const first=p.candela[c][a]*(1-t)+p.candela[c][b]*t,last=p.candela[d][a]*(1-t)+p.candela[d][b]*t;return first*(1-u)+last*u;
  }
  function sampleCandela(photometry,theta,phi){number(theta,'Vertical angle',0,180);number(phi,'Horizontal angle',-36000,36000);return candelaAt(normalizePhotometry(photometry),theta,phi);}
  function prepare(p){const map=new Map(p.photometries.map(v=>[v.id,v]));return p.fixtures.map(f=>{const y=f.yaw*DEG,t=f.tilt*DEG,cy=Math.cos(y),sy=Math.sin(y),ct=Math.cos(t),st=Math.sin(t);return{f,p:map.get(f.photometryId),axis:[st*cy,st*sy,-ct],c0:[ct*cy,ct*sy,st],c90:[-sy,cy,0]};});}
  function pointLux(prepared,point){let sum=0;for(const a of prepared){const f=a.f,dx=point.x-f.x,dy=point.y-f.y,dz=point.z-f.z;if(dz>=0||f.multiplier===0)continue;const r2=dx*dx+dy*dy+dz*dz,r=Math.sqrt(r2),ray=[dx/r,dy/r,dz/r];const dot=v=>ray[0]*v[0]+ray[1]*v[1]+ray[2]*v[2];const theta=Math.acos(Math.max(-1,Math.min(1,dot(a.axis))))/DEG,phi=Math.atan2(dot(a.c90),dot(a.c0))/DEG;sum+=candelaAt(a.p,theta,phi)*(-dz/r)/r2*f.multiplier;}if(!Number.isFinite(sum))fail('Illuminance overflow.');return sum;}
  function illuminanceAt(raw,point){const p=validateProject(raw);record(point,'Point');for(const axis of ['x','y','z'])number(point[axis],'Point '+axis,-1e5,1e5);return pointLux(prepare(p),point);}
  function calculate(raw){const p=validateProject(raw),all=prepare(p);return{zones:p.zones.map(z=>{const prepared=all.filter(a=>a.f.zoneId===undefined||a.f.zoneId===z.id);const nx=Math.ceil(z.width/z.spacing)+1,ny=Math.ceil(z.length/z.spacing)+1,points=[];let min=Infinity,max=0,total=0;for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){const x=z.x+i*z.width/(nx-1),y=z.y+j*z.length/(ny-1),lux=pointLux(prepared,{x,y,z:z.z});points.push({x,y,z:z.z,lux,fc:lux/FC});min=Math.min(min,lux);max=Math.max(max,lux);total+=lux;}const avg=total/points.length;return{id:z.id,name:z.name,nx,ny,points,fixtureCount:prepared.length,stats:{minLux:min,avgLux:avg,maxLux:max,minFc:min/FC,avgFc:avg/FC,maxFc:max/FC,avgMinRatio:min>0?avg/min:null,maxMinRatio:min>0?max/min:null,uniformity:avg>0?min/avg:0}};}),fixtureCount:p.fixtures.length,assumptions:assumptions.slice()};}
  function serializeProject(p){const text=JSON.stringify(validateProject(p),null,2);if(bytes(text)>LIMITS.projectBytes)fail('Project exceeds 4 MiB.');return text;}
  function deserializeProject(text){if(typeof text!=='string'||bytes(text)>LIMITS.projectBytes)fail('Project must be JSON text no larger than 4 MiB.');let p;try{p=JSON.parse(text);}catch(_){fail('Invalid project JSON.');}return validateProject(p);}
  return Object.freeze({version:'1.1.0',SCHEMA,LIMITS,assumptions,units:Object.freeze({feetToMeters,metersToFeet,luxToFc,fcToLux}),feetToMeters,metersToFeet,luxToFc,fcToLux,createQuickProject,parseIES,validateProject,calculate,illuminanceAt,sampleCandela,serializeProject,deserializeProject});
});

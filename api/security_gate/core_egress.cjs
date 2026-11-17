'use strict';
/* Core-container egress boundary. Fixed local services and existing provider
 * read APIs only. Public research must use the owner-reviewed Biggy broker.
 * No request bodies, headers, URLs or credentials are logged by this module. */
const http=require('node:http'),https=require('node:https'),net=require('node:net');
const {URL}=require('node:url');
const LOCAL=new Set(['host.docker.internal','192.168.0.15']);
const LOCAL_PORTS=new Set([1234,8790,5004,5014,8787]);
const DB=new Set(['postgres','biggy-pa-core-postgres']);
const PUBLIC=new Set(['gmail.googleapis.com','www.googleapis.com','oauth2.googleapis.com']);
const blocked=()=>{const e=new Error('Security gate held unapproved Core egress');e.code='BIGGY_PRIVACY_GATE_HELD';throw e;};
function socketAllowed(host,port){
 host=String(host||'localhost').toLowerCase();port=Number(port);
 return (LOCAL.has(host)&&LOCAL_PORTS.has(port))||(['localhost','127.0.0.1','::1'].includes(host)&&[5678,5679,5680].includes(port))||(DB.has(host)&&port===5432)||(PUBLIC.has(host)&&port===443);
}
function permitted(url,method){
 method=String(method||'GET').toUpperCase();
 if(url.username||url.password||url.hash)return false;
 const host=url.hostname.toLowerCase(),port=Number(url.port||(url.protocol==='https:'?443:80));
 if(LOCAL.has(host)&&LOCAL_PORTS.has(port)&&url.protocol==='http:'){
  if(port===1234)return method==='POST'&&url.pathname==='/v1/chat/completions'||method==='GET'&&url.pathname==='/v1/models';
  if(port===8790)return method==='POST'&&['/api/jarvis-ii/pa-context','/api/jarvis-ii/pa-calendar','/api/jarvis-ii/pa-mail','/api/jarvis-ii/pa-football','/api/jarvis-ii/security-gate/research','/api/biggy/core-reflex/observe'].includes(url.pathname);
  return method==='POST'&&['/resolve','/retrieve','/rag/retrieve','/query','/v1/retrieve','/api/rag/retrieve'].includes(url.pathname);
 }
 if(['localhost','127.0.0.1','::1'].includes(host)&&[5678,5680].includes(port)&&url.protocol==='http:')return method==='POST'&&['/webhook/pa-core','/webhook/jarvis-ii-pa','/webhook/jarvis-ii'].includes(url.pathname);
 if(url.protocol!=='https:'||port!==443)return false;
 if(host==='gmail.googleapis.com')return method==='GET'&&/^\/gmail\/v1\/users\/me\/(?:messages|threads)(?:\/[^/]+)?$/.test(url.pathname);
 if(host==='www.googleapis.com')return method==='GET'&&/^\/calendar\/v3\/calendars\/[^/]+\/events(?:\/[^/]+)?$/.test(url.pathname);
 if(host==='oauth2.googleapis.com')return method==='POST'&&url.pathname==='/token';
 return false;
}
function requestURL(args,protocol){
 const first=args[0];let url,options={};
 if(typeof first==='string'||first instanceof URL){url=new URL(first);if(args[1]&&typeof args[1]==='object')options=args[1];}
 else{options=first||{};const host=options.hostname||options.host||'localhost';const port=options.port?':'+options.port:'';url=new URL((options.protocol||protocol)+'//'+host+port+(options.path||'/'));}
 // Node options override a URL argument. Check the resulting destination too.
 if(options.hostname)url.hostname=options.hostname;
 if(options.host){const target=new URL((options.protocol||url.protocol)+'//'+options.host);url.hostname=target.hostname;if(target.port)url.port=target.port;}
 if(options.protocol)url.protocol=options.protocol;
 if(options.port)url.port=String(options.port);
 if(options.path){const path=new URL(options.path,url);url.pathname=path.pathname;url.search=path.search;}
 if(options.socketPath||options.createConnection)blocked();
 return {url,method:options.method||'GET'};
}
for(const module of [http,https]){
 const request=module.request,protocol=module===https?'https:':'http:';
 module.request=function(...args){const {url,method}=requestURL(args,protocol);if(!permitted(url,method))blocked();return request.apply(this,args);};
 module.get=function(...args){const req=module.request(...args);req.end();return req;};
}
const connect=net.Socket.prototype.connect;
net.Socket.prototype.connect=function(...args){
 let first=args[0],host,port;
 if(Array.isArray(first)){args=first;first=args[0];}
 if(typeof first==='object'&&first!==null){if(first.path||first.socketPath)blocked();host=first.host||first.hostname;port=first.port;}
 else{port=first;host=typeof args[1]==='string'?args[1]:'localhost';}
 if(!socketAllowed(host,port))blocked();return connect.apply(this,args);
};
if(globalThis.fetch){const fetch=globalThis.fetch;globalThis.fetch=function(input,init){const url=new URL(typeof input==='string'||input instanceof URL?input:input.url);const method=init?.method||input?.method||'GET';if(!permitted(url,method)||init?.dispatcher)blocked();return fetch.call(this,input,{...init,redirect:'error'});};}
// Any undici/raw SDK request still crosses the socket guard. Direct provider
// APIs (including Firecrawl and cloud models) are absent from the socket set.
module.exports={permitted,socketAllowed,requestURL};
// A shell/native child must not become an unguarded egress relay. N8n's JS
// runner may start Node; enforce the same preload even if it supplies an env.
const cp=require('node:child_process');
function childOptions(options){
 if(options?.shell)blocked();
 const env={...(options?.env||process.env)};
 env.NODE_OPTIONS='--require='+__filename;
 return {...options,env};
}
function nodeCommand(command){if(command!==process.execPath&&command!=='node')blocked();}
for(const key of ['spawn','spawnSync','execFile','execFileSync']){
 const original=cp[key];cp[key]=function(command,args,options,callback){nodeCommand(command);
  if(!Array.isArray(args)){callback=options;options=args;args=[];}
  if(typeof options==='function'){callback=options;options={};}
  return original.call(this,process.execPath,args,childOptions(options),callback);
 };
}
cp.exec=cp.execSync=blocked;
const fork=cp.fork;
cp.fork=function(path,args,options){if(!Array.isArray(args)){options=args;args=[];}if(options?.execPath&&options.execPath!==process.execPath)blocked();const safe=childOptions(options);safe.execArgv=['--require',__filename];return fork.call(this,path,args,safe);};
const threads=require('node:worker_threads'),Worker=threads.Worker;
threads.Worker=class extends Worker{constructor(path,options={}){super(path,{...options,env:typeof options.env==='symbol'?options.env:{...process.env,...(options.env||{}),NODE_OPTIONS:'--require='+__filename},execArgv:['--require',__filename]});}};

// Private boot receipt binds process evidence to loaded policy bytes. No user
// content or credentials are recorded; proof is local to this container.
if(process.env.BIGGY_CORE_GATE_RECEIPTS==='1'){
 const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
 const receipt={schema:'biggy.core-egress.boot.v1',pid:process.pid,parent_pid:process.ppid,started:Date.now(),policy_sha256:crypto.createHash('sha256').update(fs.readFileSync(__filename)).digest('hex')};
 const file=path.join(path.dirname(__filename),'guard-active-'+process.pid+'.json'),temp=file+'.tmp';
 fs.writeFileSync(temp,JSON.stringify(receipt),{mode:0o600});fs.renameSync(temp,file);
}

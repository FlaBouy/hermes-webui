/* Biggy-owned browser wrapper. Sequence inspired by Zubair V8 teardown.py;
   no imports, config, state, API or service dependencies on V8. REA remains passive. */
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import net from 'node:net';
import dns from 'node:dns/promises';
import {createRequire} from 'node:module';
import {spawn} from 'node:child_process';

export function publicAddress(address) {
  if (net.isIP(address) === 4) {
    const [a,b] = address.split('.').map(Number);
    return !(a===0||a===10||a===127||a>=224||a===169&&b===254||a===172&&b>=16&&b<=31||a===192&&[0,168].includes(b)||a===100&&b>=64&&b<=127||a===198&&[18,19,51].includes(b)||a===203&&b===0);
  }
  // IPv6 public global unicast only. No mapped IPv4, link-local, ULA, documentation.
  return net.isIP(address)===6 && /^[23]/i.test(address) && !/^2001:(db8|0:)/i.test(address);
}
export async function publicURL(raw) {
  const u = new URL(raw);
  if (!['http:','https:'].includes(u.protocol)||u.username||u.password||u.port&&!['80','443'].includes(u.port)) throw Error('Public HTTP(S) websites only');
  const host = u.hostname.replace(/^\[|\]$/g,'');
  if (/localhost$|\.local$|\.internal$|\.ts\.net$/i.test(host)) throw Error('Private destination blocked');
  const addresses = net.isIP(host) ? [{address:host}] : await dns.lookup(host,{all:true});
  if (!addresses.length||addresses.some(v=>!publicAddress(v.address))) throw Error('Private or reserved destination blocked');
  return u.href;
}
const sleep = ms => new Promise(resolve=>setTimeout(resolve,ms));
const emit = (step,state='running',detail='') => process.stdout.write(JSON.stringify({step,state,detail})+'\n');

export async function run(config) {
  const require = createRequire(path.join(config.package,'package.json'));
  const {chromium} = require('playwright-core');
  const metadata = JSON.parse(await fs.readFile(path.join(config.package,'package.json'),'utf8'));
  if (metadata.version!=='6.5.0') throw Error('REA version changed');
  const out = config.output, children = new Set();
  let context, cancelled=false, forced=false, fatal=null, closing=Promise.resolve();
  const facts={schema:'biggy.rea.website-evidence.v1',requested_url:config.url,rea_version:metadata.version,
    operations:{},measurements:null,fingerprints:[],limits:config.limits,
    limitations:['REA script capture is origin-bounded.','Resource timing byte fields can be zero or unavailable for cross-origin resources; they are not total downloaded bytes.',
      'Fingerprints are hints from observed globals/source strings, not proof of library execution.',
      'Public-request checks are not an OS-level network containment proof.']};
  const cleanup=()=>{
    closing=closing.then(async()=>{
      for(const child of children) {if(child.exitCode===null){child.kill('SIGTERM');setTimeout(()=>{if(child.exitCode===null)child.kill('SIGKILL');},2000).unref();}}
      if(context) {const owned=context;context=null;try {await owned.close();facts.cleanup={browser_close_returned:true};}
        catch {facts.cleanup={browser_close_returned:false,error:'Owned browser close was not confirmed'};}}
    });
    return closing;
  };
  const cancel=()=>{cancelled=true;void cleanup();};
  process.on('SIGTERM',cancel);process.on('SIGINT',cancel);
  const timer=setTimeout(()=>{forced=true;cancel();},config.limits.wall_seconds*1000);
  const check=()=>{if(cancelled)throw Error(forced?'Analysis deadline exceeded':'Cancelled');};
  const save=async(name,value)=>fs.writeFile(path.join(out,name),JSON.stringify(value,null,2),{mode:0o600});
  const rea=(operation,endpoint,target,extra=[])=>new Promise(resolve=>{
    check(); emit(operation);
    const child=spawn(process.execPath,[path.join(config.package,'scripts/rea.mjs'),operation,endpoint,target,...extra,'--json'],
      {env:{...process.env,REA_PACKAGE_VERSION:metadata.version},stdio:['ignore','pipe','pipe']});
    children.add(child);let buffers=[],errors=[],size=0,errorSize=0,overflow=false;
    const stop=setTimeout(()=>{child.kill('SIGTERM');setTimeout(()=>{if(child.exitCode===null)child.kill('SIGKILL');},2000).unref();},operation==='analyze-web-bundle'?120000:60000);
    child.stdout.on('data',chunk=>{size+=chunk.length;if(size>config.limits.max_output_bytes){overflow=true;child.kill('SIGTERM');}else buffers.push(chunk);});
    child.stderr.on('data',chunk=>{errorSize+=chunk.length;if(errorSize<=65536)errors.push(chunk);});
    child.once('error',err=>{clearTimeout(stop);children.delete(child);resolve({ok:false,error:String(err.message).slice(0,200)});});
    child.once('close',async(code)=>{
      clearTimeout(stop);children.delete(child);
      let result;try {const raw=JSON.parse(Buffer.concat(buffers).toString('utf8'));result={ok:code===0&&!overflow&&raw&&typeof raw.normalized_result==='object'&&!raw.error,result:raw,exit_code:code};}
      catch {result={ok:false,error:overflow?'Output exceeded limit':'REA returned no valid JSON',exit_code:code};}
      try {await save(operation+'.json',result);}catch {}
      facts.operations[operation]={ok:result.ok,evidence:operation+'.json',error:result.error||null};
      emit(operation,result.ok?'completed':'partial',result.error||'REA output retained');resolve(result);
    });
  });
  const profile=path.join(out,'browser-profile');
  try {
    const url=await publicURL(config.url);check();
    // Claim a fresh loopback port. Browser launch failing after release is fatal;
    // never attach to an unrelated listener as a fallback.
    const port=await new Promise((resolve,reject)=>{const s=net.createServer();s.once('error',reject);s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p));});});
    emit('open');
    context=await chromium.launchPersistentContext(profile,{executablePath:config.chrome,headless:true,
      viewport:{width:1280,height:820},acceptDownloads:false,serviceWorkers:'block',
      args:[`--remote-debugging-port=${port}`,'--remote-debugging-address=127.0.0.1','--disable-extensions','--no-first-run','--no-default-browser-check']});
    check();
    await context.route('**/*',async route=>{
      try {await publicURL(route.request().url());await route.continue();}
      catch {await route.abort('blockedbyclient');}
    });
    const page=context.pages()[0]||await context.newPage();
    context.on('page',p=>{if(p!==page)void p.close();});
    emit('load');await page.goto(url,{waitUntil:'domcontentloaded',timeout:30000});
    try {await page.waitForLoadState('load',{timeout:15000});}catch {facts.limitations.push('Load event timeout; capture continued with current page.');}
    await sleep(2500);check();
    facts.final_url=await publicURL(page.url());
    const cdp=await context.newCDPSession(page);
    const identity=await cdp.send('Target.getTargetInfo');
    const endpoint=`http://127.0.0.1:${port}`, target=identity.targetInfo.targetId;
    // Context is newly launched/owned; target ID comes from its authenticated local handle.
    const watching=rea('inspect-web-page',endpoint,target,['--observation-ms','7000','--include-script-sources']);
    await sleep(1200);
    for(let i=0;i<16;i++){check();await page.mouse.move(640,410);await page.mouse.wheel(0,260);await sleep(280);}
    const inspected=await watching;check();
    const bundled=await rea('analyze-web-bundle',endpoint,target);check();
    for(let i=0;i<12;i++){check();await page.mouse.wheel(0,-900);await sleep(60);}
    await page.evaluate(()=>scrollTo(0,0));await sleep(1200);
    const shot=await rea('capture-web-screenshot',endpoint,target);check();
    const art=shot.result?.normalized_result?.artifact;
    if(shot.ok&&typeof art?.data_base64==='string') {
      const png=Buffer.from(art.data_base64,'base64');
      if(png.length<=config.limits.max_output_bytes&&png.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10]))) {
        await fs.writeFile(path.join(out,'screenshot.png'),png,{mode:0o600});facts.screenshot='screenshot.png';
      }
    }
    emit('assets');
    facts.measurements=await page.evaluate(()=>({source:'Biggy browser DOM and Resource Timing, not REA',title:document.title,
      url:location.href,viewport:[innerWidth,innerHeight],dom:document.querySelectorAll('*').length,canvases:document.querySelectorAll('canvas').length,
      images:document.images.length,videos:document.querySelectorAll('video').length,
      screens:Math.round(document.documentElement.scrollHeight/Math.max(1,innerHeight)*10)/10,
      fonts:[...new Set([...document.fonts].filter(f=>f.status==='loaded').map(f=>f.family))].slice(0,24),
      globals:{gsap:window.gsap?.version||null,three:window.__THREE__||null,next:!!window.__NEXT_DATA__,nuxt:!!window.__NUXT__},
      resources:performance.getEntriesByType('resource').slice(0,900).map(e=>({url:e.name,kind:e.initiatorType,
        transfer_bytes:e.transferSize,encoded_bytes:e.encodedBodySize,decoded_bytes:e.decodedBodySize}))}));
    const nr=inspected.result?.normalized_result||{};
    facts.scripts={source:'inspect-web-page.json $.result.normalized_result.scripts',total:nr.scripts?.total||0,
      items:(nr.scripts?.items||[]).slice(0,128).map(it=>({url:it.url,bytes:it.length,is_module:it.is_module}))};
    const patterns=[['Three.js',/Three\.js Authors|THREE\.WebGLRenderer|__THREE__/],['GSAP',/GSAP \d|\bgsap\b/],['React',/@license React|react-dom|__reactFiber/],['Next.js',/__NEXT_DATA__|_next\/static/],['Lenis',/lenis-smooth|lenis-stopped/],['WebGL shaders',/gl_FragColor|gl_Position|#version 300 es/],['Vite',/__vitePreload|vite\/modulepreload-polyfill/]];
    for(const [name,pattern] of patterns){const match=(nr.scripts?.items||[]).find(it=>pattern.test(String(it.source?.artifact?.text||'')));
      if(match)facts.fingerprints.push({name,confidence:'source-string hint',evidence:'inspect-web-page.json',script:match.url});}
    for(const [name,value] of Object.entries(facts.measurements.globals))if(value)facts.fingerprints.push({name,value,confidence:'observed page global',evidence:'facts.json $.measurements.globals'});
    facts.bundle={source:'analyze-web-bundle.json $.result.normalized_result',observations:bundled.result?.normalized_result?.observations||null};
    if(Object.values(facts.operations).some(v=>!v.ok))facts.limitations.push('One or more upstream REA operations failed; this is partial evidence.');
  } catch(error) {fatal=String(error.message||error).slice(0,300);facts.error=fatal;emit('finish',cancelled?'cancelled':'error',fatal);}
  finally {clearTimeout(timer);await cleanup();await fs.rm(profile,{recursive:true,force:true});await save('facts.json',facts);process.removeListener('SIGTERM',cancel);process.removeListener('SIGINT',cancel);}
  if(facts.cleanup?.browser_close_returned===false){fatal=fatal||'Owned browser cleanup unconfirmed';emit('finish','cleanup_uncertain',fatal);}
  return fatal?1:0;
}
if(process.argv[1]&&path.resolve(process.argv[1])===path.resolve(new URL(import.meta.url).pathname)) {
  let input='';for await(const chunk of process.stdin){input+=chunk;if(input.length>16000)throw Error('Input too large');}
  try {process.exitCode=await run(JSON.parse(input));}catch(error){emit('finish','error',String(error.message||error));process.exitCode=1;}
}

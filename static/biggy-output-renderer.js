/* Governed output sinks. Stored engine/voice preferences remain authoritative. */
(function(root){
  'use strict';
  const MAX_BYTES=5*1024*1024;
  function preferences(storage){
    const engine=storage.getItem('hermes-tts-engine')||'browser';
    return {engine,voice:storage.getItem('hermes-tts-voice')||'',rate:parseFloat(storage.getItem('hermes-tts-rate')),pitch:parseFloat(storage.getItem('hermes-tts-pitch'))};
  }
  function nativeBody(text,prefs){
    if(prefs.engine==='openai'||prefs.engine==='elevenlabs')return {text,engine:prefs.engine};
    const rate=Number.isNaN(prefs.rate)?'':`${prefs.rate>=1?'+':''}${Math.round((prefs.rate-1)*100)}%`;
    const pitch=Number.isNaN(prefs.pitch)?'':`${prefs.pitch>=1?'+':''}${Math.round((prefs.pitch-1)*50)}Hz`;
    return {text,voice:prefs.voice||'zh-CN-XiaoxiaoNeural',rate,pitch};
  }
  function media(blob,ctx,env=root){
    return new Promise(resolve=>{
      let audio,url,settled=false,stopWanted=false,started=false,startTimer,playTimer,contextTimer;
      const finish=(state,stopped)=>{if(settled)return;settled=true;env.clearTimeout(startTimer);env.clearTimeout(playTimer);env.clearInterval(contextTimer);ctx.signal.removeEventListener('abort',stop);if(audio){audio.onended=audio.onerror=audio.onpause=audio.onplaying=null;}if(url)env.URL.revokeObjectURL(url);env.__biggyBrowserAudioActive=!stopped;resolve({state,stopped});};
      const stop=()=>{stopWanted=true;try{audio?.pause();if(audio&&!audio.paused)throw Error('Playback did not pause');env.__biggyBrowserAudioActive=false;finish('interrupted',true);return true;}catch(_){finish('unknown',false);return false;}};
      ctx.registerStop(stop);
      if(ctx.signal.aborted||!ctx.isCurrent()){finish('interrupted',true);return;}
      try{
        url=env.URL.createObjectURL(blob);audio=new env.Audio(url);audio.dataset.biggyAudioKind=ctx.kind||'final';env.__biggyBrowserAudioActive=true;
        audio.onended=()=>finish(stopWanted?'interrupted':'completed',true);
        audio.onpause=()=>{if(!audio.ended)finish('interrupted',audio.paused===true);};
        audio.onerror=()=>{try{audio.pause();finish('unknown',audio.paused===true);}catch(_){finish('unknown',false);}};
        audio.onplaying=()=>{if(started)return;started=true;env.clearTimeout(startTimer);const seconds=audio.duration;if(Number.isFinite(seconds)&&seconds>300){stop();return;}const timeout=Number.isFinite(seconds)&&seconds>0?Math.min(300000,seconds*1000+5000):300000;playTimer=env.setTimeout(()=>{const stopped=stop();if(!stopped)finish('unknown',false);},timeout);};
        startTimer=env.setTimeout(()=>stop(),15000);contextTimer=env.setInterval(()=>{if(!ctx.isCurrent())stop();},100);
        ctx.signal.addEventListener('abort',stop,{once:true});Promise.resolve(audio.play()).catch(()=>{try{audio.pause();finish('unknown',audio.paused===true);}catch(_){finish('unknown',false);}});
      }catch(_){finish('unknown',!audio||audio.paused===true);}
    });
  }
  function browser(text,prefs,ctx,env=root){
    return new Promise(resolve=>{
      let settled=false,stopWanted=false,timer,contextTimer,utter;
      const finish=(state,stopped)=>{if(settled)return;settled=true;env.clearTimeout(timer);env.clearInterval(contextTimer);ctx.signal.removeEventListener('abort',stop);env.__biggyBrowserAudioActive=!stopped;resolve({state,stopped});};
      const stop=()=>{stopWanted=true;try{env.speechSynthesis.cancel();const stopped=!env.speechSynthesis.speaking&&!env.speechSynthesis.pending;if(stopped)env.__biggyBrowserAudioActive=false;finish(stopped?'interrupted':'unknown',stopped);return stopped;}catch(_){finish('unknown',false);return false;}};
      ctx.registerStop(stop);if(ctx.signal.aborted||!ctx.isCurrent()){finish('interrupted',true);return;}
      try{
        utter=new env.SpeechSynthesisUtterance(text);const voice=env.speechSynthesis.getVoices().find(value=>value.name===prefs.voice);if(voice)utter.voice=voice;
        if(Number.isFinite(prefs.rate))utter.rate=Math.min(2,Math.max(0.5,prefs.rate));if(Number.isFinite(prefs.pitch))utter.pitch=Math.min(2,Math.max(0,prefs.pitch));
        utter.onend=()=>finish(stopWanted?'interrupted':'completed',true);utter.onerror=()=>{try{env.speechSynthesis.cancel();finish('unknown',!env.speechSynthesis.speaking&&!env.speechSynthesis.pending);}catch(_){finish('unknown',false);}};
        env.__biggyBrowserAudioActive=true;timer=env.setTimeout(()=>stop(),300000);contextTimer=env.setInterval(()=>{if(!ctx.isCurrent())stop();},100);ctx.signal.addEventListener('abort',stop,{once:true});env.speechSynthesis.speak(utter);
      }catch(_){finish('unknown',!env.speechSynthesis?.speaking&&!env.speechSynthesis?.pending);}
    });
  }
  async function native(segment,ctx,prefs,env=root){
    if(ctx.signal.aborted||!ctx.isCurrent())return {state:'interrupted',stopped:true};
    if(prefs.engine==='browser')return browser(segment.text,prefs,ctx,env);
    if(!['edge','openai','elevenlabs'].includes(prefs.engine)&&!env._hermesTtsIsRegistered?.(prefs.engine))return {state:'unknown',stopped:true};
    const abort=new AbortController();let cancelled=false;const cancel=()=>{cancelled=true;abort.abort();return true;};ctx.registerStop(cancel);ctx.signal.addEventListener('abort',cancel,{once:true});const timeout=env.setTimeout(cancel,45000);
    let blob,rejectAbort;const aborted=new Promise((_,reject)=>{rejectAbort=()=>reject(Error('Generation canceled'));abort.signal.addEventListener('abort',rejectAbort,{once:true});});
    aborted.catch(()=>{});
    try{
      if(env._hermesTtsIsRegistered?.(prefs.engine)){
        const bytes=await Promise.race([env._hermesTtsSynth(prefs.engine,segment.text,{voice:prefs.voice,rate:prefs.rate,pitch:prefs.pitch,headers:ctx.headers,signal:abort.signal}),aborted]);blob=new env.Blob([bytes]);
      }else{
        const response=await env.fetch('/api/tts',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',...(env.__HERMES_CONFIG__?.csrfToken?{'X-Hermes-CSRF-Token':env.__HERMES_CONFIG__.csrfToken}:{}),...ctx.headers},body:JSON.stringify(nativeBody(segment.text,prefs)),signal:abort.signal});
        if(!response.ok)throw Error('TTS generation refused');
        const expected=ctx.proof,offset=response.headers.get('X-Biggy-Audio-Offset'),next=response.headers.get('X-Biggy-Audio-Next-Offset');if(!/^\d+$/.test(offset||'')||!/^\d+$/.test(next||'')||Number(offset)!==expected.offset||Number(next)!==expected.next_offset)throw Error('Audio segment identity changed');blob=await response.blob();
        const length=response.headers.get('Content-Length');if(length!==null&&Number(length)!==blob.size)throw Error('Audio download is incomplete');
      }
      if(cancelled||ctx.signal.aborted||!ctx.isCurrent())return {state:'interrupted',stopped:true};if(!blob.size||blob.size>MAX_BYTES)throw Error('Audio exceeds its bound');
    }catch(_){return {state:'unknown',stopped:true};}
    finally{env.clearTimeout(timeout);ctx.signal.removeEventListener('abort',cancel);abort.signal.removeEventListener('abort',rejectAbort);}
    return media(blob,ctx,env);
  }
  async function sidecar(segment,ctx,options={},env=root){
    let terminal=false;ctx.registerStop(()=>terminal);
    if(ctx.signal.aborted||!ctx.isCurrent())return {state:'interrupted',stopped:true};
    const body={text:segment.text,wait:true};if(options.purpose!=='local_voice_final'&&options.voice_id)body.voice_id=options.voice_id;
    try{
      // HTTP abort is not hardware Stop. The core owns exact scoped revocation
      // and retains custody until a terminal server receipt is available.
      const result=await env.api('/api/extensions/biggy-brand/sidecar/speak',{method:'POST',retries:0,timeoutMs:360000,timeoutToast:false,headers:{'Content-Type':'application/json',...ctx.headers},body:JSON.stringify(body)});
      const receipt=result?.output_receipt,p=ctx.proof;
      if(result?.status!=='completed'||result.waited!==true||result.returncode!==0||typeof result.playback_started_at!=='number'||result.playback_evidence!=='sidecar_process_completed_only'||!receipt||['session_id','client_id','playback_id','offset','next_offset'].some(key=>receipt[key]!==p[key]))throw Error('Sidecar process completion is unqualified');
      terminal=true;
      return {state:'completed',stopped:true,serverReceipt:{ok:true,session_id:p.session_id,client_id:p.client_id,playback_id:p.playback_id,completed_chars:result.completed_chars,total_chars:result.total_chars,complete:result.complete},evidence:'sidecar_process_completed_only'};
    }catch(_){return {state:'unknown',stopped:terminal};}
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={preferences,nativeBody,media,browser,native,sidecar};
  else root.BiggyOutputRenderer={preferences:()=>preferences(root.localStorage),native,media,browser,sidecar,engine:prefs=>{if(prefs.engine==='browser')return 'browser';if(['edge','openai','elevenlabs'].includes(prefs.engine)||root._hermesTtsIsRegistered?.(prefs.engine))return 'native_tts';throw Error('The stored TTS engine is not ready. No alternate engine was selected.');}};
})(typeof window==='undefined'?globalThis:window);

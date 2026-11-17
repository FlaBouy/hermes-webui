const req=$('Build Research Answer Request').first().json; const base=req.base||{}; const res=$json||{}; let parsed=null;
try{const body=typeof res.body==='string'?JSON.parse(res.body):res.body; const content=String(body?.choices?.[0]?.message?.content||'').replace(/^\s*```(?:json)?/i,'').replace(/```\s*$/,'').trim(); parsed=JSON.parse(content);}catch(e){parsed=null;}
const sources=Array.isArray(req.sources)?req.sources:[]; const byUrl=new Map(sources.map(s=>[s.url,s]));
const used=[...new Set((Array.isArray(parsed?.source_urls)?parsed.source_urls:[]).map(u=>String(u).trim()))].map(u=>byUrl.get(u)).filter(Boolean);
const answer=String(parsed?.answer||'').replace(/\s+/g,' ').replace(/\s@\s?/g,' at ').trim().slice(0,700);
const ok=parsed?.status==='ANSWERED'&&!!answer&&used.length>0;
const citations=ok?used.map(s=>({source:s.source_host,title:s.title,url:s.url,locator:s.url})):[];
const verifiedMap=base.status==='COMPLETED'&&base.map_view_model?.available===true;
const lodgingGroups=[...(Array.isArray(base.trip_plan_view_model?.categories)?base.trip_plan_view_model.categories:[]),base.recommendation_view_model,base.lodging_view_model].filter(g=>g&&g.category==='lodging'&&g.available!==false);
const seenLodging=new Set(); const lodging=[];
for(const g of lodgingGroups) for(const h of (Array.isArray(g.options)?g.options:[])) {
 const name=String(h.name||'').replace(/\s+/g,' ').trim();
 const url=String(h.url||''); const key=String(h.address||name).toLowerCase().replace(/[^a-z0-9]/g,'');
 if(!name||!/^https:\/\//i.test(url)||seenLodging.has(key)) continue;
 seenLodging.add(key);lodging.push({name,url});
}
const lodgingPartial=lodging.length ? 'I found lodging listings including '+lodging.slice(0,3).map(h=>h.name).join(', ')+'. They are in the accommodations tab. Room availability and rates for your dates have not been verified.' : '';
const spoken=ok?answer:(sources.length?"I searched the web but could not verify an answer from the sources I found.":"The web search came back empty, so I can't verify that.");
return [{json:{...base,status:ok||verifiedMap?'COMPLETED':'NO_VERIFIED_EVIDENCE',spokenText:!ok&&lodgingPartial?lodgingPartial:(!ok&&verifiedMap?'The route map is ready. I could not verify the requested accommodation details from the sources found.':spoken),citations:[...(Array.isArray(base.citations)?base.citations:[]),...citations],answer:{...(base.answer&&typeof base.answer==='object'?base.answer:{}),research:{question:req.question,answer:ok?answer:'',verified:ok,status:ok?'ANSWERED':'NOT_VERIFIED'},evidence:{provider:'firecrawl',class:'untrusted_public_web',trusted:false,source_count:sources.length,cited_count:citations.length}},auditChain:[...(Array.isArray(base.auditChain)?base.auditChain:[]),{stage:'general_research',status:ok?'answered':'not_verified',sources:sources.length,cited:citations.length,search_error:req.search_error||undefined}]}}];
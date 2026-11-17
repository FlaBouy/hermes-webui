const fs=require('fs'),vm=require('vm'),assert=require('assert');
const source=fs.readFileSync('/Users/rick/hermes-webui/work/opencode-live-harness/app/static/opencode-start-recovery.js','utf8');
let data=new Map(), removed=false;const key='opencode-recovered-draft:default:s1';
let box={dataset:{sessionId:'s1',restoredDraftId:'old'},_recoveredFiles:[{name:'proof.txt',size:73}],querySelector:()=>({textContent:'original'}),remove(){removed=true}};
let doc={getElementById:id=>id==='opencodeRecoveredDraft'?box:null};
let store={getItem:k=>data.get(k)||null,removeItem:k=>data.delete(k),setItem:(k,v)=>data.set(k,v)};
let window={addEventListener(){}};vm.runInNewContext(source,{window,document:doc,localStorage:store,setInterval(){},setTimeout(){},S:{activeProfile:'default'}});
function reset(){data.set(key,'old');removed=false;box.dataset.restoredDraftId='old'}
const run=(sid,text,files,start)=>window.__retireSubmittedOpenCodeDraft(sid,'default',text,files,start);
reset();run('s1','original',[{name:'proof.txt',size:73}],{stream_id:'new'});assert(removed&&!data.has(key));
for(const [sid,text,files,start] of [['s1','edited',[{name:'proof.txt',size:73}],{stream_id:'x'}],['s1','original',[],{stream_id:'x'}],['s1','original',[{name:'wrong.txt',size:73}],{stream_id:'x'}],['s1','original',[{name:'proof.txt',size:73}],{}],['s2','original',[{name:'proof.txt',size:73}],{stream_id:'x'}]]){reset();run(sid,text,files,start);assert(!removed&&data.has(key));}
reset();box.dataset.restoredDraftId='';run('s1','original',[{name:'proof.txt',size:73}],{stream_id:'x'});assert(!removed&&data.has(key));
console.log('PASS: exact restored submission retires panel; edited/missing/wrong file, absent start, other session, and un-restored drafts remain.');

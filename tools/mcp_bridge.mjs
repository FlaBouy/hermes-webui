// One bridge and one REA process per authenticated owner/conversation scope.
// Parent owns authorization, target snapshots, bounds and process-group cleanup.
import { pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';
const pkg=process.argv[2];
const {Client}=await import(pathToFileURL(`${pkg}/node_modules/@modelcontextprotocol/client/dist/index.mjs`).href);
const {StdioClientTransport}=await import(pathToFileURL(`${pkg}/node_modules/@modelcontextprotocol/client/dist/stdio.mjs`).href);
const {TOOL_CONTRACTS}=await import(pathToFileURL(`${pkg}/dist/contracts/toolContracts.js`).href);
const contracts=new Map(TOOL_CONTRACTS.map(x=>[x.name,x]));
const client=new Client({name:'biggy-rea-gui',version:'1.0.0'});
let transport=null, current=null, ready=false, closing=false;
const ownerPid=process.ppid;let lastActivity=Date.now();
const emit=row=>process.stdout.write(JSON.stringify(row)+'\n');
async function close(){if(closing)return;closing=true;clearInterval(watchdog);current?.controller.abort();const deadline=setTimeout(()=>{try{process.kill(-process.pid,'SIGKILL');}catch{process.exit(1);}},7000);try{await client.close();}finally{clearTimeout(deadline);input.close();process.exitCode=0;}}
// A hard-killed WebUI cannot run Python atexit. Its detached bridge still
// observes parent adoption and closes the owned MCP/provider session.
const watchdog=setInterval(()=>{if(process.ppid!==ownerPid||(!current&&Date.now()-lastActivity>900000))void close();},1000);
process.once('SIGTERM',()=>void close());process.once('SIGINT',()=>void close());
const input=createInterface({input:process.stdin,crlfDelay:Infinity});
input.on('close',()=>void close());
for await(const line of input){
 lastActivity=Date.now();
 if(Buffer.byteLength(line)>1048576){emit({error:'Input exceeds bound'});continue;}
 let row;try{row=JSON.parse(line);}catch{emit({error:'Invalid input JSON'});continue;}
 if(row.action==='cancel'){if(current&&current.id===row.request_id)current.controller.abort();continue;}
 if(row.action==='close'){await close();break;}
 if(current){emit({id:row.id,error:'Session busy'});continue;}
 const controller=new AbortController();current={id:row.id,controller};
 // Keep the input loop free to receive cancellation while provider work runs.
 void(async()=>{
  try{
   if(!ready){
    transport=new StdioClientTransport({command:process.execPath,args:[`${pkg}/scripts/rea.mjs`,'--mcp'],env:process.env,stderr:'pipe'});
    // Never relay provider diagnostics into owner-facing text or dump secrets.
    transport.stderr?.on('data',()=>{});
    await client.connect(transport);
    const identity=client.getServerVersion();if(identity?.name!=='rea'||identity.version!=='6.5.0')throw Error('Unexpected REA server identity');
    const advertised=[];let cursor;do{const page=await client.listTools(cursor?{cursor}:{});advertised.push(...page.tools.map(t=>t.name));cursor=page.nextCursor;}while(cursor);
    if(advertised.length!==contracts.size||advertised.some(name=>!contracts.has(name)))throw Error('MCP catalog differs from the bound installed release');
    ready=true;
   }
   let result;
   if(row.action==='catalog'){
    const tools=[];let cursor;do{const page=await client.listTools(cursor?{cursor}:{});tools.push(...page.tools);cursor=page.nextCursor;}while(cursor);
    result={tools:tools.map(x=>({name:x.name,title:x.title,description:x.description,inputSchema:x.inputSchema})),server:client.getServerVersion()};
   }else if(row.action==='call'){
    const contract=contracts.get(row.name);if(!contract)throw Error('Unknown installed operation');
    const parsed=contract.inputSchema.safeParse(row.arguments);
    if(!parsed.success)throw Error('Arguments do not satisfy the installed operation schema: '+parsed.error.issues.map(x=>x.path.join('.')+': '+x.message).slice(0,8).join('; '));
    result=await client.callTool({name:row.name,arguments:parsed.data},undefined,{signal:controller.signal,timeout:row.timeout_ms||120000});
   }else throw Error('Unknown bridge action');
   emit({id:row.id,result});
  }catch(error){emit({id:row.id,error:String(error.message).slice(0,1000),cancelled:controller.signal.aborted});}
  finally{current=null;}
 })();
}

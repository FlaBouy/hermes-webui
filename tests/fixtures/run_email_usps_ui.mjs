import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
class Node {
 constructor(doc,tag){this.ownerDocument=doc;this.tagName=tag;this.children=[];this.attributes={};this.style={};this.listeners={};this.isConnected=false;this._text='';}
 set textContent(value){this._text=String(value);this.children=[];}
 get textContent(){return this._text+this.children.map(x=>x.textContent).join(' ');}
 setAttribute(name,value){this.attributes[name]=value;}
 append(...values){for(const value of values){value.isConnected=this.isConnected;this.children.push(value);}}
 replaceChildren(...values){this._text='';this.children=[];this.append(...values);}
 addEventListener(name,fn){this.listeners[name]=fn;}
 remove(){this.isConnected=false;}
}
const doc={defaultView:{parent:{biggyEmailReadScope:()=>({profile:'biggy',accountEpoch:0})}},hidden:false,listeners:{},createElement(tag){return new Node(this,tag);},addEventListener(name,fn){this.listeners[name]=fn;}};
const container=new Node(doc,'div');container.isConnected=true;
let payload={rule:{revision:1},usps:{config:{enabled:true},quiet:false,stale:false,gaps:[],items:[],status:'Ready',heads_up_count:0}};
let reads=0;
const context={WeakMap,Set,URL,Date,fetch:async()=>{reads++;return {ok:true,json:async()=>payload};}};
const source=fs.readFileSync(process.argv[2]||'static/biggy-email-subscriptions.js','utf8').replaceAll('export function ','function ');
vm.runInNewContext(source+'\nglobalThis.uspsUi={mountUspsHeadsUp,refreshUspsHeadsUp,publishUspsSnapshot};',context);
const api=context.uspsUi,controller=api.mountUspsHeadsUp(container);await controller.refresh();const root=container.children[0];
assert.equal(root.tagName,'button');assert.equal(root.textContent,'Mail watch');assert.equal(root.children.length,0);assert.doesNotMatch(root.style.cssText,/flex-basis/);assert.match(root.title,/not established clear/);
payload={...payload,rule:{revision:2},usps:{...payload.usps,items:[{classification:'important',heads_up:true},{classification:'review'},{classification:'review',stale:true},{classification:'junk'}]}};
api.publishUspsSnapshot(doc,payload);assert.equal(root.textContent,'Mail watch2');assert.equal(root.children.length,1);assert.match(root.attributes['aria-label'],/2 previews need attention/);
api.publishUspsSnapshot(doc,{...payload,rule:{revision:1},usps:{...payload.usps,config:{enabled:false}}});assert.equal(root.textContent,'Mail watch2');
payload={...payload,rule:{revision:3},usps:{...payload.usps,quiet:true,items:[{classification:'important',heads_up:false},{classification:'review'}]}};await controller.refresh();assert.equal(root.textContent,'Mail watch · Quiet1');
payload={...payload,rule:{revision:4},usps:{...payload.usps,quiet:false,stale:true}};await controller.refresh();assert.equal(root.textContent,'Mail watch · Stale');assert.equal(root.children.length,0);
payload={...payload,rule:{revision:5},usps:{...payload.usps,stale:false,gaps:['Missing preview']}};await controller.refresh();assert.equal(root.textContent,'Mail watch · Needs attention');assert.equal(root.children.length,0);
payload={...payload,rule:{revision:6},usps:{...payload.usps,config:{enabled:false}}};await controller.refresh();assert.equal(root.textContent,'Mail watch · Paused');
controller.destroy();const before=reads;api.refreshUspsHeadsUp(doc);assert.equal(reads,before);assert.equal(root.isConnected,false);
console.log('PASS: compact Mail watch button; idle has no card/count; actionable-only badge; quiet/stale/source-failure/paused states; old-response rejection and teardown.');

const fs=require('fs'), vm=require('vm'), assert=require('assert');
const src=fs.readFileSync(process.argv[2], 'utf8');
const start=src.indexOf('    const installAutoReadSink = function () {');
const end=src.indexOf('    if (!installAutoReadSink()) {',start);
assert(start>=0&&end>start);
const wrapper=src.slice(start,end)+'\ninstallAutoReadSink();';
function check(pref){let calls=0;const root={window:{autoReadLastAssistant(){calls+=100}},localStorage:{getItem(){return pref}},S:{messages:[{role:'assistant',content:'example'}]},document:{querySelectorAll(){return [{dataset:{rawText:'example'}}]}},speakOnSmedley(){calls++},mobile:false};vm.runInNewContext(wrapper,root);root.window.autoReadLastAssistant();return calls;}
assert.equal(check(null),0,'unset preference must be silent');
assert.equal(check('false'),0,'disabled auto-read must be silent');
assert.equal(check('true'),1,'enabled auto-read must still speak');
console.log('Auto-read preference tests passed (no audio played).');

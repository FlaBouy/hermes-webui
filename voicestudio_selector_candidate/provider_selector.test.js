const assert=require('assert');
const fs=require('fs');
const path=require('path');
const {get_provider}=require('./provider_selector');

function run(){
  let passed=0,total=0;
  // default provider
  delete process.env.VOICESTUDIO_PROVIDER;
  try{total++; assert.strictEqual(get_provider(),'elevenlabs');passed++;}
  catch(e){console.error('default',e.message);}
  // env override
  process.env.VOICESTUDIO_PROVIDER='anotherprovider';
  try{total++; assert.strictEqual(get_provider(),'anotherprovider');passed++;}
  catch(e){console.error('env',e.message);}
  // config file
  const cfgPath=path.join(__dirname,'config.json');
  fs.writeFileSync(cfgPath,JSON.stringify({provider:'configprov'}));
  delete process.env.VOICESTUDIO_PROVIDER;
  try{total++; assert.strictEqual(get_provider(),'configprov');passed++;}
  catch(e){console.error('config',e.message);}
  fs.unlinkSync(cfgPath);
  // unknown provider
  process.env.VOICESTUDIO_PROVIDER='unknown';
  try{total++; get_provider(); console.error('should have failed');}
  catch(e){passed++;}
  // report
  fs.writeFileSync('test_report.txt',`${passed}/${total} passed`);
}
run();

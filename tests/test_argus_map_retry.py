"""Map acknowledgments must reflect the final render, not a superseded attempt."""
import os
from pathlib import Path
import subprocess
import json
from tests.js_source_extract import extract_function

ROOT=Path(os.environ.get('MAP_CANDIDATE',Path(__file__).resolve().parents[1]))
SOURCE=(ROOT/'static/biggy-brand.js').read_text()


def test_final_queued_render_result_drives_map_acknowledgment():
    fn=extract_function(SOURCE,'renderMapViewModel')
    script='''
const assert=require('node:assert/strict');
let mapRenderPromise=null,pendingMapViewModel=null,pendingMapCameraViewport='',lastMapViewportKey='',lastAttemptedViewportKey='',staticMapImage=null,mapZoomStep=0;
const readTravelMapCanvasViewport=()=>({width:900,height:500});
const travelMapCameraFitPlan=()=>({pendingViewport:''});
const applyTravelMapCameraFit=()=>undefined;
let jobs=[],calls=[];
const renderMapViewModelOnce=model=>{calls.push(model);return new Promise((resolve,reject)=>jobs.push({resolve,reject}));};
'''+fn+'''
(async()=>{
 for(const [first,last] of [[false,true],[true,false],[true,true],[false,false]]){
  jobs=[];calls=[];
  const original=renderMapViewModel('old-generation');
  assert.equal(renderMapViewModel('superseded'),original);
  assert.equal(renderMapViewModel('current-generation'),original);
  jobs.shift().resolve(first);await Promise.resolve();await Promise.resolve();
  assert.deepEqual(calls,['old-generation','current-generation']);
  jobs.shift().resolve(last);
  assert.equal(await original,last,'ack must reflect the final queued generation');
  assert.equal(mapRenderPromise,null);
 }
 jobs=[];const failed=renderMapViewModel('failure');jobs.shift().reject(new Error('image error'));
 await assert.rejects(failed,/image error/);assert.equal(mapRenderPromise,null);
 console.log(JSON.stringify({passed:true,network_calls:0,ui_actions:0}));
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result=subprocess.run(['node','-e',script],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
    assert json.loads(result.stdout)['passed']


def test_camera_fit_returns_its_render_for_ack_settlement():
    fn=extract_function(SOURCE,'applyTravelMapCameraFit')
    script='''
const assert=require('node:assert/strict');let lastMapViewModel={id:'same-route'},lastMapViewportKey='',pendingMapCameraViewport='',staticMapImage=null,mapRenderPromise=null,mapZoomStep=0;
const readTravelMapCanvasViewport=()=>({width:900,height:500});const travelMapCameraFitPlan=()=>({action:'render',pendingViewport:''});
const pending=Promise.resolve(true);const renderMapViewModel=()=>pending;
'''+fn+'''
assert.equal(applyTravelMapCameraFit(),pending);console.log('passed');
'''
    result=subprocess.run(['node','-e',script],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr

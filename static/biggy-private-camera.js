/* Fixed-id operator-requested viewing. No URL/name resolver or background fetch. */
import {createCameraPane} from '/static/sentinel-camera-viewer.js?v=44a40f69f72fc156';
const IDS = new Set(['camera-driveway', 'camera-back-yard']);
let current = null;
let generation = 0;

export async function runPrivateCamera(win, doc, payload) {
  if (!payload || Object.keys(payload).sort().join(',') !== 'camera_id,mode,schema'
      || payload.schema !== 'biggy.reolink.request.v1' || !IDS.has(payload.camera_id)
      || !['open', 'still', 'close'].includes(payload.mode)) {
    return {ok: false, detail: 'private camera request refused'};
  }
  if (doc.hidden || win.top !== win
      || doc.documentElement.dataset.profile && doc.documentElement.dataset.profile !== 'biggy') {
    return {ok: false, detail: 'Biggy top screen unavailable'};
  }
  if (payload.mode === 'close') {
    const owner = win[Symbol.for('biggy.sentinel.camera-pane')];
    // Target identity comes from the shared viewer factory, never a DOM title.
    if (owner?.view?.isConnected && !IDS.has(owner.cameraId)) {
      return {ok: false, detail: 'private camera viewer identity unconfirmed'};
    }
    if (!owner?.view?.isConnected || owner.view.ownerDocument !== doc || owner.cameraId !== payload.camera_id) {
      return {ok: true, detail: 'reolink:' + payload.camera_id + ':already_closed'};
    }
    ++generation; // invalidate delayed frame/decode work before releasing sources
    owner.close();
    return {ok: !owner.view.isConnected, detail: 'reolink:' + payload.camera_id + ':closed'};
  }
  const requestGeneration = ++generation;
  current?.close();
  let owned;
  owned = createCameraPane(win, doc, payload.camera_id, () => {
    if (current === owned) current = null;
  }, {fixed: true, mode: payload.mode});
  current = owned;
  const pane = doc.getElementById('argusSentinelCameraView');
  const ownsPane = () => current === owned && generation === requestGeneration && pane?.isConnected;
  const closeOwn = () => { if (current === owned) owned?.close(); };
  if (!pane || !owned) return {ok: false, detail: 'private camera pane unavailable'};

  const key = payload.camera_id === 'camera-driveway' ? 'driveway' : 'backyard';
  const expected = new URL('/api/reolink/' + key + (payload.mode === 'still' ? '.jpg' : '.mp4'), win.location.origin).href;
  if (payload.mode === 'still') {
    const image = pane.querySelector('img');
    try {
      if (!image || image.src !== expected) throw Error('still binding mismatch');
      await image.decode();
      if (!ownsPane() || !image.naturalWidth || doc.hidden) throw Error('still not observed');
    } catch {
      closeOwn(); // A delayed previous decode must never close a newer request.
      return {ok: false, detail: 'private still not received'};
    }
  } else {
    const video = pane.querySelector('video');
    if (!video || video.src !== expected || !ownsPane()) {
      closeOwn();
      return {ok: false, detail: 'private view not opened'};
    }
    // This confirms opening only. Playback/scene evidence is deliberately separate.
  }
  return {ok: true, detail: 'reolink:' + payload.camera_id + ':' + payload.mode};
}

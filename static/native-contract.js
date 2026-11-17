export function validateReleaseConfig(c) {
 if(!c || typeof c!=="object" || Array.isArray(c) || c.schemaVersion!==1 || typeof c.enabled!=="boolean")return null;
 if(Object.keys(c).some(k=>!["schemaVersion","enabled","hostOrigin","nativeOrigin","sourceRevision","mountPath"].includes(k)))return null;
 if(c.enabled===false)return Object.freeze({schemaVersion:1,enabled:false});
 const origin=s=>{try{const u=new URL(s);return typeof s==='string'&&u.protocol==='https:'&&u.origin===s&&!u.username&&!u.password&&!u.search&&!u.hash&&u.pathname==='/'&&(u.hostname==='127.0.0.1'||u.hostname==='smedley.tail061f03.ts.net');}catch{return false;}};
 if(!origin(c.hostOrigin)||c.nativeOrigin!==c.hostOrigin||c.mountPath!=='/biggy-native/'||!/^[a-f0-9]{40}$/.test(c.sourceRevision||''))return null;
 return Object.freeze({...c});
}
export function acceptRequestId(id, prior) {
 const m=typeof id==="string" && /^(?:biggy|capture)-(\d+)-(\d+)$/.exec(id);
 if(!m)return null;const epoch=Number(m[1]),seq=Number(m[2]);
 if(!Number.isSafeInteger(epoch)||!Number.isSafeInteger(seq)||seq<1)return null;
 if(prior&&(epoch<prior.epoch||(epoch===prior.epoch&&seq<=prior.seq)))return null;
 return {epoch,seq};
}

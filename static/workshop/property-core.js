import * as THREE from './vendor/three.module.js';
import {GLTFLoader} from './vendor/GLTFLoader.js';
export const MODEL_SHA='a5fc0c80ae6ca45deba78d6a497b677768bc004b19c2bab5560aedfa3a7c7aee';
export const layerNames=['Base_ground_and_floors','Walls_and_openings','Roof_and_gutters','Site_yard_and_structures','Septic','Fence_and_gates','Furniture','Fixtures_counters_appliances','Computers_and_network'];
export const counts=[26,67,15,173,3,10,55,29,32];
export const initialState=()=>({schema:'biggy.workshop.property.v1',units:'m',model_sha256:MODEL_SHA,parts:layerNames.map(name=>({name,visible:true,offset:[0,0,0]}))});
export function validateState(s){if(!s||Object.keys(s).sort().join(',')!=='model_sha256,parts,schema,units'||s.schema!=='biggy.workshop.property.v1'||s.units!=='m'||s.model_sha256!==MODEL_SHA||!Array.isArray(s.parts)||s.parts.length!==9)throw Error('Approved property build required');s.parts.forEach((p,i)=>{if(Object.keys(p).sort().join(',')!=='name,offset,visible'||p.name!==layerNames[i]||typeof p.visible!=='boolean'||!Array.isArray(p.offset)||p.offset.length!==3||p.offset.some(x=>typeof x!=='number'||!Number.isFinite(x)||Math.abs(x)>10))throw Error('All nine bounded layers required');});return structuredClone(s);}
export async function loadProperty(bytes){
 if(!(bytes instanceof ArrayBuffer)||bytes.byteLength!==5114444)throw Error('Property byte quota');
 const hash=[...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(x=>x.toString(16).padStart(2,'0')).join('');if(hash!==MODEL_SHA)throw Error('Property source hash mismatch');
 const dv=new DataView(bytes);const doc=JSON.parse(new TextDecoder().decode(new Uint8Array(bytes,20,dv.getUint32(12,true))));if(doc.buffers.some(x=>x.uri)||doc.images.some(x=>x.uri))throw Error('External resources forbidden');
 const gltf=await new GLTFLoader().parseAsync(bytes,'');const root=gltf.scene;const layers=layerNames.map((name,i)=>{const n=root.getObjectByName(name);let count=0;n?.traverse(x=>{if(x.isMesh||x.isLine||x.isPoints)count++;});if(!n||count!==counts[i])throw Error('Original layer hierarchy mismatch '+name+' '+count+' expected '+counts[i]);n.userData.originalPosition=n.position.clone();return n;});
 const meshes=[];root.traverse(n=>{if(n.isMesh||n.isLine||n.isPoints)meshes.push(n);});if(meshes.length!==410)throw Error('Mesh inventory mismatch');
 let current=initialState();function apply(s){s=validateState(s);current=structuredClone(s);s.parts.forEach((p,i)=>{layers[i].visible=p.visible;layers[i].position.copy(layers[i].userData.originalPosition).add(new THREE.Vector3(...p.offset).multiplyScalar(1/.3048));});root.updateMatrixWorld(true);}
 function dispose(){root.traverse(n=>{if(n.geometry)n.geometry.dispose();for(const m of Array.isArray(n.material)?n.material:n.material?[n.material]:[]){for(const v of Object.values(m))if(v?.isTexture){v.source?.data?.close?.();v.dispose();}m.dispose();}});root.removeFromParent();}
 return {root,layers,meshes,apply,explode(value){apply(current);if(value)layers.forEach((m,i)=>m.position.y+=(i+1)*2);},dispose,stats:()=>({layers:layers.map((n,i)=>({name:n.name,visible:n.visible,meshes:counts[i]})),meshes:meshes.length,bounds:new THREE.Box3().setFromObject(root).toArray?.()})};
}

// Health lives inside the existing Workspace document; no parent DOM or navigation.
import {mountHealth} from '/static/biggy-health.js?v=6d0fa2e9e1f1da9b99d8';
const HEALTH_THEME_TOKENS=['--bg','--surface','--text','--muted','--border','--accent','--blue','--warning','--error','--radius-sm','--radius-card','--space-1','--space-2','--space-3','--space-4','--font-ui','--font-size-xs','--font-size-sm','--font-size-md'];
function bindHealthTheme(root){
 let owner=window;try{while(owner.parent&&owner.parent!==owner&&owner.parent.location.origin===window.location.origin)owner=owner.parent;}catch{}
 const source=owner.document.documentElement;
 function sync(){const values=owner.getComputedStyle(source);for(const name of HEALTH_THEME_TOKENS){const value=values.getPropertyValue(name).trim();if(value)root.style.setProperty(name,value);}root.style.colorScheme=source.classList.contains('dark')?'dark':'light';}
 sync();const observer=new MutationObserver(sync);observer.observe(source,{attributes:true,attributeFilter:['class','style','data-skin','data-font-size']});return()=>observer.disconnect();
}
export function bindNativeWorkspaceHealth(button) {
 const doc=button?.ownerDocument,win=doc?.defaultView;
 if(!doc||win!==window||win.parent===win||!['/biggy-workspace/','/biggy-workspace','/biggy-workspace/index.html'].includes(win.location.pathname)
  ||win.frameElement?.dataset.testid!=='biggy-planner-workspace-frame'||button.id!=='open-health-dashboard'||button.dataset.nativeHealthBound==='true')return null;
 button.dataset.nativeHealthBound='true';let current=null,disposed=false;
 const style=doc.createElement('link');style.rel='stylesheet';style.href='/static/biggy-health.css?v=workspace-native-c8087e6741ea40f9';doc.head.append(style);
 function close(restoreFocus=true){
  if(!current)return;const previous=current;current=null;previous.view.dispose();previous.stopTheme();previous.root.remove();
  for(const [node,inert]of previous.inert){if(node.isConnected)node.inert=inert;}
  button.setAttribute('aria-expanded','false');if(restoreFocus&&button.isConnected)button.focus({preventScroll:true});
 }
 function open(){
  if(disposed||current||!button.isConnected)return false;
  const root=doc.createElement('section');root.style.cssText='position:fixed;inset:0;z-index:2147483000;overflow:auto;';
  root.setAttribute('aria-label','Health dashboard');
  const inert=[...doc.body.children].filter(node=>node instanceof win.HTMLElement).map(node=>[node,node.inert]);
  for(const [node]of inert)node.inert=true;
  doc.body.append(root);
  const stopTheme=bindHealthTheme(root);
  try{const view=mountHealth(root,{onBack:()=>close()});current={root,view,inert,stopTheme};button.setAttribute('aria-expanded','true');return true;}
  catch(error){stopTheme();root.remove();for(const [node,value]of inert)if(node.isConnected)node.inert=value;throw error;}
 }
 function click(event){event.preventDefault();event.stopImmediatePropagation();open();}
 function key(event){if(current&&event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();event.stopImmediatePropagation();close();}}
 function dispose(){if(disposed)return;disposed=true;close(false);button.removeEventListener('click',click);doc.removeEventListener('keydown',key,true);style.remove();}
 button.disabled=false;button.setAttribute('aria-controls','biggyHealthDashboard');button.setAttribute('aria-expanded','false');
 button.addEventListener('click',click);doc.addEventListener('keydown',key,true);win.addEventListener('pagehide',dispose,{once:true});
 return {open,close,dispose};
}

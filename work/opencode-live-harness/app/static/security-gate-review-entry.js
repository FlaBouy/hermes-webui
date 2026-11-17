import {openLocalGate} from './biggy-local-gate.js?v=gate-local-routing-1';
const open=()=>openLocalGate(document,null);
document.getElementById('openLocalGate').addEventListener('click',open);
open();

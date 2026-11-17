/* The same display-only card controls for Paperclip and Temporal. */
(() => {
  'use strict';
  const renders = new WeakMap();
  const local = new Map();
  const digest = /^[a-f0-9]{64}$/;
  const operationId = /^[a-f0-9-]{36}$/;
  const actions = [
    ['acknowledge','Acknowledge'],
    ['archive','Archive card'],
    ['restore','Restore card'],
  ];
  const el = (tag,text) => {
    const node=document.createElement(tag);
    if(text)node.textContent=text;
    return node;
  };
  function fence(key) {
    if(local.has(key))return local.get(key);
    try {
      const saved=sessionStorage.getItem(key);
      return operationId.test(saved||'') ? saved : null;
    } catch { return null; }
  }
  function reserve(key,value) {
    if(value)local.set(key,value);
    else local.delete(key);
    try {
      if(value)sessionStorage.setItem(key,value);
      else sessionStorage.removeItem(key);
    } catch {}
  }
  function button(label,handler,disabled=false) {
    const control=el('button',label);
    control.type='button';
    control.className='biggy-settings-session-control';
    control.disabled=disabled;
    control.addEventListener('click',handler);
    return control;
  }
  function mount(host,{id,idKey,read,readOperation,send,heading,changed}) {
    const token={};
    renders.set(host,token);
    const current=()=>renders.get(host)===token;
    const key='biggy.owner-card.v1.'+idKey+'.'+id;
    const status=el('p','Loading exact card status…');
    status.setAttribute('role','status');
    status.setAttribute('aria-live','polite');
    const content=el('div');
    host.replaceChildren(status,content);
    const exact=view=>view?.[idKey]===id&&digest.test(view.revision)&&typeof view.archiveAllowed==='boolean';
    function render(view) {
      if(!current())return;
      if(!exact(view))throw Error('Card identity changed');
      const title=heading?.(view);
      const state=view.disposition?.state;
      const archived=state==='archived';
      const active=!view.executionTerminal;
      const execution=String(view.executionState||'unknown').replaceAll('_',' ').toLowerCase();
      const desc=el('p','Execution · '+execution+'. Card · '+(state||'current')+'.');
      const urgent=view.pendingOwnerDecision||view.attentionState==='reconcile';
      const info=el('p',urgent?'Archiving records your disposition. The unresolved item stays in attention.':
        active?'Archiving clears the card from attention. Work continues under its existing controls.':
        'Archiving clears the card from attention and keeps the execution record in history.');
      const notices=[];
      if(view.pendingOwnerDecision)notices.push(el('p','The pending owner decision remains active until it is resolved separately.'));
      else if(view.attentionState==='reconcile')notices.push(el('p','The uncertain execution outcome still needs reconciliation.'));
      if(view.coordinatorReconciliation)notices.push(el('p','Historical predecessor · original outcome '+execution+' retained. Verified follow-up · '+(view.coordinatorReconciliation.successorId||'')+'. '+view.coordinatorReconciliation.reason));
      if(view.disposition?.at) {
        const at=typeof view.disposition.at==='number' ? view.disposition.at*1000 : view.disposition.at;
        notices.push(el('p',view.disposition.reason+' · '+new Date(at).toLocaleString()));
      }
      content.replaceChildren(...(title ? [el('h3',title)] : []),desc,info,...notices);
      const pending=fence(key);
      if(pending) {
        content.append(button('Check original disposition',()=>void observe(pending)));
        return;
      }
      if(!view.canWrite) {
        content.append(el('p','Sign in to Biggy as the owner to record a disposition.'));
        return;
      }
      const reason=el('input');
      reason.type='text';
      reason.required=true;
      reason.maxLength=240;
      reason.autocomplete='off';
      const label=el('label','Reason for disposition ');
      label.append(reason);
      const controls=el('div');
      controls.className='controls temporal-decision-controls';
      content.append(label,controls);
      for(const [action,text] of actions) {
        if(archived!==(action==='restore'))continue;
        controls.append(button(text,async()=>{
          if(!current()||fence(key))return;
          const why=reason.value.trim();
          if(!why) {
            status.textContent='Enter a brief reason for the disposition.';
            reason.focus();
            return;
          }
          const operation=crypto.randomUUID();
          reserve(key,operation);
          for(const control of controls.children)control.disabled=true;
          try {
            const reply=await send({revision:view.revision,operationId:operation,action,reason:why});
            if(!exact(reply)||reply.acceptedOperationId!==operation)throw Error('Original send unconfirmed');
            reserve(key,null);
            if(!current())return;
            status.textContent='Biggy recorded your card disposition.';
            render({...view,...reply});
            changed?.();
          } catch(error) {
            if(error.rejected) {
              reserve(key,null);
              if(current())void observe(null,'Biggy rejected this disposition. Review the refreshed card before trying again.');
            } else if(current()) {
              status.textContent='The disposition is unconfirmed. Check the original card before acting again.';
              render(view);
            }
          }
        },action==='archive'&&!view.archiveAllowed));
      }
    }
    async function observe(operation,message='') {
      if(operation) {
        let receipt;
        try { receipt=await readOperation(operation); } catch {}
        if(receipt?.[idKey]===id&&receipt.operationId===operation&&receipt.disposition?.operationId===operation) {
          reserve(key,null);
          message='Biggy confirmed the original disposition.';
          if(current())changed?.();
        } else message='The original disposition remains unconfirmed. It has not been sent again.';
      }
      try {
        const view=await read();
        if(!current())return;
        if(!exact(view))throw Error('Card identity changed');
        status.textContent=message;
        render(view);
      } catch {
        if(current())status.textContent=(message?message+' ':'')+'Biggy could not read the exact card disposition.';
      }
    }
    void observe(fence(key));
  }
  window.BiggyOwnerDisposition=Object.freeze({mount});
})();

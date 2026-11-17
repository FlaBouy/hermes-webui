/* Same-pane exact release decisions. Only the authenticated server can authorize effects. */
(() => {
  'use strict';
  const root = '/temporal/owner-actions';
  if(parent!==window)try {
    const theme=parent.document.documentElement;
    document.documentElement.classList.toggle('dark',theme.classList.contains('dark'));
    if(theme.dataset.skin)document.documentElement.dataset.skin=theme.dataset.skin;
  } catch {}
  const list = document.getElementById('decisionList');
  const status = document.getElementById('decisionStatus');
  const held = new Set();
  const known = /^[a-f0-9]{64}$/;
  const taskPattern = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/;
  const element = (tag,text) => {
    const node=document.createElement(tag);
    if(text)node.textContent=text;
    return node;
  };
  const key = proposal => 'temporal.owner-decision.v1.'+proposal.task_id+'.'+proposal.proposal_sha256;
  function reserved(proposal) {
    try { return held.has(key(proposal)) || sessionStorage.getItem(key(proposal))==='reserved'; }
    catch { return held.has(key(proposal)); }
  }
  function reserve(proposal) {
    held.add(key(proposal));
    try { sessionStorage.setItem(key(proposal),'reserved'); } catch {}
  }
  async function json(path, options) {
    const response=await fetch(root+path,{credentials:'same-origin',cache:'no-store',...options});
    const data=await response.json();
    if(!response.ok) {
      const error=Error(data.error||'Decision source unavailable');
      error.rejected=path==='/disposition'&&([400,403].includes(response.status)||data.outcome==='rejected');
      throw error;
    }
    return data;
  }
  function refreshParent() {
    if(parent!==window)try {
      parent.document.dispatchEvent(new parent.Event('biggy:temporal-owner-decision-observed'));
    } catch {}
  }
  function exact(observed,proposal) {
    return observed?.task_id===proposal.task_id && observed.proposal_sha256===proposal.proposal_sha256;
  }
  function action(label,handler,disabled=false) {
    const button=element('button',label);
    button.type='button';
    button.className='biggy-settings-session-control';
    button.disabled=disabled;
    button.addEventListener('click',handler);
    return button;
  }
  async function check(proposal,card) {
    try {
      const observed=await json('/proposal/'+encodeURIComponent(proposal.task_id));
      if(!exact(observed,proposal))throw Error('identity drift');
      if(observed.state==='AWAITING_OWNER') {
        status.textContent='Temporal recorded no decision for this exact Temporal proposal. Its original send remains unconfirmed.';
      } else {
        card.remove();refreshParent();
        status.textContent='Temporal recorded the original proposal as '+observed.state.toLowerCase().replaceAll('_',' ')+'.';
      }
    } catch {
      status.textContent='Could not confirm the original proposal. The previous request has not been replayed.';
    }
  }
  function draw(proposal,canDecide) {
    const card=element('section');card.className='temporal-decision-card';
    card.append(element('h2',proposal.task_label || proposal.task_id),
      element('p',proposal.reason),element('p',proposal.effect),
      element('p','Scope · '+proposal.scope),
      element('p','Decision due '+new Date(proposal.deadline*1000).toLocaleString()));
    const evidence=element('details');
    evidence.append(element('summary','Task and artifact evidence'),element('p',proposal.task_id),
      element('p','Artifact SHA-256 '+proposal.artifact_sha256),element('p','Proposal SHA-256 '+proposal.proposal_sha256));
    card.append(evidence);
    const controls=element('div');controls.className='temporal-decision-controls';card.append(controls);
    function showCheck() {
      controls.replaceChildren(action('Check original decision',()=>void check(proposal,card)));
    }
    if(reserved(proposal)) {
      showCheck();
      return card;
    }
    if(!canDecide)card.append(element('p','A signed Biggy owner session is required to record a decision.'));
    for(const [decision,label] of [['approve','Approve exact release'],['reject','Reject release'],['cancel','Cancel release']]) {
      controls.append(action(label,async()=>{
        if(reserved(proposal))return;
        let csrf;
        try { csrf=parent.__HERMES_CONFIG__?.csrfToken; } catch {}
        if(!csrf) {
          status.textContent='Biggy could not confirm a signed session for this decision.';
          return;
        }
        reserve(proposal);
        for(const button of controls.children)button.disabled=true;
        try {
          const response=await json('/decide',{method:'POST',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':csrf},
            body:JSON.stringify({task_id:proposal.task_id,proposal_sha256:proposal.proposal_sha256,decision})});
          if(!exact(response,proposal)||response.decision!==decision||response.state==='AWAITING_OWNER')throw Error('unconfirmed decision');
          card.remove();refreshParent();
          status.textContent='Temporal recorded your decision.';
        } catch {
          status.textContent='The decision outcome is unconfirmed. Check the original proposal.';
          showCheck();
        }
      },!canDecide));
    }
    return card;
  }
  async function load() {
    try {
      const data=await json('/pending');
      if(data.schema!=='biggy.temporal.owner-actions.v1'||!Array.isArray(data.items)||data.items.length>20)throw Error('invalid list');
      const cards=data.items.filter(item=>item?.state==='AWAITING_OWNER'&&taskPattern.test(item.task_id)&&known.test(item.proposal_sha256));
      status.textContent=cards.length?'Review the exact proposed action before deciding.':'No Temporal decision is needed from you.';
      list.replaceChildren(...cards.map(item=>draw(item,data.canDecide===true)));
    } catch {
      status.textContent='Temporal could not confirm pending owner decisions.';
    }
  }
  const picker=document.getElementById('temporalCardSelect');
  const lookup=document.getElementById('temporalCardLookup');
  const field=document.getElementById('temporalCardId');
  const disposition=document.getElementById('temporalCardDisposition');
  function openCard(id) {
    if(!taskPattern.test(id)) {
      disposition.textContent='Enter an exact Temporal task ID.';
      return;
    }
    const path='/card/'+encodeURIComponent(id);
    window.BiggyOwnerDisposition?.mount(disposition,{
      id,idKey:'taskId',read:()=>json(path),readOperation:id=>json(path+'/operations/'+id),
      heading:view=>view.taskLabel||id,
      send:body=>{
        let csrf;
        try { csrf=parent.__HERMES_CONFIG__?.csrfToken; } catch {}
        if(!csrf)throw Object.assign(Error('Signed owner session unavailable'),{rejected:true});
        return json('/disposition',{method:'POST',headers:{
          'Content-Type':'application/json','X-Hermes-CSRF-Token':csrf},
          body:JSON.stringify({...body,taskId:id})});
      },
      changed:()=>void cards(),
    });
  }
  async function cards() {
    try {
      const response=await fetch('/temporal/task-observations',{credentials:'same-origin',cache:'no-store'});
      if(!response.ok)throw Error('Task source unavailable');
      const data=await response.json();
      if(data.schema!=='biggy.temporal.task-observations.v1'||!Array.isArray(data.tasks)||data.tasks.length>30)
        throw Error('Task source unconfirmed');
      const selected=picker.value;
      picker.replaceChildren(new Option('Select a task',''));
      for(const row of data.tasks)if(taskPattern.test(row.task_id)) {
        picker.add(new Option(row.task_label+(row.owner_disposition?.state==='archived'?' · Archived card':''),row.task_id));
      }
      picker.value=selected;
    } catch {
      if(picker.options.length===1)picker.options[0].text='Recent tasks unavailable · enter an exact task ID';
    }
  }
  picker.addEventListener('change',()=>{if(picker.value)openCard(picker.value);});
  lookup.addEventListener('submit',event=>{event.preventDefault();openCard(field.value.trim());});
  function openLinkedCard() {
    const match=location.hash.match(/^#task=([A-Za-z0-9][A-Za-z0-9_.-]{0,95})$/);
    if(match) { field.value=match[1];openCard(match[1]); }
  }
  window.addEventListener('hashchange',openLinkedCard);
  openLinkedCard();
  void cards();
  void load();
})();

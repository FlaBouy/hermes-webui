/* Biggy-owned catalog content; the existing central pane owns geometry/lifecycle. */
(function () {
  'use strict';
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const LOGOS = Object.freeze({canva:'canva',zapier:'zapier',notion:'notion',figma:'figma',webflow:'webflow',wix:'wix',airtable:'airtable',clickup:'clickup',dropbox:'dropbox',vercel:'vercel',netlify:'netlify',cloudinary:'cloudinary',linear:'linear',paypal:'paypal',square:'square',github:'github',stripe:'stripe',huggingface:'huggingface',cfdocs:'cloudflare',gmail:'gmail',gcal:'googlecalendar',gsheets:'googlesheets',gdrive:'googledrive',gdocs:'googledocs'});

  function mount(root, { api } = {}) {
    if (!root || typeof api !== 'function') throw new Error('Biggy Armory is not ready.');
    let disposed=false,mode='catalog',cards=[],results=[],query='',notice='',busy=false,epoch=0,editing=null,detail=null,removing='',draft={};
    const controllers=new Set();
    let managerRead;
    const request=async(operation,body)=>{
      if(disposed)throw new Error('Armory closed.');
      const controller=new AbortController();controllers.add(controller);
      try{return await api('/api/biggy/armory/'+operation,{method:body?'POST':'GET',...(body?{body:JSON.stringify(body)}:{}),signal:controller.signal,timeoutMs:body&&operation==='validate'?75000:operation==='search'?30000:15000,retries:0,timeoutToast:false,redirect401:false});}
      finally{controllers.delete(controller);}
    };
    const button=(label,action)=>{
      const node=make('button',label,'biggy-planner-close-workspace');node.type='button';node.disabled=busy;node.addEventListener('click',action);return node;
    };
    const input=(name,value='',type='text')=>{const node=make('input',undefined,'biggy-armory-search');node.name=name;node.type=type;node.value=value;return node;};
    const label=(name,node)=>{const wrap=make('label',name,'biggy-armory-field');wrap.append(node);return wrap;};
    async function load(){
      if(disposed)return;
      const data=await request('catalog');
      if(data?.schema!=='biggy.armory.catalog.v1'||data.owner!=='biggy'||!Array.isArray(data.cards))throw Error('Catalog unavailable. Sign in to Biggy if your session expired, then retry.');
      if(data.cards.some(card=>!card||typeof card.id!=='string'||typeof card.name!=='string'||typeof card.description!=='string'))throw Error('Invalid catalog response.');
      if(!disposed)cards=data.cards;
    }
    async function perform(action,success){
      if(busy||disposed)return;busy=true;notice='Working…';const mine=epoch;render();
      try{const value=await action();if(disposed)return;if(!value||value.error)throw Error(value?.error||'Request did not complete.');await load();if(!disposed&&epoch===mine){notice=success;editing=null;detail=null;removing='';draft={};}}
      catch(error){if(!disposed){try{await load();}catch(_){}}if(!disposed&&epoch===mine)notice=String(error?.message||'Request failed. For a save, refresh before retrying; the response may have been lost.');}
      finally{busy=false;if(!disposed)render();}
    }
    function selectMode(next){if(disposed)return;mode=next;query='';detail=null;editing=null;removing='';notice='';epoch++;render();}
    function logo(card){
      const heading=make('div',undefined,'biggy-armory-card-heading');
      const fallback=make('span',card.name.slice(0,2).toUpperCase(),'biggy-armory-logo-fallback');const slug=LOGOS[card.id];
      if(slug){fallback.hidden=true;const image=make('img',undefined,['notion','vercel','github'].includes(slug)?'biggy-armory-logo biggy-armory-logo-dark':'biggy-armory-logo');image.src=`/static/biggy-armory-logos/${slug}.svg`;image.alt='';image.width=28;image.height=28;image.addEventListener('error',()=>{image.remove();fallback.hidden=false;},{once:true});heading.append(image);}
      heading.append(fallback,make('h3',card.name));return heading;
    }
    function cardNode(card){
      const article=make('article',undefined,'biggy-armory-card');article.dataset.toolId=card.id;article.append(logo(card),make('p',card.description));
      const verification=card.verification;
      if(card.last_error)article.append(make('p',card.last_error));
      const state=card.state||'saved';
      article.append(make('small',state==='validated'?`Validated ${verification?.tool_count||0} tools · ${new Date((verification?.verified_at||0)*1000).toLocaleString()}`:state==='paused'?'Paused · validation required after resume':state==='attention'?'Validation failed · needs attention':state==='catalog'?'Catalog entry · not validated':'Saved · not validated'));
      if(mode==='connections'){
        article.append(make('p',card.endpoint_host||'Account endpoint setup required'));
        if(['none','unknown'].includes(card.auth_type)&&state!=='paused')article.append(button('Validate connection',()=>perform(()=>request('validate',{id:card.id,revision:card.revision||0}),'Connection validated by MCP handshake and tool discovery. No tool was invoked.')));
        else if(state!=='paused')article.append(make('p','Account sign-in setup is not available yet.'));
        article.append(button(state==='paused'?'Resume':'Pause',()=>perform(()=>request(state==='paused'?'resume':'pause',{id:card.id,revision:card.revision||0}),state==='paused'?'Resumed. Validate before use.':'Paused. Biggy will not treat this entry as validated.')));
        article.append(button('Disconnect locally',()=>perform(()=>request('disconnect',{id:card.id,revision:card.revision||0}),'Local validation cleared. No provider grant was revoked.')));
        article.append(button('Details',()=>{detail=card;render();}));
        if(card.custom){article.append(button('Edit',()=>{editing=card;draft={name:card.name,description:card.description};mode='custom';render();}));article.append(button(removing===card.id?'Confirm remove':'Remove',()=>{if(removing!==card.id){removing=card.id;render();}else perform(()=>request('remove',{id:card.id,revision:card.revision||0}),'Custom tool removed.');}));}
      }
      return article;
    }
    function customForm(){
      const form=make('form',undefined,'biggy-armory-form');const name=input('name',draft.name??editing?.name??'');name.maxLength=80;name.required=true;
      const description=input('description',draft.description??editing?.description??'');description.maxLength=240;
      const url=input('endpoint',draft.endpoint||'','url');url.required=!editing;url.placeholder=editing?'Leave blank to keep existing endpoint':'https://example.com/mcp';
      const publicEndpoint=input('public_endpoint','','checkbox');publicEndpoint.checked=!!draft.public_endpoint;
      for(const field of [name,description,url])field.addEventListener('input',()=>{draft[field.name]=field.value;});
      publicEndpoint.addEventListener('change',()=>{draft.public_endpoint=publicEndpoint.checked;});
      form.append(make('h3',editing?'Edit custom tool':'Add custom remote tool'),label('Name',name),label('Description',description),label(editing?'Public MCP endpoint (optional replacement)':'Public MCP endpoint',url),label('This endpoint is public and contains no credentials.',publicEndpoint),make('p','Only public HTTPS endpoints are supported here. Personal URLs, tokens and account sign-in need protected credential setup.'));
      const save=button('Save tool',()=>{});save.type='submit';form.append(save);
      if(editing)form.append(button('Cancel edit',()=>{editing=null;selectMode('connections');}));
      form.addEventListener('submit',event=>{event.preventDefault();const body={name:name.value,description:description.value,endpoint:url.value.trim(),public_endpoint:publicEndpoint.checked,...(editing?{id:editing.id,revision:editing.revision}: {})};draft={...body};perform(()=>request(editing?'edit':'custom',body),'Tool saved in Biggy. Connection has not been validated.');});return form;
    }
    function renderBiggyTools() {
      const company = '954cb6d4-49db-48c6-bb7d-070786c607d3';
      const base = '/paperclip/api/companies/' + company;
      const grid = make('div', undefined, 'biggy-armory-grid');
      const section = (title, text) => {
        const card = make('article', undefined, 'biggy-armory-card');
        card.append(make('h3', title), make('p', text));
        grid.append(card);
        return card;
      };
      const navigate = (card, title, detail) => {
        const feedback = make('p', '', 'biggy-armory-status');
        feedback.setAttribute('role', 'status');
        const trigger = button(title, event => {
          if (!event.isTrusted) return;
          const name = detail.mode ? 'biggy:paperclip-tools-request' : 'biggy:paperclip-issue-request';
          const opened = !document.dispatchEvent(new CustomEvent(name, {
            cancelable: true, detail: {...detail, returnFocus: trigger},
          }));
          feedback.textContent = opened ? '' : 'Paperclip could not open in this view.';
        });
        card.append(trigger, feedback);
      };
      const connectors = section('Paperclip connectors', 'Browse Paperclip, Composio and Arcade discovery in Paperclip. Check Installed there for saved connections.');
      const connectorStatus = make('p');
      connectorStatus.setAttribute('role', 'status');
      connectors.append(connectorStatus);
      navigate(connectors, 'Open Paperclip connectors', {mode: 'apps'});
      const skills = section('Paperclip skills', 'Skills describe procedures. Connector permissions and tool tests are separate.');
      const skillStatus = make('p');
      skillStatus.setAttribute('role', 'status');
      skills.append(skillStatus);
      navigate(skills, 'Open Paperclip skills', {mode: 'skills'});
      const files = section('Task evidence', 'Results and verification stay with their Paperclip tasks. A completed run does not by itself mean its contents were reviewed for accuracy.');
      navigate(files, 'Open Paperclip tasks', {mode: 'issues'});
      navigate(files, 'Open Paperclip artifacts', {mode: 'artifacts'});
      section('Biggy’s native reads', 'Scheduled jobs, Skills, Spaces and Agent Profiles metadata were verified through Biggy Send on November 10, 2026. This test covered reading only.');
      section('Browser and desktop controls', 'General browser and desktop control is unavailable to Biggy. Existing features keep their own permissions.');
      root.append(make('h2', 'Biggy Tools'), make('p', 'Use Paperclip for work, skills, connections and task evidence.', 'biggy-armory-note'), grid);
      const read = async path => {
        const controller = new AbortController();
        controllers.add(controller);
        try {
          return await api(path, {method:'GET', signal:controller.signal, timeoutMs:7000, retries:0,
                                  timeoutToast:false, redirect401:false});
        } finally { controllers.delete(controller); }
      };
      async function refresh(event) {
        if (event) managerRead = undefined;
        refreshButton.disabled = true;
        connectorStatus.textContent = 'Checking saved connections…';
        skillStatus.textContent = 'Checking installed skills…';
        try {
          managerRead ??= Promise.allSettled([
            read(base + '/tools/connections'), read('/paperclip/api/mcp/connections'), read(base + '/skills'),
          ]);
          const [connections, mcp, skillList] = await managerRead;
          if (disposed || !grid.isConnected) return;
          const saved = connections.status === 'fulfilled' && Array.isArray(connections.value?.connections);
          const assistant = mcp.status === 'fulfilled' && Array.isArray(mcp.value);
          connectorStatus.textContent = [
            saved ? connections.value.connections.length + ' saved company connections' : 'Saved company connections unavailable',
            assistant ? mcp.value.length + ' saved assistant connections' : 'Assistant connections unavailable',
          ].join(' · ') + '. This check does not run tools.';
          const items = skillList.status === 'fulfilled' && Array.isArray(skillList.value) ? skillList.value : null;
          skillStatus.textContent = items && items.every(item => item?.companyId === company && typeof item.name === 'string')
            ? 'Installed skills: ' + (items.map(item => item.name).join(', ') || 'none') + '.'
            : 'Installed skill list unavailable.';
        } finally {
          if (!disposed && grid.isConnected) refreshButton.disabled = false;
        }
      }
      const refreshButton = button('Refresh Paperclip status', refresh);
      refreshButton.disabled = false;
      root.append(refreshButton);
      void refresh();
    }
    function render(){
      if(disposed)return;root.replaceChildren();
      const nav=make('nav',undefined,'biggy-armory-tabs');nav.setAttribute('aria-label','Tool Armory views');
      for(const [key,title] of [['catalog','Tools'],['connections','Manage connections'],['find','Find new tools'],['custom','Add custom tool']]){const tab=button(title,()=>selectMode(key));tab.disabled=false;tab.setAttribute('aria-current',mode===key?'page':'false');nav.append(tab);}
      root.append(nav);
      const status=make('p',notice,'biggy-armory-status');status.setAttribute('role','status');status.setAttribute('aria-live','polite');root.append(status);
      if(mode==='biggy'){renderBiggyTools();return;}
      if(mode==='custom'){root.append(customForm());return;}
      if(mode==='find'){
        const form=make('form',undefined,'biggy-armory-find');const field=input('query',query);field.placeholder='Search server names';field.required=true;field.maxLength=100;field.setAttribute('aria-label','Search public MCP registry');field.addEventListener('input',()=>{query=field.value;});const submit=button('Search',()=>{});submit.type='submit';form.append(field,submit,make('p','Searches public remote MCP server names. Adding saves metadata only.'));
        form.addEventListener('submit',event=>{event.preventDefault();query=field.value;const searchEpoch=epoch;perform(async()=>{const result=await request('search',{query});if(!disposed&&epoch===searchEpoch)results=result.results||[];return result;},'Search complete. Select a result to inspect it.');});root.append(form);
        const grid=make('div',undefined,'biggy-armory-grid');for(const found of results){const item=make('article',undefined,'biggy-armory-card');item.append(make('h3',found.name),make('p',found.description),make('small',found.endpoint_host),button('Details',()=>{detail=found;render();}),button('Add to Biggy',()=>perform(()=>request('add',{registry_id:found.registry_id}),'Remote tool added to Biggy. Connection has not been validated.')));grid.append(item);}root.append(grid);
      }else{
        root.append(make('p',mode==='connections'?'Validate public connections, pause, or clear local validation. Credentials and tool execution are not enabled.':'Browse catalog and saved tools. Connection validation is separate from tool execution.','biggy-armory-note'));
        const field=input('filter',query);field.placeholder='Search saved tools';field.setAttribute('aria-label','Search tools');
        const count=make('p','','biggy-armory-status');const grid=make('div',undefined,'biggy-armory-grid');
        const paint=()=>{const visible=cards.filter(card=>`${card.name} ${card.description}`.toLowerCase().includes(query.toLowerCase()));count.textContent=`${visible.length} of ${cards.length} tools.`;grid.replaceChildren(...visible.map(cardNode));};field.addEventListener('input',()=>{query=field.value;paint();});root.append(field,count,grid);paint();
      }
      if(detail){const box=make('section',undefined,'biggy-armory-detail');box.append(make('h3',detail.name),make('p',detail.description),make('p',detail.endpoint_host||''));if(detail.verification?.tool_names)box.append(make('p','Discovered tools: '+detail.verification.tool_names.join(', ')));box.append(button('Close details',()=>{detail=null;render();}));root.append(box);}
      root.append(button('Refresh saved tools',()=>perform(async()=>({ok:true}),'Saved tools refreshed.')));
    }
    render();perform(async()=>({ok:true}),'');
    return Object.freeze({selectMode,dispose(){if(disposed)return;disposed=true;epoch++;for(const controller of controllers)controller.abort();controllers.clear();root.replaceChildren();}});
  }

  window.BiggyArmory = Object.freeze({ mount });
})();

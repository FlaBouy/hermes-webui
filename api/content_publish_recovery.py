"""Independent, read-only recovery of one already-fenced existing publication.

No composer, upload, execute_job, consent renewal, or Post entry point exists.
The original submission witness stays immutable; a new read witness is explicit.
"""
import argparse,hashlib,json,os,time,uuid,math,stat,subprocess
from pathlib import Path
from urllib.parse import urlsplit
from api import content_poc as core
from api.content_publication import Publication
from api.content_publish_authority import valid
from api.content_publish_receipt_identity import valid_at_fence
from api.content_publish_execution import private_json,contract_for
from api.content_publish_browser import BrowserAdapter
from api.content_publish_session import locations

SCOPE='independent_existing_post_read_only'
ACTIONS=['read_account','read_existing_post','read_observed_image']

def admit(row,grant,hold,now):
    if (not isinstance(grant,dict) or grant.get('scope')!=SCOPE or grant.get('actions')!=ACTIONS
            or grant.get('attempt_id')!=row['id'] or grant.get('package_sha256')!=row['package']['package_sha256']
            or grant.get('profile')!=str(locations()[1]) or not grant.get('source_reference')
            or type(grant.get('expires_at')) not in (int,float) or not math.isfinite(grant['expires_at']) or grant['expires_at']<=now):
        raise core.Unavailable('Exact existing-result read authority unavailable')
    if (row.get('state')!='unknown' or row.get('post_fenced_at') is None or not row.get('execution_id')
            or not valid_at_fence(row,row.get('submission_witness'),Publication.TARGET,row['post_fenced_at'])
            or not valid(row.get('approval'),row['package'],row['id'],row['approval'].get('session_binding'),hold,readonly=True,now=now)):
        raise core.Conflict('Original fenced publication witness or read consent unavailable')
    if grant.get('lookup_existing_post') is True:
        if (grant.get('observed_post_url') or grant.get('expected_headline')!=row['package']['plan']['headline']
                or grant.get('expected_account_id')!=Publication.TARGET['account_id']
                or grant.get('expected_group_url')!='https://www.skool.com/aiworkshop'
                or grant.get('original_submission_witness_sha256')!=row['submission_witness']['sha256']
                or grant.get('original_post_fenced_at')!=row['post_fenced_at']):
            raise core.Conflict('Existing-post lookup does not bind exact approved publication')
        return None
    u=urlsplit(grant.get('observed_post_url',''))
    if (u.scheme!='https' or u.netloc!='www.skool.com' or not u.path.startswith('/aiworkshop/')
            or len(u.path)<=len('/aiworkshop/') or u.query or u.fragment):
        raise core.Conflict('Exact previously observed post URL required')
    if (grant.get('original_submission_witness_sha256')!=row['submission_witness']['sha256']
            or grant.get('original_post_fenced_at')!=row['post_fenced_at']
            or not grant.get('observed_url_evidence_reference')):
        raise core.Conflict('Read grant does not bind original observed submission')
    source=Path(grant['observed_url_evidence_reference'])
    from api.pa_planner_passive_cache import _safe_path
    _safe_path(source)
    if source.stat().st_uid!=os.getuid() or source.stat().st_size>65536:
        raise core.Conflict('Observed URL evidence ownership or bound differs')
    observed=source.read_bytes()
    if (hashlib.sha256(observed).hexdigest()!=grant.get('observed_url_evidence_sha256')
            or json.loads(observed).get('url')!=grant['observed_post_url']):
        raise core.Conflict('Previously observed exact post URL evidence changed')
    return grant['observed_post_url']


def discover_existing_post(page,headline,evidence,deadline=None):
    """Observe actual exact-title links only; native result proof still decides identity."""
    if page.url.rstrip('/')!='https://www.skool.com/aiworkshop':raise core.Conflict('Exact group required for permalink discovery')
    end=time.monotonic()+5
    while True:
        checkpoint(evidence,'discover_exact_existing_permalink',deadline)
        snapshot=page.locator('a[href]').evaluate_all("""(es,title)=>{
            if(es.length>10000)return {overflow:true,links:[]};
            return {overflow:false,links:es.filter(e=>e.innerText.trim()===title&&e.getClientRects().length).map(e=>({url:e.href,title:e.innerText.trim()}))};
        }""",headline)
        if snapshot.get('overflow'):raise core.Conflict('Existing-post link snapshot exceeds bound')
        urls=set()
        for item in snapshot['links']:
            u=urlsplit(item['url'])
            if u.scheme=='https' and u.netloc=='www.skool.com' and u.path.startswith('/aiworkshop/') and len(u.path)>len('/aiworkshop/') and not u.query and not u.fragment:urls.add(item['url'])
        if len(urls)>1:raise core.Conflict('Ambiguous exact-title existing-post permalinks')
        if len(urls)==1:
            url=urls.pop();output=evidence/'observed-existing-post-url.json'
            output.write_text(json.dumps({'url':url,'headline':headline,'group_url':page.url,'observed_at':time.time(),'source':'visible_exact_title_anchor'},indent=2)+'\n');output.chmod(0o600)
            return url,output
        if time.monotonic()+.25>end:raise core.Unavailable('No unique observed exact-title existing post permalink')
        page.wait_for_timeout(250)


def allow_request(request):
    """Server writes and cross-site navigation cannot leave this context."""
    u=urlsplit(request.url)
    return (request.method in {'GET','HEAD'} and u.scheme=='https'
            and (u.hostname=='skool.com' or (u.hostname or '').endswith('.skool.com') or u.hostname in {'fonts.googleapis.com','fonts.gstatic.com','017ae153ccc5.edge.sdk.awswaf.com'}))

def checkpoint(evidence,stage,deadline=None):
    remaining=(deadline-time.monotonic()) if deadline is not None else 30
    item={'stage':stage,'time_utc':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),'remaining_seconds':round(remaining,2)}
    (evidence/'progress.json').write_text(json.dumps(item,indent=2)+'\n')
    (evidence/'progress.json').chmod(0o600)
    with (evidence/'progress.jsonl').open('a') as history:history.write(json.dumps(item)+'\n')
    (evidence/'progress.jsonl').chmod(0o600)
    if remaining<=0:raise core.Unavailable('Independent read total deadline exceeded at '+stage)
    return min(30000,max(1,int(remaining*1000)))


def header_avatar(page,group_selector,evidence=None,deadline=None,*,read_index=None,read_digest=None):
    # Click qualification requires unique real hit; covered post reads retain prior index+hash.
    if (read_index is None)!=(read_digest is None):raise core.Conflict('Incomplete prior navbar read identity')
    if evidence is not None:checkpoint(evidence,'header_heading_snapshot',deadline)
    headings=page.locator(group_selector).evaluate_all("es=>es.map(e=>{const r=e.getBoundingClientRect();return {visible:!!e.getClientRects().length,x:r.x,y:r.y,width:r.width,height:r.height}})")
    if len(headings)!=1 or not headings[0]['visible']:raise core.Conflict('Unique observed group identity unavailable')
    labels=page.get_by_text('AI Workshop',exact=True).evaluate_all("es=>es.filter(e=>Array.from(e.childNodes).filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim()==='AI Workshop').map(e=>{const r=e.getBoundingClientRect();return {visible:!!e.getClientRects().length,x:r.x,y:r.y,width:r.width,height:r.height}}).filter(r=>r.visible&&r.y>=0&&r.width>0&&r.height>0&&r.height<=80)")
    if not labels:raise core.Conflict('Observed top navbar group label unavailable')
    top=min(v['y'] for v in labels);top_labels=[v for v in labels if abs(v['y']-top)<1]
    unique={(v['x'],v['y'],v['width'],v['height']):v for v in top_labels}
    if len(unique)!=1:raise core.Conflict('Top navbar group label is ambiguous')
    box=next(iter(unique.values()))
    expression="""es=>es.map((e,index)=>{const r=e.getBoundingClientRect(),images=e.querySelectorAll('img'),style=getComputedStyle(e),x=r.x+r.width/2,y=r.y+r.height/2,hit=document.elementFromPoint(x,y);let opacity=1,node=e,depth=0;while(node&&depth++<24){opacity*=Number(getComputedStyle(node).opacity);node=node.parentElement}return {index,tag:e.tagName,role:e.getAttribute('role'),visible:!!e.getClientRects().length&&style.visibility!=='hidden',x:r.x,y:r.y,width:r.width,height:r.height,image_count:images.length,alt:images.length===1?images[0].getAttribute('alt'):null,source:images.length===1?images[0].getAttribute('src'):null,pointer_events:style.pointerEvents,opacity,center_in_view:x>=0&&x<innerWidth&&y>=0&&y<innerHeight,hit_within:hit?.closest('button')===e,hit_tag:hit?.tagName,hit_classes:hit?.className}})"""
    selector='button:has(img)'
    if evidence is not None:checkpoint(evidence,'header_buttons_snapshot',deadline)
    snapshots=page.locator(selector).evaluate_all(expression)
    def qualifies(v):
        return (v['visible'] and v['width']>0 and v['height']>0 and v['image_count']==1
                and v['pointer_events']!='none' and v['opacity']>0 and v['center_in_view']
                and (v['hit_within'] if read_index is None else v['index']==read_index and hashlib.sha256((v.get('source') or '').encode()).hexdigest()==read_digest)
                and v['x']>=box['x']+box['width'] and abs(v['y']+v['height']/2-box['y']-box['height']/2)<=max(48,box['height']*2))
    candidates=[v for v in snapshots if qualifies(v)]
    if evidence is not None:
        record=evidence/'header-candidates.json';record.write_text(json.dumps({'heading':box,'qualified_group_identity':headings[0],'rendered_group_labels':labels,'candidates':snapshots,'eligible_count':len(candidates)},indent=2)+'\n');record.chmod(0o600)
    if len(candidates)!=1 or not candidates[0].get('source'):raise core.Conflict('Unique topmost navbar account control unavailable; post authors are not identity proof')
    observed=candidates[0];node=page.locator(selector).nth(observed['index'])
    if evidence is not None:checkpoint(evidence,'header_anchor_revalidate',deadline)
    current=node.evaluate('(e)=>('+expression+')([e])[0]',timeout=1500)
    current['index']=observed['index']
    if (not qualifies(current) or current['tag']!='BUTTON' or current['role']!=observed['role']
            or current['source']!=observed['source']):raise core.Conflict('Navbar account changed during bounded snapshot')
    return node,hashlib.sha256(current['source'].encode()).hexdigest()


def read_account_anchor(page,locator,digest,post_url,qualified_at):
    anchor=locator.element_handle(timeout=1500)
    if anchor is None:raise core.Conflict('Qualified navbar anchor disappeared')
    document=anchor.evaluate_handle('e=>e.ownerDocument')
    def close():
        for handle in (document,anchor):
            try:handle.dispose()
            except Exception:pass
    def guard():
        try:
            if page.is_closed() or page.url!=post_url or not 0<=time.time()-qualified_at<=180:return False
            observed=anchor.evaluate("(e,doc)=>({connected:e.isConnected&&e.ownerDocument===doc&&doc===document,tag:e.tagName,sources:Array.from(e.querySelectorAll('img')).map(i=>i.getAttribute('src'))})",document)
            sources=observed.get('sources',[])
            return observed.get('connected') is True and observed.get('tag')=='BUTTON' and len(sources)==1 and isinstance(sources[0],str) and hashlib.sha256(sources[0].encode()).hexdigest()==digest
        except Exception:return False
    guard.close=close
    if not guard():close();raise core.Conflict('Fresh independent navbar account anchor changed')
    return guard


def qualify_account(page,post_url,evidence,group_selector,deadline=None):
    group='https://www.skool.com/aiworkshop'
    if page.url.rstrip('/')!=group:raise core.Conflict('Exact group identity qualification page required')
    checkpoint(evidence,'qualify_header',deadline)
    avatar,digest=header_avatar(page,group_selector,evidence,deadline)
    header_index=avatar.evaluate("e=>Array.from(document.querySelectorAll('button')).filter(n=>n.querySelector('img')).indexOf(e)",timeout=1500)
    avatar.click(timeout=min(10000,checkpoint(evidence,'open_account_menu',deadline)))
    link=page.get_by_role('link',name='Profile',exact=True)
    if link.count()==1 and link.is_visible():
        own=urlsplit(link.get_attribute('href') or '').path
        if own!='/@rick-messer-2585':raise core.Conflict('Authenticated own profile differs')
        avatar.click(timeout=min(10000,checkpoint(evidence,'close_account_menu',deadline)))
    else:
        control=page.get_by_text('Profile',exact=True)
        if control.count()!=1 or not control.is_visible():raise core.Conflict('Unique own-profile menu witness unavailable')
        control.click(timeout=min(10000,checkpoint(evidence,'open_own_profile',deadline)));page.wait_for_url('**/@*',timeout=min(10000,checkpoint(evidence,'wait_own_profile',deadline)))
        if urlsplit(page.url).path!='/@rick-messer-2585':raise core.Conflict('Authenticated own profile differs')
    if page.url.rstrip('/')!=group:page.goto(group,wait_until='domcontentloaded',timeout=checkpoint(evidence,'return_group',deadline))
    if header_avatar(page,group_selector,evidence,deadline)[1]!=digest:raise core.Conflict('Own-account avatar changed before result navigation')
    page.goto(post_url,wait_until='domcontentloaded',timeout=checkpoint(evidence,'navigate_existing_post',deadline))
    if header_avatar(page,group_selector,evidence,deadline,read_index=header_index,read_digest=digest)[1]!=digest:raise core.Conflict('Own-account avatar changed on result page')
    if page.url!=post_url:raise core.Conflict('Exact observed post changed during account qualification')
    node,digest=header_avatar(page,group_selector,evidence,deadline,read_index=header_index,read_digest=digest);qualified_at=time.time()
    guard=read_account_anchor(page,node,digest,post_url,qualified_at)
    picture=evidence/'independent-account.png';page.screenshot(path=str(picture),full_page=False,mask=[page.locator('input[type=password]')],timeout=5000);picture.chmod(0o600)
    return guard,{'account_id':Publication.TARGET['account_id'],'own_profile_path':'/@rick-messer-2585','avatar_sha256':digest,'qualified_at':qualified_at,'evidence_reference':str(picture)}

def verify_page(workflow,row,grant,page,evidence,*,adapter_class=BrowserAdapter,deadline=None):
    """Independently qualified page, original immutable artifact, native verifier."""
    contract=contract_for(workflow.root)
    post_url=grant['observed_post_url'];guard,identity=qualify_account(page,post_url,evidence,contract.group_title,deadline)
    session=str(uuid.uuid4());token=uuid.uuid4().hex
    original_witness=core.digest(row['submission_witness']);original_fence=row['post_fenced_at']
    def artifact(plan):
        raw,_=workflow.store.artifact(plan['selection']['job_id'])
        return {'bytes':raw,'filename':'approved-'+plan['graphic_sha256'][:12]+'.png'}
    class ObservedAdapter(adapter_class):
        def exact_https_source_diagnostic(self,source,approved,qualification,source_guard):
            proof=super().exact_https_source_diagnostic(source,approved,qualification,source_guard)
            if qualification.get('published_full_resolution') is True and isinstance(proof.get('_published_png_bytes'),bytes):
                picture=evidence/'observed-full-resolution.png';picture.write_bytes(proof['_published_png_bytes']);picture.chmod(0o600)
                metadata={'actual_observed_source':source,'source_kind':qualification.get('source_kind','observed_dom_image'),'observed_png_sha256':hashlib.sha256(proof['_published_png_bytes']).hexdigest()}
                output=evidence/'observed-full-resolution-source.json';output.write_text(json.dumps(metadata,indent=2)+'\n');output.chmod(0o600)
            return proof
        def exact_https_resource_diagnostic(self,locator,approved,qualification):
            proof=super().exact_https_resource_diagnostic(locator,approved,qualification)
            if qualification.get('published_full_resolution') is True and isinstance(proof.get('_published_png_bytes'),bytes):
                picture=evidence/'observed-full-resolution.png';picture.write_bytes(proof['_published_png_bytes']);picture.chmod(0o600)
                metadata={'observed_dom_source':locator.evaluate('e=>e.currentSrc||e.src'),'observed_png_sha256':hashlib.sha256(proof['_published_png_bytes']).hexdigest()}
                source=evidence/'observed-full-resolution-source.json';source.write_text(json.dumps(metadata,indent=2)+'\n');source.chmod(0o600)
            return proof
        def _published_media_proof(self,*args,**kwargs):
            checkpoint(evidence,'verify_native_media',deadline)
            image=args[0]
            snapshot=image.evaluate_all("""es=>es.slice(0,3).map(e=>{const r=e.getBoundingClientRect(),hit=document.elementFromPoint(Math.max(0,Math.min(innerWidth-1,r.x+r.width/2)),Math.max(0,Math.min(innerHeight-1,r.y+r.height/2)));return {tag:e.tagName,classes:e.className,source:e.tagName==='IMG'?(e.currentSrc||e.src):getComputedStyle(e).backgroundImage,rect:{x:r.x,y:r.y,width:r.width,height:r.height},hit_tag:hit?.tagName,hit_classes:hit?.className,hit_within:e===hit||e.contains(hit),ancestors:[e.parentElement,e.parentElement?.parentElement,e.parentElement?.parentElement?.parentElement].filter(Boolean).map(n=>({tag:n.tagName,classes:n.className,role:n.getAttribute('role')}))}})""")
            details=evidence/'native-media-before-action.json';details.write_text(json.dumps({'count':image.count(),'images':snapshot},indent=2)+'\n');details.chmod(0o600)
            popups=[];downloads=[]
            self.page.on('popup',lambda popup:popups.append(popup))
            self.page.on('download',lambda item:downloads.append(item))
            def visible_images():
                return self.page.locator('img').evaluate_all("es=>es.filter(e=>{const r=e.getBoundingClientRect();return e.currentSrc.startsWith('https://assets.skool.com')&&r.width>100&&r.height>100}).slice(0,20).map(e=>{const r=e.getBoundingClientRect();return {src:e.currentSrc,alt:e.alt,naturalWidth:e.naturalWidth,naturalHeight:e.naturalHeight,rect:{x:r.x,y:r.y,width:r.width,height:r.height},visible:!!e.getClientRects().length,modal_role:e.closest('[role=dialog]')?.getAttribute('role')}})")
            before=visible_images()
            public={'attachment':image.evaluate("e=>({html:e.outerHTML.slice(0,5000),parent_html:e.parentElement?.outerHTML.slice(0,7000),nearest_link:e.closest('a[href]')?.href})"),
                'image_metadata':self.page.locator('meta[property="og:image"],meta[property="og:url"],meta[name="twitter:image"],link[rel="image_src"],link[rel="canonical"]').evaluate_all("es=>es.map(e=>({tag:e.tagName,property:e.getAttribute('property'),value:e.getAttribute('content')||e.getAttribute('href')}))")}
            output=evidence/'public-image-controls.json';output.write_text(json.dumps(public,indent=2)+'\n');output.chmod(0o600)
            trace_handle=image.evaluate_handle("e=>{const trace=[];for(const type of ['pointerdown','pointerup','click'])document.addEventListener(type,event=>{const t=event.target;trace.push({type,x:event.clientX,y:event.clientY,trusted:event.isTrusted,target_tag:t.tagName,target_classes:typeof t.className==='string'?t.className:'',path:event.composedPath().slice(0,10).map(n=>({tag:n.tagName||'#document',classes:typeof n.className==='string'?n.className:'',role:n.getAttribute?.('role'),aria_disabled:n.getAttribute?.('aria-disabled')}))})},{capture:true,passive:true});return trace}")
            try:proof=super()._published_media_proof(*args,**kwargs)
            finally:
                metadata={'before_images':before,'after_images':visible_images(),'pointer_trace':trace_handle.evaluate('items=>items.slice(-12)'),'popups':[{'url':item.url} for item in popups],'downloads':[{'url':item.url,'suggested_filename':item.suggested_filename} for item in downloads]}
                trace_handle.dispose()
                output=evidence/'actual-media-events.json';output.write_text(json.dumps(metadata,indent=2)+'\n');output.chmod(0o600)
            checkpoint(evidence,'native_media_verified',deadline)
            return proof
    driver=ObservedAdapter(page,contract,workflow.publisher_jobs if hasattr(workflow,'publisher_jobs') else None,artifact,
        lambda execution,phase:phase=='reconcile_readonly' and guard() is True,evidence,session,
        account_guard=guard,avatar_witness=identity['avatar_sha256'],page_token=token)
    driver.result_identity_guard=lambda:guard() is True and page.url==post_url
    checkpoint(evidence,'native_result_read',deadline)
    try:result=driver._settled_result(row)
    finally:guard.close()
    observation=result.setdefault('observation',{})
    if result.get('state')=='published':
        if observation.get('post_url')!=post_url or observation.get('published_media_proof',{}).get('exact_pixels') is not True:
            raise core.Conflict('Independent result lacks exact observed URL and full pixel proof')
        witness={'scope':SCOPE,'attempt_id':row['id'],'dispatch_id':row['dispatch_id'],'execution_id':row['execution_id'],
            'package_sha256':row['package']['package_sha256'],'original_submission_witness_sha256':row['submission_witness']['sha256'],
            'original_post_fenced_at':original_fence,'read_session':session,'read_page_token':token,
            'observed_post_url':post_url,'identity':identity,'observed_at':time.time(),
            'media_proof_sha256':core.digest(observation['published_media_proof']),'allowed_actions':ACTIONS}
        witness['sha256']=core.digest(witness);observation['independent_read_witness']=witness
        result['publication_origin']='independent_existing_post_exact_pixels'
    assert original_witness==core.digest(row['submission_witness']) and original_fence==row['post_fenced_at']
    return dict(result,attempt_id=row['id'],execution_id=row['execution_id'],package_sha256=row['package']['package_sha256'])

def validate_independent_result(row,result,post_url,now):
    if result.get('state')!='published':return
    observation=result.get('observation',{});witness=observation.get('independent_read_witness',{})
    content={key:value for key,value in witness.items() if key!='sha256'}
    proof=observation.get('published_media_proof',{})
    if (witness.get('sha256')!=core.digest(content) or witness.get('scope')!=SCOPE
            or witness.get('attempt_id')!=row['id'] or witness.get('dispatch_id')!=row['dispatch_id']
            or witness.get('execution_id')!=row['execution_id'] or witness.get('package_sha256')!=row['package']['package_sha256']
            or witness.get('original_submission_witness_sha256')!=row['submission_witness']['sha256']
            or witness.get('original_post_fenced_at')!=row['post_fenced_at']
            or not witness.get('read_session') or witness['read_session']==row['submission_witness']['session_binding']
            or not witness.get('read_page_token') or witness['read_page_token']==row['submission_witness']['page_token']
            or witness.get('observed_post_url')!=post_url or observation.get('post_url')!=post_url
            or witness.get('allowed_actions')!=ACTIONS or witness.get('identity',{}).get('account_id')!=Publication.TARGET['account_id']
            or witness.get('identity',{}).get('own_profile_path')!='/@rick-messer-2585'
            or not 0<=now-witness.get('observed_at',0)<=180
            or witness.get('media_proof_sha256')!=core.digest(proof)
            or proof.get('exact_pixels') is not True or proof.get('width')!=1536 or proof.get('height')!=1024
            or proof.get('approved_png_sha256')!=row['package']['plan']['graphic_sha256']):
        raise core.Conflict('Independent existing-result witness failed validation')


def diagnose_page(page,evidence,deadline):
    session=None
    try:
        checkpoint(evidence,'diagnostic_before_compositor',deadline)
        session=page.context.new_cdp_session(page)
        rendered=session.send('Page.captureScreenshot',{'format':'png','fromSurface':True,'captureBeyondViewport':False})
        import base64
        picture=evidence/'baseline-compositor.png';picture.write_bytes(base64.b64decode(rendered['data']));picture.chmod(0o600)
        checkpoint(evidence,'diagnostic_compositor_saved',deadline)
        expression="""(()=>({ready:document.readyState,url:location.origin+location.pathname,title:document.title,groupHeadings:Array.from(document.querySelectorAll('a[href=\"/aiworkshop\"]')).slice(0,12).map(e=>({text:(e.textContent||'').trim().slice(0,100),visible:!!e.getClientRects().length})),buttonCount:document.querySelectorAll('button').length}))()"""
        checkpoint(evidence,'diagnostic_before_native_runtime',deadline)
        observed=session.send('Runtime.evaluate',{'expression':expression,'returnByValue':True,'awaitPromise':False,'timeout':3000})
        output=evidence/'native-header-diagnostic.json';output.write_text(json.dumps(observed,indent=2)+'\n');output.chmod(0o600)
        checkpoint(evidence,'diagnostic_native_runtime_saved',deadline)
        return {'state':'unknown','diagnostic_only':True,'evidence_reference':str(picture),'native_diagnostic_reference':str(output)}
    finally:
        if session is not None:
            try:session.detach()
            except Exception:pass


def run(grant_path,*,playwright_factory=None):
    from api.content_runtime import adapter_for_home
    from api.content_simple_engine import Workflow
    from api.content_simple import dedicated_publisher
    from playwright.sync_api import sync_playwright
    runtime,profile=locations();qualification=private_json(runtime/'publication-recovery-code.json')
    if not qualification or qualification.get('scope')!=SCOPE or qualification.get('sha256')!=hashlib.sha256(Path(__file__).read_bytes()).hexdigest():raise core.Unavailable('Qualified read-only recovery implementation required')
    grant=private_json(Path(grant_path));home=runtime.parent.parent.parent
    workflow=Workflow(runtime.parent/'simple-workflow',adapter=adapter_for_home(home,mode='owner',actor='authenticated_owner'),allow_mock=False)
    publisher=dedicated_publisher(workflow);row=publisher.jobs.read(grant['attempt_id'])
    hold=private_json(runtime/'owner-browser-hold.json');url=admit(row,grant,hold,time.time())
    ready=private_json(runtime/'ready.json')
    if not ready or ready.get('browser_started') is not False or ready.get('profile')!=str(profile):raise core.Conflict('Existing task-owned browser must be stopped before isolated recovery')
    from api.pa_planner_passive_cache import _safe_path
    _safe_path(profile)
    if profile.stat().st_uid!=os.getuid() or stat.S_IMODE(profile.stat().st_mode)!=0o700:raise core.Conflict('Task-owned profile ownership changed')
    lock=profile/'SingletonLock'
    if lock.exists() or lock.is_symlink():raise core.Conflict('Task-owned browser profile is already in use')
    processes=subprocess.check_output(['ps','-axo','command='],text=True)
    if any('--user-data-dir='+str(profile) in command for command in processes.splitlines()):raise core.Conflict('Task-owned profile has a live browser process')
    release=private_json(runtime/'publication-execution-code.json')
    required={'content_publish_receipt_identity','content_publish_receipt_wait','content_publish_jobs','content_publish_browser','content_publish_authority','content_publish_contract','content_publish_execution'}
    if not release or set(release.get('files',{}))!=required:raise core.Unavailable('Complete qualified verifier dependencies required')
    for name,digest in release['files'].items():
        dependency=Path(__file__).with_name(name+'.py')
        if dependency.is_symlink() or dependency.stat().st_uid!=os.getuid() or dependency.stat().st_mode&0o022 or hashlib.sha256(dependency.read_bytes()).hexdigest()!=digest:raise core.Unavailable('Qualified verifier dependency changed: '+name)
    with workflow.store.db() as db:
        raw=db.execute('SELECT payload FROM jobs WHERE id=?',(row['id'],)).fetchone()[0]
    payload_sha=hashlib.sha256(raw.encode()).hexdigest()
    evidence=workflow.root/'publication-evidence'/row['id']/('independent-read-'+uuid.uuid4().hex);evidence.mkdir(mode=0o700)
    import faulthandler
    trace=(evidence/'own-python-stacks.txt').open('x');(evidence/'own-python-stacks.txt').chmod(0o600)
    faulthandler.dump_traceback_later(10,repeat=True,file=trace)
    blocked=[];asset_gets=[];deadline=time.monotonic()+75
    checkpoint(evidence,'before_playwright',deadline)
    with (playwright_factory or sync_playwright)() as engine:
        checkpoint(evidence,'before_headless_launch',deadline)
        try:
            context=engine.chromium.launch_persistent_context(str(profile),channel='chrome',headless=True,accept_downloads=False,service_workers='block',viewport={'width':1280,'height':900},timeout=min(30000,checkpoint(evidence,'launch_headless_chrome',deadline)))
        except BaseException as error:
            (evidence/'startup-failure.json').write_text(json.dumps({'type':type(error).__name__,'reason':str(error)[:300]},indent=2)+'\n');(evidence/'startup-failure.json').chmod(0o600)
            raise
        checkpoint(evidence,'headless_context_ready',deadline)
        def filter_request(route):
            if allow_request(route.request):
                if urlsplit(route.request.url).hostname=='assets.skool.com':asset_gets.append({'url':route.request.url,'resource_type':route.request.resource_type})
                route.continue_()
            else:
                blocked.append({'method':route.request.method,'host':urlsplit(route.request.url).hostname,'path':urlsplit(route.request.url).path[:200],'resource_type':route.request.resource_type})
                route.abort()
        context.route('**/*',filter_request)
        # An intercepted WebSocket has NO upstream unless connect_to_server is called.
        # Do not call synchronous close from this event-loop callback.
        context.route_web_socket('**/*',lambda ws:None)
        own_pages=[]
        context.on('page',lambda page:own_pages.append(page))
        page=context.pages[0] if len(context.pages)==1 else None
        if page is None:context.close();raise core.Conflict('No unique isolated initial recovery page')
        try:
            get_errors=[];page_errors=[]
            page.on('pageerror',lambda error:page_errors.append(str(error).splitlines()[0][:250]))
            def response_error(response):
                if response.request.method=='GET' and response.status>=400:
                    value=urlsplit(response.url);get_errors.append({'host':value.hostname,'path':value.path[:200],'status':response.status})
            page.on('response',response_error)
            page.set_default_timeout(10000);page.goto('https://www.skool.com/aiworkshop',wait_until='domcontentloaded',timeout=checkpoint(evidence,'navigate_group',deadline))
            effective_grant=grant
            if grant.get('lookup_existing_post') is True:
                url,observed_path=discover_existing_post(page,grant['expected_headline'],evidence,deadline)
                effective_grant=dict(grant,observed_post_url=url,observed_url_evidence_reference=str(observed_path),observed_url_evidence_sha256=hashlib.sha256(observed_path.read_bytes()).hexdigest())
            result=diagnose_page(page,evidence,deadline) if grant.get('diagnostic_only') is True else verify_page(workflow,row,effective_grant,page,evidence,deadline=deadline)
        except BaseException as error:
            failure={'type':type(error).__name__,'reason':str(error)[:300],'url':page.url.split('?')[0].split('#')[0],'last_read_stage':json.loads((evidence/'progress.json').read_text()).get('stage')}
            try:
                picture=evidence/'recovery-stopped.png';page.screenshot(path=str(picture),full_page=False,mask=[page.locator('input[type=password]')],timeout=5000);picture.chmod(0o600);failure['evidence_reference']=str(picture)
                failure['controls']=page.locator('button,[role=dialog]').evaluate_all("es=>es.filter(e=>e.getClientRects().length).slice(0,40).map(e=>({tag:e.tagName,role:e.getAttribute('role'),text:e.tagName==='BUTTON'?(e.innerText||'').slice(0,100):null,classes:e.className}))")
            except Exception as capture_error:
                failure['screenshot_error']=type(capture_error).__name__
                # Own isolated headless target only; outer supervisor bounds CDP.
                if page.url.startswith('https://www.skool.com/aiworkshop'):
                    session=None
                    try:
                        checkpoint(evidence,'failure_compositor_capture')
                        session=context.new_cdp_session(page)
                        image=session.send('Page.captureScreenshot',{'format':'png','fromSurface':True,'captureBeyondViewport':False})
                        import base64
                        picture=evidence/'recovery-stopped-compositor.png';picture.write_bytes(base64.b64decode(image['data']));picture.chmod(0o600);failure['evidence_reference']=str(picture)
                    except Exception as compositor_error:failure['compositor_error']=type(compositor_error).__name__
                    finally:
                        if session is not None:
                            try:session.detach()
                            except Exception:pass
            (evidence/'failure.json').write_text(json.dumps(failure,indent=2)+'\n');(evidence/'failure.json').chmod(0o600)
            raise
        finally:
            (evidence/'blocked-requests.json').write_text(json.dumps(blocked[:100],indent=2)+'\n');(evidence/'blocked-requests.json').chmod(0o600)
            errors=evidence/'public-read-errors.json';errors.write_text(json.dumps({'get_errors':get_errors[:50],'page_errors':page_errors[:20]},indent=2)+'\n');errors.chmod(0o600)
            assets=evidence/'actual-asset-requests.json';assets.write_text(json.dumps(asset_gets[:100],indent=2)+'\n');assets.chmod(0o600)
            checkpoint(evidence,'close_headless_context')
            context.set_offline(True)
            context.unroute_all(behavior='ignoreErrors')
            context.close()
            checkpoint(evidence,'headless_context_closed')
    faulthandler.cancel_dump_traceback_later();trace.close()
    (evidence/'result.json').write_text(json.dumps(result,indent=2)+'\n');(evidence/'result.json').chmod(0o600)
    if grant.get('diagnostic_only') is True:
        return dict(result,id=row['id'],post_fenced_at=row['post_fenced_at'])
    # Revalidate current owner read authority and immutable package before CAS acceptance.
    admit(publisher.jobs.read(row['id']),private_json(Path(grant_path)),private_json(runtime/'owner-browser-hold.json'),time.time())
    if grant.get('lookup_existing_post') is True:
        current=observed_path.read_bytes()
        if hashlib.sha256(current).hexdigest()!=effective_grant['observed_url_evidence_sha256'] or json.loads(current).get('url')!=url:
            raise core.Conflict('Observed existing-post URL evidence changed before result acceptance')
    publisher.jobs._current(row['package'])
    validate_independent_result(row,result,url,time.time())
    return publisher.jobs.record_result(row['id'],result,expected_payload_sha256=payload_sha)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('grant');args=parser.parse_args();value=run(args.grant);print(json.dumps({key:value.get(key) for key in ['id','state','external_verified','post_fenced_at','publication_origin']},indent=2))

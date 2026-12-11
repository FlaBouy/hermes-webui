"""Read-only qualification of the installed image publisher's DOM contract.

Selectors are observations supplied by the source owner, never permissions.
Qualification checks the real page and an existing own-author/category post.
No fill, upload, submit, navigation or browser-storage access is exposed here.
"""
from dataclasses import asdict
import json
import time
from pathlib import Path
from urllib.parse import urlsplit, urljoin
from api import content_poc as core
from api.content_publication import Publication
from api.content_publish_browser import Contract

def qualify(page, values, identity, evidence_dir, *, clock=time.time):
    if (not isinstance(identity, dict) or identity.get('authenticated_account_id') != Publication.TARGET['account_id']
            or not all(identity.get(k) is True for k in ['account_verified','group_verified','category_verified'])
            or not callable(identity.get('_guard')) or identity['_guard']() is not True):
        raise core.Unavailable('Fresh exact-account/group/category proof required')
    url=urlsplit(page.url)
    if url.scheme!='https' or url.hostname!='www.skool.com' or url.path.rstrip('/')!='/aiworkshop':
        raise core.Conflict('Exact group page required')
    contract=Contract(**values)
    if not contract.qualification_reference or contract.qualification_reference.startswith('LOCAL_'):
        raise core.Unavailable('Real observed selector reference required')
    def one(selector, root=None):
        n=(root or page).locator(selector)
        if n.count()!=1 or not n.is_visible():raise core.Conflict('Control absent or ambiguous: '+selector[:120])
        return n
    if one(contract.group_title).inner_text().strip()!='AI Workshop':raise core.Conflict('Group heading changed')
    category=one(contract.feed_category)
    if (category.inner_text().strip()!='Local AI/Setup 🤖' or category.get_attribute('id')!='chip-filter-chip-'+Publication.TARGET['category_id']):
        raise core.Conflict('Category ID/label changed')
    root=one(contract.composer)
    if one(contract.title,root).get_attribute('placeholder')!='Title':raise core.Conflict('Title control changed')
    editor=one(contract.body,root)
    if contract.body_contenteditable and editor.get_attribute('contenteditable')!='true':raise core.Conflict('Body editor changed')
    Path(evidence_dir).mkdir(parents=True,exist_ok=True,mode=0o700)
    diagnostic=Path(evidence_dir)/'publication-qualified-controls.json'
    diagnostic.write_text(json.dumps({'root':root.evaluate('e=>({tag:e.tagName,classes:e.className})'),'buttons':root.locator('button').evaluate_all("es=>es.map(e=>({text:e.textContent,innerText:e.innerText,visible:!!e.getClientRects().length}))"),'post_count':root.locator(contract.post_button).count()},indent=2));diagnostic.chmod(0o600)
    post=one(contract.post_button,root)
    if post.inner_text().strip().casefold()!='post' or post.evaluate('e=>e.tagName')!='BUTTON':raise core.Conflict('Post control changed')
    if contract.file_input is None:raise core.Unavailable('Observed native image input required')
    file=root.locator(contract.file_input)
    if file.count()!=1 or file.get_attribute('type')!='file':raise core.Conflict('Native image input changed')
    samples=[]
    sample_failures=[]
    from api.content_publish_execution import private_json
    candidate=private_json(Path(evidence_dir)/'publisher-contract-candidate.json') or {}
    sample_href=candidate.get('sample_permalink')
    if sample_href:
        from api.content_publish_diagnostic import classify,read_editor
        if one(contract.title,root).input_value() or not contract.body_contenteditable or classify(read_editor(one(contract.body,root)))!='structural_empty' or root.locator(contract.file_input).evaluate('e=>e.files.length'):
            raise core.Conflict('Existing composer content preserved; sample navigation stopped')
        links=page.locator('a[href]').evaluate_all("es=>es.map(e=>e.getAttribute('href'))")
        if sample_href not in links or not sample_href.startswith('/aiworkshop/') or '?'in sample_href or '#'in sample_href:raise core.Conflict('Sample URL was not observed in current group')
        page.goto('https://www.skool.com'+sample_href,wait_until='domcontentloaded',timeout=30000)
        page.locator(contract.published_post).wait_for(state='visible',timeout=10000)
    for sample in page.locator(contract.published_post).all():
        try:
            author=one(contract.published_account,sample)
            if urlsplit(author.get_attribute('href') or '').path!='/@rick-messer-2585':continue
            c=one(contract.published_category,sample)
            attribute=contract.published_category_id_attribute
            if attribute is None:
                if c.inner_text().strip()!='Local AI/Setup 🤖':continue
            elif c.get_attribute(attribute)!=Publication.TARGET['category_id']:continue
            link=urljoin(page.url,one(contract.published_link,sample).get_attribute('href') or '') if contract.published_link else page.url
            u=urlsplit(link)
            if u.scheme!='https' or u.hostname!='www.skool.com' or not u.path.startswith('/aiworkshop/'):continue
            title=one(contract.published_title,sample).inner_text()
            body_control=one(contract.published_body,sample)
            more=body_control.get_by_text('See more',exact=True)
            if more.count()==1 and more.is_visible():more.click()
            body=body_control.inner_text()
            if contract.published_image=='@approved_visual':
                from api.content_publish_browser import BrowserAdapter
                probe=object.__new__(BrowserAdapter);probe.avatar_witness=identity.get('account_witness_sha256')
                media=probe._media(sample)
                if len(media)!=1:raise core.Conflict('Published media absent or ambiguous: '+str(len(media)))
                image=media[0]
            else:image=one(contract.published_image,sample)
            if not title or not body:continue
            samples.append({'permalink':link,'headline_sha256':core.digest(title),'body_sha256':core.digest(body),
                            'image_tag':image.evaluate('e=>e.tagName')})
        except Exception as error:sample_failures.append(str(error)[:160]);continue
    if not samples:
        debug=Path(evidence_dir)/'publication-sample-controls.json'
        debug.write_text(json.dumps({'failures':sample_failures,'backgrounds':page.locator('div').evaluate_all("es=>es.filter(e=>e.getClientRects().length&&getComputedStyle(e).backgroundImage!=='none').slice(0,20).map(e=>({classes:e.className,width:e.getBoundingClientRect().width,height:e.getBoundingClientRect().height,ancestors:[e.parentElement,e.parentElement?.parentElement].filter(Boolean).map(p=>p.className)}))")},indent=2));debug.chmod(0o600)
        raise core.Unavailable('Result qualification stopped before upload/Post: '+str(sample_failures)[:180])
    if identity['_guard']() is not True:raise core.Conflict('Identity proof expired during qualification')
    root=Path(evidence_dir);root.mkdir(parents=True,exist_ok=True,mode=0o700)
    picture=root/'post-contract-qualification.png';page.screenshot(path=str(picture),mask=[page.locator('input[type="password"]')]);picture.chmod(0o600)
    if sample_href:page.goto('https://www.skool.com/aiworkshop',wait_until='domcontentloaded',timeout=30000)
    return {'contract':asdict(contract),'sha256':core.digest(asdict(contract)),
            'evidence_reference':str(picture),'qualified_at':clock(),'target':dict(Publication.TARGET),
            'samples':samples[:3],'upload_count':0,'post_clicks':0}

def descriptors(page, runtime):
    """Bounded public DOM shape for choosing selectors; no state mutation."""
    if urlsplit(page.url).hostname!='www.skool.com' or not (urlsplit(page.url).path.rstrip('/')=='/aiworkshop' or urlsplit(page.url).path.startswith('/aiworkshop/')):
        raise core.Conflict('Exact dedicated group page required')
    runtime=Path(runtime)
    inspection=runtime/'publication-readonly-sample.json'
    if inspection.exists():
        from api.content_publish_execution import private_json
        request=private_json(inspection)
        href=request['href']
        expected=page.locator('a[href]').evaluate_all("es=>es.map(e=>e.getAttribute('href'))")
        if href not in expected or not (href=='/aiworkshop' or href.startswith('/aiworkshop/')) or '?' in href or '#' in href:raise core.Conflict('Sample permalink was not observed on this exact group page')
        inspection.rename(runtime/('publication-readonly-sample-'+str(time.time_ns())+'.used.json'))
        page.goto('https://www.skool.com'+href,wait_until='domcontentloaded',timeout=30000)
    rows=page.locator('a[href],input,textarea,[contenteditable=true],button').evaluate_all('''nodes=>nodes.filter(e=>e.getClientRects().length||e.type==='file').slice(0,200).map(e=>({tag:e.tagName,id:e.id,testid:e.getAttribute('data-testid'),role:e.getAttribute('role'),text:e.tagName==='BUTTON'?(e.innerText||'').slice(0,120):e.tagName==='A'?(e.innerText||'').slice(0,160):null,href:e.tagName==='A'?new URL(e.href).pathname:null,type:e.type||null,placeholder:e.getAttribute('placeholder'),valueLength:['INPUT','TEXTAREA'].includes(e.tagName)?e.value.length:null,fileCount:e.type==='file'?e.files.length:null,classes:typeof e.className==='string'?e.className:null,ancestors:[e.parentElement,e.parentElement?.parentElement,e.parentElement?.parentElement?.parentElement].filter(Boolean).map(p=>({tag:p.tagName,id:p.id,classes:p.className,role:p.getAttribute('role')}))}))''')
    shapes=page.locator('h1,h2,h3,p,img,[data-testid]').evaluate_all('''es=>es.filter(e=>e.getClientRects().length).slice(0,160).map(e=>({tag:e.tagName,id:e.id,testid:e.getAttribute('data-testid'),text:(e.innerText||e.alt||'').slice(0,1500),classes:typeof e.className==='string'?e.className:null,ancestors:[e.parentElement,e.parentElement?.parentElement,e.parentElement?.parentElement?.parentElement].filter(Boolean).map(p=>({tag:p.tagName,id:p.id,classes:p.className}))}))''')
    direct=page.locator('div,span').evaluate_all("es=>es.filter(e=>e.getClientRects().length&&[...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim())).slice(0,250).map(e=>({tag:e.tagName,text:[...e.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join('').slice(0,2000),classes:e.className,id:e.id,ancestors:[e.parentElement,e.parentElement?.parentElement,e.parentElement?.parentElement?.parentElement,e.parentElement?.parentElement?.parentElement?.parentElement].filter(Boolean).map(p=>({tag:p.tagName,classes:p.className,id:p.id}))}))")
    p=runtime/'publication-contract-descriptors.json';p.write_text(json.dumps({'rows':rows,'shapes':shapes,'direct':direct,'url':page.url},indent=2));p.chmod(0o600)
    picture=runtime/'publication-contract-page.png';page.screenshot(path=str(picture),mask=[page.locator('input[type="password"]')]);picture.chmod(0o600)
    return {'state':'readonly_contract_descriptors','snapshot_reference':str(p),'screenshot_reference':str(picture),'nodes':len(rows),'uploads':0,'post_clicks':0}

def prepare_empty_feed(page, runtime):
    """Dismiss only structurally empty test UI; preserve all text and media."""
    from api.content_publish_diagnostic import read_editor, classify
    from api.content_publish_session import current_avatar
    if urlsplit(page.url).hostname!='www.skool.com' or urlsplit(page.url).path.rstrip('/')!='/aiworkshop':
        raise core.Conflict('Exact dedicated group page required')
    closed=0
    for _ in range(2):
        if page.locator('input[type=file]').evaluate_all('es=>es.some(e=>e.files.length>0)'):
            raise core.Conflict('Existing selected file preserved')
        for node in page.locator('input:not([type=hidden]):not([type=file]):not([type=password]),textarea,[contenteditable=true]').all():
            if not node.is_visible():continue
            if node.evaluate('e=>e.isContentEditable'):
                if classify(read_editor(node))!='structural_empty':raise core.Conflict('Existing editor content preserved')
            elif node.input_value():raise core.Conflict('Existing input preserved')
        title=page.locator('input[placeholder="Title"]')
        if title.count()!=1 or not title.is_visible():break
        avatar=current_avatar(page)[1]
        root=title
        for depth in range(10):
            root=root.locator('xpath=..')
            if root.locator('[contenteditable=true]').count()==1 and root.get_by_role('button',name=__import__('re').compile('^post$',__import__('re').I)).count()==1:break
        else:raise core.Conflict('Composer scope changed')
        for image in root.locator('img').all():
            if image.is_visible():
                import hashlib
                box=image.bounding_box()
                if not box or max(box['width'],box['height'])>64 or hashlib.sha256((image.get_attribute('src')or'').encode()).hexdigest()!=avatar:
                    raise core.Conflict('Existing attachment preserved')
        if root.locator('video,iframe').count() or root.locator('[style]').evaluate_all("es=>es.some(e=>getComputedStyle(e).backgroundImage!=='none')"):
            raise core.Conflict('Existing attached media preserved')
        cancel=page.get_by_role('button',name=__import__('re').compile('^cancel$',__import__('re').I))
        visible=[n for n in cancel.all() if n.is_visible()]
        if len(visible)!=1:raise core.Conflict('No unique empty-dialog Cancel control; state preserved')
        visible[0].click();closed+=1
    if any(n.is_visible() for n in page.locator('input[placeholder="Title"],[contenteditable=true],[role=dialog]').all()):
        raise core.Conflict('Remaining editor/dialog preserved')
    return {'state':'empty_test_ui_dismissed','closed_empty_controls':closed,'uploads':0,'post_clicks':0,'text_entries':0}


def publication_feed(page, contract):
    """Return from an observed read-only group post; never discard an editor.

    Runs only inside an exact approved dispatch. Login and foreign pages are
    never redirected, and a draft/dialog must be resolved by its owner.
    """
    value=urlsplit(page.url)
    if (value.scheme!='https' or value.hostname!='www.skool.com'
            or value.username or value.password or value.port not in (None,443)
            or not (value.path.rstrip('/')=='/aiworkshop' or value.path.startswith('/aiworkshop/'))):
        raise core.Conflict('Dedicated page is outside the approved group; preserved')
    if value.path.rstrip('/')=='/aiworkshop':return False
    composer=page.locator(contract.composer)
    if any(n.is_visible() for n in composer.all()):
        raise core.Conflict('Existing composer preserved; no navigation')
    focused=page.locator(':focus')
    if focused.count() and focused.evaluate("e=>['INPUT','TEXTAREA'].includes(e.tagName)||e.isContentEditable"):
        raise core.Conflict('Focused owner input preserved; no navigation')
    from api.content_publish_diagnostic import read_editor,classify
    for node in page.locator('[contenteditable=true],textarea,input:not([type=hidden]):not([type=file]):not([type=password])').all():
        if not node.is_visible():continue
        if node.evaluate('e=>e.isContentEditable'):
            if classify(read_editor(node))!='structural_empty':raise core.Conflict('Existing editor content preserved; no navigation')
        elif node.input_value():raise core.Conflict('Existing input preserved; no navigation')
    for dialog in page.locator('[role=dialog]').all():
        if dialog.is_visible():
            raise core.Conflict('Existing dialog preserved; no navigation')
    if page.locator('input[type=file]').evaluate_all('es=>es.some(e=>e.files.length>0)'):
        raise core.Conflict('Selected upload preserved; no navigation')
    if page.locator(contract.published_post).count()!=1:
        # The group About page holds nothing of the owner (every check above passed), and it is where Skool
        # sends a signed-out visitor. Try the feed; landing anywhere else means the sign-in has lapsed.
        if value.path.rstrip('/')!='/aiworkshop/about':
            raise core.Conflict('Dedicated page is not an observed read-only group post; preserved')
        page.goto(Publication.TARGET['group_url'],wait_until='domcontentloaded',timeout=contract.timeout_ms)
        if urlsplit(page.url).path.rstrip('/')!='/aiworkshop':
            raise core.Conflict('The publishing browser is signed out of Skool. Sign in to Skool in the publishing window, then press Publish again. Nothing was posted')
        return True
    page.goto(Publication.TARGET['group_url'],wait_until='domcontentloaded',timeout=contract.timeout_ms)
    return True

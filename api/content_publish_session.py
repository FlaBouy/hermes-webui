"""Approved isolated publishing browser with owner-local typed IPC.

Read-only session approval is separate from disabled-by-default publication
execution. No credentials export, remote debug listener or normal-profile
attachment is exposed. Live execution requires separate exact authority.
"""
import argparse
import hashlib
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import stat
import time
from urllib.parse import urlsplit, urlunsplit
import uuid

HOME = Path("/Users/rick/.hermes/profiles/biggy")
GROUP = "https://www.skool.com/aiworkshop"
APPROVAL_REF = "Sentinel_a03d117c48b08191bb0f8dfc3da6b10b"
COMMANDS = {"status", "readonly_observation", "verify_account", "inspect_empty_composer", "open_empty_composer", "diagnose_composer", "window_minimize", "window_restore", "close", "inspect_video_controls", "publication_contract_descriptors", "prepare_empty_feed", "qualify_publication_contract"}
EXECUTION_COMMANDS = {"execute_job", "reconcile_job", "attachment_prepare", "attachment_upload", "attachment_observe", "draft_prepare", "draft_observe", "draft_package", "draft_package_observe", "video_execute", "video_reconcile", "video_post_prepared"}


def locations():
    root = HOME / "webui-state/content"
    return root / "publisher-runtime", root / "publisher-browser"


def safe_entry(path, mode=None):
    if path.is_symlink():
        raise RuntimeError("Publisher path is a symlink")
    info = path.stat()
    if info.st_uid != os.getuid() or (mode is not None and stat.S_IMODE(info.st_mode) != mode):
        raise RuntimeError("Publisher path ownership or mode differs")
    return info


def browser_use_gate():
    runtime,profile=locations()
    hold=runtime/'owner-browser-hold.json'
    if not hold.exists():return
    info=safe_entry(hold,0o600)
    if not stat.S_ISREG(info.st_mode) or info.st_size>8192:raise RuntimeError('Owner hold metadata needs review')
    record=json.loads(hold.read_text())
    if record.get('scope')!='live_browser_withdrawn' or record.get('profile')!=str(profile) or not record.get('source_reference'):raise RuntimeError('Owner hold metadata needs review')
    resume=runtime/'owner-browser-resume.json'
    if not resume.exists():raise RuntimeError('Browser use is paused by the owner')
    info=safe_entry(resume,0o600)
    if not stat.S_ISREG(info.st_mode) or info.st_size>8192:raise RuntimeError('Resume metadata needs review')
    grant=json.loads(resume.read_text())
    if (grant.get('supersedes_hold_reference')!=record.get('source_reference') or not grant.get('source_reference')
            or grant.get('source_reference')==record.get('source_reference') or grant.get('profile')!=str(profile)
            or grant.get('scope') not in {'one_coordinated_draft_acceptance_no_post','one_exact_nonduplicate_publication_acceptance'} or type(grant.get('expires_at')) not in (int,float) or not math.isfinite(grant['expires_at']) or grant['expires_at']<=time.time()):
        raise RuntimeError('Fresh owner permission required before any live browser use')


def public_resume_package():
    runtime,_=locations()
    if not (runtime/'owner-browser-hold.json').exists():return None
    browser_use_gate()
    value=json.loads((runtime/'owner-browser-resume.json').read_text())
    if value.get('scope')!='one_exact_nonduplicate_publication_acceptance':
        raise RuntimeError('Draft-preview permission never enables Post')
    from api.content_publication import Publication
    digest=value.get('package_sha256')
    if (value.get('target')!=Publication.TARGET or not isinstance(digest,str)
            or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest)):
        raise RuntimeError('Exact separate nonduplicate publication authority required')
    return digest


def public_execution_enabled(execution):
    try:public_resume_package()
    except RuntimeError:return False
    return execution.enabled()


def approval(*, check_hold=True):
    if check_hold:browser_use_gate()
    runtime, _ = locations()
    safe_entry(runtime, 0o700)
    path = runtime / "owner-approval.json"
    info = safe_entry(path, 0o600)
    if not stat.S_ISREG(info.st_mode) or info.st_size > 8192:
        raise RuntimeError("Invalid publisher approval record")
    value = json.loads(path.read_text())
    if (value.get("source_reference") != APPROVAL_REF
            or value.get("scope") != "dedicated_session_readonly_qualification"
            or value.get("profile") != str(locations()[1])):
        raise RuntimeError("Exact dedicated-session approval required")
    return value


def retained_result_page(registry, session, operation):
    """Select only an already-owned open attempt page; never start a browser."""
    retained=registry.get((session, operation))
    if (not retained or not retained.get('page_token') or not retained.get('package_sha256')
            or retained.get('page') is None or retained['page'].is_closed()):
        raise RuntimeError('Retained exact-attempt result page unavailable; no browser started')
    return retained['page']



def canonical_retained_result_page(session, operation):
    # The -m service runs as __main__, while ActorRuntime owns the canonical
    # imported module registry. Never inspect the launcher namespace instead.
    from api import content_publish_session as owner
    return retained_result_page(getattr(owner, '_attempt_pages', {}), session, operation)


def command_approval(payload):
    """Status is noninteractive; public actions require a persisted exact grant."""
    name=payload.get('command')
    if name in {'status', 'close'}:return approval(check_hold=False)
    if name in {'execute_job','reconcile_job'}:
        approval(check_hold=False)
        from api.content_runtime import adapter_for_home
        from api.content_simple_engine import Workflow
        from api.content_publish_execution import Publisher
        adapter=adapter_for_home(HOME,mode='owner',actor='authenticated_owner')
        workflow=Workflow(HOME/'webui-state/content/simple-workflow',adapter=adapter,allow_mock=False)
        publisher=Publisher(workflow,None,None)
        operation=payload['operation_id']
        value=publisher.jobs.read(operation)
        if value.get('dispatch_id')!=payload.get('dispatch_id'):raise RuntimeError('Exact dispatch identity changed')
        runtime,_=locations()
        ready=__import__('api.content_publish_execution',fromlist=['private_json']).private_json(runtime/'ready.json')
        grant=publisher.stored_grant(operation,value['package']['package_sha256'],readonly=name=='reconcile_job')
        if not grant or grant.get('session_binding')!=ready.get('session_binding'):raise RuntimeError('Exact current package/browser consent required')
        return grant
    return approval()


def request(command, timeout=10):
    """Authenticated WebUI context may call this owner-local read-only transport.

    This local function does not create a new HTTP route or bypass existing WebUI
    Host/Origin/CSRF/profile checks. Future HTTP wiring must retain those checks.
    """
    if command not in COMMANDS:
        raise ValueError("Unsupported publisher-session command")
    return _exchange({"command": command}, timeout)


def execution_request(command, operation_id, dispatch_id, timeout=120):
    if command not in EXECUTION_COMMANDS:
        raise ValueError("Unsupported execution command")
    if any(str(uuid.UUID(value)) != value for value in (operation_id, dispatch_id)):
        raise ValueError("Canonical execution identities required")
    return _exchange({"command": command, "operation_id": operation_id, "dispatch_id": dispatch_id}, timeout)


def _exchange(payload, timeout):
    command_approval(payload)
    runtime, _ = locations()
    path = runtime / "control.sock"
    if not stat.S_ISSOCK(safe_entry(path, 0o600).st_mode):
        raise RuntimeError("Publisher control path is not a socket")
    request_id = str(uuid.uuid4())
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
        channel.settimeout(timeout)
        channel.connect(str(path))
        channel.sendall(json.dumps(dict(payload, request_id=request_id)).encode() + b"\n")
        raw = b""
        while b"\n" not in raw:
            block = channel.recv(8192)
            if not block:
                raise RuntimeError("Publisher response unavailable")
            raw += block
            if len(raw) > 65536:
                raise RuntimeError("Publisher response exceeds bound")
    result = json.loads(raw.split(b"\n", 1)[0])
    if result.get("request_id") != request_id:
        raise RuntimeError("Uncorrelated publisher-session response")
    return result


def send_response(channel, value):
    """A lost local response must not destroy the retained browser context."""
    try:
        channel.sendall(json.dumps(value).encode()+b"\n")
        return True
    except OSError:
        return False


def safe_url(url):
    value = urlsplit(url)
    # Never return login redirect parameters, fragments or embedded credentials.
    path = value.path if value.path == "/login" or value.path.startswith(("/aiworkshop", "/@")) else "/"
    return urlunsplit((value.scheme, value.hostname or "", path, "", ""))


def current_avatar(page):
    candidates=[]
    for avatar in page.locator('button:has(img[alt="Rick Messer"])').all():
        box=avatar.bounding_box()
        if avatar.is_visible() and box and box['y']>=0:candidates.append((box['y'],avatar))
    if not candidates:raise RuntimeError('Current account avatar is unavailable')
    avatar=min(candidates,key=lambda row:row[0])[1]
    image=avatar.locator('img[alt="Rick Messer"]')
    if image.count()!=1:raise RuntimeError('Current account avatar is ambiguous')
    source=image.get_attribute('src') or ''
    if not source:raise RuntimeError('Current account avatar witness is unavailable')
    return avatar,hashlib.sha256(source.encode()).hexdigest()


def qualify_identity(page,runtime,ready):
    # Preserve any open draft, dialog or focused editor. Never navigate away
    # merely to refresh identity proof while the owner is composing.
    if any(item.is_visible() for item in page.locator('[role="dialog"],textarea,[contenteditable="true"]').all()):
        raise RuntimeError('Open editor or dialog preserved; identity navigation stopped')
    focused=page.locator(':focus')
    if focused.count() and focused.evaluate("e=>['INPUT','TEXTAREA'].includes(e.tagName)||e.isContentEditable"):
        raise RuntimeError('Focused owner input preserved')
    value=dict(ready,url=safe_url(page.url),observed_at=time.time())
    # The observed account avatar is a read-only menu.
    # No composer, input, upload or provider mutation.
    # Grounded in the fresh read-only DOM observation:
    # both responsive account buttons contain this img.
    account = page.locator('button:has(img[alt="Rick Messer"])')
    category = page.get_by_role("button", name="Local AI/Setup 🤖", exact=True)
    category_id = "764297d31a00409c81f15e313739124d"
    category_observed = {"count": category.count()}
    if category_observed["count"] == 1:
        category_observed.update(id=category.get_attribute("id"),
                                 testid=category.get_attribute("data-testid"),
                                 text=category.inner_text())
    observed_url = urlsplit(page.url)
    title = page.title()
    group_ok = (observed_url.hostname == "www.skool.com"
                and observed_url.path.rstrip("/") == "/aiworkshop"
                and "aiworkshop" in title.lower().replace(" ", ""))
    category_ok = (category_observed["count"] == 1
                   and (category_observed.get("id") == "chip-filter-chip-" + category_id
                        or category_observed.get("testid") == "chip-filter-chip-" + category_id))
    account_ok = False
    own_profile = None
    # Skool renders more than one responsive account
    # avatar. Use the uppermost visible avatar in the
    # observed navigation, never a post-author link.
    candidates = []
    for avatar in account.all():
        box = avatar.bounding_box()
        if avatar.is_visible() and box and box["y"] >= 0:
            candidates.append((box["y"], avatar))
    if group_ok and candidates:
        account = min(candidates, key=lambda row: row[0])[1]
        account.click()
        profile_link = page.get_by_role("link", name="Profile", exact=True)
        if profile_link.count() == 1 and profile_link.is_visible():
            own_profile = profile_link.get_attribute("href")
            account_ok = urlsplit(own_profile or "").path == "/@rick-messer-2585"
        elif page.get_by_text("Profile", exact=True).count() == 1:
            # Some Skool menus use a button instead of
            # a link. Reading one's own profile is still
            # read-only; no composer or settings action.
            page.get_by_text("Profile", exact=True).click()
            try:
                page.wait_for_url("**/@*", timeout=10000)
            except Exception:
                pass
            own_profile = page.url
            account_ok = urlsplit(own_profile).path == "/@rick-messer-2585"
        picture = runtime / "qualification.png"
        page.screenshot(path=str(picture), full_page=False,
                        mask=[page.locator("input")])
        picture.chmod(0o600)
        if urlsplit(page.url).path.rstrip("/") == "/aiworkshop":
            account.click()  # Close only the same profile menu.
        else:
            page.goto(GROUP, wait_until="domcontentloaded", timeout=30000)
    ready.update(state="qualified_readonly" if account_ok and group_ok and category_ok else "qualification_incomplete",
                 account_verified=account_ok, group_verified=group_ok,
                 category_verified=category_ok)
    value.update(ready, url=safe_url(page.url), observed_at=time.time(),
                 authenticated_account_id="rick-messer-2585" if account_ok else None,
                 own_profile_menu_href=safe_url(own_profile) if own_profile else None,
                 page_title=title, category_observation=category_observed,
                 account_avatar_count=account.count(),
                 group_url=GROUP if group_ok else None,
                 category_id=category_id if category_ok else None,
                 evidence_reference=str(runtime / "qualification.png") if account_ok else None,
                 read_only=True)
    if all(value.get(k) is True for k in ['account_verified','group_verified','category_verified']):
        _,witness=current_avatar(page)
        observed=time.time()
        def guard():
            try:return 0<=time.time()-observed<=60 and current_avatar(page)[1]==witness
            except Exception:return False
        ready.update(authenticated_account_id='rick-messer-2585',account_witness_sha256=witness,qualification_observed_at=observed)
        value['_guard']=guard
        value['account_witness_sha256']=witness
        value['qualification_observed_at']=observed
    return value


def publication_identity(page,runtime,ready):
    """Preserve an open composer while checking a recent exact-account witness."""
    open_editor=any(n.is_visible() for n in page.locator('[contenteditable=true],textarea,[role=dialog]').all())
    if not open_editor:return qualify_identity(page,runtime,ready)
    witness=current_avatar(page)[1]
    observed=ready.get('qualification_observed_at',0)
    if (page.url.rstrip('/')!=GROUP or ready.get('authenticated_account_id')!='rick-messer-2585'
            or not all(ready.get(k)is True for k in ['account_verified','group_verified','category_verified'])
            or not 0<=time.time()-observed<=180 or witness!=ready.get('account_witness_sha256')):
        raise RuntimeError('Open draft preserved; fresh prior exact-account witness required')
    category=page.locator('#chip-filter-chip-764297d31a00409c81f15e313739124d')
    if category.count()!=1 or category.inner_text().strip()!='Local AI/Setup 🤖':raise RuntimeError('Category witness changed')
    return dict(ready,_guard=lambda:0<=time.time()-observed<=180 and current_avatar(page)[1]==witness)


def inspect_composer(page, runtime, opening=False, draft_authority=None):
    """Approved empty-composer qualification only: never fill, attach or Post."""
    from api.content_publish_execution import private_json
    record = private_json(runtime / "composer-inspection-approval.json")
    if draft_authority is not None:
        # Internal fixed callback from the complete draft flow. load() validates
        # exact package/session, expiry and CURRENT withdrawal at point of use.
        value, _, grant = draft_authority()
        if (value.get('state')!='running' or value.get('phase')!='qualifying'
                or grant.get('scope')!='exact_draft_image_text_category_no_post'
                or value.get('session_binding')!=grant.get('session_binding')
                or value.get('package',{}).get('package_sha256')!=grant.get('package_sha256')):
            raise RuntimeError('Current exact draft composer authority required')
        # Retained opener descriptors are observations, never renewed authority.
        if not record:raise RuntimeError('Observed composer opener unavailable')
    elif (not record or record.get("scope") != "empty_composer_no_text_upload_post"
            or record.get("source_reference") != "Sentinel_13c145bc81848191b2167744af423825"
            or record.get("profile") != str(locations()[1])
            or type(record.get("expires_at")) not in (int, float) or not math.isfinite(record["expires_at"]) or record["expires_at"] <= time.time()):
        raise RuntimeError("Current empty-composer inspection approval required")
    if safe_url(page.url).rstrip("/") != GROUP:
        raise RuntimeError("Expected dedicated group page required")
    editors = page.locator('input:not([type="hidden"]):not([type="password"]),textarea,[contenteditable="true"]')
    populated = []
    for editor in editors.all():
        if not editor.is_visible(): continue
        kind = editor.evaluate("e=>e.isContentEditable?'editable':e.tagName.toLowerCase()")
        value = editor.inner_text() if kind == "editable" else editor.input_value()
        if kind=='editable':
            from api.content_publish_diagnostic import read_editor,classify
            if classify(read_editor(editor))=='structural_empty':value=''
        if value: populated.append({"kind":kind,"characters":len(value)})
    if populated:
        return {"state":"existing_content_preserved", "populated_editors":populated,
                "opened":False,"text_entries":0,"uploads":0,"post_clicks":0}
    if opening:
        if any(item.is_visible() for item in page.locator('[role="dialog"],textarea,[contenteditable="true"]').all()):
            return {"state":"existing_editor_preserved","opened":False,"text_entries":0,"uploads":0,"post_clicks":0}
        control = record.get("observed_open_button")
        if not isinstance(control,str) or not 0 < len(control) < 120:
            raise RuntimeError("Observed exact open-composer button is not yet qualified")
        button=(page.get_by_text(control,exact=True) if record.get("open_control_kind")=="text" else page.get_by_role("button",name=control,exact=True))
        if button.count()!=1 or not button.is_visible():raise RuntimeError("Observed composer opener changed")
        button.click()
        page.wait_for_timeout(300)
    nodes=page.locator('button,input,textarea,[contenteditable="true"],[role="button"],[role="textbox"],[role="dialog"],[role="combobox"],[role="option"]')
    observed=[]
    for item in nodes.all():
        if not item.is_visible() and item.get_attribute('type')!='file':continue
        observed.append(item.evaluate("e=>({tag:e.tagName.toLowerCase(),role:e.getAttribute('role'),text:e.tagName==='BUTTON'?e.innerText:null,id:e.id,testid:e.getAttribute('data-testid'),label:e.getAttribute('aria-label'),placeholder:e.getAttribute('placeholder'),type:e.getAttribute('type'),accept:e.getAttribute('accept'),multiple:e.multiple===true,classes:e.className,title:e.getAttribute('title'),svgPaths:Array.from(e.querySelectorAll('svg path')).slice(0,3).map(p=>p.getAttribute('d')),ancestors:Array.from((function*(x){for(let i=0;x&&i<3;i++,x=x.parentElement)yield x})(e.parentElement)).map(p=>({tag:p.tagName.toLowerCase(),role:p.getAttribute('role'),id:p.id,classes:p.className})),contenteditable:e.getAttribute('contenteditable'),disabled:e.disabled===true})"))
    picture=runtime/("composer-open-empty.png" if opening else "composer-before.png")
    page.screenshot(path=str(picture),full_page=False,mask=[page.locator('input[type="password"]')]);picture.chmod(0o600)
    descriptors=runtime/("composer-open-controls.json" if opening else "composer-before-controls.json")
    descriptors.write_text(json.dumps({"controls":observed},indent=2));descriptors.chmod(0o600)
    return {"state":"empty_composer_observed" if opening else "readonly_controls_observed", "opened":opening,
            "control_count":len(observed),"controls_reference":str(descriptors),
            "evidence_reference":str(picture),"text_entries":0,"uploads":0,"post_clicks":0}


def retained_page(context):
    """Never navigate a nonblank page restored from the dedicated profile."""
    pages = [page for page in context.pages if not page.is_closed()]
    nonblank = [page for page in pages if page.url not in {"about:blank", "chrome://newtab/"}]
    matching = [page for page in nonblank if safe_url(page.url).rstrip("/") == GROUP]
    if matching:
        return matching[0]
    if nonblank:
        # Retain an existing login, owner-selected page or possible draft.
        # Qualification will fail closed instead of redirecting this page.
        return nonblank[0]
    page = pages[0] if pages else context.new_page()
    page.goto(GROUP, wait_until="domcontentloaded", timeout=30000)
    return page


def draft_runtime(page,ready,runtime,workflow_factory,operation,dispatch,readonly):
    # Fixed module and digest: updates can be qualified in the background without
    # closing this retained context. No client supplies code or a module path.
    import importlib
    from api.content_publish_execution import private_json
    from api import content_poc as core
    checkpoint=private_json(runtime/'draft-command-code.json')
    source=Path(__file__).with_name('content_publish_draft.py')
    info=source.lstat()
    if (source.is_symlink() or info.st_uid!=os.getuid() or info.st_mode&0o022
            or not checkpoint or not checkpoint.get('source_reference')
            or checkpoint.get('sha256')!=hashlib.sha256(source.read_bytes()).hexdigest()):
        raise core.Unavailable('Qualified draft-only implementation is unavailable')
    from api import content_publish_draft
    module=importlib.reload(content_publish_draft)
    from api.content_publish_attachment import Attachment
    workflow=workflow_factory();observer=Attachment(workflow,page,ready,runtime)
    surface=module.DraftSurface(page,observer.root,observer.scope,runtime/'draft-preparation-evidence'/operation,avatar_witness=ready.get('account_witness_sha256'))
    draft=module.Draft(workflow,surface,runtime,ready['session_binding'])
    value,_=draft.load(operation)
    if value.get('dispatch_id')!=dispatch:raise core.Conflict('Exact draft dispatch identity changed')
    return draft.run(operation,readonly=readonly)


def draft_package_runtime(page,ready,runtime,workflow_factory,operation,dispatch,readonly):
    import importlib
    from api.content_publish_execution import private_json
    release=private_json(runtime/'draft-flow-code.json')
    expected={'content_publish_draft_flow','content_publish_draft','content_publish_attachment','content_publish_window'}
    if not release or set(release.get('files',{}))!=expected or not release.get('source_reference'):
        raise RuntimeError('Qualified complete draft implementation unavailable')
    modules={}
    for name in ['content_publish_draft','content_publish_window','content_publish_attachment','content_publish_draft_flow']:
        path=Path(__file__).with_name(name+'.py');info=path.lstat()
        if path.is_symlink() or info.st_uid!=os.getuid() or info.st_mode&0o022 or hashlib.sha256(path.read_bytes()).hexdigest()!=release['files'][name]:raise RuntimeError('Draft implementation changed')
        module=importlib.import_module('api.'+name)
        if hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()!=release['files'][name]:raise RuntimeError('Draft implementation origin changed')
        modules[name]=importlib.reload(module)
    flow=modules['content_publish_draft_flow'].Flow(workflow_factory(),page,ready,runtime,
        lambda:qualify_identity(page,runtime,ready),lambda:inspect_composer(page,runtime,True,draft_authority=lambda:flow.load(operation,dispatch)),
        lambda action:modules['content_publish_window'].control(page,action))
    return flow.run(operation,dispatch,readonly=readonly)


def video_modules(runtime):
    import importlib
    from api.content_publish_execution import private_json
    names=['content_video_jobs','content_video_browser','content_video_inspection','content_video_publication']
    record=private_json(runtime/'video-execution-code.json')
    if not record or not record.get('source_reference') or set(record.get('files',{}))!=set(names):raise RuntimeError('Qualified complete video implementation unavailable')
    modules={}
    for name in names:
        path=Path(__file__).with_name(name+'.py');info=path.lstat()
        if path.is_symlink() or info.st_uid!=os.getuid() or info.st_mode&0o022 or hashlib.sha256(path.read_bytes()).hexdigest()!=record['files'][name]:raise RuntimeError('Qualified video implementation changed')
        module=importlib.import_module('api.'+name)
        if Path(module.__file__).resolve()!=path.resolve():raise RuntimeError('Video implementation origin changed')
        modules[name]=importlib.reload(module)
    return modules

def publication_modules(runtime):
    import importlib
    from api.content_publish_execution import private_json
    names=['content_publish_receipt_identity','content_publish_receipt_wait','content_publish_jobs','content_publish_browser','content_publish_authority','content_publish_contract','content_publish_execution']
    record=private_json(runtime/'publication-execution-code.json')
    if not record or not record.get('source_reference') or set(record.get('files',{}))!=set(names):raise RuntimeError('Qualified complete publisher implementation unavailable')
    result={}
    for name in names:
        path=Path(__file__).with_name(name+'.py')
        if path.is_symlink() or path.stat().st_uid!=os.getuid() or path.stat().st_mode&0o022 or hashlib.sha256(path.read_bytes()).hexdigest()!=record['files'][name]:raise RuntimeError('Qualified publisher implementation changed')
    for name in names:
        path=Path(__file__).with_name(name+'.py')
        module=importlib.import_module('api.'+name)
        if Path(module.__file__).resolve()!=path.resolve():raise RuntimeError('Publisher module origin changed')
        result[name]=importlib.reload(module)
    return result


def initialize_page(context,runtime):
    startup_window=None
    if (runtime/'owner-browser-hold.json').exists():
        initial=context.pages[0] if context.pages else context.new_page()
        try:
            from api.content_publish_window import control
            startup_window=control(initial,'minimize')
        except Exception as error:
            startup_window={'state':'minimize_unverified','error_type':type(error).__name__}
    return retained_page(context),startup_window


def record_browser_start_failure(workflow_factory, command, failure):
    # The exact command was admitted but no execution handler has run. Persist
    # a definite pre-Post stop instead of pretending delivery might have posted.
    from api.content_publish_jobs import Jobs
    workflow = workflow_factory()
    with workflow.store.db() as db, db:
        db.execute('BEGIN IMMEDIATE')
        value = Jobs._get(db, command['operation_id'])
        if (value.get('dispatch_id') != command['dispatch_id'] or value['state'] != 'prepared'
                or value.get('post_fenced_at') is not None):
            raise RuntimeError('Browser startup stop cannot change an advanced attempt')
        value.update(state='blocked', external_write=False, external_verified=False,
            stopped_phase='browser_start', remote_draft_possible=True,
            reason='Dedicated browser startup stopped before upload or Post: ' + type(failure).__name__)
        Jobs._save(db, value)
    return {'operation_id': command['operation_id'], 'dispatch_id': command['dispatch_id'],
            'package_sha256': value['package']['package_sha256'], 'state': 'blocked'}


def run_actor(*, deferred=False):
    """Launch only the separately approved profile using public Playwright API."""
    approval(check_hold=not deferred)
    runtime, profile = locations()
    safe_entry(profile, 0o700)
    socket_path = runtime / "control.sock"
    if socket_path.exists() or socket_path.is_symlink():
        raise RuntimeError("Existing publisher control path needs reconciliation")
    session_id = str(uuid.uuid4())
    from playwright.sync_api import sync_playwright
    context = None
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server, sync_playwright() as engine:
        server.bind(str(socket_path))
        owned_socket = socket_path.lstat()
        socket_path.chmod(0o600)
        server.listen(1)
        server.settimeout(1)
        try:
            from api.content_publish_execution import ActorRuntime
            def workflow_factory():
                from api.content_runtime import adapter_for_home
                from api.content_simple_engine import Workflow
                adapter = adapter_for_home(HOME, mode="owner", actor="authenticated_owner")
                return Workflow(HOME / "webui-state/content/simple-workflow", adapter=adapter, allow_mock=False)
            page = None
            ready = {"state": "service_available_browser_not_started", "pid": os.getpid(),
                     "session_binding": session_id, "profile": str(profile),
                     "url": None, "readonly_only": True, "browser_started": False,
                     "account_verified": False, "group_verified": False,
                     "category_verified": False,
                     "execution_protocol_version": 2, "qualification_protocol_version": 2,
                     "draft_protocol_version": 1, "video_protocol_version": 1,
                     "startup_window": None,
                     "ready_at": datetime.now(timezone.utc).isoformat()}
            path = runtime / "ready.json"
            def save_ready():
                temporary = runtime / ('ready-' + uuid.uuid4().hex + '.tmp')
                temporary.write_text(json.dumps(ready, indent=2))
                temporary.chmod(0o600)
                os.replace(temporary, path)
            def bootstrap(payload=None):
                nonlocal context, page, execution
                if context is not None and page is None:
                    raise RuntimeError('Existing browser context preserved after failed startup; review before another start')
                if context is not None and page is not None and not page.is_closed() and ready.get('page_start_pending'):
                    raise RuntimeError('Partially restored page preserved; no duplicate browser startup')
                if payload is not None:
                    if payload.get('command') != 'execute_job':
                        raise RuntimeError('Only a new exact owner-approved publication may start a deferred browser')
                    command_approval(payload)
                if context is not None and page is not None and page.is_closed():
                    # Preserve every other page/draft; acquire a fresh page only
                    # for this exact approved execution in the existing context.
                    page = context.new_page()
                    page.goto(GROUP, wait_until='domcontentloaded', timeout=30000)
                    startup_window = None
                else:
                    context = engine.chromium.launch_persistent_context(
                        str(profile), channel="chrome", headless=False,
                        chromium_sandbox=True, accept_downloads=False, timeout=30000)
                    page, startup_window = initialize_page(context, runtime)
                page.set_default_timeout(10000)
                ready.update(state='login_window_ready', browser_started=True, page_start_pending=False,
                             url=safe_url(page.url), startup_window=startup_window)
                execution = ActorRuntime(page, session_id, workflow_factory,
                    account_verifier=lambda: publication_identity(page, runtime, ready))
                save_ready()
                if payload is not None:
                    command_approval(payload)
            execution = ActorRuntime(None, session_id, workflow_factory, deferred=True)
            save_ready()
            if not deferred:
                bootstrap()
            closing = False
            while not closing:
                try:
                    channel, _ = server.accept()
                except socket.timeout:
                    continue
                with channel:
                    channel.settimeout(5)
                    raw = b""
                    while b"\n" not in raw and len(raw) <= 8192:
                        block = channel.recv(4096)
                        if not block:
                            break
                        raw += block
                    command = {}
                    try:
                        command = json.loads(raw)
                        expected = {"request_id", "command"}
                        if command.get("command") in EXECUTION_COMMANDS:
                            expected |= {"operation_id", "dispatch_id"}
                        if set(command) != expected:
                            raise ValueError("Invalid request fields")
                        if str(uuid.UUID(command["request_id"])) != command["request_id"]:
                            raise ValueError("Invalid request identity")
                        if command["command"] not in COMMANDS | EXECUTION_COMMANDS:
                            raise ValueError("Unsupported command")
                        command_approval(command)  # Per-operation authority, never a global enable.
                        # A dead dedicated browser is a recoverable service
                        # state, not yesterday's signed-in readiness. Status
                        # never launches a replacement or replays an attempt.
                        browser = getattr(context, 'browser', None) if context is not None else None
                        if deferred and browser is not None and not browser.is_connected():
                            context, page = None, None
                            execution = ActorRuntime(None, session_id, workflow_factory, deferred=True)
                            ready.update(state='service_available_browser_not_started', browser_started=False,
                                account_verified=False, group_verified=False, category_verified=False,
                                authenticated_account_id=None,account_witness_sha256=None,qualification_observed_at=None)
                            save_ready()
                        if deferred and page is not None and page.is_closed():
                            execution = ActorRuntime(None, session_id, workflow_factory, deferred=True)
                            ready.update(state='service_available_page_not_ready', page_start_pending=True,
                                account_verified=False, group_verified=False, category_verified=False)
                            save_ready()
                        if command['command'] == 'reconcile_job':
                            # Result reads belong to the fenced attempt page, never
                            # the replaceable default page or browser startup path.
                            canonical_retained_result_page(session_id, command['operation_id'])
                        if (page is None or ready.get('page_start_pending')) and command['command'] not in {'status', 'close', 'reconcile_job'}:
                            try:
                                bootstrap(command)
                            except Exception as failure:
                                if command['command'] != 'execute_job':
                                    raise
                                result = record_browser_start_failure(workflow_factory, command, failure)
                                ready.update(state='browser_start_failed' if context is not None else 'service_available_browser_not_started', browser_started=context is not None)
                                save_ready()
                                send_response(channel, {'request_id': command['request_id'], 'result': result})
                                continue
                        if command["command"] in EXECUTION_COMMANDS:
                            if any(str(uuid.UUID(command[key])) != command[key] for key in ("operation_id", "dispatch_id")):
                                raise ValueError("Invalid execution identity")
                            if command['command'] in {'video_execute','video_reconcile','video_post_prepared'}:
                                modules=video_modules(runtime)
                                result=modules['content_video_publication'].actor_handle(page,ready,runtime,workflow_factory,command['command'],command['operation_id'],command['dispatch_id'])
                            elif command["command"] in {'draft_package','draft_package_observe'}:
                                from api.content_publish_draft_flow import acknowledgement
                                result=acknowledgement(draft_package_runtime(page,ready,runtime,workflow_factory,command["operation_id"],command["dispatch_id"],command["command"]=='draft_package_observe'))
                            elif command["command"].startswith("draft_"):
                                result=draft_runtime(page,ready,runtime,workflow_factory,command["operation_id"],command["dispatch_id"],command["command"]=='draft_observe')
                            elif command["command"].startswith("attachment_"):
                                from api.content_publish_attachment import Attachment
                                try:
                                    result=Attachment(workflow_factory(),page,ready,runtime).handle(command["command"],command["operation_id"],command["dispatch_id"])
                                except Exception as failure:
                                    from api import content_poc as core
                                    if not isinstance(failure,(core.Conflict,core.Unavailable)):raise
                                    result={"state":"blocked_before_upload","operation_id":command["operation_id"],"reason":str(failure),"error_type":type(failure).__name__,"post_clicks":0}
                            else:
                                modules=publication_modules(runtime)
                                execution=modules['content_publish_execution'].ActorRuntime(page,session_id,workflow_factory,account_verifier=lambda:publication_identity(page,runtime,ready))
                                result = execution.handle(command["command"], command["operation_id"], command["dispatch_id"])
                            send_response(channel,{"request_id": command["request_id"], "result": result})
                            continue
                        value = dict(ready, url=safe_url(page.url) if page is not None else None, observed_at=time.time())
                        value["publication_enabled"] = False  # Availability is not an action grant.
                        value["publication_capability_ready"] = execution.enabled()
                        if page is not None and page.is_closed() and not deferred:
                            value["state"] = "dedicated_page_closed"
                        if command['command']=='publication_contract_descriptors':
                            modules=publication_modules(runtime)
                            value=modules['content_publish_contract'].descriptors(page,runtime)
                        if command['command']=='prepare_empty_feed':
                            modules=publication_modules(runtime)
                            public_resume_package()
                            value=modules['content_publish_contract'].prepare_empty_feed(page,runtime)
                        if command['command']=='qualify_publication_contract':
                            modules=publication_modules(runtime)
                            qualify=modules['content_publish_contract'].qualify
                            from api.content_publish_execution import private_json
                            candidate=private_json(runtime/'publisher-contract-candidate.json')
                            if not candidate:raise RuntimeError('Observed contract candidate absent')
                            proof=publication_identity(page,runtime,ready)
                            value=qualify(page,candidate['contract'],proof,runtime)
                            target=HOME/'webui-state/content/simple-workflow/publisher-selector-contract.json'
                            tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(value,indent=2));tmp.chmod(0o600);os.replace(tmp,target)
                        if command["command"] == "readonly_observation":
                            # Read visible UI only; never inputs, credentials, app
                            # globals, cookies, local storage or request headers.
                            value["buttons"] = page.get_by_role("button").all_text_contents()[:40]
                            value["profile_links"] = page.locator('a[href^="/@"]').evaluate_all(
                                "els => els.slice(0,30).map(e => ({text:e.innerText, path:new URL(e.href).pathname}))")
                            value["button_observations"] = page.locator('button').evaluate_all(
                                "els => els.slice(0,25).map(e => ({text:e.innerText, label:e.getAttribute('aria-label'), id:e.id, testid:e.getAttribute('data-testid'), images:Array.from(e.querySelectorAll('img')).map(i=>i.alt)}))")
                            value["account_verified"] = False
                            value["qualification"] = "observations_only; post-author-login verification still required"
                        if command["command"] in {"inspect_empty_composer", "open_empty_composer"}:
                            value=inspect_composer(page,runtime,command["command"] == "open_empty_composer")
                        if command['command']=='inspect_video_controls':
                            modules=video_modules(runtime);value=modules['content_video_inspection'].inspect(page,ready,runtime)
                        if command["command"] == "diagnose_composer":
                            from api.content_publish_diagnostic import snapshot
                            value=snapshot(page,runtime)
                        if command["command"] in {'window_minimize','window_restore'}:
                            from api.content_publish_execution import private_json
                            permit=private_json(runtime/'window-control-approval.json')
                            if (not permit or permit.get('profile')!=str(profile) or permit.get('session_binding')!=session_id
                                    or not permit.get('source_reference') or permit.get('expires_at',0)<=time.time()):
                                raise RuntimeError('Current dedicated-window control approval required')
                            from api.content_publish_window import control
                            value=control(page,'minimize' if command['command']=='window_minimize' else 'restore')
                        if command["command"] == "verify_account":
                            value=qualify_identity(page,runtime,ready)
                            value.pop('_guard',None)
                        if command["command"] == "close":
                            value["state"] = "closing_dedicated_session"
                            closing = True
                        response = {"request_id": command["request_id"], "result": value}
                    except Exception as error:
                        response = {"request_id": command.get("request_id") if isinstance(command, dict) else None,
                                    "error_type": type(error).__name__}
                        if type(error).__name__ in {'Unavailable','Conflict','RuntimeError','ValueError'}:response['reason']=str(error)[:300]
                    send_response(channel,response)
        finally:
            if context is not None:
                context.close()
            if socket_path.exists() or socket_path.is_symlink():
                current_socket = socket_path.lstat()
                if (stat.S_ISSOCK(current_socket.st_mode)
                        and (current_socket.st_dev, current_socket.st_ino) == (owned_socket.st_dev, owned_socket.st_ino)):
                    socket_path.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["actor", "service", *sorted(COMMANDS)])
    args = parser.parse_args()
    if args.command == "actor":
        run_actor()
    elif args.command == "service":
        from api.content_publish_lifecycle import service_slot
        with service_slot(locations()[0]):
            run_actor(deferred=True)
    else:
        print(json.dumps(request(args.command), indent=2))

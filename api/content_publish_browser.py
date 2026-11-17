"""Actual Playwright publication algorithm; live construction remains disabled.

Only local intercepted-page fixtures supply a qualified DOM contract and trusted
per-package authority today. The actor command remains disabled without scoped authority. A live
contract must be observed/qualified after explicit composer/test authorization.
"""
from dataclasses import dataclass
import hashlib
import io
import re
from pathlib import Path
import time
import uuid
from api.content_publish_receipt_wait import settle_result
from api import content_publish_receipt_identity as receipt_identity
from urllib.parse import urlsplit, urljoin

from PIL import Image, ImageChops, ImageStat
from api import content_poc as core
from api.content_publication import Publication



def exact_published_png_pixels(observed, approved):
    """Published PNG containers may differ; every decoded RGBA pixel must match."""
    def decode(raw):
        if not isinstance(raw,bytes) or not 0<len(raw)<=6*1024*1024:raise core.Conflict('Published PNG exceeds bounded verification')
        with Image.open(io.BytesIO(raw)) as image:
            if image.format!='PNG' or image.size!=(1536,1024):raise core.Conflict('Full-resolution PNG required for exact published verification')
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:return image.convert('RGBA').tobytes()
    expected=decode(approved);actual=decode(observed)
    if actual!=expected:raise core.Conflict('Published graphic pixels differ from the approved graphic')
    return {'kind':'exact_decoded_rgba_png','approved_png_sha256':hashlib.sha256(approved).hexdigest(),
            'observed_png_sha256':hashlib.sha256(observed).hexdigest(),'pixel_sha256':hashlib.sha256(actual).hexdigest(),
            'width':1536,'height':1024,'container_bytes_identical':observed==approved,'exact_pixels':True}

def live_adapter(*args, permit=None, **kwargs):
    # A trusted runtime loader supplies this callable after checking owner-only
    # deployment permission and the observed DOM contract. No HTTP flag is used.
    if permit is None or permit() is not True:
        raise core.Unavailable("Live composer, upload and Post are disabled pending exact-content test authorization")
    return BrowserAdapter(*args, **kwargs)


def account_continuity(page, proof):
    """Retain the exact freshly qualified account node for one execution.

    Snapshot age is checked on entry. Later phases observe the same connected
    node/document and image digest directly, rather than choosing another
    responsive avatar after the composer scrolls. Per-package authority is
    independently checked by every write gate; this guard grants no authority.
    """
    from api.content_publish_session import current_avatar
    initial = proof.get('_guard')
    if not callable(initial) or initial() is not True:
        raise core.Conflict('Fresh exact-account proof required before retaining identity')
    avatar, digest = current_avatar(page)
    if not digest or digest != proof.get('account_witness_sha256'):
        raise core.Conflict('Exact-account identity changed before execution')
    anchor = avatar.element_handle()
    if anchor is None:
        raise core.Unavailable('Qualified account anchor disappeared')
    try:
        document = anchor.evaluate_handle('e => e.ownerDocument')
    except Exception:
        anchor.dispose()
        raise

    def close():
        for handle in (document, anchor):
            try:
                handle.dispose()
            except Exception:
                pass

    def guard():
        try:
            url = urlsplit(page.url)
            if (page.is_closed() or url.scheme != 'https' or url.hostname != 'www.skool.com'
                    or url.username or url.password or url.port not in (None, 443)
                    or not (url.path == '/aiworkshop' or url.path.startswith('/aiworkshop/'))):
                return False
            value = anchor.evaluate('''(e, doc) => ({
                same_document: e.isConnected && e.ownerDocument === doc && doc === document,
                sources: Array.from(e.querySelectorAll('img[alt="Rick Messer"]')).map(i => i.getAttribute('src'))
            })''', document)
            sources = value.get('sources', [])
            return (value.get('same_document') is True and len(sources) == 1
                    and isinstance(sources[0], str)
                    and hashlib.sha256(sources[0].encode()).hexdigest() == digest)
        except Exception:
            return False

    if not guard():
        close()
        raise core.Conflict('Qualified account anchor changed before execution')
    guard.close = close
    return guard


@dataclass(frozen=True)
class Contract:
    qualification_reference: str
    account_profile: str | None
    group_title: str
    feed_category: str
    open_composer: str
    composer: str
    title: str
    body: str
    file_trigger: str
    attachment_image: str
    attachment_name: str | None
    category: str
    post_button: str
    published_post: str
    published_title: str
    published_body: str
    published_account: str
    published_category: str
    published_image: str
    published_link: str
    body_contenteditable: bool = False
    category_option: str | None = None
    category_id_attribute: str | None = "data-category-id"
    file_input: str | None = None
    timeout_ms: int = 5000
    published_category_id_attribute: str | None = "data-category-id"
    upload_error: str | None = None
    attachment_resource_origin: str | None = None


class BrowserAdapter:
    def __init__(self, page, contract, jobs, artifact_reader, authorize, evidence_dir,
                 session_binding, clock=time.time, account_guard=None, avatar_witness=None, page_token=None, result_identity_guard=None):
        if not isinstance(contract, Contract) or not contract.qualification_reference:
            raise core.Unavailable("Observed DOM contract required")
        self.page, self.c, self.jobs = page, contract, jobs
        self.artifact_reader, self.authorize = artifact_reader, authorize
        self.evidence = Path(evidence_dir)
        self.evidence.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.binding, self.clock = session_binding, clock
        self.account_guard = account_guard
        self.avatar_witness = avatar_witness
        self.page_token, self.result_identity_guard = page_token, result_identity_guard

    def _one(self, selector, root=None):
        value = (root or self.page).locator(selector)
        if value.count() != 1 or not value.is_visible():
            raise core.Unavailable("Expected visible control is absent or ambiguous")
        return value

    def _scope(self, check_category=True, result_only=False):
        value = urlsplit(self.page.url)
        if (value.scheme != "https" or value.hostname != "www.skool.com"
                or value.username or value.password or value.port not in (None, 443)
                or not (value.path == "/aiworkshop" or value.path.startswith("/aiworkshop/"))
                or any(part in {".", ".."} for part in value.path.split("/"))):
            raise core.Conflict("Current page is outside the approved group")
        if self._one(self.c.group_title).inner_text().strip() != "AI Workshop":
            raise core.Conflict("Current group identity changed")
        if result_only:
            if self.result_identity_guard is None or self.result_identity_guard() is not True:
                raise core.Conflict('Retained exact-attempt result identity changed')
        elif self.account_guard is not None:
            if self.account_guard() is not True:
                raise core.Conflict("Fresh exact-account UI witness changed or expired")
        else:
            if self.c.account_profile is None:
                raise core.Conflict("Fresh exact-account witness is unavailable")
            account = urlsplit(self._one(self.c.account_profile).get_attribute("href") or "")
            if account.path != "/@rick-messer-2585":
                raise core.Conflict("Current authenticated account changed")
        if check_category:
            category = self._one(self.c.feed_category)
            if (category.inner_text().strip() != "Local AI/Setup 🤖"
                    or category.get_attribute("id") != "chip-filter-chip-" + Publication.TARGET["category_id"]):
                raise core.Conflict("Current group category changed")
    def _capture(self, name):
        path = self.evidence / (name + "-" + uuid.uuid4().hex + ".png")
        self.page.screenshot(path=str(path), full_page=False,
                             mask=[self.page.locator('input[type="password"]')])
        path.chmod(0o600)
        return str(path)

    def _current_identity(self):
        if self.avatar_witness and self.account_guard is not None:
            if self.account_guard() is not True:
                raise core.Conflict('Qualified account anchor changed')
            return {'kind': 'avatar', 'sha256': self.avatar_witness}
        if self.avatar_witness:
            from api.content_publish_session import current_avatar
            return {'kind': 'avatar', 'sha256': current_avatar(self.page)[1]}
        if not self.c.account_profile:
            raise core.Unavailable('Exact account identity witness unavailable')
        path = urlsplit(self._one(self.c.account_profile).get_attribute('href') or '').path
        if path != '/@rick-messer-2585':
            raise core.Conflict('Qualified account profile changed')
        return {'kind': 'qualified_profile_link', 'sha256': hashlib.sha256(path.encode()).hexdigest()}

    def _claim_post(self, execution):
        # Refresh the live, retained account anchor immediately before the
        # fence. Upload/fill duration must not age out the earlier snapshot.
        execution = dict(execution, check=self.readonly_check(execution))
        identity = self._current_identity()
        fresh = self.account_guard() is True if self.account_guard is not None else True
        try:
            witness = receipt_identity.capture(execution, session=self.binding,
                page_token=self.page_token, identity=identity, target=Publication.TARGET,
                now=self.clock(), fresh_guard=fresh)
        except (KeyError, TypeError, ValueError) as error:
            raise core.Unavailable('Fresh exact pre-Post receipt witness unavailable') from error
        if not self.jobs.claim_post(execution, submission_witness=witness, fresh_check=execution['check']):
            return False
        saved = self.jobs.read(execution['id'])
        self.result_identity_guard = lambda: receipt_identity.result_read_allowed(saved,
            session=self.binding, page_token=self.page_token, identity=self._current_identity(),
            target=Publication.TARGET, readonly_grant_valid=self.authorize(saved, 'reconcile_readonly'))
        return True

    def readonly_check(self, job):
        if self.authorize(job, "read_only") is not True:
            raise core.Unavailable("Read-only session access unavailable")
        self._scope()
        return {"read_only": True, "authenticated_account_id": Publication.TARGET["account_id"],
                "group_url": Publication.TARGET["group_url"], "category_id": Publication.TARGET["category_id"],
                "observed_at": self.clock(), "session_binding": self.binding,
                "evidence_reference": self._capture("account-check"),
                "account_identity": self._current_identity(), "require_submission_witness": True}

    def _gate(self, execution, phase):
        if self.authorize(execution, phase) is not True:
            raise core.Unavailable("Exact external action authority unavailable")
        self.jobs.validate_execution(execution)
        if execution["check"]["session_binding"] != self.binding:
            raise core.Conflict("Dedicated session changed")
        self._scope()

    def _stage(self, execution, stage, **checks):
        """Persist only bounded hashes/booleans, never browser text or secrets."""
        writer = getattr(self.jobs, 'record_stage', None)
        if writer:
            writer(execution, stage, checks)

    def _compatible(self, root, plan):
        # A partially prepared exact package may advance; foreign owner edits
        # must never be overwritten, even after a failed previous action.
        title = self._one(self.c.title, root).input_value()
        body = self._body(root)
        if title not in ('', plan['headline']) or body not in ('', plan['copy']):
            raise core.Conflict('Existing owner text differs from approved package; preserved')
        if root.locator('video,audio,iframe').count():
            raise core.Conflict('Unexpected composer media preserved')
        if self._category_state(root)=='foreign':
            raise core.Conflict('Existing owner category differs; preserved')
        return title, body

    def _body(self, root):
        control = self._one(self.c.body, root)
        if self.c.body_contenteditable:
            from api.content_publish_diagnostic import read_editor,classify
            if classify(read_editor(control))=='structural_empty':return ""
            from api.content_publish_diagnostic import read_editor
            from api.content_publish_draft import paragraph_text
            canonical=paragraph_text(read_editor(control))
            return canonical if canonical is not None else control.inner_text()
        return control.input_value()

    def _fill_body(self, root, text):
        control = self._one(self.c.body, root)
        if not self.c.body_contenteditable:
            control.fill(text)
            return
        # Rich editors can serialize literal newlines plus generated block tags
        # twice. Use visible soft line breaks and normal text input, then require
        # exact rendered text before Post. Never use editor private state APIs.
        control.fill("")
        for index, line in enumerate(text.split("\n")):
            if index:
                control.press("Shift+Enter")
            if line:
                self.page.keyboard.insert_text(line)

    def _body_empty(self, root):
        if self.c.body_contenteditable:
            from api.content_publish_diagnostic import read_editor,classify
            return classify(read_editor(self._one(self.c.body,root)))=='structural_empty'
        return not self._body(root)

    def _body_matches(self,root,text):
        if self.c.body_contenteditable:
            from api.content_publish_diagnostic import read_editor
            if read_editor(self._one(self.c.body,root)).get('media_count',0):return False
        return self._body(root)==text

    def _media(self,root):
        nodes=root.locator('img,div')
        indices=nodes.evaluate_all("es=>es.map((e,i)=>({i,visible:!!e.getClientRects().length,media:e.tagName==='IMG'||getComputedStyle(e).backgroundImage!=='none'})).filter(v=>v.visible&&v.media).map(v=>v.i)")
        result=[]
        for i in indices:
            node=nodes.nth(i)
            if node.evaluate('e=>e.tagName')=='IMG' and self.avatar_witness:
                box=node.bounding_box()
                if box and max(box['width'],box['height'])<=64 and hashlib.sha256((node.get_attribute('src')or'').encode()).hexdigest()==self.avatar_witness:continue
            result.append(node)
        return result

    def _empty(self, root):
        media=self._media(root) if self.c.attachment_image=='@approved_visual' else root.locator(self.c.attachment_image).all()
        return (not self._one(self.c.title, root).input_value()
                and self._body_empty(root) and not media
                and not root.locator('video,audio,iframe').count())

    def _source(self, execution):
        value = self.artifact_reader(execution["package"]["plan"])
        raw, filename = value["bytes"], value["filename"]
        expected = execution["package"]["plan"]["graphic_sha256"]
        if (not isinstance(raw, bytes) or hashlib.sha256(raw).hexdigest() != expected
                or len(raw) != execution["package"]["png_bytes"]
                or not isinstance(filename, str) or Path(filename).name != filename
                or not filename.endswith(".png") or expected[:12] not in filename):
            raise core.Conflict("Immutable approved PNG or filename changed")
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != "PNG":
                raise core.Conflict("Approved artifact is not PNG")
            image.verify()
        return raw, filename

    def _visual_image(self, locator, raw):
        if not locator.is_visible():
            return False
        proof=self._resource_proof(locator, raw)
        if proof is not None:
            return proof
        if locator.evaluate("e=>e.tagName.toLowerCase()") != 'img':
            style=locator.evaluate("e=>({image:getComputedStyle(e).backgroundImage,size:getComputedStyle(e).backgroundSize,position:getComputedStyle(e).backgroundPosition})")
            if style['image']=='none' or style['size']!='cover' or style['position'] not in ('50% 50%','center center'):return False
            from api.content_publish_draft import cropped_visual_match
            return cropped_visual_match(Image.open(io.BytesIO(locator.screenshot())),raw,cover=True)
        info = locator.evaluate("async e => {const src=e.currentSrc||e.src;try{await Promise.race([e.decode(),new Promise((_,reject)=>setTimeout(()=>reject(Error('decode timeout')),1500))]);return {complete:e.complete&&src===(e.currentSrc||e.src),width:e.naturalWidth,height:e.naturalHeight,source:src}}catch{return {complete:false,width:0,height:0}}}")
        if not info["complete"] or min(info["width"], info["height"]) < 1:
            return False
        rendered = Image.open(io.BytesIO(locator.screenshot())).convert("RGB")
        with Image.open(io.BytesIO(raw)) as source:
            source = source.convert("RGBA")
            flattened = Image.new("RGBA", source.size, "white")
            flattened.alpha_composite(source)
            expected = flattened.convert("RGB")
        # Locator screenshots round fractional CSS bounds to device pixels and
        # can include one edge pixel. Reject cropping/aspect changes beyond it.
        if min(rendered.size) < 16 or abs(rendered.width - expected.width / expected.height * rendered.height) > 2:
            return False
        # Fractional x/y bounds can add a background pixel on either edge. Only
        # that one-pixel border may be excluded; no content crop or fuzzy source
        # substitution is permitted. Exact source bytes were independently bound.
        for left in (0, 1):
            for top in (0, 1):
                for right in (0, 1):
                    for bottom in (0, 1):
                        sample = rendered.crop((left, top, rendered.width-right, rendered.height-bottom))
                        scaled = expected.resize(sample.size, Image.Resampling.LANCZOS)
                        mean = sum(ImageStat.Stat(ImageChops.difference(scaled, sample)).mean) / 3
                        if mean <= 3 and locator.evaluate('(e,src)=>(e.currentSrc||e.src)===src',info['source']):
                            return True
        return False

    def _exact_resource(self, locator, raw):
        return self._resource_proof(locator,raw) is True

    def _resource_proof(self, locator, raw):
        """Hash the existing PNG resource, independent of CSS presentation.

        Only embedded PNG/data and this exact Skool origin's blob URLs qualify.
        HTTP/CDN resource reads need separate real-site qualification. No new
        provider request, cookie/storage export, or cross-origin bypass.
        """
        import base64
        try:
            if not locator.is_visible():return False
            data=locator.evaluate('''async e=>{
              if(location.origin!=='https://www.skool.com')return null;
              let src=e.tagName==='IMG'?(e.currentSrc||e.src):null;
              if(!src){const m=getComputedStyle(e).backgroundImage.match(/^url\\(["']?(.*?)["']?\\)$/);if(!m)return null;src=m[1]}
              const u=new URL(src);
              const embedded=src.startsWith('data:image/png;base64,');
              if(!embedded&&(u.protocol!=='blob:'||u.origin!==location.origin))return null;
              const unchanged=()=>e.isConnected&&(e.tagName==='IMG'?(e.currentSrc||e.src)===src:getComputedStyle(e).backgroundImage.includes(src));
              if(e.tagName==='IMG'){
                try{await Promise.race([e.decode(),new Promise((_,reject)=>setTimeout(()=>reject(Error('decode timeout')),1500))])}catch{return false}
                if(!unchanged()||!e.complete||!e.naturalWidth||!e.naturalHeight)return false;
              }
              if(embedded)return src.length<=8400000&&unchanged()?src:false;
              const response=await fetch(src,{credentials:'omit',redirect:'error',signal:AbortSignal.timeout(3000)});
              if(!response.ok||!response.body)return null;
              const reader=response.body.getReader(),chunks=[];let size=0;
              try{for(;;){const {done,value}=await reader.read();if(done)break;size+=value.length;
                if(size>6291456){await reader.cancel();return null}chunks.push(value)}}finally{reader.releaseLock()}
              let binary='';for(const chunk of chunks)for(let i=0;i<chunk.length;i+=8192)binary+=String.fromCharCode(...chunk.subarray(i,i+8192));
              return unchanged()?'data:image/png;base64,'+btoa(binary):false;
            }''')
            if data is None:return self._qualified_https_resource_proof(locator,raw)
            if not isinstance(data,str) or not data.startswith('data:image/png;base64,') or len(data)>8400000:return False
            decoded=base64.b64decode(data.split(',',1)[1],validate=True)
            exact=len(decoded)==len(raw) and hashlib.sha256(decoded).digest()==hashlib.sha256(raw).digest()
            if not exact:return False
            return self._exact_resource_presentation(locator,raw)
        except Exception:
            return False

    def _exact_resource_presentation(self, locator, raw):
        if not locator.is_visible():return False
        box=locator.bounding_box()
        if not box or not all(isinstance(box.get(key),(int,float)) and __import__('math').isfinite(box[key]) and box[key]>0 for key in ('width','height')):return False
        tag=locator.evaluate('e=>e.tagName')
        if tag=='IMG':
            info=locator.evaluate('e=>({connected:e.isConnected,complete:e.complete,width:e.naturalWidth,height:e.naturalHeight})')
            with Image.open(io.BytesIO(raw)) as source:dimensions=source.size
            return info=={'connected':True,'complete':True,'width':dimensions[0],'height':dimensions[1]}
        style=locator.evaluate('e=>({connected:e.isConnected,size:getComputedStyle(e).backgroundSize,position:getComputedStyle(e).backgroundPosition})')
        return style in ({'connected':True,'size':'cover','position':'50% 50%'},{'connected':True,'size':'cover','position':'center center'})

    def _qualified_https_resource_proof(self, locator, raw):
        origin=getattr(self.c,'attachment_resource_origin',None)
        if origin!='https://assets.skool.com':return None
        page=self.page
        def scoped():
            u=urlsplit(page.url)
            return (not page.is_closed() and u.scheme=='https' and u.hostname=='www.skool.com' and not u.username and not u.password
                    and u.port in (None,443) and (u.path.rstrip('/')=='/aiworkshop' or u.path.startswith('/aiworkshop/')))
        if not scoped() or not self._exact_resource_presentation(locator,raw):return False
        source=locator.evaluate(r'''e=>{if(!e.isConnected)return null;if(e.tagName==='IMG')return e.currentSrc||e.src;const m=getComputedStyle(e).backgroundImage.match(/^url\(["']?(.*?)["']?\)$/);return m?m[1]:null}''')
        if not isinstance(source,str):return False
        proof=self.exact_https_resource_diagnostic(locator,raw,{'origin':origin,'source_reference_sha256':hashlib.sha256(source.encode()).hexdigest()})
        with Image.open(io.BytesIO(raw)) as expected:dimensions=expected.size
        return bool(proof.get('resource_matches_expected') is True and proof.get('resource_unchanged') is True
                    and proof.get('resource_format')=='PNG' and proof.get('resource_mime')=='image/png'
                    and (proof.get('resource_width'),proof.get('resource_height'))==dimensions
                    and scoped() and self._exact_resource_presentation(locator,raw))

    def exact_https_resource_diagnostic(self, locator, raw, qualification):
        """Read the pinned existing DOM HTTPS image through the shared verifier."""
        source_script=r'''e=>{if(!e.isConnected)return null;if(e.tagName==='IMG')return e.currentSrc||e.src;const m=getComputedStyle(e).backgroundImage.match(/^url\(["']?(.*?)["']?\)$/);return m?m[1]:null}'''
        source=locator.evaluate(source_script)
        return self.exact_https_source_diagnostic(source,raw,qualification,
            lambda:locator.evaluate(source_script)==source)

    def exact_https_source_diagnostic(self, source, raw, qualification, source_guard):
        """Bounded pinned observed HTTPS PNG read; DOM/event provenance is explicit."""
        import ssl
        import urllib.request
        from PIL import Image
        if source_guard() is not True:raise core.Conflict('Observed image source changed before resource read')
        digest=lambda value:hashlib.sha256(value.encode()).hexdigest() if isinstance(value,str) else None
        reference=digest(source)
        if reference!=qualification['source_reference_sha256']:raise core.Conflict('Observed attachment source changed before resource read')
        u=urlsplit(source)
        segments=[part for part in u.path.split('/') if part]
        expected_shape=[1,32,68] if qualification.get('published_full_resolution') is True else [1,32,64]
        if (u.scheme!='https' or u.hostname!='assets.skool.com' or u.port not in (None,443)
                or u.username or u.password or u.query or u.fragment or u.netloc!='assets.skool.com'
                or [len(part) for part in segments]!=expected_shape
                or qualification.get('published_full_resolution') is True and not __import__('re').fullmatch(r'[a-f0-9]{64}\.png',segments[-1])
                or qualification.get('origin')!='https://assets.skool.com'):
            raise core.Conflict('Observed attachment origin or shape changed')
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ssl.create_default_context()),NoRedirect())
        request=urllib.request.Request(source,headers={'Accept':'image/png,image/*;q=0.9','User-Agent':'PublisherExactResourceRead/1'},method='GET')
        deadline=time.monotonic()+3;chunks=[];size=0
        try:
            with opener.open(request,timeout=3) as response:
                if response.status!=200 or response.geturl()!=source:raise core.Conflict('Resource response changed or redirected')
                declared=response.headers.get('Content-Length')
                if declared and (not declared.isdigit() or int(declared)>6*1024*1024):raise core.Unavailable('Resource exceeds bounded read')
                mime=response.headers.get('Content-Type','').split(';',1)[0].strip().lower()
                while True:
                    if declared and size==int(declared):break
                    if time.monotonic()>=deadline:raise core.Unavailable('Resource read exceeded three-second bound')
                    transport=getattr(getattr(getattr(response,'fp',None),'raw',None),'_sock',None)
                    if transport is None:raise core.Unavailable('Bounded HTTPS transport unavailable')
                    transport.settimeout(max(.001,deadline-time.monotonic()))
                    chunk=response.read1(min(65536,6*1024*1024+1-size))
                    if not chunk:break
                    size+=len(chunk)
                    if size>6*1024*1024:raise core.Unavailable('Resource exceeds bounded read')
                    chunks.append(chunk)
        except (core.Conflict,core.Unavailable):raise
        except Exception as error:raise core.Unavailable('Exact asset read failed: '+type(error).__name__) from None
        if time.monotonic()>deadline:raise core.Unavailable('Resource read exceeded three-second bound')
        if source_guard() is not True:raise core.Conflict('Observed attachment source changed during resource read')
        after=source
        resource=b''.join(chunks);observed=hashlib.sha256(resource).hexdigest()
        try:
            with Image.open(io.BytesIO(resource)) as image:
                image.verify();dimensions=image.size;format=image.format
        except Exception as error:raise core.Unavailable('Observed resource is not a valid image: '+type(error).__name__) from None
        result={'resource_sha256':observed,'resource_bytes':size,'resource_mime':mime,'resource_width':dimensions[0],
                'resource_height':dimensions[1],'resource_format':format,'resource_unchanged':True,
                'before_source_reference_sha256':reference,'after_source_reference_sha256':digest(after),
                'resource_matches_expected':observed==hashlib.sha256(raw).hexdigest() and size==len(raw),
                'https_get_count':1,'credentials_sent':False,'proxy_enabled':False,'redirects_allowed':False,'tls_verified':True}
        if qualification.get('published_full_resolution') is True:result['_published_png_bytes']=resource
        return result

    def attachment_diagnostic(self, root, raw):
        """No screenshot/input/navigation; only bounded existing embedded/blob bytes."""
        import hashlib
        expected=hashlib.sha256(raw).hexdigest()
        result=root.locator('img,div').evaluate_all(r'''async (nodes, avatar) => {
          const hash=async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(b=>b.toString(16).padStart(2,'0')).join('');
          const textHash=s=>hash(new TextEncoder().encode(s));
          if(location.origin!=='https://www.skool.com')return {error:'foreign_origin',candidates:[]};
          if(nodes.length>512)return {error:'node_budget_exceeded',node_count:nodes.length,candidates:[]};
          const media=nodes.filter(e=>e.getClientRects().length&&(e.tagName==='IMG'||getComputedStyle(e).backgroundImage!=='none'));
          if(media.length>16)return {error:'media_budget_exceeded',media_count:media.length,candidates:[]};
          let total=0;const result=[];
          for(const e of media){
            const style=getComputedStyle(e),box=e.getBoundingClientRect();
            let src=e.tagName==='IMG'?(e.currentSrc||e.src):null;
            if(!src){const match=style.backgroundImage.match(/^url\(["']?(.*?)["']?\)$/);src=match?match[1]:null}
            const source=src&&src.length<=8400000?await textHash(src):null;
            const rawAttribute=e.tagName==='IMG'?(e.getAttribute('src')||''):'';
            const rawHash=e.tagName==='IMG'&&rawAttribute.length<=8400000?await textHash(rawAttribute):null;
            const row={element_index:nodes.indexOf(e),tag:e.tagName,box:{x:box.x,y:box.y,width:box.width,height:box.height},background_size:style.backgroundSize,background_position:style.backgroundPosition,source_reference_sha256:source,raw_attribute_sha256:rawHash,
              complete:e.tagName==='IMG'?e.complete:null,natural_width:e.tagName==='IMG'?e.naturalWidth:null,natural_height:e.tagName==='IMG'?e.naturalHeight:null,
              avatar_excluded:e.tagName==='IMG'&&Math.max(box.width,box.height)<=64&&rawHash===avatar};
            result.push(row);
            if(!src||src.length>8400000){row.proof_reason='missing_or_oversized_source';continue}
            let url;try{url=new URL(src)}catch{row.proof_reason='invalid_source';continue}
            row.source_scheme=url.protocol;row.same_origin=url.origin===location.origin;
            row.source_origin=url.origin;row.source_hostname=url.hostname;row.source_port=url.port||null;
            row.source_effective_port=url.port||({'https:':'443','http:':'80'}[url.protocol]||null);
            row.has_url_credentials=!!(url.username||url.password);
            const segments=url.pathname.split('/').filter(Boolean);
            row.path_shape={segment_count:segments.length,segment_lengths:segments.slice(0,32).map(v=>v.length),
              segment_kinds:segments.slice(0,32).map(v=>/^\d+$/.test(v)?'numeric':/^[a-f0-9-]{16,}$/i.test(v)?'opaque_identifier':'segment'),
              image_suffix:(url.pathname.match(/\.(png|jpe?g|webp|gif|avif)$/i)||[])[1]?.toLowerCase()||null};
            row.query_parameter_names=[...new Set([...url.searchParams.keys()])].slice(0,32).map(v=>/^[A-Za-z0-9_.-]{1,64}$/.test(v)?v:'<redacted-name>');

            const unchanged=()=>e.isConnected&&(e.tagName==='IMG'?(e.currentSrc||e.src)===src:getComputedStyle(e).backgroundImage.includes(src));
            if(row.avatar_excluded){row.proof_reason='qualified_avatar_excluded';continue}
            const embedded=src.startsWith('data:image/png;base64,');
            if(!embedded&&(url.protocol!=='blob:'||url.origin!==location.origin)){row.proof_reason='http_or_unqualified_resource_not_read';continue}
            try{
              let bytes,mime;
              if(embedded){const binary=atob(src.split(',')[1]);if(binary.length>6291456){row.proof_reason='resource_budget_exceeded';continue}bytes=Uint8Array.from(binary,c=>c.charCodeAt(0));mime='image/png'}
              else{
                const response=await fetch(src,{credentials:'omit',redirect:'error',signal:AbortSignal.timeout(3000)});
                if(!response.ok||!response.body){row.proof_reason='blob_unavailable';continue}
                mime=response.headers.get('content-type')||'';const reader=response.body.getReader(),chunks=[];let size=0;
                try{for(;;){const part=await reader.read();if(part.done)break;size+=part.value.length;if(size>6291456||total+size>12582912){await reader.cancel();throw Error('resource_budget_exceeded')}chunks.push(part.value)}}finally{reader.releaseLock()}
                bytes=new Uint8Array(size);let offset=0;for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.length}
              }
              total+=bytes.length;if(total>12582912){row.proof_reason='total_resource_budget_exceeded';continue}
              row.resource_sha256=await hash(bytes);row.resource_bytes=bytes.length;row.resource_mime=mime;
              try{const bitmap=await createImageBitmap(new Blob([bytes],{type:mime}));row.resource_width=bitmap.width;row.resource_height=bitmap.height;bitmap.close()}catch{row.resource_decode_failed=true}
              row.source_unchanged=unchanged();row.resource_unchanged=row.source_unchanged;row.proof_reason=row.source_unchanged?'resource_observed':'source_changed';
            }catch(error){row.proof_reason=error?.message==='resource_budget_exceeded'?'resource_budget_exceeded':'resource_read_exception';row.error_type=error?.name||'Error'}
          }
          return {node_count:nodes.length,media_count:media.length,candidate_count:result.filter(r=>!r.avatar_excluded).length,resource_bytes_read:total,candidates:result};
        }''',getattr(self,'avatar_witness',None))
        for candidate in result.get('candidates',[]):
            if candidate.get('resource_sha256'):
                candidate['resource_matches_expected']=candidate['resource_sha256']==expected and candidate.get('resource_bytes')==len(raw)
                candidate['existing_resource_proof_reason']=('exact_resource' if candidate['resource_matches_expected'] else 'resource_hash_or_size_mismatch') if candidate.get('source_unchanged') else 'source_changed'
            else:candidate['existing_resource_proof_reason']=candidate.get('proof_reason','resource_unobserved')
        return {**result,'expected_png_sha256':expected,'expected_png_bytes':len(raw),'media_verification_changed':False,
                'screenshots':0,'uploads':0,'text_entries':0,'post_clicks':0,'navigation':0,'focus_changes':0}

    def _recoverable_attachment(self, root, raw):
        media=self._media(root)
        return len(media)==1 and self._exact_resource(media[0],raw)

    def _attachment(self, root, raw, filename):
        if self.c.attachment_image=='@approved_visual':
            nodes=self._media(root)
            return len(nodes)==1 and self._visual_image(nodes[0],raw)
        image = self._one(self.c.attachment_image, root)
        if self.c.attachment_name is not None and self._one(self.c.attachment_name, root).inner_text().strip() != filename:
            return False
        return self._visual_image(image, raw)

    def _category_control(self, root):
        # Generated CSS may change while the observed button labels remain.
        # Never bypass an ambiguous/hidden qualified control or a foreign value.
        qualified = root.locator(self.c.category)
        count = qualified.count()
        if count:
            return self._one(self.c.category, root)
        if not re.fullmatch(r'button(?:[.#][A-Za-z0-9_-]+)*', self.c.category):
            raise core.Unavailable("Expected category control is absent")
        semantic = root.get_by_role('button', name=re.compile(r'^(?:Select a category|Local AI\/Setup 🤖)$'), exact=True)
        if semantic.count() != 1 or not semantic.is_visible():
            raise core.Unavailable("Expected category control is absent or ambiguous")
        return semantic

    def _set_category(self, root):
        state=self._category_state(root)
        if state=='expected':return
        if state!='unselected':raise core.Conflict('Existing owner category differs; preserved')
        category = self._category_control(root)
        if self.c.category_option is None:
            category.select_option(Publication.TARGET["category_id"])
        else:
            category.click()
            self._one(self.c.category_option).click()

    def _category_state(self, root):
        """An absent/ambiguous control raises; foreign selection is preserved."""
        if self._category_matches(root):return 'expected'
        category=self._category_control(root)
        if self.c.category_option is None:
            return 'unselected' if category.input_value()=='' else 'foreign'
        selected_id=category.get_attribute(self.c.category_id_attribute) if self.c.category_id_attribute else None
        return 'unselected' if not selected_id and category.inner_text().strip()=='Select a category' else 'foreign'

    def _category_matches(self, root):
        category = self._category_control(root)
        if self.c.category_option is None:
            return category.input_value() == Publication.TARGET["category_id"]
        return ((self.c.category_id_attribute is None or category.get_attribute(self.c.category_id_attribute) == Publication.TARGET["category_id"])
                and category.inner_text().strip() == "Local AI/Setup 🤖")

    def _verified_post(self, plan, raw, filename):
        """Fresh readback after the durable claim, immediately before click."""
        root=self._one(self.c.composer)
        if (self._one(self.c.title,root).input_value()!=plan['headline']
                or not self._body_matches(root,plan['copy']) or not self._category_matches(root)
                or not self._attachment(root,raw,filename)):
            raise core.Conflict('Composer changed after Post claim; fence retained, no click')
        post=self._one(self.c.post_button,root)
        if post.is_disabled():raise core.Unavailable('Post control changed after claim; fence retained, no click')
        return post

    def submit(self, execution):
        """Real public Playwright actions; called only on intercepted fixtures now."""
        plan = execution["package"]["plan"]
        phase, draft, filled, post_clicked = "preflight", False, False, False
        try:
            self._gate(execution, "open_composer")
            raw, filename = self._source(execution)
            existing = self.reconcile(execution)
            if existing.get("state") == "published":
                return dict(existing, post_clicked=False, form_filled=False,
                            remote_draft_possible=False, publication_origin="observed_existing")
            composer = self.page.locator(self.c.composer)
            if composer.count() and composer.is_visible():
                self._compatible(composer, plan)
            if not composer.count() or not composer.is_visible():
                self._one(self.c.open_composer).click()
            composer = self._one(self.c.composer)
            self._compatible(composer, plan)
            has_media = not self._empty(composer) and bool(self._media(composer))
            if has_media and not self._recoverable_attachment(composer, raw):
                raise core.Conflict('Full existing graphic cannot be verified; preserve draft and qualify media recovery')
            self._stage(execution, 'composer_acquired', existing_graphic=has_media)
            self._gate(execution, "upload")
            phase = "upload"
            payload={"name": filename, "mimeType": "image/png", "buffer": raw}
            if has_media:
                draft = True
            elif self.c.file_input is not None:
                file=composer.locator(self.c.file_input)
                if file.count()!=1 or file.get_attribute('type')!='file':raise core.Conflict('Observed file input changed')
                draft=True
                file.set_input_files(payload,timeout=self.c.timeout_ms)
            else:
                with self.page.expect_file_chooser(timeout=self.c.timeout_ms) as chooser:
                    self._one(self.c.file_trigger, composer).click()
                draft = True  # Once bytes are offered, a provider draft may exist.
                chooser.value.set_files(payload, timeout=self.c.timeout_ms)
            if self.c.attachment_image=='@approved_visual':
                deadline=self.clock()+self.c.timeout_ms/1000
                end=time.monotonic()+self.c.timeout_ms/1000
                while time.monotonic()<end and not self._attachment(composer,raw,filename):time.sleep(.1)
            else:
                image = composer.locator(self.c.attachment_image)
                image.wait_for(state="visible", timeout=self.c.timeout_ms)
            if not self._attachment(composer, raw, filename):
                raise core.Unavailable("Attachment does not visibly match the approved PNG")
            phase = "verified_attachment"
            self._stage(execution, phase, attachment_verified=True)
            self._gate(execution, "fill")
            title, body = self._compatible(composer, plan)
            phase = "fill_title"
            filled = True  # A failed fill may still have changed part of a draft.
            if title != plan['headline']:
                self._gate(execution, 'fill')
                title, body = self._compatible(composer, plan)
                if title != plan['headline']:
                    self._one(self.c.title, composer).fill(plan["headline"])
            if self._one(self.c.title, composer).input_value() != plan['headline']:
                raise core.Conflict('Title fill did not persist')
            self._stage(execution, 'title_verified', title_verified=True)
            self._compatible(composer, plan)
            phase = "fill_copy"
            if not self._body_matches(composer, plan['copy']):
                self._gate(execution, 'fill')
                self._compatible(composer, plan)
                if not self._body_matches(composer, plan['copy']):
                    self._fill_body(composer, plan["copy"])
            if not self._body_matches(composer, plan['copy']):
                raise core.Conflict('Body fill did not persist')
            self._stage(execution, 'body_verified', body_verified=True)
            filled = True
            phase = "select_category"
            if not self._category_matches(composer):
                self._gate(execution, 'fill')
                self._compatible(composer, plan)
                self._set_category(composer)
            if not self._category_matches(composer):
                raise core.Conflict('Category selection did not persist')
            self._stage(execution, 'category_verified', category_verified=True)
            phase = "final_verification"
            self._gate(execution, "post")
            if (self._one(self.c.title, composer).input_value() != plan["headline"]
                    or not self._body_matches(composer,plan["copy"]) or not self._category_matches(composer)
                    or not self._attachment(composer, raw, filename)):
                raise core.Conflict("Composer no longer matches the exact approved package")
            post = self._one(self.c.post_button, composer)
            if post.is_disabled():
                raise core.Unavailable("Post control is disabled")
            self._stage(execution, 'final_verification', title_verified=True, body_verified=True,
                        category_verified=True, attachment_verified=True, submit_enabled=True)
            if not self._claim_post(execution):
                return {"state": "unknown", "post_clicked": None, "form_filled": filled,
                        "remote_draft_possible": draft, "reason": "Post claim already fenced or owner disposition changed"}
            phase, post_clicked = "post_fenced", False
            post=self._verified_post(plan,raw,filename)
            post_clicked=None
            post.click(timeout=self.c.timeout_ms)
            post_clicked = True
            self._stage(execution, 'submit_activated', post_clicked=True)
            result = self._settled_result(execution)
            self._stage(execution, 'published_verification', published=result.get('state') == 'published')
            return dict(result, post_clicked=True, form_filled=True, remote_draft_possible=True)
        except Exception as error:
            evidence = None
            field_checks={}
            try:
                root=self._one(self.c.composer)
                for field,actual,expected in [('title',self._one(self.c.title,root).input_value(),plan['headline']),
                                               ('body',self._body(root),plan['copy'])]:
                    field_checks[field]={'matches':actual==expected,
                        'actual_sha256':hashlib.sha256(actual.encode()).hexdigest(),
                        'expected_sha256':hashlib.sha256(expected.encode()).hexdigest()}
                field_checks['category']={'matches':self._category_matches(root)}
            except Exception:
                pass
            try:
                evidence = self._capture("stopped-" + phase)
            except Exception:
                pass
            explicit_upload_error=False
            if phase=='upload' and self.c.upload_error:
                try:explicit_upload_error=self.page.locator(self.c.upload_error).is_visible()
                except Exception:pass
            state = "unknown" if phase == "post_fenced" else ("upload_failed" if explicit_upload_error else "unknown") if phase == "upload" else "blocked_before_post"
            return {"state": state, "post_clicked": post_clicked, "form_filled": filled,
                    "remote_draft_possible": draft, "error_type": type(error).__name__,
                    "phase": phase,
                    "reason": str(error)[:300] if isinstance(error,(core.Conflict,core.Unavailable)) else "Browser operation did not complete; inspect the saved evidence",
                    "observation": {"evidence_reference": evidence,'field_checks':field_checks}}

    def post_prepared(self, execution):
        """Explicitly reconfirmed exact existing draft: never upload or fill."""
        self._gate(execution,'post')
        execution = dict(execution, check=self.readonly_check(execution))
        plan=execution['package']['plan'];raw,filename=self._source(execution)
        root=self._one(self.c.composer)
        if (self._one(self.c.title,root).input_value()!=plan['headline']
                or not self._body_matches(root,plan['copy'])
                or not self._category_matches(root) or not self._attachment(root,raw,filename)):
            raise core.Conflict('Existing draft differs from exact approved package; preserved')
        post=self._one(self.c.post_button,root)
        if post.is_disabled():raise core.Unavailable('Post is disabled')
        self._capture('exact-prepared-before-post')
        if not self._claim_post(execution):raise core.Conflict('Post already fenced; no click')
        clicked=False
        try:
            post=self._verified_post(plan,raw,filename)
            clicked=None
            post.click(timeout=self.c.timeout_ms)
            clicked=True
            self.page.wait_for_timeout(1200)
            result=self._settled_result(execution)
            return dict(result,post_clicked=True,form_filled=True,remote_draft_possible=True)
        except Exception as error:return {'state':'unknown','post_clicked':clicked,'form_filled':True,'remote_draft_possible':True,'error_type':type(error).__name__}

    def _published_media_proof(self, image, raw, filename, post=None):
        """Read observed full-resolution PNG pixels; never derive a provider URL."""
        if getattr(self.c,'attachment_resource_origin',None)!='https://assets.skool.com':raise core.Conflict('Published image origin is not qualified')
        page=self.page;before_url=page.url
        self._scope(check_category=False,result_only=getattr(self,'result_identity_guard',None) is not None)
        if page.is_closed():raise core.Conflict('Published page closed')
        source_script=r'''e=>{if(!e.isConnected)return null;if(e.tagName==='IMG')return e.currentSrc||e.src;const m=getComputedStyle(e).backgroundImage.match(/^url\(["']?(.*?)["']?\)$/);return m?m[1]:null}'''
        thumbnail_source=image.evaluate(source_script)
        if not isinstance(thumbnail_source,str) or not image.is_visible():raise core.Conflict('Observed post image unavailable')
        metadata=page.locator('meta[property="og:image"]')
        if metadata.count():
            if metadata.count()!=1:raise core.Conflict('Published image metadata is ambiguous')
            full_source=metadata.get_attribute('content') or ''
            original=urlsplit(thumbnail_source);full_url=urlsplit(full_source)
            original_parts=original.path.split('/');full_parts=full_url.path.split('/')
            original_id=re.fullmatch(r'([a-f0-9]{64})(?:-md)?\.png',original_parts[-1])
            full_id=re.fullmatch(r'([a-f0-9]{64})\.png',full_parts[-1])
            if (original.scheme!='https' or original.netloc!='assets.skool.com' or original.query or original.fragment
                    or full_url.scheme!='https' or full_url.netloc!='assets.skool.com' or full_url.query or full_url.fragment
                    or not original_id or not full_id or original_id.group(1)!=full_id.group(1)
                    or original_parts[:-1]!=full_parts[:-1]):
                raise core.Conflict('Observed metadata image does not match the post attachment lineage')
            def metadata_guard():
                if (page.is_closed() or page.url!=before_url or metadata.count()!=1
                        or metadata.get_attribute('content')!=full_source or image.evaluate(source_script)!=thumbnail_source):return False
                self._scope(check_category=False,result_only=getattr(self,'result_identity_guard',None) is not None)
                return True
            proof=self.exact_https_source_diagnostic(full_source,raw,{'origin':'https://assets.skool.com',
                'source_reference_sha256':hashlib.sha256(full_source.encode()).hexdigest(),'published_full_resolution':True,
                'source_kind':'observed_post_og_image'},metadata_guard)
            pixels=exact_published_png_pixels(proof.pop('_published_png_bytes'),raw)
            if not metadata_guard():raise core.Conflict('Observed post metadata linkage changed during verification')
            return {**pixels,'observed_full_source_reference_sha256':hashlib.sha256(full_source.encode()).hexdigest(),
                'observed_thumbnail_source_reference_sha256':hashlib.sha256(thumbnail_source.encode()).hexdigest(),
                'source_observed_from_dom':True,'source_observed_from_metadata':'og:image',
                'observed_asset_url':full_source,'url_derived':False}
        full=image
        tag=image.evaluate('e=>e.tagName')
        if tag!='IMG' or image.get_attribute('alt')!=filename:
            from api import content_publish_session as session
            registry=getattr(session,'_published_image_viewers',None)
            if registry is None:registry={};session._published_image_viewers=registry
            key=(self.binding,self.page_token)
            owned=registry.get(key)
            expected={'page':page,'filename':filename,'thumbnail_source':thumbnail_source,'post_url':before_url}
            viewer=self.page.get_by_role('img',name=filename,exact=True)
            if owned is not None and owned!=expected:raise core.Conflict('Other owned image viewer preserved; source linkage changed')
            if owned is None:
                if viewer.count() and viewer.is_visible():raise core.Conflict('Existing image viewer preserved; post-to-image linkage is not established')
                u=urlsplit(thumbnail_source);parts=[part for part in u.path.split('/') if part]
                if (u.scheme!='https' or u.netloc!='assets.skool.com' or u.query or u.fragment or len(parts)!=3
                        or len(parts[0])!=1 or len(parts[1])!=32 or not __import__('re').fullmatch(r'[a-f0-9]{64}-md\.png',parts[2])):
                    raise core.Conflict('Observed published thumbnail shape is not qualified')
                if len(registry)>=64:raise core.Unavailable('Image viewer ownership budget exceeded; existing views preserved')
                activation=image
                role=image.locator('xpath=ancestor::div[@role="button"][1]') if tag=='DIV' else None
                if role is not None and role.count():
                    if role.count()!=1 or post is None or post.count()!=1:
                        raise core.Conflict('Unique verified-post image control required')
                    handle=role.element_handle()
                    try:
                        if handle is None or post.evaluate('(p,e)=>p.contains(e)',handle) is not True:
                            raise core.Conflict('Image control is outside the verified post')
                    finally:
                        if handle is not None:handle.dispose()
                    label=(role.get_attribute('aria-label') or role.inner_text()).strip().casefold()
                    if label in {'post','publish','publish now'} or role.locator('input,textarea,form').count():
                        raise core.Conflict('Publication control cannot be used for image observation')
                    activation=role
                image.evaluate("e=>e.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'})")
                hit=activation.evaluate("""e=>{const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,h=document.elementFromPoint(x,y);return {in_view:x>=0&&x<innerWidth&&y>=0&&y<innerHeight,hit_within:e===h||e.contains(h),tag:e.tagName,role:e.getAttribute('role')}}""")
                if (image.evaluate(source_script)!=thumbnail_source or page.url!=before_url
                        or not activation.is_visible() or not hit['in_view'] or not hit['hit_within']):
                    raise core.Unavailable('Observed image control is covered or changed; existing result preserved')
                self._scope(check_category=False,result_only=getattr(self,'result_identity_guard',None) is not None)
                try:
                    if (role is not None and activation is role and role.get_attribute('aria-disabled')=='true'
                            and role.get_attribute('aria-roledescription')=='sortable'):
                        wrapper=role.element_handle()
                        try:
                            point=image.evaluate("""(e,wrapper)=>{const r=e.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2,h=document.elementFromPoint(x,y),disabled=[];let n=e,action=false;while(n){if(['post','publish','publish now'].includes((n.getAttribute('aria-label')||'').trim().toLowerCase()))action=true;if(n.hasAttribute('disabled')||n.getAttribute('aria-disabled')==='true')disabled.push(n);n=n.parentElement}return {x,y,hit_within:e===h||e.contains(h),self_disabled:e.hasAttribute('disabled')||e.getAttribute('aria-disabled')==='true',only_sortable_disabled:disabled.length===1&&disabled[0]===wrapper,native_disabled:!!e.closest('button[disabled],input[disabled],select[disabled],textarea[disabled]'),form_ancestor:!!e.closest('form'),action_ancestor:action||!!e.closest('button,input,select,textarea')}}""",wrapper)
                        finally:
                            if wrapper is not None:wrapper.dispose()
                        if (point['self_disabled'] or point['native_disabled'] or point['form_ancestor'] or point['action_ancestor']
                                or not point['only_sortable_disabled'] or not point['hit_within']
                                or image.evaluate(source_script)!=thumbnail_source or page.url!=before_url):
                            raise core.Conflict('Disabled image control is outside the qualified sortable-only read case')
                        self._scope(check_category=False,result_only=getattr(self,'result_identity_guard',None) is not None)
                        page.mouse.click(point['x'],point['y'])
                    else:
                        activation.click(timeout=self.c.timeout_ms)
                except Exception as error:
                    self._media_activation_error={'type':type(error).__name__,'message':str(error)[:1600],'control':hit}
                    raise
                registry[key]=expected
            full=self.page.get_by_role('img',name=filename,exact=True)
            try:full.wait_for(state='visible',timeout=self.c.timeout_ms)
            except Exception:raise core.Unavailable('Published image view is still loading; existing viewer retained') from None
            if full.count()!=1:raise core.Conflict('No unique observed full-resolution approved image')
        info=full.evaluate("""async (e, timeout) => {
          const source=e.currentSrc||e.src;
          try{await Promise.race([e.decode(),new Promise((_,reject)=>setTimeout(()=>reject(Error('decode timeout')),timeout))])}catch{return {connected:e.isConnected,source_stable:source===(e.currentSrc||e.src),complete:false,width:0,height:0}}
          return {connected:e.isConnected,source_stable:source===(e.currentSrc||e.src),complete:e.complete,width:e.naturalWidth,height:e.naturalHeight};
        }""",min(1500,self.c.timeout_ms))
        if info.get('connected') is not True or info.get('source_stable') is not True:
            raise core.Conflict('Published image source changed during decode')
        if info.get('complete') is not True:
            raise core.Unavailable('Published image decode is incomplete')
        if (info.get('width'),info.get('height'))!=(1536,1024):
            raise core.Conflict('Published image dimensions differ from the approved graphic')
        source=full.evaluate(source_script)
        if not isinstance(source,str):raise core.Conflict('Full-resolution observed source unavailable')
        proof=self.exact_https_resource_diagnostic(full,raw,{'origin':'https://assets.skool.com',
            'source_reference_sha256':hashlib.sha256(source.encode()).hexdigest(),'published_full_resolution':True})
        observed=proof.pop('_published_png_bytes')
        pixels=exact_published_png_pixels(observed,raw)
        if (self.page is not page or page.is_closed() or page.url!=before_url or image.evaluate(source_script)!=thumbnail_source
                or full.evaluate(source_script)!=source):raise core.Conflict('Observed post/image linkage changed during verification')
        self._scope(check_category=False,result_only=getattr(self,'result_identity_guard',None) is not None)
        return {**pixels,'observed_full_source_reference_sha256':hashlib.sha256(source.encode()).hexdigest(),
                'observed_thumbnail_source_reference_sha256':hashlib.sha256(thumbnail_source.encode()).hexdigest(),
                'source_observed_from_dom':True,'url_derived':False}

    def _settled_result(self, execution):
        return settle_result(lambda: self.reconcile(execution), self.page.wait_for_timeout)

    def reconcile(self, execution):
        """Observe existing results only; no composer, upload or Post is repeated."""
        checks={}
        try:
            if self.authorize(execution, "reconcile_readonly") is not True:
                raise core.Unavailable("Read-only reconciliation authority unavailable")
            self._scope(check_category=False, result_only=self.result_identity_guard is not None)
            plan = execution["package"]["plan"]
            raw, filename = self._source(execution)
            posts = self.page.locator(self.c.published_post).filter(
                has=self.page.locator(self.c.published_title).filter(has_text=plan["headline"]))
            if posts.count() == 0:
                # Skool's group feed is an excerpt. Follow only an actually
                # observed exact-title group permalink, preserving any draft.
                editor=self.page.locator(self.c.composer)
                if editor.count() and editor.is_visible() and not self._empty(editor):
                    return {"state":"unknown","reason":"Existing draft preserved during result check"}
                # One current DOM snapshot avoids stale per-anchor auto-waits
                # while Skool hydrates or refreshes the feed.
                links=self.page.locator('a[href]').evaluate_all("""(es,title)=>{
                    if(es.length>10000)return null;
                    return es.filter(e=>e.innerText.trim()===title&&e.getClientRects().length).map(e=>e.href);
                }""",plan['headline'])
                if links is None:raise core.Unavailable('Existing post link snapshot exceeds bound')
                hrefs=[]
                for href in links:
                    u=urlsplit(href)
                    if u.scheme=='https' and u.netloc=='www.skool.com' and u.path.startswith('/aiworkshop/') and len(u.path)>len('/aiworkshop/') and not u.query and not u.fragment:hrefs.append(href)
                hrefs=list(dict.fromkeys(hrefs))
                if len(hrefs)==1:
                    self.page.goto(hrefs[0],wait_until='domcontentloaded',timeout=self.c.timeout_ms)
                    self.page.locator(self.c.published_post).wait_for(state='visible',timeout=self.c.timeout_ms)
                    posts=self.page.locator(self.c.published_post).filter(has=self.page.locator(self.c.published_title).filter(has_text=plan['headline']))
            if posts.count() != 1:
                return {"state": "unknown", "reason": "No unique observed matching post"}
            post = posts
            title = self._one(self.c.published_title, post).inner_text()
            body_control=self._one(self.c.published_body,post)
            more=body_control.get_by_text('See more',exact=True)
            if more.count()==1 and more.is_visible():more.click()
            paragraphs=body_control.locator('div.sc-3f0e3d8e-3')
            body='\n\n'.join(n.inner_text() for n in paragraphs.all()) if paragraphs.count() else body_control.inner_text()
            account = urlsplit(self._one(self.c.published_account, post).get_attribute("href") or "").path
            category_control = self._one(self.c.published_category, post)
            if self.c.published_category_id_attribute is None:
                category = Publication.TARGET['category_id'] if category_control.inner_text().strip() == 'Local AI/Setup 🤖' else None
            else:
                category = category_control.get_attribute(self.c.published_category_id_attribute)
            link = urljoin(self.page.url,self._one(self.c.published_link, post).get_attribute("href") or "") if self.c.published_link else self.page.url
            url = urlsplit(link)
            if self.c.published_image=='@approved_visual':
                media=self._media(post)
                if len(media)!=1:return {'state':'unknown','reason':'Published media absent or ambiguous'}
                image=media[0]
            else:image = self._one(self.c.published_image, post)
            fields={'title':title==plan['headline'],'copy':body==plan['copy'],'author':account=='/@rick-messer-2585',
                    'category':category==Publication.TARGET['category_id'],'permalink':url.scheme=='https' and url.hostname=='www.skool.com'
                    and not url.username and not url.password and url.port in (None,443) and url.path.startswith('/aiworkshop/')}
            checks={key:{'matches':matches} for key,matches in fields.items()}
            checks['copy'].update(actual_sha256=hashlib.sha256(body.encode()).hexdigest(),expected_sha256=hashlib.sha256(plan['copy'].encode()).hexdigest())
            if not all(fields.values()):
                return {'state':'unknown','reason':'Observed post does not match the approved package','observation':{'field_checks':checks}}
            checks['media']={'matches':False,'verification':'exact_full_resolution_rgba_png'}
            media_proof=self._published_media_proof(image,raw,filename,post=post)
            checks['media']['matches']=True
            return {"state": "published", "observation": {
                "authenticated_account_id": Publication.TARGET["account_id"],
                "group_url": Publication.TARGET["group_url"], "category_id": category,
                "headline": title, "copy": body, "post_url": link,
                "attachment_verified": True, "approved_png_sha256": plan["graphic_sha256"],"published_media_proof":media_proof,"field_checks":checks,
                "evidence_reference": self._capture("observed-post")}}
        except Exception as error:
            reason=str(error)[:180] if isinstance(error,(core.Conflict,core.Unavailable)) else 'Published result read did not complete'
            observation={'field_checks':checks}
            if getattr(self,'_media_activation_error',None):observation['media_activation_error']=self._media_activation_error
            if 'link' in locals() and checks.get('permalink',{}).get('matches') is True:
                observation['observed_post_url']=link
            try:observation['evidence_reference']=self._capture('result-read-stopped')
            except Exception:pass
            return {"state":"unknown","error_type":type(error).__name__,"reason":reason,"observation":observation}

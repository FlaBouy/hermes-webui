"""Opt-in, same-origin bridge to the fixed local SENTINEL service."""

import os
import urllib.error
import urllib.request

LIMIT = 32 * 1024 * 1024


def handle_get(handler, parsed):
    if not parsed.path.startswith("/sentinel/"):
        return False
    if os.environ.get("ARGUS_SENTINEL_ENABLED") != "1":
        handler.send_error(404)
        return True

    if parsed.path.startswith('/sentinel/network/'):
        return handle_network_get(handler, parsed)

    # No client-supplied destination, credentials, cookies or redirect following.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    url = "http://127.0.0.1:8795" + parsed.path
    if parsed.query:
        url += "?" + parsed.query
    try:
        with urllib.request.build_opener(NoRedirect).open(url, timeout=18) as response:
            data = response.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError("SENTINEL response exceeds bound")
            handler.send_response(200)
            for key in (
                "Content-Type",
                "Content-Security-Policy",
                "Referrer-Policy",
                "X-Content-Type-Options",
            ):
                if response.headers.get(key):
                    handler.send_header(key, response.headers[key])
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("Content-Length", str(len(data)))
            handler.end_headers()
            handler.wfile.write(data)
    except urllib.error.HTTPError as error:
        handler.send_error(404 if error.code == 404 else 502, "SENTINEL unavailable")
        error.close()
    except (OSError, ValueError):
        handler.send_error(502, "SENTINEL unavailable")
    return True


def handle_post(handler, parsed):
    """Called only after the parent route's authentication and CSRF checks."""
    allowed = {"/sentinel/api/knowledge/ask", "/sentinel/api/knowledge/speak", "/sentinel/api/infrastructure/action", "/sentinel/api/property/model/action"}
    if not parsed.path.startswith("/sentinel/"):
        return False
    if os.environ.get("ARGUS_SENTINEL_ENABLED") != "1" or parsed.path not in allowed:
        handler.send_error(404)
        return True
    try:
        length = int(handler.headers.get("Content-Length", "0"))
        if (
            not 0 < length <= (1_000_000 if parsed.path == "/sentinel/api/property/model/action" else 16384)
            or parsed.query
            or handler.headers.get("Content-Type") != "application/json"
        ):
            raise ValueError("Invalid request")
        body = handler.rfile.read(length)
        if len(body) != length:
            raise ValueError("Incomplete request")
    except ValueError:
        handler.send_error(400)
        return True

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    request = urllib.request.Request(
        "http://127.0.0.1:8795" + parsed.path.removeprefix("/sentinel"),
        data=body,
        headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:8795"},
    )
    try:
        with urllib.request.build_opener(NoRedirect).open(
            request, timeout=35
        ) as response:
            kind = response.headers.get("Content-Type", "")
            if kind not in ("application/json", "audio/mpeg"):
                raise ValueError("Invalid response type")
            data = response.read(8_000_001)
            if len(data) > 8_000_000:
                raise ValueError("Response exceeds bound")
            handler.send_response(200)
            handler.send_header("Content-Type", kind)
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("Content-Length", str(len(data)))
            handler.end_headers()
            handler.wfile.write(data)
    except urllib.error.HTTPError as error:
        handler.send_error(
            error.code if error.code in (400, 403, 404, 409, 413, 429, 503) else 502,
            "SENTINEL request unavailable",
        )
        error.close()
    except (OSError, ValueError):
        handler.send_error(502, "SENTINEL request unavailable")
    return True


"""Fixed-destination GET-only PRISM presentation bridge; parent enforces auth."""
import re
import urllib.error
import urllib.request

PREFIX = '/sentinel/network'
READS = {'/api/office/snapshot', '/api/office/catalog', '/api/office/operations/status', '/api/office/operations/changes'}
LIMIT = 32 * 1024 * 1024
POLICY = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; worker-src 'self' blob:; frame-src 'none'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"
BOOT = r'''<script>
// N1: transient, bounded startup evidence. No logging, storage or network output.
(() => {
 const prefix='Network · View only · Commands and sessions unavailable';
 const files=new Set(['office-memory-69b8e953eb2c.js','office-memory-a070756e4e7c.js','office-zofRlD3E.css']);
 const names=new Set(['Error','TypeError','ReferenceError','SyntaxError','RangeError','URIError','EvalError','AggregateError','SecurityError','AbortError','NetworkError']);
 const directives=new Set(['script-src','script-src-elem','style-src','style-src-elem','connect-src','worker-src','default-src','frame-src']);
 let status='N1: JavaScript started',priority=0,mounted=false,timer;
 const show=()=>{const banner=document.getElementById('network-view-only');if(banner)banner.textContent=prefix+' · '+status;};
 const report=(value,rank)=>{if(rank<priority)return;priority=rank;status=value;show();};
 const file=value=>{try{const url=new URL(value,location.href);if(url.origin!==location.origin)return 'external resource';const name=url.pathname.split('/').pop();return files.has(name)?name:'resource';}catch{return 'resource';}};
 const type=value=>{try{return names.has(value?.name)?value.name:'Error';}catch{return 'Error';}};
 const mountedCheck=()=>{const root=document.getElementById('root');if(!mounted&&root?.querySelector('[data-office-poc="true"]')){mounted=true;clearTimeout(timer);if(priority<=1)priority=0;report('N1: App mounted',0);}show();};
 addEventListener('error',event=>{
  const target=event.target;
  if(target&&target!==window&&(target.tagName==='SCRIPT'||target.tagName==='LINK')){
   report('N1: Resource load failed · '+file(target.src||target.href),3);
  }else{
   const line=Number.isInteger(event.lineno)&&event.lineno>0&&event.lineno<100000?':'+event.lineno:'';
   report('N1: Runtime '+type(event.error)+' · '+file(event.filename)+line,4);
  }
 },true);
 addEventListener('unhandledrejection',event=>report('N1: Unhandled '+type(event.reason),4));
 addEventListener('securitypolicyviolation',event=>{
  const directive=directives.has(event.effectiveDirective)?event.effectiveDirective:'policy';
  report('N1: CSP blocked · '+directive,4);
 });
 addEventListener('load',event=>{if(!mounted&&event.target?.tagName==='SCRIPT'&&file(event.target.src)==='office-memory-69b8e953eb2c.js')report('N1: Module loaded; awaiting app',0);},true);
 addEventListener('DOMContentLoaded',()=>{
  mountedCheck();
  const root=document.getElementById('root');
  if(root)new MutationObserver(mountedCheck).observe(root,{childList:true,subtree:true});
 });
 timer=setTimeout(()=>{if(!mounted)report('N1: Startup timeout; app not mounted',1);},25000);
})();

</script><script>
// Display-only recovery. The server independently rejects non-allowlisted paths.
(() => {
 const base='/sentinel/network', reads=new Set(['/api/office/snapshot','/api/office/operations/status','/api/office/operations/changes']);
 const original=window.fetch.bind(window);
 window.fetch=(input,options={})=>{
  const url=new URL(typeof input==='string'||input instanceof URL?input:input.url,location.href);
  const method=String(options.method||(input instanceof Request?input.method:'GET')).toUpperCase();
  if(method!=='GET'||url.origin!==location.origin)return Promise.resolve(new Response(JSON.stringify({error:'Network presentation is view only.'}),{status:403,headers:{'Content-Type':'application/json'}}));
  if(reads.has(url.pathname)){url.pathname=base+url.pathname;return original(url,options);}
  if(url.pathname.startsWith(base+'/assets/'))return original(input,options);
  return Promise.resolve(new Response(JSON.stringify({error:'Unavailable in Network presentation.'}),{status:403,headers:{'Content-Type':'application/json'}}));
 };
 window.WebSocket=class{constructor(){throw Error('Sessions are disabled in Network presentation.');}};
 const disable=()=>document.querySelectorAll('button').forEach(b=>{
  const text=[b.textContent,b.title,b.getAttribute('aria-label')].join(' ');
  if(/terminal|desktop|refresh|check|capture|sample|start|stop|approve|execute|propose|cancel|run fixture|ingest|publish|restart|recover/i.test(text)){b.disabled=true;b.title='Unavailable in view-only presentation';}
 });
 addEventListener('DOMContentLoaded',()=>{disable();new MutationObserver(disable).observe(document.getElementById('root'),{childList:true,subtree:true});});
})();
</script><style>body{padding-top:28px!important}#network-view-only{position:fixed;z-index:99999;top:0;left:0;right:0;height:28px;display:flex;align-items:center;justify-content:center;background:#122838;color:#bde8ea;font:13px system-ui}button:disabled{opacity:.4}</style>'''

def network_path(path, query):
    if query or '%' in path or '\\' in path:
        return None
    suffix = path.removeprefix(PREFIX)
    if suffix == '/office.html' or suffix in READS:
        return suffix
    if re.fullmatch(r'/assets/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:js|css|svg|png|jpg|jpeg|webp|woff2?|ttf|json)', suffix):
        return suffix
    return None

def adapt_network(data, kind, path):
    if path == '/office.html':
        if 'text/html' not in kind:
            raise ValueError('Unexpected Network document')
        text = data.decode('utf-8').replace('"/assets/', '"'+PREFIX+'/assets/')
        return text.replace('<head>', '<head>'+BOOT, 1).replace('<body ', '<body ', 1).replace('<div id="root">', '<div id="network-view-only">Network · View only · Commands and sessions unavailable · N1: JavaScript pending</div><noscript><p style="color:#bde8ea;padding:12px">N1: Network cannot start while JavaScript is disabled.</p></noscript><div id="root">', 1).encode()
    if path.endswith('.js') and ('javascript' in kind):
        # Vite's preload helper uses root-relative chunk URLs.
        return data.replace(b'"/assets/', ('"'+PREFIX+'/assets/').encode()).replace(b"'/assets/", ("'"+PREFIX+'/assets/').encode())
    return data

def handle_network_get(handler, parsed):
    suffix = network_path(parsed.path, parsed.query)
    if suffix is None:
        handler.send_error(404)
        return True
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    try:
        # No forwarded browser Origin, cookies, credentials or destination input.
        with urllib.request.build_opener(NoRedirect).open('http://127.0.0.1:5280'+suffix, timeout=8) as response:
            data=response.read(LIMIT+1)
            if len(data)>LIMIT: raise ValueError('Network response too large')
            kind=response.headers.get('Content-Type','application/octet-stream')
            data=adapt_network(data,kind,suffix)
            handler.send_response(200)
            for key,value in [('Content-Type',kind),('Content-Security-Policy',POLICY),('X-Content-Type-Options','nosniff'),('Cache-Control','no-store'),('Content-Length',str(len(data)))]:
                handler.send_header(key,value)
            handler.end_headers();handler.wfile.write(data)
    except urllib.error.HTTPError as error:
        handler.send_error(404 if error.code==404 else 502,'Network view unavailable');error.close()
    except (OSError,ValueError):
        handler.send_error(502,'Network view unavailable')
    return True

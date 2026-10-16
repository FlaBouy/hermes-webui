"""Biggy remote-only Armory. No credentials, OAuth, local packages or tool execution."""
from __future__ import annotations
import copy
import concurrent.futures
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import tempfile
import threading
import time
import urllib.parse
import uuid

REGISTRY = 'https://registry.modelcontextprotocol.io/v0.1/servers'
MAX_BYTES = 262144
LOCK = threading.RLock()
SEARCHES = {}
RESOLVER = concurrent.futures.ThreadPoolExecutor(max_workers=2,thread_name_prefix='biggy-armory-dns')
DNS_SLOTS = threading.BoundedSemaphore(2)

class Refused(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def text(value, limit=160):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit or any(ord(c)<32 for c in value):
        raise Refused('Enter valid text within the field limit.')
    return value.strip()


def endpoint(value):
    """Public noncredential HTTPS endpoints only; no userinfo/query/fragment."""
    value = text(value, 1500)
    try:
        parsed = urllib.parse.urlsplit(value)
        if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.port not in (None,443)
            or '\\' in value or any(c.isspace() for c in value)):
            raise ValueError()
        host = parsed.hostname.encode('idna').decode('ascii').lower()
        if host in {'localhost','metadata.google.internal'} or host.endswith(('.local','.internal','.localhost','.invalid')):
            raise ValueError()
        try:
            if not ipaddress.ip_address(host).is_global:raise ValueError()
        except ValueError:
            if re.fullmatch(r'[0-9.:]+', host):raise ValueError()
        if not re.fullmatch(r'[a-z0-9.-]+',host) or '.' not in host:raise ValueError()
        # Personal MCP URLs often contain bearer material in the path.
        if re.search(r'(?i)(?:/(?:token|secret|api[_-]?key)(?:/|=)|/api/mcp/[^/]+|/[a-z0-9_-]{40,}(?:/|$))',urllib.parse.unquote(parsed.path)):
            raise Refused('Personal or credential-bearing URLs need protected credential setup; use a public endpoint here.')
        return urllib.parse.urlunsplit(('https',host,parsed.path or '/', '', ''))
    except Refused:raise
    except Exception:raise Refused('Use a public HTTPS endpoint without credentials, query parameters or fragments.') from None


def public_addresses(host):
    try:
        if not DNS_SLOTS.acquire(blocking=False):raise Refused('Remote DNS is busy; try again later.',503)
        try:future=RESOLVER.submit(socket.getaddrinfo,host,443,type=socket.SOCK_STREAM)
        except BaseException:DNS_SLOTS.release();raise
        future.add_done_callback(lambda _:DNS_SLOTS.release())
        infos=future.result(timeout=3)
        addresses=list(dict.fromkeys(info[4][0] for info in infos))
        if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):raise ValueError()
        return addresses
    except Exception:raise Refused('Endpoint must resolve only to public internet addresses.',502) from None


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, ip, timeout):
        super().__init__(host,443,timeout=timeout,context=ssl.create_default_context())
        self.pinned_ip=ip
        self.network_socket=None
    def connect(self):
        raw=socket.create_connection((self.pinned_ip,443),timeout=self.timeout)
        try:
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host,do_handshake_on_connect=False)
            self.network_socket=self.sock
            self.sock.do_handshake()
        except BaseException:raw.close();raise


def request(url, payload=None, headers=None, *, registry=False):
    """One request, fixed DNS answer, no redirects/proxies, bounded body/deadline."""
    parsed=urllib.parse.urlsplit(url)
    if registry:
        if parsed.scheme!='https' or parsed.hostname!='registry.modelcontextprotocol.io' or parsed.path!='/v0.1/servers':raise Refused('Registry destination refused.')
    else:
        endpoint(url)
    addresses=public_addresses(parsed.hostname)
    network_budget=25 if registry else 10
    connection=PinnedHTTPS(parsed.hostname,addresses[0],25 if registry else 8)
    body=json.dumps(payload).encode() if payload is not None else None
    safe_headers={'Accept':'application/json, text/event-stream','User-Agent':'Biggy-Armory/1.0'}
    if body is not None:safe_headers['Content-Type']='application/json'
    safe_headers.update(headers or {})
    started=time.monotonic()
    def expire():
        sock=connection.network_socket
        if sock:
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
            sock.close()
    deadline=threading.Timer(network_budget,expire);deadline.daemon=True;deadline.start()
    try:
        connection.request('POST' if body is not None else 'GET',urllib.parse.urlunsplit(('','',parsed.path or '/',parsed.query,'')),body,safe_headers)
        response=connection.getresponse()
        chunks=[];size=0
        while True:
            remaining=network_budget-(time.monotonic()-started)
            if remaining<=0:raise TimeoutError()
            if connection.sock:connection.sock.settimeout(min(remaining,25 if registry else 8))
            chunk=response.read1(min(8192,MAX_BYTES+1-size))
            if not chunk:break
            chunks.append(chunk);size+=len(chunk)
            if size>MAX_BYTES:raise Refused('Remote response exceeds the allowed size.',502)
            if payload is not None and 'id' in payload and 'text/event-stream' in response.getheader('Content-Type',''):
                try:
                    rpc_packet(b''.join(chunks),{'content-type':'text/event-stream'},payload['id'])
                    break
                except Refused:pass
        return response.status,{k.lower():v for k,v in response.getheaders()},b''.join(chunks)
    except Refused:raise
    except Exception:raise Refused('Remote endpoint did not complete the request.',502) from None
    finally:deadline.cancel();connection.close()


def rpc_packet(raw,headers,identity):
    try:
        if 'text/event-stream' in headers.get('content-type',''):
            packets=[]
            for event in raw.decode().replace('\r\n','\n').split('\n\n'):
                lines=[line[5:].lstrip() for line in event.splitlines() if line.startswith('data:')]
                if lines:
                    value=json.loads('\n'.join(lines))
                    if isinstance(value,dict) and value.get('id')==identity:packets.append(value)
            if len(packets)!=1:raise ValueError()
            packet=packets[0]
        else:packet=json.loads(raw)
        if not isinstance(packet,dict) or packet.get('jsonrpc')!='2.0' or packet.get('id')!=identity or 'error' in packet or not isinstance(packet.get('result'),dict):raise ValueError()
        return packet['result']
    except Exception:raise Refused('Endpoint did not return a valid MCP response.',502) from None


def verify_mcp(url, transport=request):
    """Discover capabilities only. Never tools/call. Ephemeral session not persisted."""
    init={'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'Biggy Armory','version':'1.0'}}}
    status,headers,raw=transport(url,init)
    if status in (401,403):raise Refused('Authentication required. Credential setup is not enabled yet.',409)
    if status!=200:raise Refused('Endpoint rejected MCP initialization.',502)
    result=rpc_packet(raw,headers,1)
    version=result.get('protocolVersion')
    if version not in {'2025-03-26','2025-06-18','2025-11-25','2026-07-28'} or not isinstance(result.get('capabilities'),dict) or not isinstance(result.get('serverInfo'),dict):raise Refused('Endpoint returned an unsupported MCP handshake.',502)
    session=headers.get('mcp-session-id')
    if session is not None and (not isinstance(session,str) or not 1<=len(session)<=256 or any(ord(c)<33 or ord(c)>126 for c in session)):raise Refused('Invalid remote MCP session.',502)
    shared={'MCP-Protocol-Version':version}
    if session:shared['Mcp-Session-Id']=session
    status,_,_=transport(url,{'jsonrpc':'2.0','method':'notifications/initialized'},shared)
    if status not in (200,202,204):raise Refused('Endpoint rejected MCP initialization completion.',502)
    tools=[];cursor=None
    for page in range(3):
        params={'cursor':cursor} if cursor else {}
        status,headers,raw=transport(url,{'jsonrpc':'2.0','id':page+2,'method':'tools/list','params':params},shared)
        if status!=200:raise Refused('Endpoint did not provide its MCP tool list.',502)
        packet=rpc_packet(raw,headers,page+2)
        rows=packet.get('tools')
        if not isinstance(rows,list) or any(not isinstance(row,dict) or not isinstance(row.get('name'),str) or not row['name'] or not isinstance(row.get('inputSchema'),dict) for row in rows):raise Refused('Invalid MCP tool list.',502)
        tools.extend(rows)
        if len(tools)>200:raise Refused('Remote tool listing exceeds the allowed size.',502)
        cursor=packet.get('nextCursor')
        if not cursor:break
        if not isinstance(cursor,str) or len(cursor)>2048:raise Refused('Invalid MCP listing cursor.',502)
    if cursor:raise Refused('Tool listing could not complete within the allowed pages.',502)
    if not tools:raise Refused('Endpoint has no discoverable MCP tools.',409)
    return {'verified_at':int(time.time()),'protocol_version':version,'tool_count':len(tools),'tool_names':[text(row['name'],128) for row in tools],'scope':'initialize_and_tools_list_only'}


class Store:
    def __init__(self,path):self.path=Path(path)
    def read(self):
        if not self.path.exists():return {'schema':1,'entries':{}}
        if self.path.is_symlink() or not self.path.is_file():raise Refused('Armory storage is unavailable.',503)
        try:
            with self.path.open('rb') as stream:raw=stream.read(1048577)
            if len(raw)>1048576:raise ValueError()
            state=json.loads(raw)
            if not isinstance(state,dict) or state.get('schema')!=1 or not isinstance(state.get('entries'),dict) or len(state['entries'])>200:raise ValueError()
            for identity,row in state['entries'].items():
                if not isinstance(identity,str) or not isinstance(row,dict) or row.get('id')!=identity or not isinstance(row.get('name'),str) or not isinstance(row.get('description'),str) or not isinstance(row.get('endpoint'),str) or not isinstance(row.get('revision'),int) or row.get('state') not in {'saved','validated','paused','attention'}:raise ValueError()
                if type(row.get('revision')) is not int or row['revision']<0 or type(row.get('custom')) is not bool or row.get('auth_type') not in {'none','unknown','oauth','token','google','url'}:raise ValueError()
                verification=row.get('verification')
                if row['state']=='validated' and not isinstance(verification,dict):raise ValueError()
                if verification is not None:
                    if not isinstance(verification,dict) or type(verification.get('tool_count')) is not int or not 1<=verification['tool_count']<=200 or not isinstance(verification.get('tool_names'),list) or len(verification['tool_names'])!=verification['tool_count'] or any(not isinstance(name,str) or not 1<=len(name)<=128 for name in verification['tool_names']) or type(verification.get('verified_at')) is not int:raise ValueError()
            return state
        except Exception:raise Refused('Armory storage needs recovery; no data was overwritten.',503) from None
    def transaction(self,change):
        with LOCK:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            lockpath=self.path.with_suffix('.lock')
            fd=os.open(lockpath,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX)
                state=self.read();value=change(state)
                encoded=json.dumps(state).encode()
                if len(encoded)>1048576:raise Refused('Armory storage limit reached; no changes were saved.',409)
                if self.path.is_symlink():raise Refused('Armory storage is unavailable.',503)
                tmpfd,tmp=tempfile.mkstemp(prefix='.armory-',dir=self.path.parent)
                try:
                    with os.fdopen(tmpfd,'wb') as stream:stream.write(encoded);stream.flush();os.fsync(stream.fileno())
                    os.chmod(tmp,0o600);os.replace(tmp,self.path)
                finally:
                    if os.path.exists(tmp):os.unlink(tmp)
                return value
            finally:os.close(fd)


class Service:
    def __init__(self,path,curated,*,transport=request):
        self.store=Store(path);self.curated={row['id']:copy.deepcopy(row) for row in curated};self.transport=transport
    def rows(self):
        saved=self.store.read()['entries'];rows=copy.deepcopy(self.curated)
        rows.update(copy.deepcopy(saved));return rows
    def project(self,row):
        parsed=urllib.parse.urlsplit(row.get('endpoint',''))
        return {k:copy.deepcopy(row[k]) for k in ['id','name','description','auth_type','custom','revision','state','verification','last_error'] if k in row}|{'endpoint_host':parsed.hostname or '', 'endpoint_redacted':parsed.hostname or '', 'credential_setup_available':False,'execution_available':False}
    def catalog(self):
        return {'schema':'biggy.armory.catalog.v1','owner':'biggy','connections_available':True,'credential_setup_available':False,'execution_available':False,'cards':[self.project(row) for row in self.rows().values()]}
    def _current(self,state,identity,revision):
        row=state['entries'].get(identity) or self.curated.get(identity)
        if not row:raise Refused('Tool entry not found.',404)
        if row.get('revision',0)!=revision:raise Refused('Tool changed. Refresh before trying again.',409)
        return copy.deepcopy(row)
    def mutate(self,operation,body):
        if operation in {'custom','edit'}:
            name=text(body.get('name'),80);description=text(body.get('description') or 'Custom remote MCP server',240)
            url=endpoint(body['endpoint']) if body.get('endpoint') else None
            if operation=='custom' and not url:raise Refused('Enter a public endpoint.')
            if url and body.get('public_endpoint') is not True:raise Refused('Confirm that this is a public endpoint with no embedded credentials.')
            def save(state):
                if operation=='edit':
                    row=self._current(state,body.get('id'),body.get('revision'))
                    if not row.get('custom'):raise Refused('Only custom entries can be edited.')
                else:row={'id':'custom-'+uuid.uuid4().hex,'custom':True,'auth_type':'unknown','revision':0}
                if any(other['name'].casefold()==name.casefold() and other['id']!=row['id'] for other in self.rows().values()):raise Refused('A tool with this name is already saved.',409)
                if operation=='custom' and len(state['entries'])>=200:raise Refused('Armory saved-entry limit reached.',409)
                row.update(name=name,description=description,state='saved',revision=row['revision']+1,verification=None,last_error=None)
                if url:row['endpoint']=url
                state['entries'][row['id']]=row;return self.project(row)
            return self.store.transaction(save)
        identity=text(body.get('id'),100);revision=body.get('revision')
        if operation=='validate':
            row=self.rows().get(identity)
            if not row or row.get('revision',0)!=revision:raise Refused('Tool changed. Refresh before validating.',409)
            if row.get('state')=='paused':raise Refused('Resume this entry before validating.',409)
            if row.get('auth_type') not in {'none','unknown'}:raise Refused('This provider needs credential setup, which is not enabled yet.',409)
            try:
                verification=verify_mcp(row['endpoint'],self.transport)
            except Refused as error:
                def failed(state):
                    current=self._current(state,identity,revision);current.update(state='attention',verification=None,last_error=str(error),revision=revision+1);state['entries'][identity]=current
                self.store.transaction(failed)
                raise
            def verified(state):
                current=self._current(state,identity,revision);current.update(state='validated',verification=verification,last_error=None,revision=revision+1);state['entries'][identity]=current;return self.project(current)
            return self.store.transaction(verified)
        def change(state):
            row=self._current(state,identity,revision)
            if operation=='remove':
                if not row.get('custom'):raise Refused('Curated cards cannot be removed.')
                del state['entries'][identity];return {'removed':True}
            if operation not in {'pause','resume','disconnect'}:raise Refused('Unknown Armory operation.',404)
            row.update(state='paused' if operation=='pause' else 'saved',verification=None,last_error=None,revision=revision+1)
            state['entries'][identity]=row;return self.project(row)
        return self.store.transaction(change)
    def search(self,query):
        query=text(query,100)
        url=REGISTRY+'?'+urllib.parse.urlencode({'search':query,'limit':12,'version':'latest'})
        status,_,raw=self.transport(url,registry=True)
        if status!=200:raise Refused('Registry search is unavailable.',502)
        try:
            data=json.loads(raw);servers=data['servers']
            if not isinstance(servers,list) or len(servers)>30:raise ValueError()
        except Exception:raise Refused('Registry returned an invalid response.',502) from None
        candidates=[]
        for item in servers:
            server=item.get('server',item) if isinstance(item,dict) else {}
            if not isinstance(server,dict):continue
            for remote in server.get('remotes',[]) if isinstance(server.get('remotes',[]),list) else []:
                try:url=endpoint(remote.get('url'));name=text(server.get('name'),160);description=text(server.get('description') or name,1000)
                except (Refused,AttributeError):continue
                identity=hashlib.sha256((name+'\n'+url).encode()).hexdigest()
                candidate={'id':identity,'name':name,'description':description[:240],'endpoint':url}
                candidates.append(candidate);break
        with LOCK:
            SEARCHES[str(self.store.path)]={'expires':time.monotonic()+300,'candidates':{r['id']:r for r in candidates}}
        return {'results':[{'registry_id':r['id'],'name':r['name'],'description':r['description'],'endpoint_host':urllib.parse.urlsplit(r['endpoint']).hostname} for r in candidates],'scope':'remote_public_mcp_only'}
    def add_search_result(self,body):
        with LOCK:
            cached=SEARCHES.get(str(self.store.path),{})
            candidate=cached.get('candidates',{}).get(body.get('registry_id'))
            if not candidate or cached.get('expires',0)<time.monotonic():raise Refused('Search result expired. Search again before adding.',409)
            return self.mutate('custom',{'name':candidate['name'].split('/')[-1][:80],'description':candidate['description'],'endpoint':candidate['endpoint'],'public_endpoint':True})

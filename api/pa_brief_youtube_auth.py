"""Explicit optional YouTube consent, isolated from existing Workspace credentials.

No I/O at import. GET status does not initialize/refresh/provider-read. Only
explicit POST begin/complete writes private optional enrollment. No cookie flow.
"""
from __future__ import annotations
import contextlib, fcntl, hashlib, json, os, re, stat, tempfile, time, secrets
import logging
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

_DIAGNOSTIC_LOGGER=logging.getLogger(__name__)


def _diagnostic_stage(diagnostic,stage=None,receipt=None):
    """Request-local finite metadata only. Never copy request/pending contents."""
    if diagnostic is not None:
        if stage is not None:diagnostic['stage']=stage
        if receipt is not None:diagnostic['private_receipt']=receipt


def _log_completion_failure(path,post,diagnostic,error,code):
    if not post or path!='/api/biggy/pa/daily-brief/youtube/complete':return
    stages={'request_validation','connection_validation','callback_validation','reservation','flow_initialization','token_exchange','granted_scopes','offline_grant','account_identity','channel_identity','final_adoption'}
    stage=diagnostic.get('stage') if diagnostic.get('stage') in stages else 'request_validation'
    classes={'Exception','RuntimeError','ModuleNotFoundError','TransportError','ReadTimeout','ConnectTimeout','SSLError','InvalidScopeError','MismatchingStateError','ValueError','TypeError','KeyError','AttributeError','Warning','HttpError','RefreshError','TimeoutError','ConnectionError','JSONDecodeError','UnicodeDecodeError','InvalidGrantError','AccessDeniedError','MissingTokenError','InvalidClientError','FileNotFoundError','PermissionError','OSError'}
    kind=type(error).__name__ if type(error).__name__ in classes else 'OtherError'
    safe_code=code if code in ERROR_MESSAGES else 'connection_unknown'
    receipt=diagnostic.get('private_receipt') if diagnostic.get('private_receipt') in {'not_owned','written','write_failed'} else 'not_owned'
    try:_DIAGNOSTIC_LOGGER.warning('youtube_completion_failure stage=%s exception=%s code=%s private_receipt=%s http_status=409',stage,kind,safe_code,receipt)
    except Exception:pass  # Logging cannot change authentication or its response.


SCOPE='https://www.googleapis.com/auth/youtube.readonly'
GMAIL_SCOPE='https://www.googleapis.com/auth/gmail.readonly'
REDIRECT='http://localhost:1'
TTL=600
SCHEMA='brief.youtube.credential.v1'
CHANNEL=re.compile(r'^UC[A-Za-z0-9_-]{22}$')


def _json(path, missing=False):
    path=Path(path)
    if any(p.is_symlink() for p in (path,*path.parents)):raise ValueError('youtube_private_path_invalid')
    try:fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        if missing:return None
        raise ValueError('youtube_connection_required')
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or not 0<st.st_size<=131072:raise ValueError('youtube_private_file_invalid')
        with os.fdopen(fd,'rb',closefd=False) as stream:raw=stream.read(131073)
    finally:os.close(fd)
    value=json.loads(raw)
    if not isinstance(value,dict):raise ValueError('youtube_private_object_required')
    return value


def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def _scopes(payload):
    raw=payload.get('scopes',payload.get('scope',[]))
    if isinstance(raw,str):raw=raw.split()
    if not isinstance(raw,list) or len(raw)>64 or any(not isinstance(v,str) or len(v)>256 or not (v in {'openid','email','profile','https://mail.google.com/'} or re.fullmatch(r'https://www\.googleapis\.com/auth/[A-Za-z0-9_./-]{1,200}',v)) for v in raw):raise ValueError('youtube_existing_scopes_invalid')
    return sorted(set(raw))


def _base(config):
    config.validate()
    if config.profile!='biggy':raise ValueError('youtube_profile_invalid')
    token=_json(config.profile_home/'google_token.json');client=_json(config.profile_home/'google_client_secret.json')
    # Match the existing setup helper: both legitimate client types are supported.
    # Web clients require the exact redirect registered in their existing config.
    kinds=[kind for kind in ('installed','web') if kind in client]
    if len(kinds)!=1:raise ValueError('youtube_oauth_client_invalid')
    installed=client[kinds[0]]
    if not isinstance(installed,dict) or not isinstance(installed.get('client_id'),str) or not installed['client_id'] or not isinstance(installed.get('client_secret'),str) or not installed['client_secret']:raise ValueError('youtube_oauth_client_invalid')
    if kinds[0]=='web':
        redirects=installed.get('redirect_uris')
        if not isinstance(redirects,list) or REDIRECT not in redirects:raise ValueError('youtube_registered_redirect_required')
    if token.get('client_id')!=installed['client_id'] or token.get('client_secret')!=installed['client_secret']:raise ValueError('youtube_oauth_client_changed')
    scopes=_scopes(token)
    if GMAIL_SCOPE not in scopes:raise ValueError('youtube_existing_identity_scope_required')
    authority=_hash({'profile':config.profile,'home':str(config.profile_home),'client_id':installed['client_id'],'client_secret':installed['client_secret'],'scopes':scopes})
    return token,client,authority,_hash(token)


def _directory(config, create=False):
    config.validate();root=config.state_root/'daily-brief-youtube'
    if any(p.is_symlink() for p in (root,*root.parents)):raise ValueError('youtube_private_path_invalid')
    if create:root.mkdir(mode=0o700,exist_ok=True)
    if root.exists():
        st=root.stat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:raise ValueError('youtube_private_directory_invalid')
    return root


@contextlib.contextmanager
def _lock(config):
    root=_directory(config,True);fd=os.open(root/'consent.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:raise ValueError('youtube_lock_invalid')
        fcntl.flock(fd,fcntl.LOCK_EX);yield root
    finally:os.close(fd)


def _save(path,value):
    raw=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
    if len(raw)>131072:raise ValueError('youtube_private_file_bound')
    fd,tmp=tempfile.mkstemp(prefix='.youtube-',dir=path.parent)
    try:
        os.fchmod(fd,0o600)
        with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        if path.is_symlink():raise ValueError('youtube_private_path_invalid')
        os.replace(tmp,path);dfd=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(dfd)
        finally:os.close(dfd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def _credentials(payload):
    from google.oauth2.credentials import Credentials
    creds=Credentials.from_authorized_user_info(payload,scopes=_scopes(payload))
    if creds.expired and creds.refresh_token:
        from google.auth.transport.requests import Request
        request=Request();creds.refresh(lambda *a,**k:request(*a,**{**k,'timeout':10}))
    if not creds.valid:raise ValueError('youtube_authorization_unavailable')
    return creds


def _service(creds,api,version):
    from googleapiclient.discovery import build
    from google_auth_httplib2 import AuthorizedHttp
    import httplib2
    return build(api,version,http=AuthorizedHttp(creds,http=httplib2.Http(timeout=10),max_refresh_attempts=0),cache_discovery=False)


def _account(creds):
    value=_service(creds,'gmail','v1').users().getProfile(userId='me').execute(num_retries=0).get('emailAddress')
    if not isinstance(value,str) or not value or len(value)>320:raise ValueError('youtube_account_unqualified')
    return value


def _channels(creds):
    service=_service(creds,'youtube','v3');items=[];token=None;seen=set()
    for _ in range(10):
        packet=service.channels().list(part='id,snippet',mine=True,maxResults=50,**({'pageToken':token} if token else {})).execute(num_retries=0)
        if not isinstance(packet,dict) or not isinstance(packet.get('items'),list):raise ValueError('youtube_channel_inventory_invalid')
        for item in packet['items']:
            ident=item.get('id');title=item.get('snippet',{}).get('title')
            if not isinstance(ident,str) or not CHANNEL.fullmatch(ident) or not isinstance(title,str) or not 0<len(title)<=500 or ident in seen:raise ValueError('youtube_channel_identity_invalid')
            seen.add(ident);items.append({'id':ident,'title':title})
        token=packet.get('nextPageToken')
        if not token:return items
    raise ValueError('youtube_channel_inventory_incomplete')


def status(config):
    try:
        _token,_client,authority,_fingerprint=_base(config)
        value=_json(_directory(config)/'credential.json',True)
        connected=bool(value and value.get('schema')==SCHEMA and value.get('profile')==config.profile and value.get('authority')==authority and CHANNEL.fullmatch(str(value.get('channel_id',''))) and SCOPE in _scopes(value.get('credentials',{})))
        return {'schema':'brief.youtube.connection.v1','profile':'biggy','connected':connected,'state':'connected' if connected else 'connection_required'}
    except (ValueError,OSError,TypeError,json.JSONDecodeError):
        return {'schema':'brief.youtube.connection.v1','profile':'biggy','connected':False,'state':'connection_required'}



def _archive_prior_pending(root):
    path=root/'pending.json'
    if _json(path,True) is None:return
    # Existing consent lock serializes every writer; preserve exact prior bytes.
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        with os.fdopen(fd,'rb',closefd=False) as stream:raw=stream.read(131073)
    finally:os.close(fd)
    if not 0<len(raw)<=131072:raise ValueError('youtube_private_file_bound')
    archive=root/('pending-history-'+hashlib.sha256(raw).hexdigest()+'.json')
    try:fd=os.open(archive,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    except FileExistsError:
        _json(archive)
        if archive.read_bytes()!=raw:raise ValueError('youtube_pending_history_conflict')
        return
    with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    dfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(dfd)
    finally:os.close(dfd)


def begin(config):
    token,client,authority,fingerprint=_base(config)
    base_account=_account(_credentials(token))
    from google_auth_oauthlib.flow import Flow
    requested=sorted(set(_scopes(token))|{SCOPE})
    flow=Flow.from_client_config(client,scopes=requested,redirect_uri=REDIRECT,autogenerate_code_verifier=True)
    url,state=flow.authorization_url(access_type='offline',prompt='consent',include_granted_scopes='true',login_hint=base_account)
    if urlsplit(url).scheme!='https' or urlsplit(url).hostname!='accounts.google.com':raise ValueError('youtube_consent_url_invalid')
    with _lock(config) as root:
        if _base(config)[3]!=fingerprint:raise ValueError('youtube_existing_account_changed')
        _archive_prior_pending(root)
        _save(root/'pending.json',{'schema':'brief.youtube.pending.v1','phase':'awaiting_callback','profile':config.profile,'authority':authority,'base_fingerprint':fingerprint,'base_account':base_account,'requested_scopes':requested,'state':state,'verifier':flow.code_verifier,'created_at':time.time()})
    return {'schema':'brief.youtube.connect.v1','profile':'biggy','state':'consent_required','auth_url':url}


def _validate_pending(pending,authority,fingerprint):
    if not pending or pending.get('schema')!='brief.youtube.pending.v1' or pending.get('profile')!='biggy' or pending.get('authority')!=authority or pending.get('base_fingerprint')!=fingerprint or not isinstance(pending.get('created_at'),(int,float)) or not 0<=time.time()-pending['created_at']<=TTL:raise ValueError('youtube_consent_expired_or_account_changed')



def _fetch_token_once(flow,code,requested):
    """OAuthlib may raise after receiving a valid granted-superset token.

    Consume that exact response only. Never relax process scope policy, make a
    second exchange, or infer grants from the callback/requested scope list.
    """
    try:flow.fetch_token(code=code,timeout=10)
    except Warning as warning:
        token=getattr(warning,'token',None)
        try:
            old=_scopes({'scopes':warning.old_scope});new=_scopes({'scopes':warning.new_scope})
            if type(warning) is not Warning or not isinstance(token,dict) or not 0<len(token)<=32 or old!=sorted(set(requested)) or new==old or not set(requested)<=set(new) or _scopes(token)!=new or 'error' in token:raise ValueError('youtube_scope_response_unqualified')
            if not isinstance(token.get('access_token'),str) or not 0<len(token['access_token'])<=65536 or str(token.get('token_type','')).lower()!='bearer' or len(json.dumps(token))>131072:raise ValueError('youtube_scope_response_unqualified')
        except (AttributeError,TypeError,ValueError,OverflowError):
            raise ValueError('youtube_scope_response_unqualified') from None
        flow.oauth2session.token=dict(token)


ERROR_MESSAGES={
    'grant_declined':'Google did not grant all required reading permissions. Start a new connection and approve them.',
    'authorization_expired':'Google authorization expired or was already used. Start a new connection.',
    'account_mismatch':'Google returned a different account. Start a new connection with your existing Biggy Google account.',
    'youtube_api_disabled':'The Google project has not enabled YouTube reading. Enable the YouTube Data API for this existing project, then start a new connection.',
    'permission_denied':'Google refused YouTube reading. Start a new connection and approve the reading permission.',
    'quota_exceeded':'Google has reached its YouTube request limit. Try a new connection after the limit resets.',
    'offline_grant_missing':'Google did not provide continued access. Start a new connection and approve access again.',
    'authorization_invalid':'Google could not complete this authorization. Start a new connection.',
    'connection_unknown':'Connection did not finish. Start a new connection when ready; do not reuse the previous callback.',
}


def _safe_error_code(error):
    # Finite classification only; never persist exception text or provider body.
    reason=str(error) if isinstance(error,ValueError) else ''
    known={'youtube_required_grant_declined':'grant_declined','youtube_scope_response_unqualified':'grant_declined','youtube_offline_grant_required':'offline_grant_missing','youtube_account_mismatch':'account_mismatch','youtube_existing_account_changed':'account_mismatch','youtube_consent_expired_or_account_changed':'authorization_expired','youtube_callback_already_consumed':'authorization_expired','youtube_callback_state_invalid':'authorization_invalid'}
    if reason in known:return known[reason]
    oauth=getattr(error,'error',None)
    if oauth in {'invalid_grant','access_denied','invalid_client','unauthorized_client'}:return {'invalid_grant':'authorization_expired','access_denied':'permission_denied','invalid_client':'authorization_invalid','unauthorized_client':'authorization_invalid'}[oauth]
    try:
        raw=getattr(error,'content',None)
        if not isinstance(raw,(bytes,str)) or len(raw)>32768:return 'connection_unknown'
        packet=json.loads(raw);provider=packet.get('error',{});errors=provider.get('errors',[])
        reasons={e.get('reason') for e in errors if isinstance(e,dict)}
        # Google also reports ErrorInfo service_disabled via details.reason.
        reasons|={e.get('reason') for e in provider.get('details',[]) if isinstance(e,dict)}
        if reasons & {'accessNotConfigured','serviceDisabled','SERVICE_DISABLED'}:return 'youtube_api_disabled'
        if reasons & {'insufficientPermissions','forbidden','ACCESS_TOKEN_SCOPE_INSUFFICIENT'}:return 'permission_denied'
        if reasons & {'quotaExceeded','dailyLimitExceeded','rateLimitExceeded','RATE_LIMIT_EXCEEDED'}:return 'quota_exceeded'
    except (ValueError,TypeError,AttributeError):pass
    return 'connection_unknown'


def _observed_failure(config,error,attempt_nonce,diagnostic=None):
    """Record only an error observed by this invocation; unknown old intent stays."""
    code=_safe_error_code(error)
    try:
        root=_directory(config)
        if root.exists():
            with _lock(config):
                pending=_json(root/'pending.json',True)
                if pending and pending.get('phase') in {'exchange_reserved','awaiting_channel'} and attempt_nonce is not None and pending.get('attempt_nonce')==attempt_nonce:
                    stage=pending.get('completion_stage')
                    if stage in {'token_exchange','granted_scopes','offline_grant','account_identity','channel_identity','final_adoption'}:
                        pending['last_failure']={'stage':stage,'code':code,'exception_class':type(error).__name__ if type(error).__name__ in {'ValueError','Warning','HttpError','RefreshError','TimeoutError','ConnectionError','InvalidGrantError','AccessDeniedError','MissingTokenError','InvalidClientError'} else 'OtherError','observed_at':time.time()}
                        _save(root/'pending.json',pending)
                        _diagnostic_stage(diagnostic,receipt='written')
    except Exception:
        _diagnostic_stage(diagnostic,receipt='write_failed')
    return code


def complete(config,body,*,attempt_nonce=None,diagnostic=None):
    if not isinstance(body,dict) or set(body) not in ({'callback'},{'state','channel_id'}):raise ValueError('youtube_callback_shape')
    _diagnostic_stage(diagnostic,'connection_validation')
    with _lock(config) as root:
        token,client,authority,fingerprint=_base(config);pending=_json(root/'pending.json');_validate_pending(pending,authority,fingerprint)
        if 'callback' in body:
            _diagnostic_stage(diagnostic,'callback_validation')
            callback=body['callback']
            if not isinstance(callback,str) or len(callback)>8192:raise ValueError('youtube_callback_invalid')
            parsed=urlsplit(callback);query=parse_qs(parsed.query,keep_blank_values=True)
            if parsed.scheme!='http' or parsed.hostname!='localhost' or parsed.port!=1 or parsed.path not in ('','/') or parsed.username or parsed.password or parsed.fragment or len(query.get('state',[]))!=1 or query['state'][0]!=pending['state'] or len(query.get('code',[]))!=1 or not query['code'][0] or 'error' in query:raise ValueError('youtube_callback_state_invalid')
            if pending.get('phase')!='awaiting_callback':raise ValueError('youtube_callback_already_consumed')
            _diagnostic_stage(diagnostic,'reservation')
            pending['phase']='exchange_reserved';pending['attempt_nonce']=attempt_nonce or secrets.token_hex(16);pending['completion_stage']='token_exchange';_save(root/'pending.json',pending)
            _diagnostic_stage(diagnostic,'flow_initialization')
            from google_auth_oauthlib.flow import Flow
            flow=Flow.from_client_config(client,scopes=pending['requested_scopes'],redirect_uri=REDIRECT,state=pending['state'],code_verifier=pending['verifier'])
            _diagnostic_stage(diagnostic,'token_exchange')
            _fetch_token_once(flow,query['code'][0],pending['requested_scopes'])
            _diagnostic_stage(diagnostic,'granted_scopes')
            pending['completion_stage']='granted_scopes';_save(root/'pending.json',pending)
            granted=flow.oauth2session.token.get('scope') or getattr(flow.credentials,'granted_scopes',None)
            granted=_scopes({'scopes':granted})
            if not set(pending['requested_scopes'])<=set(granted):raise ValueError('youtube_required_grant_declined')
            credentials=json.loads(flow.credentials.to_json());credentials['scopes']=granted
            _diagnostic_stage(diagnostic,'offline_grant')
            pending['completion_stage']='offline_grant';_save(root/'pending.json',pending)
            previous=_json(root/'credential.json',True)
            if not credentials.get('refresh_token') and previous and previous.get('schema')==SCHEMA and previous.get('authority')==authority and previous.get('account')==pending['base_account'] and previous.get('credentials',{}).get('client_id')==credentials.get('client_id'):
                credentials['refresh_token']=previous['credentials'].get('refresh_token')
            if not credentials.get('refresh_token'):raise ValueError('youtube_offline_grant_required')
            _diagnostic_stage(diagnostic,'account_identity')
            pending['completion_stage']='account_identity';_save(root/'pending.json',pending)
            candidate=_credentials(credentials)
            if _account(candidate)!=pending['base_account'] or _account(_credentials(token))!=pending['base_account']:raise ValueError('youtube_account_mismatch')
            _diagnostic_stage(diagnostic,'channel_identity')
            pending['completion_stage']='channel_identity';_save(root/'pending.json',pending)
            channels=_channels(candidate)
            if not channels:raise ValueError('youtube_channel_required')
            if len(channels)!=1:return {'schema':'brief.youtube.connect.v1','profile':'biggy','state':'channel_context_unsupported','connected':False}
            pending.update(phase='awaiting_channel',credentials=credentials,channels=channels);_save(root/'pending.json',pending)
            if len(channels)>1:return {'schema':'brief.youtube.connect.v1','profile':'biggy','state':'choose_channel','selection_state':pending['state'],'channels':channels}
            selected=channels[0]['id']
        else:
            if len(pending.get('channels',[]))!=1 or pending.get('phase')!='awaiting_channel' or body['state']!=pending['state'] or body['channel_id'] not in [c['id'] for c in pending.get('channels',[])]:raise ValueError('youtube_channel_choice_invalid')
            selected=body['channel_id']
        if _base(config)[3]!=fingerprint:raise ValueError('youtube_existing_account_changed')
        _diagnostic_stage(diagnostic,'final_adoption')
        pending['completion_stage']='final_adoption';_save(root/'pending.json',pending)
        credentials=pending['credentials']
        _save(root/'credential.json',{'schema':SCHEMA,'profile':config.profile,'authority':authority,'account':pending['base_account'],'channel_id':selected,'credentials':credentials,'connected_at':time.time()})
        pending={'schema':'brief.youtube.pending.v1','phase':'consumed','created_at':pending['created_at'],'state':pending['state']};_save(root/'pending.json',pending)
    return {'schema':'brief.youtube.connect.v1','profile':'biggy','state':'connected','connected':True}


def reader_service(config):
    """Called only by guarded source adapter. Refreshes in memory, never base token."""
    token,_client,authority,_fingerprint=_base(config);value=_json(_directory(config)/'credential.json')
    if value.get('schema')!=SCHEMA or value.get('profile')!=config.profile or value.get('authority')!=authority or not CHANNEL.fullmatch(str(value.get('channel_id',''))) or SCOPE not in _scopes(value.get('credentials',{})):raise ValueError('youtube_connection_required')
    creds=_credentials(value['credentials'])
    if _account(creds)!=value.get('account') or _account(_credentials(token))!=value.get('account'):raise ValueError('youtube_account_changed')
    channels=_channels(creds)
    if value['channel_id'] not in [c['id'] for c in channels]:raise ValueError('youtube_channel_changed')
    # API mine=true resolves the authenticated channel, not an arbitrary ID.
    if len(channels)!=1:raise ValueError('youtube_channel_context_ambiguous')
    binding={'account_binding':_hash({'profile':config.profile,'account':value['account'],'channel_id':value['channel_id']}),'base_revision':_hash({'authority':authority,'refresh_token':token.get('refresh_token')}),'credential_revision':_hash(value)}
    return _service(creds,'youtube','v3'),value['channel_id'],binding



def verify_reader_binding(config,binding):
    token,_client,authority,_fingerprint=_base(config)
    current=_json(_directory(config)/'credential.json')
    return (binding.get('base_revision')==_hash({'authority':authority,'refresh_token':token.get('refresh_token')})
        and binding.get('credential_revision')==_hash(current)
        and binding.get('account_binding')==_hash({'profile':config.profile,'account':current.get('account'),'channel_id':current.get('channel_id')}))


def handle(handler,parsed,post=False,*,config=None,responder=None):
    """Existing router authenticates; explicit POST passes existing CSRF guard."""
    from .pa_brief_http import active_config
    if responder is None:
        from .helpers import j
        responder=j
    attempt_nonce=secrets.token_hex(16)
    diagnostic={'stage':'request_validation','private_receipt':'not_owned'}
    try:
        config=config or active_config()
        if parsed.query:raise ValueError('youtube_query_rejected')
        if not post and parsed.path=='/api/biggy/pa/daily-brief/youtube/status':
            return responder(handler,status(config),extra_headers={'Cache-Control':'no-store'})
        if not post or parsed.path not in ('/api/biggy/pa/daily-brief/youtube/connect','/api/biggy/pa/daily-brief/youtube/complete'):return False
        length=int(handler.headers.get('Content-Length','0'))
        if not 0<length<=12288 or handler.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError('youtube_body_invalid')
        body=json.loads(handler.rfile.read(length))
        if parsed.path.endswith('/connect'):
            if body!={}:raise ValueError('youtube_connect_shape')
            value=begin(config)
        else:value=complete(config,body,attempt_nonce=attempt_nonce,diagnostic=diagnostic)
        return responder(handler,value,extra_headers={'Cache-Control':'no-store'})
    except Exception as error:
        code=_observed_failure(config,error,attempt_nonce,diagnostic=diagnostic) if config is not None and post and parsed.path.endswith('/complete') else _safe_error_code(error)
        _log_completion_failure(parsed.path,post,diagnostic,error,code)
        return responder(handler,{'schema':'brief.youtube.connect.v1','profile':'biggy','state':'connection_not_completed','code':code,'message':ERROR_MESSAGES[code]},status=409,extra_headers={'Cache-Control':'no-store'})

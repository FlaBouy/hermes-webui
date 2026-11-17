"""One fixed-destination public search. No credentials, cookies or context input."""
import hashlib
from html.parser import HTMLParser
import ipaddress
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs,urlsplit,urlencode
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from urllib.error import HTTPError
import ssl

ENDPOINT='https://html.duckduckgo.com/html/'
PROVIDER='duckduckgo-html'
POLICY='biggy-reviewed-public-search-v1'
MAX_QUERY_BYTES=2048


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def result_url(value):
    if value.startswith('//'):value='https:'+value
    if not isinstance(value,str) or any(ord(c)<=32 or ord(c)==127 for c in value):return None
    try:p=urlsplit(value)
    except ValueError:return None
    if p.hostname in {'duckduckgo.com','html.duckduckgo.com'} and p.path=='/l/':
        value=parse_qs(p.query).get('uddg',[''])[0]
        try:p=urlsplit(value)
        except ValueError:return None
    try:port=p.port
    except ValueError:return None
    host=(p.hostname or '').lower().rstrip('.')
    if p.scheme not in {'https','http'} or not host or p.username or p.password or port not in {None,80,443} or len(value)>2048:return None
    if host=='localhost' or host.endswith(('.local','.internal','.localhost','.invalid')):return None
    try:
        if not ipaddress.ip_address(host).is_global:return None
    except ValueError:
        if '.' not in host or re.fullmatch(r'[0-9.]+',host) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',host):return None
    return value


class Results(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.items=[];self.current=None;self.title_depth=0;self.snippet_depth=0;self.hidden=0
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs);classes=attrs.get('class','').split()
        if tag in {'script','style'}:self.hidden+=1;return
        if self.hidden:return
        if tag in {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}:return
        if tag=='a' and 'result__a' in classes:
            if len(self.items)>=5:return
            self.current={'title':'','url':result_url(attrs.get('href','')),'snippet':''};self.items.append(self.current);self.title_depth=1;return
        if self.title_depth:self.title_depth+=1
        if 'result__snippet' in classes and self.current is not None:self.snippet_depth=1
        elif self.snippet_depth:self.snippet_depth+=1
    def handle_endtag(self,tag):
        if tag in {'script','style'}:self.hidden=max(0,self.hidden-1);return
        if self.hidden:return
        if self.title_depth:self.title_depth-=1
        if self.snippet_depth:self.snippet_depth-=1
    def handle_data(self,text):
        if self.hidden or self.current is None:return
        if self.title_depth:self.current['title']=(self.current['title']+text)[:512]
        if self.snippet_depth:self.current['snippet']=(self.current['snippet']+text)[:1000]
    def results(self):
        return [{'title':' '.join(x['title'].split()),'url':x['url'],'snippet':' '.join(x['snippet'].split())} for x in self.items if x['url'] and x['title'].strip()]


def search(query,opener=None):
    if not isinstance(query,str) or not 0<len(query.encode())<=MAX_QUERY_BYTES or any(ord(c)<32 for c in query):raise ValueError('Query bound')
    request=Request(ENDPOINT,data=urlencode({'q':query}).encode(),method='POST',headers={'Content-Type':'application/x-www-form-urlencoded','Accept':'text/html','User-Agent':'Biggy-Reviewed-Public-Search/1.0'})
    if opener is None:
        from urllib.request import HTTPSHandler
        context=ssl.create_default_context()
        opener=build_opener(ProxyHandler({}),NoRedirect(),HTTPSHandler(context=context)).open
    try:
        with opener(request,timeout=20) as response:
            if response.geturl()!=ENDPOINT:raise ValueError('Destination changed')
            status=response.status
            if status!=200:return {'status':'provider_unavailable','results':[]}
            if response.headers.get_content_type()!='text/html':return {'status':'unrecognized_response','results':[]}
            raw=response.read(1024*1024+1)
            if len(raw)>1024*1024:raise ValueError('Response bound')
    except HTTPError:
        # A known HTTP response is a completed attempt, never a fallback grant.
        return {'status':'provider_unavailable','results':[]}
    html=raw.decode('utf-8',errors='replace');lower=html.lower()
    if 'challenge-form' in lower or 'anomaly-modal' in lower:return {'status':'challenge','results':[]}
    parser=Results();parser.feed(html);parser.close();items=parser.results()
    status='ok' if items else 'empty' if 'no-results' in lower else 'unrecognized_response'
    return {'status':status,'results':items}


if __name__=='__main__':
    try:
        raw=sys.stdin.buffer.read(8193)
        if len(raw)>8192:raise ValueError('Input bound')
        data=json.loads(raw)
        if set(data)!={'query','attempt','worker_sha256'} or not re.fullmatch('[0-9a-f]{32}',data['attempt']):raise ValueError('Protocol')
        version=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        if data['worker_sha256']!=version:raise ValueError('Worker changed')
        result=search(data['query'])
        print(json.dumps({'attempt':data['attempt'],'query_hash':hashlib.sha256(data['query'].encode()).hexdigest(),'worker_sha256':version,**result}),flush=True)
    except Exception:
        print('{"error":"public_search_unavailable"}',flush=True);sys.exit(1)

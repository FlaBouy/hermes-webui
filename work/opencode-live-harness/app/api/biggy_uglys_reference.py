"""Read-only owner-profile reference lookup over thirteen exact packaged EPUBs."""
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlsplit, unquote, urlencode, quote
import collections, hashlib, html, io, json, os, posixpath, re, stat, threading, time, unicodedata, zipfile
import xml.etree.ElementTree as ET
PREFIX='/api/biggy/uglys/'
SOURCE=Path("/Users/rick/Mounts/Z/DATA/Electrical Resources/Ugly's Electrical References/2026-app-1.9.0-build10")
MANIFEST_SHA='de442649824c4d243f0650f71dfb1f4f8cf4bd71cd5d5ad8780a233c1170a4b4'
CSP="default-src 'none'; img-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'; connect-src 'none'; sandbox allow-same-origin"
_CACHE=None;_LOCK=threading.Lock()
BLOCKS={'p','h1','h2','h3','h4','h5','h6','li','td','th','caption','figcaption'}
TAGS=set('article section main aside header footer div span p h1 h2 h3 h4 h5 h6 ul ol li dl dt dd table thead tbody tfoot tr td th colgroup col caption sup sub small strong em b i u s del ins code pre blockquote br hr img figure figcaption a abbr address cite q mark wbr math mi mn mo mrow mfrac msup msub msubsup munder mover munderover mtable mtr mtd msqrt mroot mtext'.split())
DROP={'script','iframe','object','embed','form','input','button','textarea','select','option','link','meta','base','style','audio','video','source','svg'}
ATTRS={'id','class','title','lang','dir','role','aria-label','colspan','rowspan','span','headers','scope','abbr','width','height','alt','start','type','reversed','display'}
VOID={'br','hr','img','col','wbr'}
CSS_PROPERTIES=set('color background-color font-family font-size font-weight font-style font-variant line-height text-align text-indent text-decoration text-transform vertical-align letter-spacing word-spacing white-space width min-width max-width height min-height max-height display float clear table-layout border-collapse border-spacing caption-side list-style-type list-style-position'.split())
CSS_PROPERTIES.update(base+suffix for base in ['margin','padding','border'] for suffix in ['', '-top','-right','-bottom','-left','-width','-style','-color','-top-width','-right-width','-bottom-width','-left-width'])
def tag(node):return node.tag.rsplit('}',1)[-1].lower() if isinstance(node.tag,str) else ''
def sha(raw):return hashlib.sha256(raw).hexdigest()
def text(node):return ' '.join(' '.join(node.itertext()).split())
def norm(value):return ' '.join(unicodedata.normalize('NFKC',value).casefold().split())
def safe_name(name):
 return isinstance(name,str) and bool(name) and len(name)<4096 and not name.startswith('/') and '\\' not in name and '\x00' not in name and '..' not in PurePosixPath(name).parts and not re.match(r'^[A-Za-z]:',name)
def read_owned(path,limit,metadata_only=False):
 path=Path(path);fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
 try:
  for part in path.parts[1:-1]:
   child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd);os.close(fd);fd=child
  source=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
  try:
   info=os.fstat(source)
   if not stat.S_ISREG(info.st_mode) or info.st_size>limit:raise ValueError('Reference source is not a bounded regular file.')
   identity=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns,stat.S_IMODE(info.st_mode))
   if metadata_only:return identity
   with os.fdopen(source,'rb',closefd=False) as stream:raw=stream.read(limit+1)
   if len(raw)>limit:raise ValueError('Reference source exceeds bound.')
   return raw
  finally:os.close(source)
 finally:os.close(fd)
def xml(raw):
 if len(raw)>2097152 or b'<!ENTITY' in raw.upper():raise ValueError('Unsupported XML declaration or size.')
 return ET.fromstring(raw)
def css_declarations(value):
 if len(value)>262144:return ''
 result=[]
 for declaration in value.split(';'):
  key,separator,item=declaration.partition(':');key=key.strip().lower();item=item.strip()
  if separator and key in CSS_PROPERTIES and len(item)<1000 and not re.search(r'url\s*\(|expression|behavior|javascript|[\\<>@{}]',item,re.I):result.append(key+':'+item)
 return ';'.join(result)
def clean_css(value):
 value=re.sub(r'/\*.*?\*/','',value,flags=re.S);result=[]
 for match in re.finditer(r'([^{}]+)\{([^{}]*)\}',value):
  selector=match[1].strip();declarations=css_declarations(match[2])
  if declarations and len(selector)<2000 and not re.search(r'[@\\<>]',selector):result.append(selector+'{'+declarations+'}')
 return '\n'.join(result)
class Book:
 def __init__(self,row,raw):
  self.row=row;self.id=row['id'];self.edition_display='2026 app collection' if self.id=='ch07' else row['edition'];self.files={};self.documents={};self.ids={};self.toc=[];self.index=[];self.unavailable_links=0
  if sha(raw)!=row['sha256']:raise ValueError('Reference source identity changed.')
  with zipfile.ZipFile(io.BytesIO(raw)) as archive:
   entries=archive.infolist();total=0
   if len(entries)>10000:raise ValueError('Archive entry bound exceeded.')
   for entry in entries:
    if not safe_name(entry.filename) or entry.filename in self.files or entry.flag_bits&1 or stat.S_IFMT(entry.external_attr>>16) not in {0,stat.S_IFREG,stat.S_IFDIR}:raise ValueError('Unsupported archive entry.')
    total+=entry.file_size
    if total>134217728 or entry.file_size>16777216:raise ValueError('Archive expansion bound exceeded.')
    if not entry.is_dir():self.files[entry.filename]=archive.read(entry)
  if 'META-INF/encryption.xml' in self.files or any(name.lower().endswith('.lcpl') for name in self.files):raise ValueError('Protected reference is not supported.')
  container=xml(self.files['META-INF/container.xml']);opf=next(n.attrib['full-path'] for n in container.iter() if tag(n)=='rootfile');package=xml(self.files[opf]);base=posixpath.dirname(opf)
  items={n.attrib['id']:n.attrib for n in package.iter() if tag(n)=='item'}
  self.spine=[posixpath.normpath(posixpath.join(base,items[n.attrib['idref']]['href'])) for n in package.iter() if tag(n)=='itemref']
  for name,data in self.files.items():
   if name.lower().endswith(('.xhtml','.html','.htm')):
    self.documents[name]=xml(data);self.ids[name]={n.attrib['id'] for n in self.documents[name].iter() if 'id' in n.attrib}
  for name,data in self.files.items():
   if name.lower().endswith('.ncx'):
    for point in xml(data).iter():
     if tag(point)!='navpoint':continue
     label=next((text(n) for n in point.iter() if tag(n)=='navlabel'),'');src=next((n.attrib.get('src') for n in point.iter() if tag(n)=='content'),None)
     target=self.resolve(name,src or '',document=True)
     if target:self.toc.append({'label':label[:200],'member':target[0],'anchor':target[1]})
  self.label='Partial '+row['edition']+' NEC summary' if row['kind']=='NEC summary' else 'Chapter '+str(int(re.match(r'ch(\d+)',self.id)[1]))+' · '+(self.toc[0]['label'] if self.toc else 'Reference')
  for member in self.spine:
   if member not in self.documents:raise ValueError('Source spine member is absent.')
   anchor='';page=None;heading=self.label
   for node in self.documents[member].iter():
    name=tag(node)
    if 'id' in node.attrib:anchor=node.attrib['id']
    if 'pagebreak' in node.attrib.get('{http://www.idpf.org/2007/ops}type','').split() or node.attrib.get('role')=='doc-pagebreak':page=node.attrib.get('title') or node.attrib.get('aria-label') or node.attrib.get('id')
    if name in {'h1','h2','h3','h4','h5','h6'} and text(node):heading=text(node)[:180]
    if name in BLOCKS and text(node):self.index.append({'text':text(node),'normalized':norm(text(node)),'member':member,'anchor':node.attrib.get('id') or anchor,'page_label':page,'topic':heading})
 def resolve(self,current,value,document=False):
  if not isinstance(value,str) or len(value)>4096:return None
  parsed=urlsplit(value)
  if parsed.scheme or parsed.netloc or parsed.query:return None
  decoded=unquote(parsed.path);fragment=unquote(parsed.fragment)
  if '\\' in decoded or '\x00' in decoded or decoded.startswith('/'):return None
  member=posixpath.normpath(posixpath.join(posixpath.dirname(current),decoded)) if decoded else current
  if not safe_name(member) or member not in self.files:return None
  if document and (member not in self.documents or fragment and fragment not in self.ids[member]):return None
  return member,fragment
 def url(self,member,anchor='',asset=False):return PREFIX+('asset' if asset else 'document')+'?'+urlencode({'book':self.id,'member':member})+('#'+quote(anchor,safe='') if anchor else '')
 def render(self,member):
  if member not in self.documents:raise ValueError('Unknown source document.')
  root=self.documents[member];body=next((n for n in root.iter() if tag(n)=='body'),root);styles=[]
  for node in root.iter():
   if tag(node)=='link' and 'stylesheet' in node.attrib.get('rel','').split():
    resolved=self.resolve(member,node.attrib.get('href',''))
    if resolved and resolved[0].lower().endswith('.css'):styles.append('<link rel="stylesheet" href="'+html.escape(self.url(resolved[0],asset=True),quote=True)+'">')
  def render_node(node):
   name=tag(node)
   if name in DROP:return ''
   contents=html.escape(node.text or '')+''.join(render_node(child)+html.escape(child.tail or '') for child in node)
   if name not in TAGS:return contents
   attrs=[]
   for key,value in node.attrib.items():
    if key in ATTRS:attrs.append((key,value))
    elif key=='style':
     clean=css_declarations(value)
     if clean:attrs.append(('style',clean))
   if name=='img':
    target=self.resolve(member,node.attrib.get('src',''))
    if not target or self.asset_type(target[0]) not in {'image/png','image/jpeg','image/gif','image/webp'}:return '<span>[Source illustration unavailable]</span>'
    attrs.append(('src',self.url(target[0],asset=True)));attrs.append(('loading','lazy'))
   if name=='a':
    target=self.resolve(member,node.attrib.get('href',''),document=True)
    if target:attrs.append(('href',self.url(*target)))
    else:attrs.extend([('aria-disabled','true'),('title','This source link is unavailable in the packaged reference.')])
   encoded=''.join(' '+key+'="'+html.escape(value,quote=True)+'"' for key,value in attrs)
   return '<'+name+encoded+'>'+('' if name in VOID else contents+'</'+name+'>')
  rendered=render_node(body)
  return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+html.escape(self.label)+'</title>'+''.join(styles)+'<style>html{color:#15202b;background:white}body{margin:16px;line-height:1.45}img{max-width:100%;height:auto}table{max-width:none;min-width:480px}td,th{white-space:nowrap!important}a{color:#096448}a[aria-disabled=true]{color:inherit;text-decoration:none}sup,sub{line-height:0}.reference-source{font:12px system-ui;border-bottom:1px solid #b7cdc4;padding-bottom:10px;margin-bottom:14px}</style></head><body><aside class="reference-source">'+html.escape(self.label+' · '+self.edition_display)+'</aside>'+rendered+'</body></html>').encode()
 def asset_type(self,member):
  raw=self.files.get(member,b'')
  if member.lower().endswith('.css'):return 'text/css; charset=utf-8'
  if raw.startswith(b'\x89PNG\r\n\x1a\n'):return 'image/png'
  if raw.startswith(b'\xff\xd8\xff'):return 'image/jpeg'
  if raw.startswith((b'GIF87a',b'GIF89a')):return 'image/gif'
  if raw[:4]==b'RIFF' and raw[8:12]==b'WEBP':return 'image/webp'
  return None
class Library:
 def __init__(self,source=SOURCE,manifest_sha=MANIFEST_SHA):
  manifest_before=read_owned(Path(source)/'source-manifest.json',1048576,True)
  raw=read_owned(Path(source)/'source-manifest.json',1048576)
  if sha(raw)!=manifest_sha:raise ValueError('Reference manifest identity changed.')
  self.source=Path(source);self.manifest_identity=read_owned(self.source/'source-manifest.json',1048576,True)
  if self.manifest_identity!=manifest_before:raise ValueError('Manifest changed during snapshot.')
  self.manifest=json.loads(raw);self.books={};self.identities={}
  for row in self.manifest['publications']:
   if not re.fullmatch(r'ch\d+(?:c)?(?:_20(?:20|23|26)NEC)?',row['id']) or not safe_name(row['filename']) or '/' in row['filename']:raise ValueError('Invalid publication identity.')
   path=Path(source)/row['filename'];identity=read_owned(path,16777216,True);raw=read_owned(path,16777216)
   if identity!=read_owned(path,16777216,True):raise ValueError('Reference changed during snapshot.')
   self.books[row['id']]=Book(row,raw);self.identities[row['id']]=identity
 def validate(self,book_id=None):
  if read_owned(self.source/'source-manifest.json',1048576,True)!=self.manifest_identity:raise ValueError('Reference manifest changed; reopen after source review.')
  for key,book in self.books.items():
   if book_id is not None and key!=book_id:continue
   if read_owned(self.source/book.row['filename'],16777216,True)!=self.identities[key]:raise ValueError('Reference source changed; reopen after source review.')
 def catalog(self):return {'publications':[{'id':b.id,'label':b.label,'edition':b.row['edition'],'edition_display':b.edition_display,'kind':b.row['kind'],'edition_basis':b.row['edition_basis'],'metadata':b.row['metadata'],'sha256':b.row['sha256'],'topics':[{**topic,'url':b.url(topic['member'],topic['anchor'])} for topic in b.toc],'documents':[{'member':name,'url':b.url(name)} for name in b.spine]} for b in self.books.values()],'about':{'source':'Owner-installed Apple app','app_version':self.manifest['app_version'],'app_build':self.manifest['app_build'],'publication_identifier':self.manifest['publication_identifier'],'page_semantics':'Original EPUB page labels; print/PDF page equivalence is not asserted.','scope':'Reference chapters and separately labelled partial NEC summaries; not the full NEC.'}}
 def search(self,query,edition):
  if not isinstance(query,str) or not 1<=len(query.strip())<=120 or edition not in {'2026','2023','2020'}:raise ValueError('Enter a search of1–120 characters and a listed edition.')
  terms=norm(query).split();hits=[];seen=set()
  for book in self.books.values():
   if book.row['edition']!=edition:continue
   for item in book.index:
    if all(term in item['normalized'] for term in terms):
     key=(book.id,item['member'],item['anchor'],item['text'])
     if key in seen:continue
     seen.add(key);position=min(item['normalized'].find(term) for term in terms);start=max(0,position-50);snippet=item['text'][start:start+240]
     hits.append({'book':book.id,'source':book.label,'edition':book.row['edition'],'edition_display':book.edition_display,'topic':item['topic'],'snippet':snippet,'page_label':item['page_label'],'member':item['member'],'anchor':item['anchor'],'url':book.url(item['member'],item['anchor'])})
  return {'query':query,'edition':edition,'total':len(hits),'results':hits[:40],'truncated':len(hits)>40}
def library(book_id=None):
 global _CACHE
 with _LOCK:
  if _CACHE is None:_CACHE=Library()
  _CACHE.validate(book_id)
 return _CACHE
def authorized(handler):
 from api.profiles import get_active_hermes_home,get_hermes_home_for_profile,get_active_profile_name
 from api.config import STATE_DIR
 from api.auth import ensure_trusted_auth_session,trusted_session_allows_active_profile
 from api.local_trust import local_access_view
 home=Path(get_hermes_home_for_profile('biggy'))
 if get_active_profile_name()!='biggy' or home!=Path(get_active_hermes_home()) or Path(STATE_DIR)!=home/'webui-state':return False
 info=ensure_trusted_auth_session(handler)
 if get_active_profile_name()!='biggy' or home!=Path(get_active_hermes_home()) or Path(STATE_DIR)!=home/'webui-state':return False
 if info and (not trusted_session_allows_active_profile(info) or float(info.get('expiry',0))<=time.time()):return False
 return bool(info and trusted_session_allows_active_profile(info) or local_access_view(handler).get('local_access') is True)
def send(handler,raw,mime,status=200,csp=CSP):
 handler.send_response(status);handler.send_header('Content-Type',mime);handler.send_header('Content-Length',str(len(raw)));handler.send_header('Cache-Control','private, no-store');handler.send_header('X-Content-Type-Options','nosniff');handler.send_header('Content-Security-Policy',csp);handler.send_header('Referrer-Policy','same-origin');handler.end_headers();handler.wfile.write(raw);return True
def handle_http(handler,parsed):
 if not parsed.path.startswith(PREFIX):return False
 try:
  if not authorized(handler):return send(handler,b'{"error":"Current private Biggy access required."}','application/json',403)
  action=parsed.path[len(PREFIX):];values=parse_qs(parsed.query,keep_blank_values=True)
  if any(len(v)!=1 for v in values.values()):raise ValueError('Duplicate request fields.')
  fields={k:v[0] for k,v in values.items()}
  allowed={'lookup':set(),'catalog':set(),'search':{'q','edition'},'document':{'book','member'},'asset':{'book','member'}}
  if action not in allowed or set(fields)!=allowed[action]:raise ValueError('Unknown reference request.')
  if action=='lookup':
   js=Path(__file__).parent.parent/'static/biggy-uglys-reference.js';css=js.with_suffix('.css');body=('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>UGLY’S REFERENCES</title><link rel="stylesheet" href="/static/biggy-uglys-reference.css?v='+sha(css.read_bytes())[:16]+'"></head><body><main id="uglys"></main><script src="/static/biggy-uglys-reference.js?v='+sha(js.read_bytes())[:16]+'" defer></script></body></html>').encode()
   return send(handler,body,'text/html; charset=utf-8',csp="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
  data=library(fields.get('book'))
  if action=='catalog':result=data.catalog()
  elif action=='search':result=data.search(fields['q'],fields['edition'])
  else:
   book=data.books.get(fields['book']);member=fields['member']
   if not book or not safe_name(member):raise ValueError('Unknown source member.')
   if action=='document':return send(handler,book.render(member),'text/html; charset=utf-8')
   mime=book.asset_type(member)
   if not mime:raise ValueError('Unsupported source resource.')
   raw=clean_css(book.files[member].decode('utf-8-sig')).encode() if mime.startswith('text/css') else book.files[member]
   return send(handler,raw,mime)
  return send(handler,json.dumps(result,ensure_ascii=False).encode(),'application/json; charset=utf-8')
 except (ValueError,KeyError,ET.ParseError,zipfile.BadZipFile):return send(handler,b'{"error":"Reference request is unavailable."}','application/json',404)
 except Exception:return send(handler,b'{"error":"Reference source is unavailable."}','application/json',503)

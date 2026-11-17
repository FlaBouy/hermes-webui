"""Readable local view derived from the SAME scanner offsets; never render HTML."""
import json
import math
from collections import Counter
import re
from html.parser import HTMLParser
from .approval_store import Denied


def merged_masks(spans):
    runs=[]
    for span in sorted(spans,key=lambda s:(s['start'],s['end'])):
        a,b=span['start'],span['end']
        if runs and a<=runs[-1][1]:runs[-1][1]=max(runs[-1][1],b)
        else:runs.append([a,b])
    return runs


class IndexedDocument:
    def __init__(self,payload,text,spans):
        self.text=text;self.runs=merged_masks(spans);self.values={};self.pos=0
        self.walk(payload,())
        if self.pos!=len(text):raise Denied('Readable view does not match inspected source')
    def consume(self,literal):
        if not self.text.startswith(literal,self.pos):raise Denied('Readable source serialization mismatch')
        start=self.pos;self.pos+=len(literal);return start
    def walk(self,value,path):
        if isinstance(value,dict):
            self.consume('{')
            for n,key in enumerate(sorted(value)):
                if n:self.consume(', ')
                self.consume(json.dumps(key,ensure_ascii=False,allow_nan=False));self.consume(': ');self.walk(value[key],path+(key,))
            self.consume('}')
        elif isinstance(value,list):
            self.consume('[')
            for n,item in enumerate(value):
                if n:self.consume(', ')
                self.walk(item,path+(n,))
            self.consume(']')
        else:
            start=self.consume(json.dumps(value,ensure_ascii=False,allow_nan=False))
            if isinstance(value,str):self.values[path]=(value,start+1)
    def string(self,path,start=0,end=None):
        value,raw=self.values[path];end=len(value) if end is None else end
        if not 0<=start<=end<=len(value):raise Denied('Readable MIME range mismatch')
        out=[];last=None;j=0
        for i,char in enumerate(value):
            width=2 if char in '\\"\b\f\n\r\t' else 6 if ord(char)<32 else 1
            stop=raw+width
            while j<len(self.runs) and self.runs[j][1]<=raw:j+=1
            mask=j if j<len(self.runs) and self.runs[j][0]<stop else None
            if start<=i<end:
                if mask is None:out.append(char)
                elif mask!=last:out.append(f'[PRIVATE_{mask}]')
                last=mask
            raw=stop
        return ''.join(out)


class ReadableHTML(HTMLParser):
    """Extract text/labels only. No DOM, scripts, styles, URLs or images execute."""
    blocked={'script','style','head','template'}
    blocks={'p','div','br','tr','li','h1','h2','h3','h4','section','table','blockquote'}
    def __init__(self):super().__init__(convert_charrefs=True);self.hidden=[];self.parts=[];self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag in self.blocked:self.hidden.append(tag);return
        if self.hidden:return
        if tag in self.blocks:self.parts.append('\n')
        if tag in ('td','th'):self.parts.append(' ')
        values=dict(attrs)
        if tag=='img' and values.get('alt'):self.parts.append('[Image: '+values['alt']+']')
        if tag=='a' and values.get('href'):
            link=values['href']
            if link not in self.links:self.links.append(link)
    def handle_endtag(self,tag):
        if tag in self.blocked:
            if self.hidden and self.hidden[-1]==tag:self.hidden.pop()
            return
        if not self.hidden and tag in self.blocks:self.parts.append('\n')
    def handle_data(self,data):
        if not self.hidden:self.parts.append(data)
    def result(self):
        lines=[re.sub(r'[ \t\u00a0]+',' ',line).strip() for line in ''.join(self.parts).splitlines()]
        return re.sub(r'\n{3,}','\n\n','\n'.join(lines)).strip()


def selected_leaves(tree):
    if 'text_range' in tree:return [tree]
    children=tree.get('parts',[])
    if tree.get('mime')=='multipart/alternative':
        choices=[selected_leaves(child) for child in children]
        plain=next((leaves for leaves in choices if leaves and all(x.get('mime')=='text/plain' for x in leaves)),None)
        return plain if plain is not None else next((leaves for leaves in reversed(choices) if leaves),[])
    return [leaf for child in children for leaf in selected_leaves(child)]


def mail_presentation(payload,text,spans,*,scan=None,receipt=None):
    doc=IndexedDocument(payload,text,spans);messages=[]
    for i,message in enumerate(payload.get('messages',[])):
        tree=message.get('mime_tree',{});headers={}
        for j,pair in enumerate(tree.get('headers',[])):
            if pair[0].lower() in ('from','to','subject','date'):
                value=doc.string(('messages',i,'mime_tree','headers',j,1))
                headers[pair[0].lower()]=(headers.get(pair[0].lower(),'')+'; '+value).strip('; ')
        sections=[];links=[]
        leaves=selected_leaves(tree)
        # Legacy plain-text fixtures have no MIME tree; actual reader always does.
        if not leaves and ('messages',i,'body') in doc.values:
            sections.append(doc.string(('messages',i,'body')))
        for leaf in leaves:
            a,b=leaf['text_range'];masked=doc.string(('messages',i,'body'),a,b)
            if leaf.get('mime')=='text/html':
                reader=ReadableHTML();reader.feed(masked);reader.close();sections.append(reader.result())
                for link in reader.links:
                    if link not in links:links.append(link)
            else:sections.append(masked.strip())
        messages.append({'headers':headers,'body':'\n\n'.join(sections),'links':links})
    return {'schema':'biggy.local-mail-review.v1','messages':messages,'redactions':len(doc.runs),'remote_content_loaded':False,'inspection':inspection_details(payload,doc,spans,scan or {},receipt or {})}


def inspection_details(payload,doc,spans,scan,receipt):
    messages=[];part_count=0
    mimes={'text/plain','text/html','multipart/mixed','multipart/alternative','multipart/related'}
    labels={'private_person','private_email','private_phone','private_address','account_number','private_date','private_url','secret','other_pii'}
    categories=Counter(s['label'] if s.get('label') in labels else 'other_pii' for s in spans)
    for i,message in enumerate(payload.get('messages',[])):
        parts=[]
        def walk(tree,path,number,part_rows):
            headers=[]
            for j,_pair in enumerate(tree.get('headers',[])):
                headers.append({'name':doc.string(path+('headers',j,0)),'value':doc.string(path+('headers',j,1))})
            mime=tree.get('mime');mime=mime if mime in mimes else 'inspected text'
            part_rows.append({'part':number,'mime':mime,'headers':headers})
            for j,child in enumerate(tree.get('parts',[])):walk(child,path+('parts',j),number+'.'+str(j+1),part_rows)
        walk(message.get('mime_tree',{}),('messages',i,'mime_tree'),'1',parts)
        part_count+=len(parts);messages.append({'number':i+1,'parts':parts})
    processing={}
    for key in ['tokens','inference_windows','cached_windows']:
        value=scan.get(key)
        if type(value) is int and 0<=value<=1000000:processing[key]=value
    if scan.get('device') in {'cpu','mps'}:processing['device']=scan['device']
    seconds=receipt.get('elapsed_seconds')
    if type(seconds) in (int,float) and math.isfinite(seconds) and 0<=seconds<=150:processing['seconds']=round(seconds,2)
    if type(receipt.get('warm_reused')) is bool:processing['warm_reused']=receipt['warm_reused']
    return {'canonical_bytes':len(doc.text.encode()),'message_count':len(messages),'part_count':part_count,'redacted_sections':len(doc.runs),'categories':[{'label':label,'spans':count} for label,count in sorted(categories.items())],'messages':messages,'processing':processing}

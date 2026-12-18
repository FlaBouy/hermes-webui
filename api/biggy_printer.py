"""Hephaestus printer models. Mounted DATA share, append-only revisions."""
import datetime as dt
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import threading
from urllib.parse import parse_qs

ROOT = Path('/Users/rick/Mounts/Z/DATA/Hephaestus/Printer Projects')
BASE = '/api/biggy/printer/models'
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,59}')
REV = re.compile(r'rev-([0-9]{6})\.json')
LOCK = threading.Lock()
BOUNDS = dict(pipe=(.85,1.25), probe=(.1968504,.30), span=(.625,1.75),
              height=(.001,39.3700787), pa=(-.023622,.0314961),
              ba=(-.023622,.0314961), reach=(.26,.7), mouth=(86,98))

# 2026-12-17 (Rick 05:08 CST): Start a project. A project carries a brief and may have starting files,
# imported from a folder Rick points at, kept beside its revisions for the design discussion.
MATERIALS = ('PETG','PLA','TPU','Other')
STARTS = ('rack','profile','dxf','stl')
FILES = 'starting-files'
FILE = re.compile(r'[A-Za-z0-9][A-Za-z0-9 ._()+,-]{0,149}')
FILE_MAX, FILE_COUNT, FILE_TOTAL = 25_000_000, 80, 250_000_000
TEXT = {'.txt','.md','.csv','.json','.scad','.py','.ino','.c','.h','.cpp','.yaml','.yml','.ini','.cfg','.html','.xml'}

def valid_name(s):
    return (isinstance(s,str) and NAME.fullmatch(s) and s.strip()==s
            and not re.fullmatch('CON|NUL|AUX|PRN|COM[1-9]|LPT[1-9]',s,re.I))

def check(data):
    if not isinstance(data,dict) or not valid_name(data.get('name')):
        raise ValueError('Choose a model name using letters, digits, spaces, dash or underscore.')
    dims = data.get('inches')
    if not isinstance(dims,dict) or set(dims)!=set(BOUNDS):
        raise ValueError('Missing dimensions.')
    for key,(lo,hi) in BOUNDS.items():
        v = dims[key]
        if type(v) not in (int,float) or not lo <= v <= hi:
            raise ValueError('Check '+key)
    profile = data.get('profile_mm')
    if profile is not None:
        if (not isinstance(profile,list) or not 2<=len(profile)<=700 or
            any(not isinstance(p,list) or len(p)!=3 or any(
                type(v) not in (float,int) or not abs(v)<1e6 for v in p) for p in profile)):
            raise ValueError('Invalid profile.')
    row=dict(schema=1,name=data['name'],inches=dims,profile_mm=profile,
             kind='rack4' if profile is None else 'profile',mouth_unit='percent')
    brief=data.get('brief')
    if brief is not None:
        row['brief']=check_brief(brief)
    return row

def check_brief(brief):
    if not isinstance(brief,dict) or not set(brief)<={'purpose','material','start','folder','source'}:
        raise ValueError('Invalid project brief.')
    purpose,folder,source=brief.get('purpose',''),brief.get('folder',''),brief.get('source','')
    if (not isinstance(purpose,str) or not 1<=len(purpose.strip())<=2000
        or brief.get('material') not in MATERIALS or brief.get('start') not in STARTS
        or not isinstance(folder,str) or len(folder)>200 or any(ord(c)<32 for c in folder)
        or not isinstance(source,str) or len(source)>300 or any(ord(c)<32 for c in source)):
        raise ValueError('Invalid project brief.')
    row=dict(purpose=purpose.strip(),material=brief['material'],start=brief['start'],folder=folder.strip())
    if source.strip():
        row['source']=source.strip()
    return row

def stl_stats(path):
    """Size, volume and triangle count of an STL (units as written in the file; usually mm)."""
    data=path.read_bytes()
    tris=[]
    n=struct.unpack_from('<I',data,80)[0] if len(data)>=84 else -1
    if n>=0 and len(data)==84+50*n:
        for i in range(n):
            v=struct.unpack_from('<9f',data,84+50*i+12);tris.append((v[0:3],v[3:6],v[6:9]))
    else:
        nums=re.findall(rb'vertex\s+(\S+)\s+(\S+)\s+(\S+)',data)
        pts=[tuple(float(x) for x in t) for t in nums]
        tris=[tuple(pts[i:i+3]) for i in range(0,len(pts)-2,3)]
    if not tris:
        raise ValueError('No triangles')
    xs=[c for t in tris for c in (t[0][0],t[1][0],t[2][0])];ys=[c for t in tris for c in (t[0][1],t[1][1],t[2][1])];zs=[c for t in tris for c in (t[0][2],t[1][2],t[2][2])]
    vol=sum((a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6 for a,b,c in tris)
    if not all(math.isfinite(v) for v in xs+ys+zs+[vol]):
        raise ValueError('Bad STL')
    return dict(triangles=len(tris),size=[round(max(q)-min(q),4) for q in (xs,ys,zs)],volume=round(abs(vol),4),units='as written in the file (usually mm)')

def revisions(folder):
    if folder.is_symlink():
        raise ValueError('Linked model folders are disabled.')
    if not folder.exists():
        return []
    return sorted(int(m[1]) for f in folder.iterdir() if (m:=REV.fullmatch(f.name))
                  and not f.is_symlink() and f.is_file())

def models():
    if ROOT.is_symlink() or not ROOT.is_dir():
        raise OSError('Printer root unavailable')
    return [{'name':f.name,'head':rev[-1]} for f in sorted(ROOT.iterdir())
            if valid_name(f.name) and not f.is_symlink() and f.is_dir() and (rev:=revisions(f))]

def fetch(name,version):
    if not valid_name(name) or not 1<=version<=999999:
        raise ValueError('Invalid model or revision.')
    folder=ROOT/name
    if version not in revisions(folder):
        raise ValueError('Revision missing.')
    file=folder/f'rev-{version:06}.json'
    if file.stat().st_size>150000:
        raise ValueError('Oversize model.')
    row=json.loads(file.read_text('utf-8'))
    return dict(check(row),rev=version,created=row.get('created',''))

def save(data):
    model=check(data)
    with LOCK:
        entries=models()
        folder=ROOT/model['name']
        if any(x['name'].lower()==folder.name.lower() and x['name']!=folder.name for x in entries):
            raise ValueError('Use the saved spelling of this model name.')
        revs=revisions(folder)
        last=revs[-1] if revs else 0
        if type(data.get('base'))!=int or data['base']!=last or last>=999999:
            raise FileExistsError()
        folder.mkdir(exist_ok=True)
        next_id=last+1
        row=dict(model,rev=next_id,created=dt.datetime.now(dt.timezone.utc).isoformat())
        file=folder/f'rev-{next_id:06}.json'
        payload=json.dumps(row,allow_nan=False)
        with file.open('x',encoding='utf-8') as out:
            out.write(payload)
        if file.read_text('utf-8')!=payload:
            raise OSError('Read-back mismatch')
        return row

def project(name):
    if not valid_name(name):
        raise ValueError('Invalid project.')
    folder=ROOT/name
    if not revisions(folder):
        raise ValueError('Save the project before adding files.')
    return folder

def file_dir(name,make=False):
    folder=project(name)/FILES
    if folder.is_symlink():
        raise ValueError('Linked file folders are disabled.')
    if make:
        folder.mkdir(exist_ok=True)
    return folder

def list_files(name):
    folder=file_dir(name)
    if not folder.is_dir():
        return []
    return [{'name':f.name,'size':f.stat().st_size} for f in sorted(folder.iterdir(),key=lambda f:f.name.lower())
            if FILE.fullmatch(f.name) and not f.is_symlink() and f.is_file()]

def add_file(name,filename,data):
    if not isinstance(filename,str) or not FILE.fullmatch(filename) or '..' in filename:
        raise ValueError('Invalid file name.')
    if not 0<len(data)<=FILE_MAX:
        raise ValueError('File too large.')
    with LOCK:
        folder=file_dir(name,make=True)
        rows=list_files(name)
        file=folder/filename
        if file.exists() or file.is_symlink():
            if not file.is_symlink() and file.is_file() and file.read_bytes()==data:
                return dict(name=filename,size=len(data),status='same')
            raise FileExistsError()
        if len(rows)>=FILE_COUNT or sum(r['size'] for r in rows)+len(data)>FILE_TOTAL:
            raise ValueError('Starting files are full for this project.')
        with file.open('xb') as out:
            out.write(data)
        if file.read_bytes()!=data:
            raise OSError('Read-back mismatch')
        return dict(name=filename,size=len(data),status='added')

def file_texts(name,budget=24000,each=8000):
    """Text of the starting files for the reviewer, within a budget. Every file is listed; unread ones say why."""
    out=[]
    for row in list_files(name):
        f=ROOT/name/FILES/row['name'];ext=f.suffix.lower();text=None;why=''
        try:
            if budget<=0:
                why='text budget used; listed only'
            elif ext in TEXT:
                with f.open('rb') as fh:
                    text=fh.read(each*4).decode('utf-8','replace')
            elif ext=='.stl':
                out.append(dict(file=row['name'],bytes=row['size'],stl=stl_stats(f),note='3D mesh; stats only'))
                continue
            elif ext=='.pdf':
                r=subprocess.run(['/opt/homebrew/bin/pdftotext','-l','8','-enc','UTF-8',str(f),'-'],
                                 capture_output=True,timeout=20)
                text=r.stdout.decode('utf-8','replace') if r.returncode==0 else None
                why='' if text else 'PDF text could not be read'
            else:
                why='not text; listed only'
        except (OSError,subprocess.SubprocessError,ValueError,struct.error):
            text=None;why='could not be read'
        text=' '.join(text.split()) if text else ''
        if text and budget>0:
            part=text[:min(each,budget)];budget-=len(part)
            out.append(dict(file=row['name'],bytes=row['size'],text=part,truncated=len(part)<len(text)))
        else:
            out.append(dict(file=row['name'],bytes=row['size'],note=why or 'text budget used; listed only'))
    return out

def handle_files(handler,q,method,respond):
    name=q['name'][0]
    if method=='GET' and 'raw' in q:   # one starting file's bytes, for the page's STL view (Rick 2026-12-17 06:03 CST)
        fn=q['file'][0]
        if not isinstance(fn,str) or not FILE.fullmatch(fn) or '..' in fn:
            raise ValueError('Invalid file name.')
        with LOCK:
            f=file_dir(name)/fn
            if f.is_symlink() or not f.is_file() or f.stat().st_size>FILE_MAX:
                raise ValueError('No such starting file.')
            data=f.read_bytes()
        handler.send_response(200)
        handler.send_header('Content-Type','application/octet-stream')
        handler.send_header('Content-Length',str(len(data)))
        handler.send_header('Cache-Control','no-store')
        handler.send_header('X-Content-Type-Options','nosniff')
        handler.end_headers()
        handler.wfile.write(data)
        return None
    if method=='GET':
        with LOCK:
            return respond(handler,{'files':list_files(name)})
    size=int(handler.headers.get('Content-Length','0'))
    if not 1<=size<=FILE_MAX or handler.headers.get_content_type()!='application/octet-stream':
        return respond(handler,{'error':'Send one file under 25 MB.'},status=400)
    data=handler.rfile.read(size)
    if len(data)!=size:
        raise ValueError()
    return respond(handler,add_file(name,q['file'][0],data))

def handle(handler,parsed,method,respond):
    try:
        if parse_qs(parsed.query).get('part') in (['mesh'],['scene'],['slice'],['assist'],['generate']):   # FORGE editor, part tools, slicing (Rick 2026-12-17 06:08 CST)
            from . import biggy_mesh
            try:
                q=parse_qs(parsed.query);me=__import__(__name__,fromlist=['x'])
                if q['part']==['generate']:
                    from . import forge_generate
                    return forge_generate.handle(me,biggy_mesh,handler,q,method,respond)
                if q['part']==['assist']:
                    from . import forge_assist
                    return forge_assist.handle(me,biggy_mesh,handler,q,method,respond)
                if q['part']==['slice']:
                    from . import vulcan_slicer
                    return vulcan_slicer.handle(me,biggy_mesh,handler,q,method,respond)
                return (biggy_mesh.handle_scene if q['part']==['scene'] else biggy_mesh.handle)(me,handler,q,method,respond)
            except FileExistsError as e:
                return respond(handler,{'error':str(e) or 'That part already exists.'},status=409)
            except (ValueError,KeyError,TypeError,IndexError,json.JSONDecodeError) as e:
                return respond(handler,{'error':str(e) if isinstance(e,ValueError) and str(e) else 'Check the part and the tool settings.'},status=400)
        if parse_qs(parsed.query).get('part')==['files']:
            try:
                return handle_files(handler,parse_qs(parsed.query),method,respond)
            except FileExistsError:
                return respond(handler,{'error':'A different file with that name is already in this project.'},status=409)
            except (ValueError,KeyError) as e:
                return respond(handler,{'error':str(e) if isinstance(e,ValueError) and str(e) else 'Check the project and file.'},status=400)
        if method=='GET':
            q=parse_qs(parsed.query)
            with LOCK:
                rows=models()
                result=(fetch(q['name'][0],int(q.get('rev',['0'])[0]))
                        if 'name' in q else {'models':rows})
        elif method=='POST':
            size=int(handler.headers.get('Content-Length','0'))
            if not 1<=size<=120000 or handler.headers.get_content_type()!='application/json':
                return respond(handler,{'error':'Expected a small JSON model.'},status=400)
            result=save(json.loads(handler.rfile.read(size).decode('utf-8')))
        else:
            return respond(handler,{'error':'Method unavailable.'},status=405)
        return respond(handler,result)
    except FileExistsError:
        return respond(handler,{'error':'A later revision exists. Reload or save with a new name.'},status=409)
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError):
        return respond(handler,{'error':'Check the model name, profile and dimensions.'},status=400)
    except OSError:
        return respond(handler,{'error':'Printer storage unavailable. Check the DATA mount and reload before saving.'},status=503)


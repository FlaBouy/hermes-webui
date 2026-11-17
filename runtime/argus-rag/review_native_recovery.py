"""Machine evidence for native PDF recovery; never fabricates visual certificates."""
from pathlib import Path
import collections,ctypes,hashlib,json,re,subprocess,time,unicodedata,xml.etree.ElementTree as ET
import pypdfium2 as pdfium
import pypdfium2.raw as raw
from pypdf import PdfReader
from pypdf.generic import ContentStream

def qualified_link_underline(glyph, links, paths):
    """Conservative semantic classification; never changes a glyph or a line."""
    l,b,r,t=glyph['bbox']
    associated=any(a<=(l+r)/2<=c and bb<=(b+t)/2<=d for a,bb,c,d in links)
    return (glyph.get('origin_known') is True and glyph.get('fill_rgba')==[0,0,255,255]
            and associated and bool(paths) and all(p['colors'] and
            all(c==[0,0,255,255] for c in p['colors']) and
            p['bounds'][3]<glyph['origin'][1]-.1 for p in paths))

def classify_link_underlines(original,page,tp,marked):
    if not marked or page.get_rotation()!=0 or any(abs(x)>.01 for x in page.get_cropbox()[:2]):return marked,{}
    fonts=original.get('/Resources',{}).get('/Font',{})
    if any(f.get_object().get('/Subtype')=='/Type3' for f in fonts.values()):return marked,{}
    links=[]
    for ref in original.get('/Annots',[]):
        a=ref.get_object()
        if a.get('/Subtype')=='/Link' and a.get('/Rect'):links.append([float(v) for v in a['/Rect']])
    if not links:return marked,{}
    paths=[]
    def color(obj,fn):
        rgba=[ctypes.c_uint() for _ in range(4)]
        return [v.value for v in rgba] if fn(obj,*[ctypes.byref(v) for v in rgba]) else None
    for obj in page.get_objects():
        if obj.type!=raw.FPDF_PAGEOBJ_PATH:continue
        l,b,r,t=obj.get_bounds();fill=ctypes.c_int();stroke=ctypes.c_int();raw.FPDFPath_GetDrawMode(obj,ctypes.byref(fill),ctypes.byref(stroke))
        if not (0<=t-b<3 and r-l>10 and (fill.value or stroke.value)):continue
        colors=[]
        if fill.value:colors.append(color(obj,raw.FPDFPageObj_GetFillColor))
        if stroke.value:colors.append(color(obj,raw.FPDFPageObj_GetStrokeColor))
        intervals=horizontal_stroke_segments(obj) if stroke.value and not fill.value else None
        for a,mid,z in intervals if intervals is not None else [(l,(b+t)/2,r)]:paths.append({'segment':[a,mid,z],'bounds':[l,b,r,t],'colors':colors})
    kept=[];classified=[]
    for mark in marked:
        ci=mark['char_index'];l,b,r,t=mark['bbox'];x=ctypes.c_double();y=ctypes.c_double();known=bool(raw.FPDFText_GetCharOrigin(tp,ci,ctypes.byref(x),ctypes.byref(y)));rgba=[ctypes.c_uint() for _ in range(4)];color_known=bool(raw.FPDFText_GetFillColor(tp,ci,*[ctypes.byref(v) for v in rgba]));rgba=[v.value for v in rgba] if color_known else None
        matching=[]
        for p in paths:
            a,mid,z=p['segment'];pl,pb,pr,pt=p['bounds']
            if t>b and pl<=l+1 and pr>=r-1 and a<r and z>l and .22<(mid-b)/(t-b)<.8:matching.append(p)
        glyph=dict(mark,origin_known=known,origin=[x.value,y.value],fill_rgba=rgba)
        if qualified_link_underline(glyph,links,matching):classified.append(dict(glyph,matching_paths=matching))
        else:kept.append(mark)
    return kept,{'kind':'opaque_blue_pdf_link_underline_below_actual_baseline','native_text_changed':False,'source_lines_removed':False,'link_rectangles':links,'page_size':list(page.get_size()),'classified_characters':classified,'remaining_marked_characters':len(kept)}

def type3_glyphs(page):
 fonts=page.get('/Resources',{}).get('/Font',{});current=None;stack=[];out=[]
 # No page-local Type3 font can be selected by the existing scanner.
 if not any(font.get_object().get('/Subtype')=='/Type3' for font in fonts.values()):return []
 for args,op in ContentStream(page.get_contents(),page.pdf).operations:
  if op==b'q':stack.append(current)
  elif op==b'Q':current=stack.pop() if stack else None
  elif op==b'Tf':current=args[0]
  elif op in {b'Tj',b'TJ',b"'",b'"'} and current in fonts:
   font=fonts[current].get_object()
   if font.get('/Subtype')!='/Type3':continue
   differences=font.get('/Encoding',{}).get('/Differences',[]);mapping={};code=0
   for v in differences:
    if isinstance(v,int):code=v
    else:mapping[code]=str(v);code+=1
   strings=args[0] if op==b'TJ' else [args[-1]]
   for value in strings:
    if not isinstance(value,(str,bytes)):continue
    data=value.original_bytes if hasattr(value,'original_bytes') else value if isinstance(value,bytes) else value.encode('latin1')
    for code in data:
     name=mapping.get(code);program=font.get('/CharProcs',{}).get(name)
     if program is None:out.append({'code':code,'unknown':True});continue
     program=program.get_object().get_data();first=int(font.get('/FirstChar',0));widths=font.get('/Widths',[]);width=str(widths[code-first]) if 0<=code-first<len(widths) else None;info={'matrix':[float(x) for x in font.get('/FontMatrix',[])],'bbox':[float(x) for x in font.get('/FontBBox',[])],'width':width,'name':name,'code':code};sha=hashlib.sha256(json.dumps(info,sort_keys=True).encode()+program).hexdigest();out.append({'code':code,'name':name,'glyph_program_sha256':sha})
 return out

def norm(s):
    return ''.join(c for c in unicodedata.normalize('NFKC',s).replace('\u00ad','') if not c.isspace())

def source_hash(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def word_bounds(page,a):
    x1,x2,y1,y2=[float(a[k]) for k in ['xMin','xMax','yMin','yMax']]
    rot=page.get_rotation();w,h=page.get_size()
    # Poppler words use displayed top-left coordinates; PDFium text uses
    # unrotated PDF coordinates. Restrict nonzero crop origins conservatively.
    crop=page.get_cropbox()
    if abs(crop[0])+abs(crop[1])>.01:raise ValueError('Nonzero crop origin requires geometry qualification')
    if rot==90:return y1,x1,y2,x2
    if rot==180:return w-x2,y1,w-x1,y2
    if rot==270:return h-y2,w-x2,h-y1,w-x1
    return x1,h-y2,x2,h-y1

def horizontal_stroke_segments(obj):
    """Actual drawn intervals, or unknown for geometry we cannot prove.

    A path bounding box includes gaps between independent subpaths. Those gaps
    are not ink and cannot prove source text was crossed out.
    """
    matrix=obj.get_matrix().get();segments=[];last=None;first=None
    def point(segment):
        x=ctypes.c_float();y=ctypes.c_float()
        if not raw.FPDFPathSegment_GetPoint(segment,ctypes.byref(x),ctypes.byref(y)):
            raise ValueError('Missing path point')
        return (matrix[0]*x.value+matrix[2]*y.value+matrix[4],
                matrix[1]*x.value+matrix[3]*y.value+matrix[5])
    def line(a,b):
        if abs(a[1]-b[1])>.0001:raise ValueError('Not a horizontal line')
        segments.append((min(a[0],b[0]),(a[1]+b[1])/2,max(a[0],b[0])))
    try:
        for i in range(raw.FPDFPath_CountSegments(obj)):
            segment=raw.FPDFPath_GetPathSegment(obj,i);kind=raw.FPDFPathSegment_GetType(segment);current=point(segment)
            if kind==raw.FPDF_SEGMENT_MOVETO:first=current
            elif kind==raw.FPDF_SEGMENT_LINETO and last is not None:line(last,current)
            else:return None
            if raw.FPDFPathSegment_GetClose(segment):
                if first is None:return None
                line(current,first);current=first
            last=current
        return segments
    except (ValueError,TypeError,OSError):
        return None

def strike_evidence(page,tp):
    by_y=collections.defaultdict(list)
    for obj in page.get_objects():
        if obj.type!=raw.FPDF_PAGEOBJ_PATH:continue
        l,b,r,t=obj.get_bounds();fill=ctypes.c_int();stroke=ctypes.c_int();raw.FPDFPath_GetDrawMode(obj,ctypes.byref(fill),ctypes.byref(stroke))
        if 0<=t-b<3 and r-l>10 and (fill.value or stroke.value):
            intervals=horizontal_stroke_segments(obj) if stroke.value and not fill.value else None
            if intervals is None:intervals=[(l,(b+t)/2,r)]
            for a,mid,z in intervals:
                for key in range(int(mid)-2,int(mid)+3):by_y[key].append((a,mid,z,l,r))
    if not by_y:return []
    marked=[]
    for i in range(tp.count_chars()):
        u=raw.FPDFText_GetUnicode(tp,i)
        if not u or chr(u).isspace():continue
        l,b,r,t=tp.get_charbox(i);h=t-b
        if h<=2:continue
        for a,y,z,path_l,path_r in by_y.get(int((b+t)/2),[]):
            if path_l<=l+1 and path_r>=r-1 and a<r and z>l and .22<(y-b)/h<.8:
                marked.append({'character':chr(u),'char_index':i,'bbox':[l,b,r,t]});break
    return marked

def visible_strike_evidence(path, page_index, marked):
    """Suppress only strokes with zero rendered effect in the text region.

    Work on a separately opened in-memory document. Remove all candidate paths
    together so duplicated visible strokes cannot mask one another. No source
    bytes are written; any uncertainty preserves the original warning.
    """
    if not marked:return marked,{}
    import math
    doc=None;page=None;removed=[]
    try:
        doc=pdfium.PdfDocument(path);page=doc[page_index]
        if page.get_rotation()!=0 or any(abs(v)>.01 for v in page.get_cropbox()[:2]):return marked,{}
        width,height=page.get_size()
        if width*height*16>30000000:return marked,{}
        before={scale:page.render(scale=scale).to_pil().convert('RGB') for scale in (2,4)}
        for obj in list(page.get_objects()):
            if obj.type!=raw.FPDF_PAGEOBJ_PATH:continue
            l,b,r,t=obj.get_bounds();fill=ctypes.c_int();stroke=ctypes.c_int();raw.FPDFPath_GetDrawMode(obj,ctypes.byref(fill),ctypes.byref(stroke))
            if 0<=t-b<3 and r-l>10 and (fill.value or stroke.value):
                page.remove_obj(obj);removed.append(obj)
        if not removed:return marked,{}
        after={scale:page.render(scale=scale).to_pil().convert('RGB') for scale in (2,4)}
        if any(before[s].size!=after[s].size for s in before):return marked,{}
        retained=[];suppressed=[]
        for item in marked:
            l,b,r,t=item['bbox'];checks=[];equal=True
            for scale in (2,4):
                box=(max(0,math.floor((l-1)*scale)),max(0,math.floor((height-t-1)*scale)),min(before[scale].width,math.ceil((r+1)*scale)),min(before[scale].height,math.ceil((height-b+1)*scale)))
                a=before[scale].crop(box);z=after[scale].crop(box);pixels=a.tobytes()
                if a.size[0]<1 or a.size[1]<1 or pixels!=z.tobytes() or all(low==255 for low,high in a.getextrema()):equal=False
                checks.append({'scale':scale,'pixel_box':box,'before_sha256':hashlib.sha256(pixels).hexdigest(),'after_sha256':hashlib.sha256(z.tobytes()).hexdigest()})
            if equal:suppressed.append({**item,'pixel_comparisons':checks})
            else:retained.append(item)
        return retained,{'method':'all_candidate_paths_removed_in_memory; exact RGB equality with visible ink at two scales','removed_path_count':len(removed),'suppressed_characters':suppressed,'retained_character_count':len(retained)}
    except Exception:
        return marked,{}
    finally:
        for obj in removed:obj.close()
        if page is not None:page.close()
        if doc is not None:doc.close()

def layout_lines(words):
    rows=[]
    for word in sorted(words,key=lambda w:(w['yMin'],w['xMin'])):
        mid=(word['yMin']+word['yMax'])/2
        row=next((r for r in reversed(rows[-3:]) if abs(r['mid']-mid)<2.5),None)
        if row is None:row={'mid':mid,'words':[]};rows.append(row)
        row['words'].append(word)
    result=[]
    for row in rows:
        previous=0;line=''
        for word in sorted(row['words'],key=lambda w:w['xMin']):
            gap=word['xMin']-previous
            line+=(' '*max(1,min(80,round(gap/5))))+word['text'];previous=word['xMax']
        result.append(line.rstrip())
    return '\n'.join(result)

def asset_identity(image):
    image=image.convert('RGBA')
    return hashlib.sha256(str(image.size).encode()+image.tobytes()).hexdigest()

def spatial_text(chars):
    rows=[]
    for c,box in sorted(chars,key=lambda item:(-(item[1][1]+item[1][3])/2,item[1][0])):
        mid=(box[1]+box[3])/2
        if not rows or abs(rows[-1][0]-mid)>2.5:rows.append((mid,[]))
        rows[-1][1].append((c,box))
    return ''.join(c for mid,row in rows for c,box in sorted(row,key=lambda item:item[1][0]))

def validate_symbol_font_review(path,review):
    """Use a rendered-glyph review only for its exact source/font/encoding."""
    if review is None:return None
    if not isinstance(review,dict) or review.get('schema')!='argus.source-symbol-font-review.v1':raise ValueError('Invalid symbol-font review')
    if review.get('source_hash')!=source_hash(path) or review.get('source_path')!=str(Path(path).resolve()):raise ValueError('Symbol-font source binding changed')
    if review.get('reviewer_kind')!='codex_visual_font_glyph_review' or not review.get('reviewed_at'):raise ValueError('Missing glyph-review provenance')
    root=Path(review['_evidence_root']);evidence=review.get('render_evidence',[])
    if len(evidence)<2:raise ValueError('Two glyph renderings required')
    for e in evidence:
        name=e['file'];p=root/name
        if Path(name).name!=name or p.is_symlink() or source_hash(p)!=e['sha256']:raise ValueError('Symbol render evidence changed')
    mapping=review.get('mapping',{});codes={int(k) for k in mapping}
    if len(codes)!=len(mapping) or not codes or any(not 1<=k<=255 for k in codes):raise ValueError('Invalid reviewed byte codes')
    for v in mapping.values():
        if not isinstance(v,dict) or not isinstance(v.get('text'),str) or len(v['text'])!=1 or not v['text'].isprintable() or not v.get('glyph_name'):raise ValueError('Incomplete semantic glyph review')
    reader=PdfReader(path);pages={}
    for index,page in enumerate(reader.pages):
        names=[];basename_fonts=[]
        for name,ref in page.get('/Resources',{}).get('/Font',{}).items():
            font=ref.get_object()
            if str(font.get('/BaseFont')).lstrip('/').split('+')[-1]==review['font_name'].lstrip('/').split('+')[-1]:basename_fonts.append(str(name))
            if str(font.get('/BaseFont'))!=review['font_name']:continue
            if font.get('/Subtype')!='/Type1' or font.get('/ToUnicode'):raise ValueError('Unexpected font type/Unicode table')
            fd=font['/FontDescriptor'].get_object();keys=[k for k in ['/FontFile','/FontFile2','/FontFile3'] if k in fd]
            if len(keys)!=1 or hashlib.sha256(fd[keys[0]].get_object().get_data()).hexdigest()!=review['font_program_sha256']:raise ValueError('Reviewed embedded font changed')
            encoding=font['/Encoding'].get_object();actual={};code=None
            for value in encoding['/Differences']:
                if isinstance(value,int):code=value
                else:actual[code]=str(value);code+=1
            if {int(k):v['glyph_name'] for k,v in mapping.items()}!=actual:raise ValueError('Reviewed encoding changed')
            names.append(str(name))
        if not names:continue
        if len(names)!=1:raise ValueError('Ambiguous symbol font resources')
        if basename_fonts!=names:raise ValueError('Ambiguous PDFium symbol font basename')
        current=None;stack=[];expected=collections.Counter()
        for args,op in ContentStream(page.get_contents(),reader).operations:
            if op==b'q':stack.append(current)
            elif op==b'Q':current=stack.pop() if stack else None
            elif op==b'Tf':current=str(args[0])
            elif op in (b'Tj',b'TJ',b"'",b'"') and current==names[0]:
                values=args[0] if op==b'TJ' else [args[-1]]
                for value in values:
                    if isinstance(value,(str,bytes)):
                        data=value.original_bytes if hasattr(value,'original_bytes') else value.encode('latin1') if isinstance(value,str) else value
                        if any(code not in codes for code in data):raise ValueError('Unreviewed symbol byte')
                        expected.update(data)
        if expected:pages[index]=dict(expected)
    if sorted(i+1 for i in pages)!=review['physical_pages']:raise ValueError('Reviewed symbol physical scope changed')
    return {'review':review,'mapping':{int(k):v['text'] for k,v in mapping.items()},'pages':pages}

def reviewed_symbol_glyphs(tp,policy,index):
    if policy is None or index not in policy['pages']:return {}
    mapped={};counter=collections.Counter();wanted=policy['review']['font_name']
    for ci in range(tp.count_chars()):
        code=raw.FPDFText_GetUnicode(tp,ci)
        if code not in policy['mapping'] or raw.FPDFText_IsGenerated(tp,ci)==1:continue
        buffer=ctypes.create_string_buffer(256);flags=ctypes.c_int();size=raw.FPDFText_GetFontInfo(tp,ci,buffer,len(buffer),ctypes.byref(flags))
        if not 0<size<=len(buffer) or buffer.value.decode('utf-8','strict') not in (wanted.lstrip('/'),wanted.lstrip('/').split('+')[-1]):continue
        box=tp.get_charbox(ci)
        if not box[2]>box[0] or not box[3]>box[1]:raise ValueError('Reviewed glyph lacks visible geometry')
        x=ctypes.c_double();y=ctypes.c_double()
        if not raw.FPDFText_GetCharOrigin(tp,ci,ctypes.byref(x),ctypes.byref(y)):raise ValueError('Symbol source origin unavailable')
        mapped[ci]={'source_char_index':ci,'original_pdf_byte':code,'text':policy['mapping'][code],'bbox':list(box),'origin':[x.value,y.value],'font_program_sha256':policy['review']['font_program_sha256']};counter[code]+=1
    if dict(counter)!=policy['pages'][index]:raise ValueError('Actual independent glyphs do not conserve encoded source bytes')
    return mapped

def decode_reviewed_symbol_blocks(html,path,policy):
    if policy is None:return {}
    specs={x.attrib['id']:x.attrib.get('family') for x in html.iter('fontspec')};doc=pdfium.PdfDocument(path);proof={}
    for source in html.findall('page'):
        index=int(source.attrib['number'])-1
        if index not in policy['pages']:continue
        page=doc[index];tp=page.get_textpage();glyphs=reviewed_symbol_glyphs(tp,policy,index);used=set();records=[]
        for block in source.findall('text'):
            if specs.get(block.attrib.get('font'))!=policy['review']['font_name'].lstrip('/'):continue
            a=dict(block.attrib);l=float(a['left']);r=l+float(a['width']);t=page.get_size()[1]-float(a['top']);b=t-float(a['height'])
            candidates=[(ci,g) for ci,g in glyphs.items() if ci not in used and l-.15<=g['origin'][0]<=r+.15 and b-.15<=g['origin'][1]<=t+.15]
            if len(candidates)!=1:raise ValueError('Poppler symbol box is not uniquely bound to an encoded source glyph')
            ci,g=candidates[0];used.add(ci);before=''.join(block.itertext());record=dict(g,poppler_before_codepoints=[ord(c) for c in before],poppler_bbox=dict(a));block.clear();block.attrib.update(a);block.text=g['text'];block.attrib['source_symbol_review']=json.dumps(record,sort_keys=True);records.append(record)
        if used!=set(glyphs):raise ValueError('Symbol reconstruction omitted or duplicated source glyphs')
        proof[index]=records;tp.close();page.close()
    doc.close();return proof


def geometry_document(path,exporter,symbol_policy=None):
    if exporter=='html':
        r=subprocess.run(['/opt/homebrew/bin/pdftohtml','-q','-enc','UTF-8','-xml','-stdout','-i','-noroundcoord','-zoom','1',str(path)],capture_output=True,timeout=180,check=True)
        # Link targets are not visible text and are not consumed by this exporter.
        # Poppler can emit malformed/UTF-16 targets that invalidate otherwise
        # intact XML. Remove only anchor wrappers, preserving their text.
        data=re.sub(br'<a(?=\s|>)[^<]*?(?:>|(?=<))',b'',r.stdout)
        data=data.replace(b'</a>',b'')
        xml_text=data.decode('utf-8')
        xml=re.sub('[\x00-\x08\x0b\x0c\x0e-\x1f]','\ufffd',xml_text);html=ET.fromstring(xml);decode_reviewed_symbol_blocks(html,path,symbol_policy);tree=ET.Element('{argus}document')
        for source in html.findall('page'):
            page=ET.SubElement(tree,'{argus}page')
            for block in source.findall('text'):
                text=''.join(block.itertext())
                if not text.strip():continue
                a=block.attrib;left=float(a['left']);top=float(a['top']);line=ET.SubElement(page,'{argus}line');word=ET.SubElement(line,'{argus}word',{'xMin':str(left),'xMax':str(left+float(a['width'])),'yMin':str(top),'yMax':str(top+float(a['height']))});word.text=text
                if 'source_symbol_review' in a:word.attrib['source_symbol_review']=a['source_symbol_review']
        return tree
    if exporter!='bbox':raise ValueError('Unsupported native geometry exporter')
    r=subprocess.run(['/opt/homebrew/bin/pdftotext','-bbox-layout',str(path),'-'],capture_output=True,text=True,timeout=180,check=True)
    return ET.fromstring(re.sub('[\x00-\x08\x0b\x0c\x0e-\x1f]','\ufffd',r.stdout))

def reviewed_image_placements(original, image_objects, reviews):
    """Bind every reviewed image draw to its independent PDFium placement.

    Resource order is not draw order. Unknown images, forms, ambiguous matrices,
    or unaccounted draws retain the raster exception for the complete page.
    """
    if not reviews or not image_objects:return []
    matrix=(1.,0.,0.,1.,0.,0.);stack=[];draws=[]
    resources=original.get('/Resources',{}).get('/XObject',{})
    def compose(a,m):
        return (a[0]*m[0]+a[2]*m[1],a[1]*m[0]+a[3]*m[1],
                a[0]*m[2]+a[2]*m[3],a[1]*m[2]+a[3]*m[3],
                a[0]*m[4]+a[2]*m[5]+a[4],a[1]*m[4]+a[3]*m[5]+a[5])
    try:
        for args,op in ContentStream(original.get_contents(),original.pdf).operations:
            if op==b'q':stack.append(matrix)
            elif op==b'Q':
                if not stack:return []
                matrix=stack.pop()
            elif op==b'cm':matrix=compose(matrix,tuple(float(v) for v in args))
            elif op==b'Do':
                name=args[0];obj=resources[name].get_object()
                if obj.get('/Subtype')!='/Image':return []
                identity=asset_identity(original.images[name].image)
                if identity not in reviews:return []
                draws.append((matrix,identity))
        if stack or len(draws)!=len(image_objects):return []
        available=list(image_objects);approved=[]
        for matrix,identity in draws:
            matches=[obj for obj in available if all(abs(a-b)<.001 for a,b in zip(matrix,obj.get_matrix().get()))]
            if len(matches)!=1:return []
            obj=matches[0];available.remove(obj)
            approved.append({'identity':identity,'text':reviews[identity]['text'],'bounds':obj.get_bounds()})
        return approved if not available else []
    except (ValueError,TypeError,OSError,KeyError,IndexError):
        return []

def source_bounds_to_display(page, bounds):
    l,b,r,t=bounds;w,h=page.get_size();rotation=page.get_rotation()
    if rotation==90:return b,l,t,r
    if rotation==180:return w-r,b,w-l,t
    if rotation==270:return w-t,h-r,w-b,h-l
    return l,h-t,r,h-b

def shaded_source_regions(page, words):
    """Literal visible text on exact opaque gray rectangles; no default inference."""
    import math
    regions=[];image=None
    for obj in page.get_objects():
        if obj.type!=raw.FPDF_PAGEOBJ_PATH:continue
        fill=ctypes.c_int();stroke=ctypes.c_int();raw.FPDFPath_GetDrawMode(obj,ctypes.byref(fill),ctypes.byref(stroke))
        if not fill.value or stroke.value:continue
        rgba=[ctypes.c_uint() for _ in range(4)]
        if not raw.FPDFPageObj_GetFillColor(obj,*[ctypes.byref(v) for v in rgba]):continue
        red,green,blue,alpha=[v.value for v in rgba]
        if alpha!=255 or not (8<=red<=247 and red==green==blue):continue
        l,b,r,t=obj.get_bounds();points=[];matrix=obj.get_matrix().get();closed=False
        if not (0<(r-l)*(t-b)<page.get_size()[0]*page.get_size()[1]*.1):continue
        for i in range(raw.FPDFPath_CountSegments(obj)):
            segment=raw.FPDFPath_GetPathSegment(obj,i);kind=raw.FPDFPathSegment_GetType(segment)
            if kind not in (raw.FPDF_SEGMENT_MOVETO,raw.FPDF_SEGMENT_LINETO):break
            x=ctypes.c_float();y=ctypes.c_float()
            if not raw.FPDFPathSegment_GetPoint(segment,ctypes.byref(x),ctypes.byref(y)):break
            points.append((matrix[0]*x.value+matrix[2]*y.value+matrix[4],matrix[1]*x.value+matrix[3]*y.value+matrix[5]));closed=bool(raw.FPDFPathSegment_GetClose(segment))
        else:
            if len(points)==5 and points[-1]==points[0]:points.pop();closed=True
            corners=[(l,b),(l,t),(r,b),(r,t)]
            if len(points)!=4 or not closed or not all(any(abs(x-a)<.01 and abs(y-z)<.01 for x,y in points) for a,z in corners):continue
            covered=[]
            for word in words:
                if not any(c.isalnum() for c in word['text']):continue
                x1,y1,x2,y2=word_bounds(page,word)
                if not (l-.15<=x1 and x2<=r+.15 and b-.15<=y1 and y2<=t+.15):continue
                if image is None:image=page.render(scale=2).to_pil().convert('RGB')
                box=(max(0,math.floor(word['xMin']*2)),max(0,math.floor(word['yMin']*2)),min(image.width,math.ceil(word['xMax']*2)),min(image.height,math.ceil(word['yMax']*2)))
                patch=image.crop(box)
                if patch.width and patch.height and min(low for low,high in patch.getextrema())<red-24:covered.append(word['text'])
            if covered:regions.append({'bounds':source_bounds_to_display(page,(l,b,r,t)),'gray_rgb':red,'text':'Gray-shaded source region contains: '+' '.join(covered)})
    return regions

def unique_word_glyph_assignment(page, words, chars):
    """Complete one-to-one independent glyph cover; ambiguity never repairs boxes."""
    if page.get_rotation()!=0:return None
    glyphs=[(c,box) for value,box in chars for c in norm(value)]
    if not glyphs or len(glyphs)>12000:return None
    targets=[norm(w['text']) for w in words]
    if sum(map(len,targets))!=len(glyphs):return None
    whole=''.join(c for c,box in glyphs);choices={};global_words=0
    def occurrences(ids,target):
        value=''.join(glyphs[i][0] for i in ids);found=[];offset=0
        while True:
            start=value.find(target,offset)
            if start<0:break
            found.append(tuple(ids[start:start+len(target)]));offset=start+1
            if len(found)>256:return []
        return found
    def coherent(ids):
        boxes=[glyphs[i][1] for i in ids];height=max(z[3]-z[1] for z in boxes)
        if height<=0:return False
        centers=[(z[1]+z[3])/2 for z in boxes]
        return (max(centers)-min(centers)<=height*.6 and all(-.15<=boxes[k+1][0]-boxes[k][0] and boxes[k+1][0]-boxes[k][2]<=height*2 for k in range(len(boxes)-1)))
    for wi,(word,target) in enumerate(zip(words,targets)):
        if not target:choices[wi]=[()];continue
        try:l,b,r,t=word_bounds(page,word)
        except (ValueError,TypeError):return None
        local=[i for i,(c,box) in enumerate(glyphs) if l-.15<=(box[0]+box[2])/2<=r+.15 and b-.15<=(box[1]+box[3])/2<=t+.15]
        matches=occurrences(local,target)
        if not matches and len(target)<=32 and not any(c.isspace() for c in word['text']):
            matches=[ids for ids in occurrences(range(len(glyphs)),target) if coherent(ids)];global_words+=1
        if not matches:return None
        choices[wi]=list(dict.fromkeys(matches))
    assigned={};used=set()
    while choices:
        progress=False
        for wi in list(choices):
            available=[ids for ids in choices[wi] if not used.intersection(ids)]
            if not available:return None
            choices[wi]=available
            if len(available)==1:
                assigned[wi]=available[0];used.update(available[0]);del choices[wi];progress=True
        if not progress:return None
    if used!=set(range(len(glyphs))):return None
    height=page.get_size()[1];updates=[];trace=[]
    for wi,word in enumerate(words):
        ids=assigned[wi]
        if not ids:updates.append({});continue
        boxes=[glyphs[i][1] for i in ids];updates.append(dict(xMin=min(z[0] for z in boxes),xMax=max(z[2] for z in boxes),yMin=height-max(z[3] for z in boxes),yMax=height-min(z[1] for z in boxes)));trace.append([word['text'],list(ids)])
    return updates,{'kind':'complete_unique_independent_glyph_cover','glyph_count':len(glyphs),'word_count':len(words),'global_sequence_word_candidates':global_words,'assignment_sha256':hashlib.sha256(json.dumps(trace,ensure_ascii=False).encode()).hexdigest()}

def source_scoped_glyph_reviews(reviews, source_identity):
    """New semantic glyph reviews can be limited to exact qualified source bytes."""
    approved={}
    for identity,review in reviews.items():
        scope=review.get('allowed_source_hashes')
        if scope is not None:
            if (not isinstance(scope,list) or not scope
                    or any(not isinstance(h,str) or not re.fullmatch(r'[0-9a-f]{64}',h) for h in scope) or len(scope)!=len(set(scope))):
                raise ValueError('Glyph evidence source scope is invalid')
            if source_identity not in scope:continue
        if review.get('review_mode')=='source_identity_type3':validate_identity_type3_evidence(review)
        approved[identity]=review
    return approved

def repair_zero_width_vertical_words(page, tp, words, chars, char_indices, mismatches, allow_short=False):
    """Repair only independently unique vertical spans anchored to collapsed boxes.

    Character content stays unchanged. Rotation, glyph coverage, source anchor,
    span order and exclusive ownership must all agree; uncertainty stays flagged.
    """
    import math
    empty=({},mismatches,{})
    if page.get_rotation()!=0 or any(abs(v)>.01 for v in page.get_cropbox()[:2]):return empty
    glyphs=[(c,box,ci) for (value,box),ci in zip(chars,char_indices,strict=True) for c in norm(value)]
    if not glyphs or len(glyphs)>12000:return empty
    if collections.Counter(''.join(g[0] for g in glyphs))!=collections.Counter(norm(''.join(w['text'] for w in words))):return empty
    sequence=''.join(g[0] for g in glyphs);angles={};bad={};height=page.get_size()[1]
    for mi,m in enumerate(mismatches):
        a=m.get('bbox',{})
        try:
            values=[float(a[k]) for k in ['xMin','xMax','yMin','yMax']]
            if not all(math.isfinite(v) for v in values):continue
            found=[i for i,w in enumerate(words) if w['text']==m.get('native') and all(abs(w[k]-float(a[k]))<.0001 for k in ['xMin','xMax','yMin','yMax'])]
            if len(found)==1:bad[mi]=found[0]
        except (KeyError,ValueError,TypeError):continue
    protected=set()
    for wi,word in enumerate(words):
        if wi in bad.values():continue
        try:l,b,r,t=word_bounds(page,word)
        except (KeyError,ValueError,TypeError):return empty
        protected.update(i for i,(_,box,_) in enumerate(glyphs) if l-.15<=(box[0]+box[2])/2<=r+.15 and b-.15<=(box[1]+box[3])/2<=t+.15)
    updates={};remaining=[];used=set();trace=[]
    for mi,m in enumerate(mismatches):
        wi=bad.get(mi);target=norm(m.get('native',''));a=m.get('bbox',{})
        if wi is None or not (1 if allow_short is True else 3)<=len(target)<=128 or abs(words[wi]['xMax']-words[wi]['xMin'])>.000001:
            remaining.append(m);continue
        l,b,r,t=word_bounds(page,a);anchor_height=t-b
        if not 2<=anchor_height<=72:remaining.append(m);continue
        matches=[];offset=0;attempts=0
        while True:
            start=sequence.find(target,offset)
            if start<0:break
            offset=start+1;attempts+=1
            if attempts>256:matches=[];break
            ids=tuple(range(start,start+len(target)))
            if protected.intersection(ids) or used.intersection(ids):continue
            span=[glyphs[i] for i in ids];boxes=[g[1] for g in span]
            if not all(all(math.isfinite(v) for v in z) and z[2]>z[0] and z[3]>z[1] for z in boxes):continue
            rotation=[]
            for _,_,ci in span:
                if ci not in angles:angles[ci]=float(raw.FPDFText_GetCharAngle(tp,ci))
                rotation.append(angles[ci])
            if not all(math.isfinite(v) and abs(math.cos(v))<.0001 and abs(math.sin(v)-math.sin(rotation[0]))<.0001 for v in rotation):continue
            xs=[(z[0]+z[2])/2 for z in boxes];ys=[(z[1]+z[3])/2 for z in boxes];width=max(z[2]-z[0] for z in boxes);direction=-math.sin(rotation[0])
            if max(xs)-min(xs)>width*.7+.15 or not b-.5<=ys[0]<=t+.5:continue
            if not all(-.15<=direction*(ys[i+1]-ys[i])<=width*3 for i in range(len(ys)-1)):continue
            left=min(z[0] for z in boxes);right=max(z[2] for z in boxes)
            if not left-.5<=l<=right+.5 or not anchor_height*.1<=right-left<=anchor_height*1.6:continue
            update=dict(xMin=left,xMax=right,yMin=height-max(z[3] for z in boxes),yMax=height-min(z[1] for z in boxes))
            matches.append((ids,update,rotation[0]))
        if len(matches)!=1:remaining.append(m);continue
        ids,update,angle=matches[0];used.update(ids);updates[wi]=update;trace.append({'word':words[wi]['text'],'word_index':wi,'source_char_indices':[glyphs[i][2] for i in ids],'angle':angle,'original_bbox':dict(a),'repaired_bbox':update})
    evidence={'kind':'unique_anchored_vertical_glyph_span','words':len(updates),'trace':trace,'trace_sha256':hashlib.sha256(json.dumps(trace,sort_keys=True).encode()).hexdigest()} if updates else {}
    return updates,remaining,evidence


def qualify_oblique_origins(origins, angles, anchor):
    import math
    if not origins or len(origins)!=len(angles) or len(anchor)!=4:return False
    if not all(len(o)==2 and all(math.isfinite(v) for v in o) for o in origins):return False
    if not all(math.isfinite(v) for v in angles+list(anchor)):return False
    a=angles[0]
    if not .1<abs(math.sin(a))<.99 or not all(abs(math.sin(v-a))<.0001 and math.cos(v-a)>.9999 for v in angles):return False
    l,b,r,t=anchor
    if not 0<r-l<=512 or not 2<=t-b<=72:return False
    x,y=origins[0]
    if not l-.02<=x<=r+.02 or not b-.02<=y<=t+.02:return False
    dx,dy=math.cos(a),-math.sin(a)
    for (x1,y1),(x2,y2) in zip(origins,origins[1:]):
        along=(x2-x1)*dx+(y2-y1)*dy;across=-(x2-x1)*dy+(y2-y1)*dx
        if not -.01<=along<=36 or abs(across)>.02:return False
    return True

def repair_oblique_words(page,tp,words,chars,char_indices,mismatches):
    import math
    empty=({},mismatches,{})
    if page.get_rotation()!=0 or any(abs(v)>.01 for v in page.get_cropbox()[:2]):return empty
    glyphs=[(c,box,ci) for (value,box),ci in zip(chars,char_indices,strict=True) for c in norm(value)]
    if not glyphs or len(glyphs)>12000 or collections.Counter(''.join(g[0] for g in glyphs))!=collections.Counter(norm(''.join(w['text'] for w in words))):return empty
    sequence=''.join(g[0] for g in glyphs);bad={};height=page.get_size()[1]
    for mi,m in enumerate(mismatches):
        a=m.get('bbox',{})
        try:
            values=[float(a[k]) for k in ['xMin','xMax','yMin','yMax']]
            if not all(math.isfinite(v) for v in values):continue
            found=[i for i,w in enumerate(words) if w['text']==m.get('native') and all(abs(w[k]-float(a[k]))<.0001 for k in ['xMin','xMax','yMin','yMax'])]
            if len(found)==1:bad[mi]=found[0]
        except (KeyError,ValueError,TypeError):continue
    protected=set()
    for wi,w in enumerate(words):
        if wi in bad.values():continue
        try:l,b,r,t=word_bounds(page,w)
        except (KeyError,ValueError,TypeError):return empty
        protected.update(i for i,(_,box,_) in enumerate(glyphs) if l-.15<=(box[0]+box[2])/2<=r+.15 and b-.15<=(box[1]+box[3])/2<=t+.15)
    updates={};remaining=[];used=set();trace=[];origin_cache={};angle_cache={}
    for mi,m in enumerate(mismatches):
        wi=bad.get(mi);target=norm(m.get('native',''))
        if wi is None or not 1<=len(target)<=128:remaining.append(m);continue
        anchor=word_bounds(page,m['bbox']);matches=[];offset=0;attempts=0
        while True:
            start=sequence.find(target,offset)
            if start<0:break
            offset=start+1;attempts+=1
            if attempts>256:matches=[];break
            ids=tuple(range(start,start+len(target)))
            if protected.intersection(ids) or used.intersection(ids):continue
            span=[glyphs[i] for i in ids];boxes=[v[1] for v in span]
            if not all(all(math.isfinite(v) for v in z) and z[2]>z[0] and z[3]>z[1] for z in boxes):continue
            for _,_,ci in span:
                if ci not in origin_cache:
                    x=ctypes.c_double();y=ctypes.c_double();ok=raw.FPDFText_GetCharOrigin(tp,ci,ctypes.byref(x),ctypes.byref(y));origin_cache[ci]=[x.value,y.value] if ok else None
                if ci not in angle_cache:angle_cache[ci]=float(raw.FPDFText_GetCharAngle(tp,ci))
            origins=[origin_cache[ci] for _,_,ci in span];angles=[angle_cache[ci] for _,_,ci in span]
            if any(o is None for o in origins) or not qualify_oblique_origins(origins,angles,anchor):continue
            update=dict(xMin=min(z[0] for z in boxes),xMax=max(z[2] for z in boxes),yMin=height-max(z[3] for z in boxes),yMax=height-min(z[1] for z in boxes));matches.append((ids,update,origins,angles))
        if len(matches)!=1:remaining.append(m);continue
        ids,update,origins,angles=matches[0];used.update(ids);updates[wi]=update;trace.append({'word':words[wi]['text'],'word_index':wi,'source_char_indices':[glyphs[i][2] for i in ids],'origins':origins,'angles':angles,'original_bbox':dict(m['bbox']),'repaired_bbox':update})
    return updates,remaining,({'kind':'unique_source_origin_oblique_run','words':len(updates),'trace':trace,'trace_sha256':hashlib.sha256(json.dumps(trace,sort_keys=True).encode()).hexdigest()} if updates else {})

def _extract_checked_before_cmap(path,profiles=None,asset_reviews=None,glyph_reviews=None,exporter='bbox',unique_glyph_assignment=False,vertical_glyph_assignment=False,link_underline_assignment=False,short_vertical_glyph_assignment=False,oblique_glyph_assignment=False,symbol_font_review=None,source_image_review=None,_native_text_path=None):

    started=time.monotonic();h=source_hash(path)
    glyph_reviews=source_scoped_glyph_reviews(glyph_reviews or {},h)
    asset_reviews=source_scoped_raster_reviews(asset_reviews or {},h)
    symbol_policy=validate_symbol_font_review(path,symbol_font_review)
    image_policy=validate_source_image_review(path,source_image_review)
    text_path=_native_text_path or path
    tree=geometry_document(text_path,exporter,symbol_policy=symbol_policy);xml_pages=[x for x in tree.iter() if x.tag.endswith('}page')];doc=pdfium.PdfDocument(text_path)
    if len(xml_pages)!=len(doc):raise ValueError('Independent engines disagree on physical page count')
    reader=PdfReader(path)
    pages=[];warnings=[]
    for index,xp in enumerate(xml_pages):
        page=doc[index];tp=page.get_textpage();words=[];word_map={};problems=[];mismatches=[]
        chars=[];loose_chars=[];char_indices=[];seen_chars=set();overprint_count=0
        symbol_glyphs=reviewed_symbol_glyphs(tp,symbol_policy,index)
        for ci in range(tp.count_chars()):
            u=raw.FPDFText_GetUnicode(tp,ci)
            if not u:continue
            c=symbol_glyphs[ci]['text'] if ci in symbol_glyphs else '-' if raw.FPDFText_IsHyphen(tp,ci)==1 else chr(u)
            box=tp.get_charbox(ci);loose=tp.get_charbox(ci,loose=True);key=(c,tuple(round(v,3) for v in box))
            if key in seen_chars and not c.isspace():overprint_count+=1;continue
            seen_chars.add(key);chars.append((c,box));char_indices.append(ci);loose_chars.append((c,loose))
        profile=profiles[index] if profiles else {}
        original=reader.pages[index]
        image_objects=[obj for obj in page.get_objects() if obj.type==raw.FPDF_PAGEOBJ_IMAGE]
        approved_assets=[]
        if image_objects:
            if image_policy is not None:
                approved_assets=qualified_source_image_placements(original,image_objects,image_policy.get(index,[]),asset_reviews,h)
            elif asset_reviews and len(image_objects)==1:
                try:
                    embedded=list(original.images)
                    if len(embedded)==1:
                        identity=asset_identity(embedded[0].image)
                        if identity in asset_reviews:
                            approved_assets.append({'identity':identity,'text':asset_reviews[identity]['text'],'bounds':image_objects[0].get_bounds()})
                except (ValueError,TypeError,OSError,KeyError):pass
            elif len(image_objects)>1:
                approved_assets=reviewed_image_placements(original,image_objects,asset_reviews)
            if not approved_assets:problems.append('Embedded raster content requires selective OCR comparison')
        for annotation in original.get('/Annots',[]):
            if annotation.get_object().get('/Subtype') not in {'/Link'}:problems.append('Source annotation requires qualified preservation')
        if profile.get('reason') in {'raster_engineering_content','raster_dominant_page'}:problems.append('Raster engineering content requires selective OCR comparison')
        for word in xp.iter():
            if not word.tag.endswith('}word'):continue
            text=''.join(word.itertext());a=word.attrib;w={k:float(a[k]) for k in ['xMin','xMax','yMin','yMax']};w['text']=text
            if a.get('source_symbol_review'):w['source_symbol_review']=json.loads(a['source_symbol_review'])
            words.append(w);word_map[id(word)]=w
            try:
                l,b,rr,t=word_bounds(page,a)
                got=''.join(c for c,(cl,cb,cr,ct) in chars if l-.15<=(cl+cr)/2<=rr+.15 and b-.15<=(cb+ct)/2<=t+.15)
                if norm(text)!=norm(got):
                    alternate=''.join(c for c,(cl,cb,cr,ct) in loose_chars if l-.15<=(cl+cr)/2<=rr+.15 and b-.15<=(cb+ct)/2<=t+.15)
                    if norm(text)==norm(alternate):got=alternate
                    elif exporter=='html':
                        for candidates in [chars,loose_chars]:
                            region=[(c,box) for c,box in candidates if l-.15<=(box[0]+box[2])/2<=rr+.15 and b-.15<=(box[1]+box[3])/2<=t+.15]
                            ordered=spatial_text(region)
                            if norm(text)==norm(ordered):got=ordered;break
                if norm(text)!=norm(got):mismatches.append({'native':text,'independent_region':got,'bbox':a})
            except Exception as exc:mismatches.append({'native':text,'error':str(exc)})
        whole=''.join(c for c,box in chars);native=''.join(w['text'] for w in words)
        conservation=collections.Counter(norm(whole))==collections.Counter(norm(native))
        sequence_equal=norm(whole)==norm(native)
        geometry_repairs=0
        if mismatches and sequence_equal and page.get_rotation()==0:
            # Full independent character sequence equality proves each word's
            # glyphs; use PDFium glyph bounds to repair Poppler font boxes.
            glyphs=[(c,box) for c,box in chars for c in norm(c)]
            cursor=0;height=page.get_size()[1]
            for word in words:
                length=len(norm(word['text']));segment=glyphs[cursor:cursor+length];cursor+=length
                if segment:
                    boxes=[box for c,box in segment];word.update(xMin=min(b[0] for b in boxes),xMax=max(b[2] for b in boxes),yMin=height-max(b[3] for b in boxes),yMax=height-min(b[1] for b in boxes))
            geometry_repairs=len(mismatches);mismatches=[]
        if mismatches and conservation and page.get_rotation()==0:
            unresolved=[];height=page.get_size()[1]
            for mismatch in mismatches:
                a=mismatch.get('bbox',{});target=norm(mismatch.get('native',''))
                if not a or float(a['yMax'])-float(a['yMin'])<height*.15:
                    unresolved.append(mismatch);continue
                l,b,rr,t=word_bounds(page,a)
                candidates=[(c,box) for c,box in chars if norm(c) and l-.15<=(box[0]+box[2])/2<=rr+.15 and b-.15<=(box[1]+box[3])/2<=t+.15]
                matches=[candidates[k:k+len(target)] for k in range(len(candidates)-len(target)+1) if norm(''.join(c for c,box in candidates[k:k+len(target)]))==target]
                if len(matches)!=1:
                    unresolved.append(mismatch);continue
                boxes=[box for c,box in matches[0]]
                word=next(w for w in words if w['text']==mismatch['native'] and all(abs(w[k]-float(a[k]))<.001 for k in ['xMin','xMax','yMin','yMax']))
                word.update(xMin=min(z[0] for z in boxes),xMax=max(z[2] for z in boxes),yMin=height-max(z[3] for z in boxes),yMax=height-min(z[1] for z in boxes));geometry_repairs+=1
            mismatches=unresolved
        vertical_evidence={}
        if mismatches and conservation and unique_glyph_assignment and vertical_glyph_assignment is True:
            updates,mismatches,vertical_evidence=repair_zero_width_vertical_words(page,tp,words,chars,char_indices,mismatches,allow_short=short_vertical_glyph_assignment)
            for wi,update in updates.items():words[wi].update(update)
            geometry_repairs+=len(updates)
        oblique_evidence={}
        if mismatches and conservation and unique_glyph_assignment and oblique_glyph_assignment is True:
            updates,mismatches,oblique_evidence=repair_oblique_words(page,tp,words,chars,char_indices,mismatches)
            for wi,update in updates.items():words[wi].update(update)
            geometry_repairs+=len(updates)
        assignment_evidence={}
        if mismatches and conservation and unique_glyph_assignment:
            assignment=unique_word_glyph_assignment(page,words,chars)
            if assignment is not None:
                updates,assignment_evidence=assignment
                for word,update in zip(words,updates):word.update(update)
                geometry_repairs+=len(mismatches);mismatches=[]
        rotation=page.get_rotation()
        rotation_geometry_verified=bool(rotation in (90,180,270) and not any(abs(v)>.01 for v in page.get_cropbox()[:2]) and conservation and not mismatches)
        if rotation and not rotation_geometry_verified:problems.append('Rotated source geometry requires qualified preservation')
        if not conservation:problems.append('Native glyph conservation differs between independent engines')
        if mismatches:problems.append(f'Independent word-box disagreement in {len(mismatches)} regions')
        if '\ufffd' in native or re.search(r'\(cid:\d+\)',native):problems.append('Unmapped or replacement font characters')
        reviewed_glyphs=[]
        glyphs_used=type3_glyphs(original)
        for glyph in glyphs_used:
            identity=glyph.get('glyph_program_sha256');review=(glyph_reviews or {}).get(identity)
            matches=[w for w in words if w['text'].strip()==chr(glyph['code'])]
            if identity_type3_reviewed(glyph,review,h):reviewed_glyphs.append(identity)
            elif review and len(matches)==1 and sum(g.get('code')==glyph['code'] for g in glyphs_used)==1:
                matches[0]['source_glyph']=matches[0]['text'];matches[0]['text']=review['text'];matches[0]['glyph_program_sha256']=identity;reviewed_glyphs.append(identity)
            else:problems.append('Custom Type3 glyph needs source-bound semantic mapping')
        strikes=strike_evidence(page,tp)
        strikes,stroke_visibility=visible_strike_evidence(path,index,strikes)
        link_style={}
        if link_underline_assignment is True:strikes,link_style=classify_link_underlines(original,page,tp,strikes)
        if strikes:problems.append('Source strike-through/revision markings require qualified preservation')
        blank=False
        if not native.strip() and not whole.strip():
            image=page.render(scale=1).to_pil().convert('RGB');blank=all(low==255 and high==255 for low,high in image.getextrema())
            if not blank:problems.append('Rendered nontext content has no recoverable native text')
        text='\n'.join(layout_lines([word_map[id(w)] for w in line if w.tag.endswith('}word')]) for line in xp.iter() if line.tag.endswith('}line'))
        items=[{'text':w['text'],'pdf_page':index+1,'bbox':{'l':w['xMin'],'t':w['yMin'],'r':w['xMax'],'b':w['yMax'],'coord_origin':'TOPLEFT'},'label':'native_text_block' if exporter=='html' else 'native_word','content_layer':'source',**({'source_symbol_review':w['source_symbol_review']} if 'source_symbol_review' in w else {}),**({'source_glyph':w['source_glyph'],'glyph_program_sha256':w['glyph_program_sha256']} if 'source_glyph' in w else {})} for w in words]
        for asset in approved_assets:
            l,b,r,t=asset['bounds'];height=page.get_size()[1]
            text+='\nEmbedded source image: '+asset['text']
            items.append({'text':asset['text'],'pdf_page':index+1,'bbox':{'l':l,'b':height-b,'r':r,'t':height-t,'coord_origin':'TOPLEFT'},'label':'codex_visual_asset_transcription','content_layer':'source','asset_pixel_sha256':asset['identity']})
        shaded_regions=shaded_source_regions(page,words)
        state='needs_review' if problems else 'verified'
        pages.append({'pdf_page':index+1,'printed_page':None,'text':text,'items':items,'processed':True,'blank_verified':blank,'quality_state':state,'extraction_method':('poppler_html_blocks+pdfium_independent_geometry' if exporter=='html' else 'poppler_bbox+pdfium_independent_word_geometry'),'warnings':problems,'native_evidence':{'reviewed_type3_glyphs':reviewed_glyphs,'reviewed_raster_assets':[a['identity'] for a in approved_assets],'sequence_equality':sequence_equal,'geometry_repairs':geometry_repairs,**({'reviewed_symbol_font_glyphs':list(symbol_glyphs.values())} if symbol_glyphs else {}),**({'oblique_geometry_repairs':oblique_evidence} if oblique_evidence else {}),'unique_glyph_assignment':assignment_evidence,**({'vertical_geometry_repairs':vertical_evidence} if vertical_evidence else {}),'exact_overprint_glyphs':overprint_count,'word_count':len(words),'glyph_conservation':conservation,'mismatches':mismatches[:20],'strike_visibility':stroke_visibility,'source_link_underline_style':link_style,'strike_character_count':len(strikes),'rotation':page.get_rotation(),'rotation_geometry_verified':rotation_geometry_verified,'gray_shaded_regions':shaded_regions,'blank_render_verified':blank}})
        if image_policy is not None and approved_assets:
            limits=list(dict.fromkeys(v.strip() for a in approved_assets for v in a['source_limitations'] if v.strip()))
            pages[-1]['visual_review']={'kind':'codex_visual_source_asset_review','source_limitations':limits,'asset_identities':[a['identity'] for a in approved_assets],'reviewed_at':max(a['reviewed_at'] for a in approved_assets)}
        warnings.extend(f'page{index+1}: {x}' for x in problems);tp.close();page.close()
    doc.close()
    if source_hash(path)!=h:raise ValueError('Source changed during machine verification')
    return {'schema':'argus.pdf.pages.v2','source_hash':h,'source_version':h,'source_readable':True,'page_count':len(pages),'quality_state':'needs_review' if warnings else 'verified','pages':pages,'warnings':warnings,'processing_options':{'engine':'native_recovery_v1_candidate','verification':'Independent native word geometry and glyph conservation; explicit white-render blank-page proof; no independent human certificate claimed','semantic_limit':'Native text and original-source geometry; no inferred diagram connections'},'timings':{'native_verification':time.monotonic()-started}}

if __name__=='__main__':
 import sys
 path=Path(sys.argv[1]);manifest=extract_checked(path);Path(sys.argv[2]).write_text(json.dumps(manifest,indent=2));print(json.dumps({'state':manifest['quality_state'],'pages':manifest['page_count'],'warnings':manifest['warnings'][:10],'seconds':manifest['timings']['native_verification']}))

def extract_hybrid_checked(path, **options):
    """Select only complete independently verified pages from the same PDF."""
    started=time.monotonic();expected=source_hash(path);variants={};errors={}
    for mode in ('html','bbox'):
        try:
            manifest=extract_checked(path,exporter=mode,**options)
        except Exception as exc:
            errors[mode]=str(exc)
            continue
        if manifest.get('source_hash')!=expected:
            raise ValueError('Native variants refer to different source bytes')
        count=manifest['page_count']
        if len(manifest['pages'])!=count or [p['pdf_page'] for p in manifest['pages']]!=list(range(1,count+1)):
            raise ValueError('Native variant has incomplete or duplicate physical pages')
        variants[mode]=manifest
        if manifest['quality_state']=='verified':
            break
    if not variants:
        raise ValueError('Both native exporters failed: '+json.dumps(errors))
    first=next(iter(variants.values()));count=first['page_count']
    if any(m['page_count']!=count for m in variants.values()):
        raise ValueError('Native variants disagree on physical page count')
    pages=[]
    for index in range(count):
        candidates=[(mode,m['pages'][index]) for mode,m in variants.items()]
        mode,page=next(((mode,p) for mode,p in candidates if p['quality_state']=='verified'),candidates[0])
        page=dict(page);page['native_evidence']=dict(page.get('native_evidence',{}),selected_exporter=mode)
        pages.append(page)
    if source_hash(path)!=expected:
        raise ValueError('Source changed during native variant qualification')
    result=dict(first,pages=pages)
    result['quality_state']='verified' if all(p['quality_state']=='verified' for p in pages) else 'needs_review'
    result['warnings']=[f"page{p['pdf_page']}: {reason}" for p in pages for reason in p.get('warnings',[])]
    result['processing_options']=dict(first['processing_options'],native_variant_policy='Same source hash and physical page identity; every published page independently verified; no partial-source admission')
    result['native_variant_evidence']={'attempted':[mode for mode in ('html','bbox') if mode in variants or mode in errors],'parsed_variants':list(variants),'errors':errors,'selected_page_counts':dict(collections.Counter(p['native_evidence']['selected_exporter'] for p in pages))}
    result['timings']={'native_verification':time.monotonic()-started}
    return result

GET7002D_SOURCE_HASH_R29 = "ef7e71559c470af2c71ac88d4973de564d0ee322989805644ddcb0cc4d343569"
GET7002D_LIBRARY_PATH_R29 = "/Users/rick/Mounts/RAG_Pool/Library/Vendor Data/GE/GE 8000 Manuals etc/GET-7002D (1).pdf"

def _get7002d_r29_library_source(path, entry):
    if not entry or entry.get("source_hash") != GET7002D_SOURCE_HASH_R29:
        return False
    from pathlib import Path as _Path
    return str(_Path(path).resolve()) == str(_Path(GET7002D_LIBRARY_PATH_R29).resolve())


def _nr31_load_validated_selection(root):
    import importlib.util as _nr31_ilu
    from pathlib import Path as _nr31_P
    from review_readiness import NotReady as _nr31_NR
    _nr31_hook=_nr31_P(__file__).resolve().parent/'nine-revisions-r27'/'nr31_validated_selection.py'
    if not _nr31_hook.is_file() or _nr31_hook.is_symlink():
        raise _nr31_NR('nr31_validated_selection_helper_missing')
    _cached=getattr(_nr31_load_validated_selection,'_mod',None)
    if _cached is None:
        _spec=_nr31_ilu.spec_from_file_location('nr31_validated_selection_r31_isolated', _nr31_hook)
        _mod=_nr31_ilu.module_from_spec(_spec)
        assert _spec.loader is not None
        _spec.loader.exec_module(_mod)
        _nr31_load_validated_selection._mod=_mod
        _cached=_mod
    try:
        return _cached.load_validated_selection(root)
    except ValueError as _exc:
        raise _nr31_NR(str(_exc)) from _exc
def _extract_selected_native_recovery_core(path, state=lambda value: None, _root=None):
    """Opt-in recovery for an exact frozen source/hash; no visual certificate."""
    import os
    from review_readiness import NotReady, validate_manifest
    root=_root if _root is not None else os.environ.get('ARGUS_REVIEW_STATE_DIR')
    if not root:return None
    config=Path(root)/'native-recovery-cohort.json'
    if not config.is_file():return None
    if config.is_symlink() or config.stat().st_size>1024*1024:raise NotReady('Native recovery scope file is invalid')
    selection=_nr31_load_validated_selection(root)
    if selection.get('schema')!='argus.native-recovery-cohort.v1':raise NotReady('Native recovery scope schema is invalid')
    entry=selection.get('sources',{}).get(str(Path(path).resolve()))
    if entry is None:return None
    if source_hash(path)!=entry.get('source_hash'):raise NotReady('Native recovery source changed; frozen cohort evidence no longer applies')
    state('INGESTING')
    try:
        assets={}
        if _get7002d_r29_library_source(path, entry):
            _raster_pool,_glyph_pool={},{}
        else:
            _raster_pool,_glyph_pool=selection.get('raster_assets',{}) or {},selection.get('reviewed_glyphs',{}) or {}
        for identity,asset in _raster_pool.items():
            asset=select_source_raster_review(identity,asset,entry['source_hash'])
            name=asset.get('render_file','')
            if Path(name).name!=name or not name:raise NotReady('Raster asset evidence must be a local basename')
            image_path=Path(root)/'native-page-reviews'/name
            if image_path.is_symlink() or source_hash(image_path)!=asset.get('render_sha256') or asset.get('reviewer_kind')!='codex_visual_asset_review' or not asset.get('reviewed_at'):raise NotReady('Raster asset evidence changed or lacks provenance')
            from PIL import Image
            with Image.open(image_path) as image:
                if asset_identity(image)!=identity:raise NotReady('Raster asset pixel identity differs')
            assets[identity]=asset
        glyphs={}
        for identity,glyph in _glyph_pool.items():
            name=glyph.get('render_file','')
            if not name or Path(name).name!=name:raise NotReady('Glyph evidence must be a local basename')
            evidence=Path(root)/'native-page-reviews'/name
            if evidence.is_symlink() or source_hash(evidence)!=glyph.get('render_sha256') or glyph.get('reviewer_kind')!='codex_visual_glyph_review' or not glyph.get('reviewed_at'):raise NotReady('Glyph evidence changed or lacks provenance')
            glyph=dict(glyph)
            if glyph.get('review_mode')=='source_identity_type3':glyph['_evidence_root']=str(evidence.parent)
            glyphs[identity]=glyph
        symbol_review=None
        if entry.get('symbol_font_review'):
            name=entry['symbol_font_review']
            if Path(name).name!=name:raise NotReady('Symbol-font review must be a local basename')
            evidence=Path(root)/'native-page-reviews'/name
            if evidence.is_symlink() or source_hash(evidence)!=entry.get('symbol_font_review_sha256'):raise NotReady('Symbol-font review evidence changed')
            symbol_review=json.loads(evidence.read_text());symbol_review['_evidence_root']=str(evidence.parent)
        image_review=None
        if entry.get('source_image_review'):
            name=entry['source_image_review']
            if Path(name).name!=name:raise NotReady('Source image review must be a local basename')
            evidence=Path(root)/'native-page-reviews'/name
            if evidence.is_symlink() or source_hash(evidence)!=entry.get('source_image_review_sha256'):raise NotReady('Source image review evidence changed')
            image_review=json.loads(evidence.read_text());image_review['_evidence_root']=str(evidence.parent)
        cmap_review=None
        if entry.get('source_font_cmap_review'):
            evidence=_crop_evidence_file(root,entry['source_font_cmap_review'],entry['source_font_cmap_review_sha256'])
            cmap_review=json.loads(evidence.read_text());cmap_review['_evidence_root']=str(evidence.parent)
        manifest=(extract_hybrid_checked(path,asset_reviews=assets,glyph_reviews=glyphs,unique_glyph_assignment=entry.get('native_glyph_assignment') is True,vertical_glyph_assignment=entry.get('native_vertical_glyph_assignment') is True,link_underline_assignment=entry.get('native_link_underline_assignment') is True,short_vertical_glyph_assignment=entry.get('native_short_vertical_glyph_assignment') is True,oblique_glyph_assignment=entry.get('native_oblique_glyph_assignment') is True,symbol_font_review=symbol_review,source_image_review=image_review,source_font_cmap_review=cmap_review) if entry.get('native_geometry_exporter')=='hybrid' else extract_checked(path,asset_reviews=assets,glyph_reviews=glyphs,exporter=entry.get('native_geometry_exporter','bbox'),unique_glyph_assignment=entry.get('native_glyph_assignment') is True,vertical_glyph_assignment=entry.get('native_vertical_glyph_assignment') is True,link_underline_assignment=entry.get('native_link_underline_assignment') is True,short_vertical_glyph_assignment=entry.get('native_short_vertical_glyph_assignment') is True,oblique_glyph_assignment=entry.get('native_oblique_glyph_assignment') is True,symbol_font_review=symbol_review,source_image_review=image_review,source_font_cmap_review=cmap_review))
        manifest['processing_options']['engine']='independent_native_recovery_v1'
        manifest['machine_verification']={'kind':'independent_pdf_engines','human_review':False,'scope_receipt':selection.get('cohort_receipt'),'source_hash':entry['source_hash'],'verified_pages':sum(p['quality_state']=='verified' for p in manifest['pages']),'page_count':manifest['page_count']}
        if entry.get('targeted_review'):
            review_name=entry['targeted_review']
            if Path(review_name).name!=review_name:raise NotReady('Targeted page evidence must be a local basename')
            review_file=Path(root)/'native-page-reviews'/review_name
            if review_file.is_symlink() or source_hash(review_file)!=entry.get('targeted_review_sha256'):raise NotReady('Targeted page evidence changed')
            review=json.loads(review_file.read_text())
            if review.get('schema')!='argus.targeted-native-review.v1' or review.get('source_hash')!=entry['source_hash'] or review.get('source_path')!=str(Path(path).resolve()) or review.get('reviewer',{}).get('kind')!='codex_visual_page_review':raise NotReady('Targeted page provenance/source mismatch')
            approved=[]
            for override in review.get('pages',[]):
                number=override['pdf_page']
                if type(number) is not int or not 1<=number<=manifest['page_count'] or number in approved:raise NotReady('Targeted page coverage invalid')
                original=manifest['pages'][number-1]
                if hashlib.sha256(original['text'].encode()).hexdigest()!=override.get('native_text_sha256'):raise NotReady('Targeted review native base changed')
                image_name=override['render_file']
                if Path(image_name).name!=image_name:raise NotReady('Targeted render must be a local basename')
                rendered=review_file.parent/image_name
                if rendered.is_symlink() or source_hash(rendered)!=override['render_sha256']:raise NotReady('Targeted render changed or missing')
                correction=override.get('native_correction_reason')
                if not override.get('text') or not override.get('items') or not review['reviewer'].get('reviewed_at'):raise NotReady('Targeted page transcription/provenance incomplete')
                if correction:
                    original['native_evidence']['pre_review_text']=original['text']
                    original['native_evidence']['pre_review_items']=original['items']
                    original['native_evidence']['native_correction_reason']=correction
                elif not override['text'].startswith(original['text']) or override['items'][:len(original['items'])]!=original['items']:raise NotReady('Targeted review cannot silently discard native evidence')
                for comparison in override.get('comparison_renders',[]):
                    name=comparison['file']
                    if Path(name).name!=name:raise NotReady('Comparison render must be a local basename')
                    evidence=review_file.parent/name
                    if evidence.is_symlink() or source_hash(evidence)!=comparison['sha256']:raise NotReady('Comparison rendering changed')
                original.update(text=override['text'],items=override['items'],printed_page=override.get('printed_page'),quality_state='verified',warnings=[],extraction_method=original['extraction_method']+'+codex_targeted_page_review',visual_review={'kind':'codex_visual_page_review','render_sha256':override['render_sha256'],'reviewed_at':review['reviewer']['reviewed_at'],'source_limitations':override.get('source_limitations',[])})
                approved.append(number)
            manifest['warnings']=[f"page{p['pdf_page']}: {w}" for p in manifest['pages'] for w in p['warnings']]
            manifest['quality_state']='verified' if all(p['quality_state']=='verified' for p in manifest['pages']) else 'needs_review'
            manifest['machine_verification']['targeted_visual_pages']=approved
            manifest['machine_verification']['human_review']=False
            manifest['machine_verification']['targeted_reviewer_kind']='codex_visual_page_review'
            manifest['machine_verification']['verified_pages']=sum(p['quality_state']=='verified' for p in manifest['pages'])
            manifest['processing_options']['engine']='independent_native_with_targeted_page_review_v1'
        # Append derived style labels only after replaying hash-bound owner/Codex
        # page edits. Existing native-text/item preimages remain compatible.
        for page in manifest['pages']:
            style=page['native_evidence'].get('source_link_underline_style',{})
            if style.get('classified_characters'):
                text='Source formatting: opaque blue underlined PDF link reference below the text baseline; original text and drawn lines preserved.'
                page['text']+='\n'+text
                boxes=[x['bbox'] for x in style['classified_characters']];height=style['page_size'][1]
                box={'l':min(x[0] for x in boxes),'t':height-max(x[3] for x in boxes),'r':max(x[2] for x in boxes),'b':height-min(x[1] for x in boxes),'coord_origin':'TOPLEFT'}
                page['items'].append({'text':text,'pdf_page':page['pdf_page'],'bbox':box,'label':'source_link_underline','content_layer':'source','qualified_character_count':len(style['classified_characters']),'evidence_kind':style['kind']})
            for region in page['native_evidence'].get('gray_shaded_regions',[]):
                l,t,r,b=region['bounds'];page['text']+='\n'+region['text']
                page['items'].append({'text':region['text'],'pdf_page':page['pdf_page'],'bbox':dict(l=l,t=t,r=r,b=b,coord_origin='TOPLEFT'),'label':'source_gray_shading','content_layer':'source','gray_rgb':region['gray_rgb']})
        validate_manifest(manifest,entry['source_hash'])
    except NotReady:raise
    except Exception as exc:raise NotReady('Native recovery could not prove fidelity: '+str(exc)) from exc
    return '\n\n'.join(p['text'] for p in manifest['pages']),manifest


def extract_selected(path, state=lambda value: None, _root=None):
    """Opt-in recovery; GET-7002D inline cohort dispatches integrated staged runtime."""
    import os
    from pathlib import Path as _P
    import json as _json
    root = _root if _root is not None else os.environ.get("ARGUS_REVIEW_STATE_DIR")
    if root:
        config = _P(root) / "native-recovery-cohort.json"
        if config.is_file() and not config.is_symlink() and config.stat().st_size <= 1024 * 1024:
            selection = _json.loads(config.read_text())
            entry = (selection.get("sources") or {}).get(str(_P(path).resolve()))
            if entry and _get7002d_r29_library_source(path, entry):
                pkg = _P(__file__).resolve().parent / "get7002d-r29"
                hook = pkg / "get7002d_integrated_extract.py"
                if hook.is_file():
                    import importlib.util
                    spec = importlib.util.spec_from_file_location("get7002d_integrated_extract", hook)
                    mod = importlib.util.module_from_spec(spec)
                    assert spec.loader is not None
                    spec.loader.exec_module(mod)
                    return mod.run(path, state, root, entry, _extract_selected_native_recovery_core)

    if root:
        _sel = _nr31_load_validated_selection(root)
        _entry = (_sel.get('sources') or {}).get(str(_P(path).resolve()))
        if _entry and _entry.get('staged_rotated_vertical_repair_v1'):
            _nhook = _P(__file__).resolve().parent / 'nine-revisions-r27' / 'nine_revisions_integrated_extract.py'
            if _nhook.is_file():
                import importlib.util as _ilu
                _spec = _ilu.spec_from_file_location('nine_revisions_integrated_extract_r31', _nhook)
                _mod = _ilu.module_from_spec(_spec)
                assert _spec.loader is not None
                _spec.loader.exec_module(_mod)
                return _mod.run(path, state, root, _entry, _extract_selected_native_recovery_core)
    return _extract_selected_native_recovery_core(path, state, _root=_root)


# Opt-in, source-specific identity review for already-correct Type3 characters.
def validate_identity_type3_evidence(review):
    if review.get('reviewer_kind')!='codex_visual_glyph_review'or not review.get('reviewed_at')or not review.get('_evidence_root'):raise ValueError('Type3 identity review lacks evidence provenance')
    root=Path(review['_evidence_root'])
    proof=[dict(file=review['render_file'],sha256=review['render_sha256'])]+review.get('comparison_renders',[])
    if len(proof)!=2:raise ValueError('Type3 identity review requires both independent renderers')
    for p in proof:
        name=p['file'];f=root/name
        if Path(name).name!=name or f.is_symlink()or source_hash(f)!=p['sha256']:raise ValueError('Type3 identity render evidence changed')

def identity_type3_reviewed(glyph,review,source_identity):
    if not review or review.get('review_mode')!='source_identity_type3':return False
    code=glyph.get('code')
    if (review.get('allowed_source_hashes')!=[source_identity]or type(code)is not int or review.get('source_code')!=code or review.get('source_glyph_name')!=glyph.get('name')or review.get('text')!=chr(code)or review.get('glyph_program_sha256')!=glyph.get('glyph_program_sha256')):raise ValueError('Type3 identity source/code/program binding changed')
    # The extractor still requires independent full-page text/geometry equality.
    # No native text, glyph, path, diagram or PDF byte is changed by this branch.
    return True


# Explicit opt-in adapter for a reviewed, hash-bound nonzero source CropBox.
# The original word_bounds guard above remains unchanged.
def _crop_evidence_file(root, name, expected):
    if not isinstance(name,str) or Path(name).name!=name or not name:
        raise ValueError('Crop evidence must be a local basename')
    p=Path(root)/'native-page-reviews'/name
    if p.is_symlink() or not p.is_file() or source_hash(p)!=expected:
        raise ValueError('Crop evidence changed or is missing')
    return p

def validate_crop_review(path, entry, root):
    """Require exact original identity, geometry and independently saved proof."""
    if not entry.get('native_crop_review'):return None
    p=_crop_evidence_file(root,entry['native_crop_review'],entry.get('native_crop_review_sha256'))
    review=json.loads(p.read_text())
    if (review.get('schema')!='argus.source-crop-geometry-review.v1'
        or review.get('source_path')!=str(Path(path).resolve())
        or review.get('source_hash')!=entry.get('source_hash')
        or source_hash(path)!=review.get('source_hash')
        or review.get('reviewer_kind')!='codex_visual_crop_geometry_review'
        or not review.get('reviewed_at')):
        raise ValueError('Crop review original identity/provenance mismatch')
    if review.get('targeted_review_sha256')!=entry.get('targeted_review_sha256'):
        raise ValueError('Crop review is not bound to selected page review')
    if (type(review.get('page_count'))is not int or not 1<=review['page_count']<=2000
        or len(review.get('pages',[]))!=review['page_count']
        or [p.get('page')for p in review['pages']]!=list(range(1,review['page_count']+1))):
        raise ValueError('Crop review physical coverage is invalid')
    evidence=review.get('evidence',[])
    if {e.get('kind')for e in evidence}!={'source_glyph_conservation','content_operations','independent_render_comparison'}:
        raise ValueError('Crop review proof coverage is incomplete')
    for e in evidence:
        data=json.loads(_crop_evidence_file(root,e.get('file'),e.get('sha256')).read_text())
        if data.get('original_sha256')!=review['source_hash'] or data.get('derivative_sha256')!=review.get('normalized_sha256'):
            raise ValueError('Crop proof source/derivative identity mismatch')
        if e['kind']=='source_glyph_conservation' and not data.get('all_characters_and_coordinates_conserved'):
            raise ValueError('Crop glyph proof did not pass')
        if e['kind']=='content_operations' and not data.get('all148_page_operations_retained'):
            raise ValueError('Crop operation proof did not pass')
        if e['kind']=='independent_render_comparison':
            if len(data.get('pages',[]))<2 or not all(r.get('poppler',{}).get('decoded_pixels_identical')for r in data['pages']):
                raise ValueError('Crop independent render comparison did not pass')
            for row in data['pages']:
                for engine in ('pdfium','poppler'):
                    item=row[engine]
                    for side in ('original','normalized'):
                        _crop_evidence_file(root,item[side],item[side+'_sha256'])
    return review

def _checked_crop_boxes(page, record):
    values=[float(v)for v in page.mediabox]+[float(v)for v in page.cropbox]
    import math
    if not all(math.isfinite(v)for v in values)or page.rotation!=0:
        raise ValueError('Crop normalization requires finite unrotated source geometry')
    media,crop=values[:4],values[4:]
    if media!=record.get('media')or crop!=record.get('crop')or record.get('rotation')!=0:
        raise ValueError('Original crop geometry differs from reviewed geometry')
    ml,mb,mr,mt=media;l,b,r,t=crop
    if not ml<=l<r<=mr or not mb<=b<t<=mt or abs(l)+abs(b)<.01:
        raise ValueError('Invalid or unnecessary nonzero crop normalization')
    if float(page.get('/UserUnit',1))!=1:
        raise ValueError('Non-default PDF user unit is not qualified')
    # Different secondary display boxes would require their own qualification.
    for name in ('trimbox','bleedbox','artbox'):
        if [float(v)for v in getattr(page,name)]!=crop:
            raise ValueError('Different secondary source page box is unqualified')
    return media,crop

def build_crop_derivative(path, output, review):
    """Translate, do not erase, source content. Never change the original file."""
    from pypdf import PdfWriter,Transformation
    from pypdf.generic import RectangleObject,NameObject,ArrayObject,FloatObject
    reader=PdfReader(path)
    if len(reader.pages)!=review['page_count']:raise ValueError('Crop source page count changed')
    writer=PdfWriter();writer.clone_document_from_reader(reader)
    for index,page in enumerate(writer.pages):
        _,crop=_checked_crop_boxes(page,review['pages'][index]);l,b,r,t=crop
        page.add_transformation(Transformation().translate(-l,-b))
        for ref in page.get('/Annots',[]):
            a=ref.get_object()
            if a.get('/Subtype')!='/Link':raise ValueError('Non-link source annotation needs separate crop qualification')
            if '/Rect'in a:
                rect=[float(v)for v in a['/Rect']]
                if len(rect)!=4:raise ValueError('Invalid source annotation rectangle')
                a[NameObject('/Rect')]=RectangleObject([rect[0]-l,rect[1]-b,rect[2]-l,rect[3]-b])
            if '/QuadPoints'in a:
                points=[float(v)for v in a['/QuadPoints']]
                if len(points)%8:raise ValueError('Invalid source link quadrilateral')
                a[NameObject('/QuadPoints')]=ArrayObject([FloatObject(v-(l if i%2==0 else b))for i,v in enumerate(points)])
        for name in ('mediabox','cropbox','trimbox','bleedbox','artbox'):
            setattr(page,name,RectangleObject([0,0,r-l,t-b]))
    with Path(output).open('wb')as f:writer.write(f)
    if source_hash(path)!=review['source_hash']or source_hash(output)!=review['normalized_sha256']:
        raise ValueError('Source or normalized bytes changed during crop qualification')
    return verify_crop_translation(path,output,review)

def verify_crop_translation(path, normalized, review):
    """Re-prove actual source operations and non-generated glyphs at use time."""
    import math
    original=PdfReader(path);derived=PdfReader(normalized)
    if len(original.pages)!=len(derived.pages)or len(original.pages)!=review['page_count']:
        raise ValueError('Normalized physical page coverage differs')
    for i,(a,b)in enumerate(zip(original.pages,derived.pages)):
        _,crop=_checked_crop_boxes(a,review['pages'][i]);l,bt,r,t=crop
        aa=ContentStream(a.get_contents(),original).operations;bb=ContentStream(b.get_contents(),derived).operations
        if not (len(bb)==len(aa)+3 and bb[0]==([],b'q') and bb[1][1]==b'cm'
                and list(bb[1][0])==[1,0,0,1,-l,-bt]and bb[2:-1]==aa and bb[-1]==([],b'Q')):
            raise ValueError('Normalized content operations differ from exact source translation')
        expected=[0.,0.,r-l,t-bt]
        if [float(v)for v in b.mediabox]!=expected or [float(v)for v in b.cropbox]!=expected or b.rotation:
            raise ValueError('Normalized display geometry differs')
    da=pdfium.PdfDocument(path);db=pdfium.PdfDocument(normalized);total=0;maximum=0.
    try:
        for i in range(len(da)):
            pa,pb=da[i],db[i];ta,tb=pa.get_textpage(),pb.get_textpage()
            try:
                l,bt,_,_=review['pages'][i]['crop']
                ia=[j for j in range(ta.count_chars())if raw.FPDFText_IsGenerated(ta,j)!=1]
                ib=[j for j in range(tb.count_chars())if raw.FPDFText_IsGenerated(tb,j)!=1]
                if len(ia)!=len(ib):raise ValueError('Crop normalization lost or added source glyphs')
                for ja,jb in zip(ia,ib):
                    if raw.FPDFText_GetUnicode(ta,ja)!=raw.FPDFText_GetUnicode(tb,jb):raise ValueError('Crop normalization changed a source glyph')
                    a=ta.get_charbox(ja);b=tb.get_charbox(jb);expected=[a[0]-l,a[1]-bt,a[2]-l,a[3]-bt]
                    error=max(abs(x-y)for x,y in zip(expected,b))
                    if not math.isfinite(error)or error>.001:raise ValueError('Crop source glyph coordinate proof failed')
                    maximum=max(maximum,error)
                total+=len(ia)
            finally:ta.close();tb.close();pa.close();pb.close()
    finally:da.close();db.close()
    if total!=review['source_glyph_count']:raise ValueError('Crop source glyph count changed')
    return {'source_hash':review['source_hash'],'normalized_sha256':source_hash(normalized),'page_count':len(original.pages),'source_glyph_count':total,'maximum_coordinate_residual':maximum,'original_content_operations_conserved':True}

_native_selected_without_crop=extract_selected

def extract_selected(path, state=lambda value: None):
    """Preserve original source identity while applying an explicit crop review."""
    import os,tempfile,copy,shutil
    from review_readiness import NotReady,validate_manifest
    root=os.environ.get('ARGUS_REVIEW_STATE_DIR')
    if root:
        _sel=_nr31_load_validated_selection(root)
        _e=(_sel.get('sources') or {}).get(str(Path(path).resolve()))
        if _e and _e.get('staged_rotated_vertical_repair_v1'):
            return _native_selected_without_crop(path,state)
    if not root:return _native_selected_without_crop(path,state)
    config=Path(root)/'native-recovery-cohort.json'
    if not config.is_file():return _native_selected_without_crop(path,state)
    try:
        if config.is_symlink()or config.stat().st_size>1024*1024:raise ValueError('Crop selector is invalid')
        selection=json.loads(config.read_text())
        if selection.get('schema')!='argus.native-recovery-cohort.v1':raise ValueError('Crop selector schema is invalid')
        entry=selection.get('sources',{}).get(str(Path(path).resolve()))
        if not entry or not entry.get('native_crop_review'):return _native_selected_without_crop(path,state)
        if entry.get('symbol_font_review'):raise ValueError('Combined crop and symbol-font review is not yet qualified')
        review=validate_crop_review(path,entry,root)
        original_page_review=json.loads(_crop_evidence_file(root,entry['targeted_review'],entry['targeted_review_sha256']).read_text())
        if original_page_review.get('source_path')!=str(Path(path).resolve())or original_page_review.get('source_hash')!=entry['source_hash']:
            raise ValueError('Crop targeted review is not bound to original source')
        with tempfile.TemporaryDirectory(prefix='argus-local-crop-')as temp:
            temp=Path(temp);normalized=temp/'normalized.pdf';proof=build_crop_derivative(path,normalized,review)
            stage=temp/'state';dest=stage/'native-page-reviews';dest.mkdir(parents=True)
            local=copy.deepcopy(selection);canonical_normalized=str(normalized.resolve());local['sources']={canonical_normalized:copy.deepcopy(entry)};selected=local['sources'][canonical_normalized]
            selected['source_hash']=review['normalized_sha256'];selected.pop('native_crop_review',None);selected.pop('native_crop_review_sha256',None)
            evidence=[]
            for kind in ('raster_assets','reviewed_glyphs'):
                evidence.extend((a['render_file'],a['render_sha256'])for a in selection.get(kind,{}).values())
            for p in original_page_review.get('pages',[]):
                evidence.append((p['render_file'],p['render_sha256']));evidence.extend((r['file'],r['sha256'])for r in p.get('comparison_renders',[]))
            for name,digest in evidence:
                source=_crop_evidence_file(root,name,digest);target=dest/name
                if target.exists()and source_hash(target)!=digest:raise ValueError('Crop evidence basename collision')
                shutil.copy2(source,target)
            adjusted=copy.deepcopy(original_page_review);adjusted['source_path']=canonical_normalized;adjusted['source_hash']=review['normalized_sha256']
            (dest/selected['targeted_review']).write_text(json.dumps(adjusted,indent=2));selected['targeted_review_sha256']=source_hash(dest/selected['targeted_review'])
            (stage/'native-recovery-cohort.json').write_text(json.dumps(local,indent=2))
            # A private state-root argument avoids changing process-wide env or
            # exposing the temporary derivative as the public document identity.
            text,manifest=_native_selected_without_crop(str(normalized),state,_root=stage)
            manifest['source_hash']=manifest['source_version']=entry['source_hash']
            manifest['machine_verification']['source_hash']=entry['source_hash']
            manifest['machine_verification']['source_crop_geometry']=proof
            manifest['processing_options']['source_crop_policy']='Exact reviewed original CropBox; translated display geometry only; original path/page identity preserved'
            for page in manifest['pages']:
                record=review['pages'][page['pdf_page']-1]
                page['native_evidence']['source_crop_geometry']={'original_crop':record['crop'],'original_media':record['media'],'original_pdf_page':page['pdf_page'],'display_origin':'original_crop_top_left','source_hash':entry['source_hash']}
            if source_hash(path)!=entry['source_hash']:raise ValueError('Original source changed during crop extraction')
            validate_manifest(manifest,entry['source_hash'])
            return text,manifest
    except NotReady:raise
    except Exception as exc:raise NotReady('Source-bound crop recovery could not prove fidelity: '+str(exc))from exc


def source_scoped_raster_reviews(reviews, source_digest):
    kept={}
    for identity,review in reviews.items():
        scope=review.get('source_scope')
        if scope is None:kept[identity]=review;continue
        if not isinstance(scope,list)or not scope or any(not isinstance(h,str)or not re.fullmatch(r'[0-9a-f]{64}',h)for h in scope):
            raise ValueError('Raster review has an invalid source scope')
        if source_digest in scope:kept[identity]=review
    return kept

# Exact-source image recovery; decoded pixels do not provide semantic approval.
def decode_source_inline_indexed4(original, args):
    from PIL import Image
    settings = args['settings']
    if set(settings) != {'/W', '/H', '/BPC', '/CS'} or int(settings['/BPC']) != 4:
        raise ValueError('Unqualified inline filter/decode/mask variant')
    width, height = int(settings['/W']), int(settings['/H'])
    if not 0 < width <= 10000 or not 0 < height <= 10000 or width * height > 5000000:
        raise ValueError('Unqualified inline image dimensions')
    cs = original['/Resources']['/ColorSpace'][settings['/CS']].get_object()
    if len(cs) != 4 or cs[:3] != ['/Indexed', '/DeviceRGB', 15]:
        raise ValueError('Unqualified inline color-space or palette variant')
    lookup = cs[3].get_object()
    palette = lookup.get_data() if hasattr(lookup, 'get_data') else bytes(lookup)
    if len(palette) != 48:
        raise ValueError('Incomplete inline RGB palette')
    data = args['data']
    stride = (width + 1) // 2
    if not isinstance(data, bytes) or len(data) != stride * height:
        raise ValueError('Inline packed row length changed')
    pixels = bytes((data[y * stride + x // 2] >> (4 if x % 2 == 0 else 0)) & 15 for y in range(height) for x in range(width))
    image = Image.frombytes('P', (width, height), pixels)
    image.putpalette(palette)
    return image.convert('RGB')


def validate_source_image_review(path, review):
    if review is None:
        return None
    if (review.get('schema') not in {'argus.source-indexed4-images.v1', 'argus.source-indexed-images.v2', 'argus.source-indexed-images.v3', 'argus.source-stencil-images.v4', 'argus.source-mixed-images.v5'}
            or review.get('source_path') != str(Path(path).resolve())
            or review.get('source_hash') != source_hash(path)
            or review.get('reviewer_kind') != 'codex_independent_source_image_decode_review'
            or not review.get('reviewed_at')):
        raise ValueError('Source image review binding changed')
    root = Path(review['_evidence_root'])
    from PIL import Image
    identities = set()
    for asset in review['assets']:
        identity = asset['identity']
        if identity in identities:
            raise ValueError('Duplicate source image identity')
        identities.add(identity)
        for key in ['decoded', 'independent', 'source_pdfium', 'source_poppler']:
            name = asset[key]
            file = root / name
            if Path(name).name != name or file.is_symlink() or source_hash(file) != asset[key + '_sha256']:
                raise ValueError('Source image evidence changed or escaped')
        for key in ['decoded', 'independent']:
            with Image.open(root / asset[key]) as image:
                if asset_identity(image) != identity:
                    raise ValueError('Independent source image pixels differ')
    if len(PdfReader(path).pages) != review['page_count']:
        raise ValueError('Source image page count changed')
    if review['schema']=='argus.source-mixed-images.v5':validate_mixed_page_evidence_v5(review,root)
    pages = collections.defaultdict(list)
    for draw in review['draws']:
        number = draw['pdf_page']
        if review['schema'] in {'argus.source-stencil-images.v4', 'argus.source-mixed-images.v5'}:
            if (type(number) is not int or not 1 <= number <= review['page_count'] or draw['identity'] not in identities
                    or draw['draw_kind'] not in {'inline','xobject'}):
                raise ValueError('Invalid stencil source image draw')
            (validate_mixed_draw_v5 if review['schema']=='argus.source-mixed-images.v5' else validate_stencil_draw_v4)(draw)
            draw['_profile_schema']=review['schema']
        else:
            if (type(number) is not int or not 1 <= number <= review['page_count']
                    or draw['identity'] not in identities
                    or draw['draw_kind'] not in {'inline', 'xobject'}
                    or not (draw['bpc'] == 4 or (draw['bpc'] == 8 and (review['schema'] == 'argus.source-indexed-images.v3' or (review['schema'] == 'argus.source-indexed-images.v2' and draw['draw_kind'] == 'xobject')))) or draw['colorspace_family'] != '/Indexed'
                    or draw['colorspace_base'] != '/DeviceRGB'
                    or (review['schema'] in {'argus.source-indexed-images.v2','argus.source-indexed-images.v3'} and (type(draw.get('palette_hival')) is not int or not 0 <= draw['palette_hival'] < (1 << draw['bpc']) or not re.fullmatch(r'[0-9a-f]{64}', draw.get('source_palette_sha256', ''))))):
                raise ValueError('Unqualified source image draw/format')
        pages[number - 1].append(draw)
    if set(d['identity'] for d in review['draws']) != identities:
        raise ValueError('Source image asset coverage incomplete')
    return dict(pages)


def qualified_source_image_placements(original, image_objects, expected, reviews, source_identity):
    stencil_v4 = bool(expected) and all(d.get('_profile_schema') == 'argus.source-stencil-images.v4' for d in expected)
    mixed_v5 = bool(expected) and all(d.get('_profile_schema') == 'argus.source-mixed-images.v5' for d in expected)
    if not image_objects or not expected:
        raise ValueError('Source image draw coverage missing')
    def compose(a, b):
        return (a[0]*b[0]+a[2]*b[1], a[1]*b[0]+a[3]*b[1], a[0]*b[2]+a[2]*b[3], a[1]*b[2]+a[3]*b[3], a[0]*b[4]+a[2]*b[5]+a[4], a[1]*b[4]+a[3]*b[5]+a[5])
    matrix = (1., 0., 0., 1., 0., 0.)
    stack, available, remaining, approved = [], list(image_objects), list(expected), []
    unreviewed = False
    inline_ordinal = 0
    resources = original.get('/Resources', {}).get('/XObject', {})
    for args, op in ContentStream(original.get_contents(), original.pdf).operations:
        if op == b'q':
            stack.append(matrix)
        elif op == b'Q':
            if not stack:
                raise ValueError('Source image graphics stack unbalanced')
            matrix = stack.pop()
        elif op == b'cm':
            matrix = compose(matrix, tuple(float(v) for v in args))
        elif op in (b'Do', b'INLINE IMAGE'):
            inline = op == b'INLINE IMAGE'
            if inline:
                ordinal = inline_ordinal
                inline_ordinal += 1
                resource = None
                width, height = int(args['settings']['/W']), int(args['settings']['/H'])
                data = args['data']
                settings_signature = hashlib.sha256(json.dumps({str(k): int(v) if isinstance(v, int) else str(v) for k, v in args['settings'].items()}, sort_keys=True).encode()).hexdigest()
            else:
                resource, ordinal = str(args[0]), None
                obj = resources[args[0]].get_object()
                if stencil_v4 or mixed_v5:
                    if mixed_v5 and obj.get('/ImageMask'):
                        raise ValueError('Mixed source mask not qualified')
                    if obj.get('/Subtype')!='/Image' or any(k in obj for k in ['/Mask','/SMask','/Decode']):
                        raise ValueError('Unqualified stencil source image/mask/decode')
                    bpc=int(obj['/BitsPerComponent']);width,height=int(obj['/Width']),int(obj['/Height'])
                    data,settings_signature=obj.get_data(),stencil_settings_signature(original,obj,False)
                else:
                    if obj.get('/Subtype') != '/Image' or obj.get('/ImageMask') or any(k in obj for k in ['/Mask', '/SMask', '/Decode']):
                        raise ValueError('Unqualified source form/mask/decode')
                    cs = obj['/ColorSpace'].get_object()
                    bpc = int(obj['/BitsPerComponent'])
                    palette = cs[3].get_object() if len(cs) == 4 else None
                    palette_bytes = palette.get_data() if hasattr(palette, 'get_data') else bytes(palette) if palette is not None else b''
                    if (bpc not in (4, 8) or len(cs) != 4 or cs[:2] != ['/Indexed', '/DeviceRGB'] or not 0 <= int(cs[2]) < (1 << bpc)
                            or len(palette_bytes) != 3 * (int(cs[2]) + 1)):
                        raise ValueError('Unqualified source XObject format')
                    width, height = int(obj['/Width']), int(obj['/Height'])
                    data, settings_signature = obj.get_data(), None
            matches = [d for d in remaining if d['draw_kind'] == ('inline' if inline else 'xobject') and d['resource'] == resource and d['inline_ordinal'] == ordinal and tuple(d['matrix']) == matrix]
            objects = [o for o in available if all(abs(a-b) < .001 for a, b in zip(matrix, o.get_matrix().get()))]
            if len(matches) != 1 or len(objects) != 1:
                raise ValueError('Source image placement ambiguous')
            record, image_object = matches[0], objects[0]
            if mixed_v5:verify_mixed_source_format_v5(original,args['settings'] if inline else obj,inline,record)
            remaining.remove(record)
            available.remove(image_object)
            if mixed_v5:settings_signature=mixed_settings_signature_v5(original,args['settings'] if inline else obj,inline)
            elif stencil_v4:settings_signature=stencil_settings_signature(original,args['settings'] if inline else obj,inline)
            if ((record['width'], record['height']) != (width, height)
                    or (not inline and (record['bpc'] != bpc or (not (stencil_v4 or mixed_v5) and record.get('source_palette_sha256') is not None and (int(cs[2]) != record.get('palette_hival') or hashlib.sha256(palette_bytes).hexdigest() != record['source_palette_sha256']))))
                    or hashlib.sha256(data).hexdigest() != record['source_stream_sha256'] or settings_signature != record['source_settings_sha256']):
                raise ValueError('Source image bytes/settings changed')
            if stencil_v4:
                settings_signature=stencil_settings_signature(original,args['settings'] if inline else obj,inline)
                if settings_signature!=record['source_settings_sha256']:
                    raise ValueError('Stencil image source settings changed')
            original_matrix = image_object.get_matrix().get()
            if inline:
                image = decode_mixed_inline_v5(original,args) if mixed_v5 else decode_stencil_inline_v4(original,args) if stencil_v4 else decode_source_inline_indexed8(original, args) if record['bpc'] == 8 else decode_source_inline_indexed4(original, args)
            else:
                bitmap = image_object.get_bitmap()
                try:
                    image = bitmap.to_pil().convert('RGB').copy()
                finally:
                    bitmap.close()
            if image_object.get_matrix().get() != original_matrix or image.size != (width, height):
                raise ValueError('Source image geometry changed during decoding')
            identity = asset_identity(image)
            if identity != record['identity']:
                raise ValueError('Source decoded pixel identity changed')
            review = reviews.get(identity)
            if (not review or review.get('source_scope') != [source_identity]
                    or review.get('semantic_state') not in {'reviewed_source_example', 'reviewed_source_example_with_limitations'}):
                unreviewed = True
                continue
            if not isinstance(review.get('text'), str) or not review['text'].strip():
                raise ValueError('Source image semantic review incomplete')
            limitations = review.get('source_limitations', [])
            if not isinstance(limitations, list) or any(not isinstance(v, str) for v in limitations):
                raise ValueError('Source image limitations invalid')
            approved.append(dict(identity=identity, text=review['text'], bounds=image_object.get_bounds(), source_limitations=limitations, reviewed_at=review['reviewed_at']))
    if stack or available or remaining:
        raise ValueError('Source image draw conservation incomplete')
    # A decoded but semantically unreviewed image keeps the complete page gated.
    return [] if unreviewed else approved


def decode_source_inline_indexed8(original, args):
    from PIL import Image
    settings=args['settings']
    if set(settings)!={'/W','/H','/BPC','/CS'} or int(settings['/BPC'])!=8:
        raise ValueError('Unqualified8bitinlinefilter/decode/maskvariant')
    width,height=int(settings['/W']),int(settings['/H'])
    if not 0<width<=10000 or not 0<height<=10000:
        raise ValueError('Unqualified8bitinlinedimensions')
    cs=original['/Resources']['/ColorSpace'][settings['/CS']].get_object()
    if len(cs)!=4 or cs[:3]!=['/Indexed','/DeviceRGB',255]:
        raise ValueError('Unqualified8bitinlinepaletteformat')
    lookup=cs[3].get_object();palette=lookup.get_data()if hasattr(lookup,'get_data')else bytes(lookup)
    data=args['data']
    if len(palette)!=768 or not isinstance(data,bytes)or len(data)!=width*height:
        raise ValueError('8bitinlinepaletteorpackedrowlengthchanged')
    image=Image.frombytes('P',(width,height),data);image.putpalette(palette)
    return image.convert('RGB')


def stencil_settings_signature(original, settings, inline):
    def canon(x):
        if hasattr(x,'get_object'):
            y=x.get_object()
            if y is not x:return canon(y)
        if hasattr(x,'get_data'):return {'stream_sha256':hashlib.sha256(x.get_data()).hexdigest()}
        if isinstance(x,dict):return {str(k):canon(v)for k,v in x.items()}
        if isinstance(x,(list,tuple)):return [canon(v)for v in x]
        if isinstance(x,bytes):return {'bytes_sha256':hashlib.sha256(x).hexdigest(),'length':len(x)}
        if x is None or isinstance(x,(int,float,bool)):return x
        return str(x)
    if inline:
        data={'settings':canon(settings)}
        if '/CS'in settings:data['colorspace']=canon(original['/Resources']['/ColorSpace'][settings['/CS']])
    else:
        keys=['/Width','/Height','/BitsPerComponent','/ImageMask','/ColorSpace','/Filter','/DecodeParms','/Decode']
        data={k:canon(settings.get(k))for k in keys}
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()

def validate_stencil_draw_v4(draw):
    if not re.fullmatch(r'[0-9a-f]{64}',draw.get('source_settings_sha256','')):
        raise ValueError('Stencil source settings binding missing')
    if draw.get('source_format')=='stencil':
        if draw['bpc']!=1 or draw['colorspace_family']!='None' or draw['colorspace_base']is not None:
            raise ValueError('Invalid stencil source format')
    elif draw.get('source_format')=='indexed':
        if draw['bpc']!=8 or draw['colorspace_family']!='/Indexed' or draw['colorspace_base']!='/DeviceRGB':
            raise ValueError('Invalid indexed stencil-profile source format')
    else:raise ValueError('Unknown stencil-profile source format')

def decode_stencil_inline_v4(original,args):
    from PIL import Image
    settings=args['settings'];width,height=int(settings['/W']),int(settings['/H']);data=args['data']
    if not 0<width<=10000 or not 0<height<=10000 or not isinstance(data,bytes):raise ValueError('Invalid stencil inline dimensions/data')
    if '/IM'in settings:
        flag=getattr(settings['/IM'],'value',settings['/IM'])
        if flag is not True or set(settings)!={'/W','/H','/BPC','/IM'} or int(settings['/BPC'])!=1:
            raise ValueError('Unqualified inline stencil/filter/decode')
        stride=(width+7)//8
        if len(data)!=stride*height:raise ValueError('Stencil packed row length changed')
        pixels=bytes(0 if (data[y*stride+x//8]>>(7-x%8))&1 else 255 for y in range(height)for x in range(width))
        return Image.frombytes('L',(width,height),pixels).convert('RGB')
    if set(settings)!={'/W','/H','/BPC','/CS'} or int(settings['/BPC'])!=8:raise ValueError('Unqualified indexed8 short-palette inline')
    cs=original['/Resources']['/ColorSpace'][settings['/CS']].get_object()
    if len(cs)!=4 or cs[:2]!=['/Indexed','/DeviceRGB']or not 0<=int(cs[2])<=255:raise ValueError('Invalid short-palette color space')
    lookup=cs[3].get_object();palette=lookup.get_data()if hasattr(lookup,'get_data')else bytes(lookup)
    if len(palette)!=3*(int(cs[2])+1)or len(data)!=width*height or max(data)>int(cs[2]):raise ValueError('Short palette or sample range changed')
    image=Image.frombytes('P',(width,height),data);image.putpalette(palette);return image.convert('RGB')


# LOCAL DEFAULT-OFF source-font metadata candidate; no production selector yet.
"""LOCAL ONLY: exact-source reviewed ToUnicode metadata repair; original untouched."""
from pathlib import Path
import hashlib, json, io
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, DecodedStreamObject, ContentStream

def sha(data):return hashlib.sha256(data).hexdigest()
def resource_identity(page, alias):
 f=page['/Resources']['/Font'][alias].get_object();fd=f['/FontDescriptor'].get_object();key=next(k for k in ['/FontFile','/FontFile2','/FontFile3']if k in fd)
 enc=f.get('/Encoding');enc=enc.get_object()if hasattr(enc,'get_object')else enc
 mapping={};code=None
 if isinstance(enc,dict):
  for item in enc.get('/Differences',[]):
   if isinstance(item,int):code=int(item)
   else:
    if code is None:raise ValueError('Encoding begins without byte')
    mapping[str(code)]=str(item);code+=1
 return dict(font_program_sha256=sha(fd[key].get_data()),PDF_encoding_signature=sha(str(enc).encode()),differences=mapping)

def used_bytes(reader,page,alias):
 import collections
 current=None;stack=[];counts=collections.Counter()
 for args,op in ContentStream(page.get_contents(),reader).operations:
  if op==b'q':stack.append(current)
  elif op==b'Q':current=stack.pop()if stack else None
  elif op==b'Tf':current=str(args[0])
  elif op in [b'Tj',b'TJ',b"'",b'"']and current==alias:
   for v in (args[0]if op==b'TJ'else[args[-1]]):
    if isinstance(v,(str,bytes)):
     data=v.original_bytes if hasattr(v,'original_bytes')else v if isinstance(v,bytes)else v.encode('latin1');counts.update(data)
 return {str(k):v for k,v in counts.items()}

def checked_profile(path, profile):
 if profile.get('schema')!='argus.local-source-font-cmap.v1':raise ValueError('Unknown review schema')
 if str(Path(path).resolve())!=profile['source'] or sha(Path(path).read_bytes())!=profile['source_hash']:raise ValueError('Wrong original source binding')
 reader=PdfReader(path)
 if len(reader.pages)!=profile['page_count']:raise ValueError('Page count changed')
 for a in profile['atlas_evidence']:
  for engine in ['pdfium','poppler']:
   name=a[engine]
   if profile.get('_evidence_root'):
    if Path(name).name!=name:raise ValueError('Atlas evidence escaped source review root')
    file=Path(profile['_evidence_root'])/name
   else:file=Path(name)
   if file.is_symlink()or sha(file.read_bytes())!=a[engine+'_sha256']:raise ValueError('Atlas evidence changed')
 actual=[]
 for n,page in enumerate(reader.pages,1):
  for alias,ref in page['/Resources']['/Font'].items():
   f=ref.get_object()
   if not f.get('/FontDescriptor'):continue
   identity=resource_identity(page,alias)
   if identity['font_program_sha256']not in profile['semantic_maps']:continue
   if f.get('/ToUnicode'):raise ValueError('Do not replace existing Unicode mapping')
   actual.append(dict(pdf_page=n,alias=str(alias),**identity,byte_counts=used_bytes(reader,page,str(alias))))
 if actual!=profile['resources']:raise ValueError('Font resources/encoding/provenance changed')
 for rec in actual:
  sem=profile['semantic_maps'][rec['font_program_sha256']]
  for code in rec['byte_counts']:
   name=rec['differences'].get(code)
   text=sem.get(name)if name is not None else profile['inherited_byte_maps'][rec['font_program_sha256']].get(code)
   if not isinstance(text,str)or len(text)!=1 or not 0<=int(code)<=255:raise ValueError('Incomplete/invalid reviewed semantic map')
 return reader

def cmap_bytes(mapping):
 entries=[f'<{int(k):02X}> <{v.encode("utf-16-be").hex().upper()}>'for k,v in sorted(mapping.items(),key=lambda x:int(x[0]))]
 lines=['/CIDInit /ProcSet findresource begin','12 dict begin','begincmap','/CIDSystemInfo << /Registry (ReviewedSource) /Ordering (Unicode) /Supplement 0 >> def','/CMapName /ExactSourceReviewed def','/CMapType 2 def','1 begincodespacerange','<00> <FF>','endcodespacerange']
 for i in range(0,len(entries),100):
  part=entries[i:i+100];lines +=[f'{len(part)} beginbfchar',*part,'endbfchar']
 return ('\n'.join(lines+['endcmap','CMapName currentdict /CMap defineresource pop','end','end'])+'\n').encode()

def build_derivative(path,profile):
 reader=checked_profile(path,profile);writer=PdfWriter();writer.clone_document_from_reader(reader)
 seen={}
 for rec in profile['resources']:
  font=writer.pages[rec['pdf_page']-1]['/Resources']['/Font'][rec['alias']].get_object();semantic=profile['semantic_maps'][rec['font_program_sha256']];mapping={k:(semantic[rec['differences'][k]]if k in rec['differences']else profile['inherited_byte_maps'][rec['font_program_sha256']][k])for k in rec['byte_counts']};data=cmap_bytes(mapping)
  if id(font)in seen:
   if seen[id(font)]!=data:raise ValueError('Shared font has inconsistent resource maps')
   continue
  seen[id(font)]=data;stream=DecodedStreamObject();stream.set_data(data);font[NameObject('/ToUnicode')]=writer._add_object(stream)
 out=io.BytesIO();writer.write(out);data=out.getvalue();check=PdfReader(io.BytesIO(data))
 if len(check.pages)!=len(reader.pages):raise ValueError('Derivative page count changed')
 for original,derived in zip(reader.pages,check.pages):
  if original.get_contents().get_data()!=derived.get_contents().get_data():raise ValueError('Content stream changed')
  for key in ['/MediaBox','/CropBox','/Rotate']:
   if original.get(key)!=derived.get(key):raise ValueError('Page geometry changed')
  for alias in original['/Resources']['/Font']:
   of=original['/Resources']['/Font'][alias].get_object();df=derived['/Resources']['/Font'][alias].get_object()
   if str(of.get('/Encoding'))!=str(df.get('/Encoding')):raise ValueError('Encoding changed')
   if of.get('/FontDescriptor')and resource_identity(original,alias)!=resource_identity(derived,alias):raise ValueError('Original font program or encoding changed')
 if sha(Path(path).read_bytes())!=profile['source_hash']:raise ValueError('Original changed during build')
 return data


def extract_checked(path,profiles=None,asset_reviews=None,glyph_reviews=None,exporter='bbox',unique_glyph_assignment=False,vertical_glyph_assignment=False,link_underline_assignment=False,short_vertical_glyph_assignment=False,oblique_glyph_assignment=False,symbol_font_review=None,source_image_review=None,source_font_cmap_review=None):
    options=dict(profiles=profiles,asset_reviews=asset_reviews,glyph_reviews=glyph_reviews,exporter=exporter,unique_glyph_assignment=unique_glyph_assignment,vertical_glyph_assignment=vertical_glyph_assignment,link_underline_assignment=link_underline_assignment,short_vertical_glyph_assignment=short_vertical_glyph_assignment,oblique_glyph_assignment=oblique_glyph_assignment,symbol_font_review=symbol_font_review,source_image_review=source_image_review)
    if source_font_cmap_review is None:return _extract_checked_before_cmap(path,**options)
    if symbol_font_review is not None:raise ValueError('Combined CMap/symbol review not qualified')
    import tempfile
    review=source_font_cmap_review
    profile_hash=hashlib.sha256(json.dumps({k:v for k,v in review.items()if not k.startswith('_')},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    data=build_derivative(path,review)
    with tempfile.TemporaryDirectory(prefix='argus-local-font-cmap-')as tmp:
        native=Path(tmp)/'metadata-only.pdf';native.write_bytes(data)
        result=_extract_checked_before_cmap(path,_native_text_path=str(native),**options)
    if result['source_hash']!=review['source_hash']:raise ValueError('Original source identity lost')
    result['processing_options']['source_font_cmap_policy']='Exact source/font program/per-resource Encoding/byte usage reviewed; temporary ToUnicode metadata only; original content/geometry/programs preserved'
    result['processing_options']['source_font_cmap_profile_sha256']=profile_hash
    for page in result['pages']:
        resources=[{k:r[k]for k in ['alias','font_program_sha256','PDF_encoding_signature','byte_counts']}for r in review['resources']if r['pdf_page']==page['pdf_page']]
        page['native_evidence']['source_font_cmap']={'source_hash':review['source_hash'],'profile_sha256':profile_hash,'original_physical_page':page['pdf_page'],'resources':resources,'temporary_derivative_sha256':hashlib.sha256(data).hexdigest(),'source_content_streams_preserved':True}
    return result


# LOCAL default-off, exact-source mixed grayscale/indexed bitmap profile.
def mixed_settings_signature_v5(original, settings, inline):
    if inline and str(settings.get('/CS')) == '/DeviceGray':
        body = {'settings': {str(k): int(v) if isinstance(v, int) else str(v) for k, v in settings.items()}, 'colorspace': '/DeviceGray'}
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return stencil_settings_signature(original, settings, inline)

def validate_mixed_draw_v5(draw):
    import math
    if (type(draw.get('width')) is not int or type(draw.get('height')) is not int
            or not 0 < draw['width'] <= 10000 or not 0 < draw['height'] <= 10000
            or type(draw.get('bpc')) is not int
            or not isinstance(draw.get('matrix'), (list, tuple)) or len(draw['matrix']) != 6
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in draw['matrix'])
            or not re.fullmatch(r'[0-9a-f]{64}', draw.get('source_settings_sha256', ''))
            or not re.fullmatch(r'[0-9a-f]{64}', draw.get('source_stream_sha256', ''))):
        raise ValueError('Invalid mixed source geometry or byte binding')
    if draw.get('source_format') == 'gray':
        if draw['bpc'] not in (1, 8) or draw['colorspace_family'] != '/DeviceGray' or draw['colorspace_base'] is not None:
            raise ValueError('Unqualified mixed gray source format')
    elif draw.get('source_format') == 'indexed':
        if (draw['bpc'] not in (4, 8) or draw['colorspace_family'] != '/Indexed' or draw['colorspace_base'] != '/DeviceRGB'
                or type(draw.get('palette_hival')) is not int or not 0 <= draw['palette_hival'] < (1 << draw['bpc'])
                or not re.fullmatch(r'[0-9a-f]{64}', draw.get('source_palette_sha256', ''))):
            raise ValueError('Unqualified mixed indexed source format')
    else:
        raise ValueError('Unknown mixed source format')

def decode_mixed_inline_v5(original, args):
    from PIL import Image
    settings, data = args['settings'], args['data']
    if set(settings) != {'/W', '/H', '/BPC', '/CS'} or not isinstance(data, bytes):
        raise ValueError('Unqualified mixed inline filter/mask/decode/settings')
    width, height, bpc = int(settings['/W']), int(settings['/H']), int(settings['/BPC'])
    if not 0 < width <= 10000 or not 0 < height <= 10000:
        raise ValueError('Invalid mixed inline dimensions')
    if str(settings['/CS']) == '/DeviceGray':
        if bpc == 1:
            stride = (width + 7) // 8
            if len(data) != stride * height:
                raise ValueError('Mixed gray packed row length changed')
            pixels = bytes(255 if (data[y*stride+x//8] >> (7-x%8)) & 1 else 0 for y in range(height) for x in range(width))
        elif bpc == 8 and len(data) == width * height:
            pixels = data
        else:
            raise ValueError('Unqualified mixed gray samples')
        return Image.frombytes('L', (width, height), pixels).convert('RGB')
    if bpc not in (4, 8):
        raise ValueError('Unqualified mixed indexed bits')
    cs = original['/Resources']['/ColorSpace'][settings['/CS']].get_object()
    if len(cs) != 4 or cs[:2] != ['/Indexed', '/DeviceRGB'] or not 0 <= int(cs[2]) < (1 << bpc):
        raise ValueError('Unqualified mixed indexed colorspace')
    lookup = cs[3].get_object()
    palette = lookup.get_data() if hasattr(lookup, 'get_data') else bytes(lookup)
    if len(palette) != 3 * (int(cs[2]) + 1):
        raise ValueError('Mixed indexed palette length changed')
    stride = (width + 1) // 2 if bpc == 4 else width
    if len(data) != stride * height:
        raise ValueError('Mixed indexed row length changed')
    pixels = bytes((data[y*stride+x//2] >> (4 if x%2 == 0 else 0)) & 15 for y in range(height) for x in range(width)) if bpc == 4 else data
    if max(pixels) > int(cs[2]):
        raise ValueError('Mixed indexed sample outside palette')
    image = Image.frombytes('P', (width, height), pixels)
    image.putpalette(palette)
    return image.convert('RGB')

def verify_mixed_source_format_v5(original, settings, inline, record):
    cs = settings.get('/CS') if inline else settings.get('/ColorSpace')
    bpc = int(settings.get('/BPC') if inline else settings.get('/BitsPerComponent'))
    if inline and set(settings) != {'/W', '/H', '/BPC', '/CS'}:
        raise ValueError('Mixed inline extra settings not qualified')
    if not inline:
        if settings.get('/ImageMask') or any(k in settings for k in ['/Mask', '/SMask', '/Decode']):
            raise ValueError('Mixed XObject mask/decode not qualified')
        if settings.get('/Filter') == '/FlateDecode':
            if settings.get('/DecodeParms') is not None:
                raise ValueError('Mixed Flate predictor not qualified')
        elif settings.get('/Filter') == '/CCITTFaxDecode':
            params = settings.get('/DecodeParms')
            if (bpc != 1 or str(cs) != '/DeviceGray' or not isinstance(params, dict)
                    or set(params) != {'/K', '/Columns'} or int(params['/K']) != -1
                    or int(params['/Columns']) != int(settings['/Width'])):
                raise ValueError('Mixed CCITT source parameters not qualified')
        else:
            raise ValueError('Mixed XObject filter not qualified')
    if str(cs) != '/DeviceGray' and isinstance(cs, str):
        cs = original['/Resources']['/ColorSpace'][cs]
    cs = cs.get_object() if hasattr(cs, 'get_object') else cs
    if str(cs) == '/DeviceGray':
        if bpc not in (1, 8) or record['source_format'] != 'gray' or record['colorspace_family'] != '/DeviceGray' or record['colorspace_base'] is not None:
            raise ValueError('Mixed actual gray format differs from review')
    elif isinstance(cs, (list, tuple)) and len(cs) == 4 and cs[:2] == ['/Indexed', '/DeviceRGB']:
        lookup = cs[3].get_object() if hasattr(cs[3], 'get_object') else cs[3]
        palette = lookup.get_data() if hasattr(lookup, 'get_data') else bytes(lookup)
        if (bpc not in (4, 8) or record['source_format'] != 'indexed' or record['colorspace_family'] != '/Indexed'
                or record['colorspace_base'] != '/DeviceRGB' or int(cs[2]) != record.get('palette_hival')
                or len(palette) != 3 * (int(cs[2]) + 1) or not 0 <= int(cs[2]) < (1 << bpc)
                or hashlib.sha256(palette).hexdigest() != record.get('source_palette_sha256')):
            raise ValueError('Mixed actual indexed format differs from review')
    else:
        raise ValueError('Mixed actual source colorspace not qualified')
    if bpc != record['bpc']:
        raise ValueError('Mixed actual bits differ from review')

def validate_mixed_page_evidence_v5(review, root):
    rows = review.get('source_page_evidence')
    if not isinstance(rows, list) or {r.get('pdf_page') for r in rows} != {d.get('pdf_page') for d in review['draws']} or len(rows) != len({r.get('pdf_page') for r in rows}):
        raise ValueError('Mixed original page evidence coverage changed')
    for row in rows:
        if type(row.get('pdf_page')) is not int or not 1 <= row['pdf_page'] <= review['page_count']:
            raise ValueError('Mixed original page evidence page invalid')
        for engine in ['pdfium', 'poppler']:
            name = row.get(engine)
            if not isinstance(name, str) or Path(name).name != name:
                raise ValueError('Mixed original page evidence escaped')
            file = root / name
            if file.is_symlink() or source_hash(file) != row.get(engine + '_sha256'):
                raise ValueError('Mixed original page evidence changed')


# LOCAL default-off, exact-reviewed source Type0 metadata profile.
"""Exact reviewed source Type0 maps; default-off integration candidate only."""
from pathlib import Path
import hashlib,json,io,collections
from pypdf import PdfReader,PdfWriter
from pypdf.generic import ContentStream,DecodedStreamObject,NameObject

def type0_sha(data):return hashlib.sha256(data).hexdigest()
def type0_canon(x):
 if hasattr(x,'get_object'):x=x.get_object()
 if isinstance(x,dict):
  out={str(k):type0_canon(v)for k,v in x.items()if str(k)not in ['/Length','/Filter','/DecodeParms']}
  if hasattr(x,'get_data'):out['__decoded_sha256']=type0_sha(x.get_data())
  return out
 if isinstance(x,(list,tuple)):return[type0_canon(v)for v in x]
 if isinstance(x,bytes):return dict(bytes_sha256=type0_sha(x))
 if x is None or isinstance(x,(int,float,bool)):return x
 return str(x)
def type0_width(font,cid):
 desc=font['/DescendantFonts'][0].get_object();rows=desc.get('/W',[]);i=0
 while i<len(rows):
  first=int(rows[i]);value=rows[i+1]
  if isinstance(value,list):
   if first<=cid<first+len(value):return float(value[cid-first])
   i+=2
  else:
   if first<=cid<=int(value):return float(rows[i+2])
   i+=3
 return float(desc.get('/DW',1000))
def type0_resource_records(reader,profile):
 records=[];families=profile['families'];donors=set()
 for n,page in enumerate(reader.pages,1):
  fonts=page['/Resources'].get('/Font',{});counts=collections.defaultdict(collections.Counter);current=None;stack=[]
  for ref in fonts.values():
   font=ref.get_object();fd=font.get('/FontDescriptor');fd=fd.get_object()if fd else{}
   if font.get('/Subtype')=='/TrueType'and fd.get('/FontFile2'):donors.add(type0_sha(fd['/FontFile2'].get_object().get_data()))
  if page.get_contents()is None:continue
  for args,op in ContentStream(page.get_contents(),reader).operations:
   if op==b'q':stack.append(current)
   elif op==b'Q':
    if not stack:raise ValueError('Unbalanced font graphics state')
    current=stack.pop()
   elif op==b'Tf':current=str(args[0])
   elif op in (b'Tj',b'TJ',b"'",b'"')and current is not None:
    font=fonts[current].get_object()
    if font.get('/Subtype')!='/Type0'or font.get('/ToUnicode')or str(font.get('/BaseFont'))not in families:continue
    if font.get('/Encoding')!='/Identity-H'or len(font['/DescendantFonts'])!=1:raise ValueError('Unreviewed Type0 encoding')
    desc=font['/DescendantFonts'][0].get_object()
    if desc.get('/Subtype')!='/CIDFontType2'or desc.get('/CIDToGIDMap')not in (None,'/Identity'):raise ValueError('Unreviewed CID mapping')
    for value in(args[0]if op==b'TJ'else[args[-1]]):
     if not isinstance(value,(str,bytes)):continue
     data=value.original_bytes if hasattr(value,'original_bytes')else value if isinstance(value,bytes)else value.encode('latin1')
     if len(data)%2:raise ValueError('Incomplete two-byte CID')
     counts[current].update(int.from_bytes(data[i:i+2],'big')for i in range(0,len(data),2))
  if stack:raise ValueError('Unbalanced page graphics state')
  for alias,cids in sorted(counts.items()):
   if not cids:continue
   font=fonts[alias].get_object();family=str(font['/BaseFont']);evidence=families[family]
   for cid in cids:
    ch=evidence['map'].get(str(cid));advance=evidence['advance'].get(str(cid))
    if not isinstance(ch,str)or len(ch)!=1 or 0xD800<=ord(ch)<=0xDFFF or advance is None:raise ValueError('Incomplete reviewed CID semantics')
    if abs(type0_width(font,cid)-advance/evidence['units_per_em']*1000)>.51:raise ValueError('Source CID width differs from donor evidence')
   records.append(dict(pdf_page=n,alias=alias,base_font=family,original_font_sha256=type0_sha(json.dumps(type0_canon(font),sort_keys=True).encode()),font_program_sha256=evidence['font_program_sha256'],font_program_role='same-source embedded TrueType semantic donor; original Type0 is unembedded',PDF_encoding_signature=type0_sha(json.dumps(type0_canon(font['/Encoding']),sort_keys=True).encode()),byte_counts={str(k):v for k,v in sorted(cids.items())}))
 for family,evidence in families.items():
  if evidence['font_program_sha256']not in donors:raise ValueError('Reviewed donor font program absent from original')
 return records

def build_type0_derivative(path,profile):
 if profile.get('schema')!='argus.source-type0-cmap.v2':raise ValueError('Invalid Type0 review schema')
 if profile.get('reviewer_kind')!='codex_source_font_program_and_render_review'or not profile.get('reviewed_at'):raise ValueError('Type0 visual review provenance missing')
 if not profile.get('atlas_evidence'):raise ValueError('Type0 paired source evidence missing')
 for record in profile['atlas_evidence']:
  for engine in ['pdfium','poppler']:
   name=record[engine];f=Path(name)
   if profile.get('_evidence_root'):
    if f.name!=name:raise ValueError('Type0 render evidence escaped root')
    f=Path(profile['_evidence_root'])/name
   if f.is_symlink()or type0_sha(f.read_bytes())!=record[engine+'_sha256']:raise ValueError('Type0 source render evidence changed')
 if str(Path(path).resolve())!=profile['source']or type0_sha(Path(path).read_bytes())!=profile['source_hash']:raise ValueError('Type0 original source binding changed')
 reader=PdfReader(path)
 if len(reader.pages)!=profile['page_count']:raise ValueError('Type0 page coverage changed')
 actual=type0_resource_records(reader,profile)
 if not actual or actual!=profile['resources']:raise ValueError('Type0 font provenance or code coverage changed')
 writer=PdfWriter();writer.clone_document_from_reader(reader);groups={}
 for row in actual:
  font=writer.pages[row['pdf_page']-1]['/Resources']['/Font'][row['alias']].get_object();key=id(font);g=groups.setdefault(key,dict(font=font,family=row['base_font'],codes=set()))
  if g['family']!=row['base_font']:raise ValueError('Shared font family conflict')
  g['codes'].update(row['byte_counts'])
 for g in groups.values():
  mapping=profile['families'][g['family']]['map'];entries=[f'<{int(k):04X}> <{mapping[k].encode("utf-16-be").hex().upper()}>'for k in sorted(g['codes'],key=int)];lines=['/CIDInit /ProcSet findresource begin','12 dict begin','begincmap','/CIDSystemInfo << /Registry (ReviewedSource) /Ordering (UCS) /Supplement 0 >> def','/CMapName /ExactReviewedType0 def','/CMapType 2 def','1 begincodespacerange','<0000> <FFFF>','endcodespacerange']
  for i in range(0,len(entries),100):part=entries[i:i+100];lines +=[f'{len(part)} beginbfchar',*part,'endbfchar']
  data=('\n'.join(lines+['endcmap','CMapName currentdict /CMap defineresource pop','end','end'])+'\n').encode();obj=DecodedStreamObject();obj.set_data(data);g['font'][NameObject('/ToUnicode')]=writer._add_object(obj)
 buf=io.BytesIO();writer.write(buf);data=buf.getvalue();after=PdfReader(io.BytesIO(data))
 if len(reader.pages)!=len(after.pages):raise ValueError('Derivative page count changed')
 for a,b in zip(reader.pages,after.pages):
  if(a.get_contents().get_data()if a.get_contents()is not None else b'')!=(b.get_contents().get_data()if b.get_contents()is not None else b''):raise ValueError('Source content changed')
  for key in ['/MediaBox','/CropBox','/Rotate']:
   if type0_canon(a.get(key))!=type0_canon(b.get(key)):raise ValueError('Source geometry changed')
  af=a['/Resources'].get('/Font',{});bf=b['/Resources'].get('/Font',{})
  if set(af)!=set(bf):raise ValueError('Source font inventory changed')
  for alias in af:
   x=af[alias].get_object();y=bf[alias].get_object();xx=type0_canon(x);yy=type0_canon(y)
   if not x.get('/ToUnicode')and y.get('/ToUnicode'):
    if x.get('/Subtype')!='/Type0'or str(x.get('/BaseFont'))not in profile['families']:raise ValueError('Unreviewed mapping addition')
    yy.pop('/ToUnicode')
   if xx!=yy:raise ValueError('Original font data changed')
 if type0_sha(Path(path).read_bytes())!=profile['source_hash']:raise ValueError('Original changed during metadata build')
 return data

_original_singlebyte_cmap_builder=build_derivative
def build_derivative(path,profile):
    if profile.get('schema')=='argus.source-type0-cmap.v2':return build_type0_derivative(path,profile)
    return _original_singlebyte_cmap_builder(path,profile)

_type0_extract_checked_before_limitations=extract_checked
import functools
@functools.wraps(_type0_extract_checked_before_limitations)
def extract_checked(path,*args,**options):
    result=_type0_extract_checked_before_limitations(path,*args,**options)
    review=options.get('source_font_cmap_review')
    if review and review.get('schema')=='argus.source-type0-cmap.v2':
        assets=source_scoped_raster_reviews(options.get('asset_reviews')or{},result['source_hash'])
        for page in result['pages']:
            page['native_evidence'].setdefault('source_font_cmap',{})['font_program_role']='Same-source embedded TrueType semantic donor; original Type0 font is unembedded. Original font data remains unchanged.'
            ids=page['native_evidence'].get('reviewed_raster_assets',[])
            if ids:
                limits=list(dict.fromkeys(v for identity in ids for v in assets[identity].get('source_limitations',[])))
                page['visual_review']={'kind':'codex_visual_source_asset_review','source_limitations':limits,'asset_identities':ids,'reviewed_at':max(assets[i]['reviewed_at']for i in ids)}
    return result
# LOCAL explicit review variants for identical pixels in separately reviewed sources.
def select_source_raster_review(identity,review,source_digest):
    variants=review.get('source_review_variants')
    if variants is None:return review
    if not isinstance(variants,dict)or not variants or not isinstance(review.get('source_scope'),list)or set(variants)!=set(review['source_scope']):
        raise ValueError('Source raster variants have invalid scope')
    for digest,variant in variants.items():
        if (not isinstance(digest,str)or not re.fullmatch(r'[0-9a-f]{64}',digest)
                or not isinstance(variant,dict)or variant.get('source_scope')!=[digest]
                or variant.get('identity')!=identity or 'source_review_variants'in variant
                or variant.get('reviewer_kind')!='codex_visual_asset_review' or not variant.get('reviewed_at')):
            raise ValueError('Source raster variant identity/review binding changed')
    return variants.get(source_digest,review)

_original_source_scoped_raster_reviews=source_scoped_raster_reviews
def source_scoped_raster_reviews(reviews,source_digest):
    selected={identity:select_source_raster_review(identity,review,source_digest)for identity,review in reviews.items()}
    return _original_source_scoped_raster_reviews(selected,source_digest)


# Default-off exact-source embedded CID metadata adapter. No source/index writes.
EMBEDDED_CID_SCHEMA = 'argus.source-embedded-cid-cmap.v1'
EMBEDDED_CID_SOURCE = '/Users/rick/Mounts/RAG_Pool/Library/Vendor Data/Honeywell/Honeywell Edge UIO/Hardware planner.pdf'
EMBEDDED_CID_SOURCE_SHA = 'e91b5e15ca5c97121a862da93b1fa93cb128a072f22f075ea55d3abbeb90c349'
EMBEDDED_CID_REFERENCE_SHA = 'c34ec37cac4a06be4d3c6662945adb3130f7abfd8e4ebd48f548026b525a19df'
EMBEDDED_CID_MAP_SHA = 'e343975ba848c8940117b8a353271917ede9bcada9878586a49965ce427eaa71'
EMBEDDED_CID_PROOF_SHA = '405b7982365526012092503dd189e0e6927db72ee35cd38c407d26f9860f63a4'

def embedded_cid_program(font):
    desc=font['/DescendantFonts'][0].get_object();fd=desc.get('/FontDescriptor');fd=fd.get_object()if fd else{}
    keys=[k for k in ['/FontFile','/FontFile2','/FontFile3']if k in fd]
    if len(keys)!=1:raise ValueError('Embedded CID font program absent or ambiguous')
    return type0_sha(fd[keys[0]].get_object().get_data())

def embedded_cid_records(reader,profile):
    records=[];used_maps=set()
    for n,page in enumerate(reader.pages,1):
        fonts=page['/Resources'].get('/Font',{});counts=collections.defaultdict(collections.Counter);current=None;stack=[]
        for ref in page['/Resources'].get('/XObject',{}).values():
            if ref.get_object().get('/Subtype')=='/Form':raise ValueError('Unreviewed embedded CID form scope')
        for args,op in ContentStream(page.get_contents(),reader).operations:
            if op==b'q':stack.append(current)
            elif op==b'Q':
                if not stack:raise ValueError('Unbalanced embedded CID graphics state')
                current=stack.pop()
            elif op==b'Tf':current=str(args[0])
            elif op in (b'Tj',b'TJ',b"'",b'"')and current is not None:
                font=fonts[current].get_object()
                if font.get('/Subtype')!='/Type0'or font.get('/ToUnicode'):continue
                if font.get('/Encoding')!='/Identity-H'or len(font['/DescendantFonts'])!=1:raise ValueError('Unreviewed embedded CID encoding')
                desc=font['/DescendantFonts'][0].get_object()
                if desc.get('/Subtype')not in ['/CIDFontType0','/CIDFontType2']or desc.get('/CIDToGIDMap')not in [None,'/Identity']:raise ValueError('Unreviewed embedded CID glyph mapping')
                h=embedded_cid_program(font)
                if h not in profile['maps']:raise ValueError('Embedded CID font not reviewed')
                used_maps.add(h)
                for value in(args[0]if op==b'TJ'else[args[-1]]):
                    if not isinstance(value,(str,bytes)):continue
                    data=value.original_bytes if hasattr(value,'original_bytes')else value if isinstance(value,bytes)else value.encode('latin1')
                    if len(data)%2:raise ValueError('Incomplete embedded CID code')
                    counts[current].update(int.from_bytes(data[i:i+2],'big')for i in range(0,len(data),2))
        if stack:raise ValueError('Unbalanced embedded CID page graphics state')
        for alias,cids in sorted(counts.items()):
            if not cids:continue
            font=fonts[alias].get_object();h=embedded_cid_program(font)
            for cid in cids:
                ch=profile['maps'][h].get(str(cid))
                if not isinstance(ch,str)or len(ch)!=1 or 0xD800<=ord(ch)<=0xDFFF:raise ValueError('Incomplete embedded CID semantics')
            records.append(dict(pdf_page=n,alias=alias,base_font=str(font['/BaseFont']),original_font_sha256=type0_sha(json.dumps(type0_canon(font),sort_keys=True).encode()),font_program_sha256=h,PDF_encoding_signature=type0_sha(json.dumps(type0_canon(font['/Encoding']),sort_keys=True).encode()),byte_counts={str(k):v for k,v in sorted(cids.items())}))
    if used_maps!=set(profile['maps']):raise ValueError('Embedded CID font coverage changed')
    return records

def build_embedded_cid_derivative(path,profile):
    if profile.get('schema')!=EMBEDDED_CID_SCHEMA:raise ValueError('Unknown embedded CID schema')
    if (profile.get('reviewer_kind')!='codex_source_font_program_and_render_review'or not profile.get('reviewed_at')or not profile.get('atlas_evidence')):raise ValueError('Embedded CID paired visual provenance missing')
    if str(Path(path).resolve())!=EMBEDDED_CID_SOURCE or profile.get('source')!=EMBEDDED_CID_SOURCE or profile.get('source_hash')!=EMBEDDED_CID_SOURCE_SHA or type0_sha(Path(path).read_bytes())!=EMBEDDED_CID_SOURCE_SHA:raise ValueError('Embedded CID original source binding changed')
    maps=profile.get('maps',{})
    if type0_sha(json.dumps(maps,sort_keys=True,separators=(',',':')).encode())!=EMBEDDED_CID_MAP_SHA:raise ValueError('Embedded CID reviewed semantic map changed')
    ref=profile.get('reference',{});reference=Path(ref.get('source',''))
    if reference.is_symlink()or not reference.is_file()or ref.get('source_hash')!=EMBEDDED_CID_REFERENCE_SHA or type0_sha(reference.read_bytes())!=EMBEDDED_CID_REFERENCE_SHA:raise ValueError('Embedded CID exact revision reference changed')
    if ref.get('publication')!='HWDOC-X430-en-U'or ref.get('date')!='June 2025'or ref.get('page_count')!=220:raise ValueError('Embedded CID reference revision changed')
    proof=profile.get('reference_glyph_proof',{})
    if proof.get('sha256')!=EMBEDDED_CID_PROOF_SHA:raise ValueError('Embedded CID glyph proof pin changed')
    root=Path(profile.get('_evidence_root',''))
    name=proof.get('file','')
    if not name or Path(name).name!=name:raise ValueError('Embedded CID glyph proof escaped evidence root')
    f=root/name
    if f.is_symlink()or type0_sha(f.read_bytes())!=EMBEDDED_CID_PROOF_SHA:raise ValueError('Embedded CID glyph proof changed')
    for record in profile['atlas_evidence']:
        for engine in ['pdfium','poppler']:
            name=record[engine]
            if not name or Path(name).name!=name:raise ValueError('Embedded CID render escaped evidence root')
            f=root/name
            if f.is_symlink()or type0_sha(f.read_bytes())!=record[engine+'_sha256']:raise ValueError('Embedded CID paired render changed')
    reader=PdfReader(path)
    if len(reader.pages)!=220 or profile.get('page_count')!=220:raise ValueError('Embedded CID physical page coverage changed')
    actual=embedded_cid_records(reader,profile)
    if not actual or actual!=profile.get('resources'):raise ValueError('Embedded CID original font/usage provenance changed')
    writer=PdfWriter();writer.clone_document_from_reader(reader);groups={}
    for row in actual:
        font=writer.pages[row['pdf_page']-1]['/Resources']['/Font'][row['alias']].get_object();g=groups.setdefault(id(font),dict(font=font,h=row['font_program_sha256'],codes=set()))
        if g['h']!=row['font_program_sha256']:raise ValueError('Embedded CID shared program conflict')
        g['codes'].update(row['byte_counts'])
    for g in groups.values():
        mapping=maps[g['h']];entries=[f'<{int(k):04X}> <{mapping[k].encode("utf-16-be").hex().upper()}>'for k in sorted(g['codes'],key=int)];lines=['/CIDInit /ProcSet findresource begin','12 dict begin','begincmap','/CIDSystemInfo << /Registry (SourceReviewed) /Ordering (UCS) /Supplement 0 >> def','/CMapName /ExactReviewedEmbeddedCID def','/CMapType 2 def','1 begincodespacerange','<0000> <FFFF>','endcodespacerange']
        for i in range(0,len(entries),100):part=entries[i:i+100];lines +=[f'{len(part)} beginbfchar',*part,'endbfchar']
        stream=DecodedStreamObject();stream.set_data(('\n'.join(lines+['endcmap','CMapName currentdict /CMap defineresource pop','end','end'])+'\n').encode());g['font'][NameObject('/ToUnicode')]=writer._add_object(stream)
    buf=io.BytesIO();writer.write(buf);data=buf.getvalue();after=PdfReader(io.BytesIO(data))
    if len(after.pages)!=len(reader.pages):raise ValueError('Embedded CID derivative page coverage changed')
    for a,b in zip(reader.pages,after.pages):
        if a.get_contents().get_data()!=b.get_contents().get_data():raise ValueError('Embedded CID source paint changed')
        for key in ['/MediaBox','/CropBox','/Rotate']:
            if type0_canon(a.get(key))!=type0_canon(b.get(key)):raise ValueError('Embedded CID source geometry changed')
        af=a['/Resources'].get('/Font',{});bf=b['/Resources'].get('/Font',{})
        if set(af)!=set(bf):raise ValueError('Embedded CID font inventory changed')
        for alias in af:
            x=af[alias].get_object();y=bf[alias].get_object();xx=type0_canon(x);yy=type0_canon(y)
            if not x.get('/ToUnicode')and y.get('/ToUnicode'):
                if x.get('/Subtype')!='/Type0'or embedded_cid_program(x)not in maps:raise ValueError('Unreviewed embedded CID Unicode addition')
                yy.pop('/ToUnicode')
            if xx!=yy:raise ValueError('Embedded CID original font data changed')
    if type0_sha(Path(path).read_bytes())!=EMBEDDED_CID_SOURCE_SHA:raise ValueError('Embedded CID source changed during extraction')
    return data

_embedded_cid_prior_build=build_derivative
@functools.wraps(_embedded_cid_prior_build)
def build_derivative(path,profile):
    if profile.get('schema')==EMBEDDED_CID_SCHEMA:return build_embedded_cid_derivative(path,profile)
    return _embedded_cid_prior_build(path,profile)

_embedded_cid_prior_extract=extract_checked
@functools.wraps(_embedded_cid_prior_extract)
def extract_checked(path,*args,**options):
    result=_embedded_cid_prior_extract(path,*args,**options);profile=options.get('source_font_cmap_review')
    if profile and profile.get('schema')==EMBEDDED_CID_SCHEMA:
        assets=source_scoped_raster_reviews(options.get('asset_reviews')or{},result['source_hash'])
        for page in result['pages']:
            evidence=page['native_evidence']['source_font_cmap'];evidence.update(font_program_role='Original embedded source CID outlines retained; exact-revision reference supplies uniquely matched missing Unicode semantics.',reference_source_hash=EMBEDDED_CID_REFERENCE_SHA,reference_glyph_proof_sha256=EMBEDDED_CID_PROOF_SHA)
            ids=page['native_evidence'].get('reviewed_raster_assets',[])
            if ids:
                limits=[]
                for identity in ids:
                    asset=assets[identity]
                    if profile['source_hash']not in asset.get('source_scope',[])or asset.get('reviewer_kind')!='codex_visual_asset_review'or not asset.get('source_limitations'):raise ValueError('Embedded CID raster limitations lack source provenance')
                    limits.extend(asset['source_limitations'])
                page['visual_review']={'kind':'codex_visual_source_asset_review','reviewed_at':profile['reviewed_at'],'source_limitations':list(dict.fromkeys(limits)),'asset_identities':ids}
    return result

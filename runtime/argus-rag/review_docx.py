"""Exact-source OOXML recovery with structural locators, never invented PDF pages.

Native table cells and run formatting survive extraction. External/unsupported
content and unreviewed drawings fail closed. No package rewriting or Office UI.
"""
from pathlib import Path, PurePosixPath
import collections, hashlib, json, os, posixpath, zipfile
import xml.etree.ElementTree as ET
from review_readiness import NotReady, digest

W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
A='http://schemas.openxmlformats.org/drawingml/2006/main'
P='http://schemas.openxmlformats.org/package/2006/relationships'
NS={'w':W,'r':R,'a':A}

def selection(path):
    root=os.environ.get('ARGUS_REVIEW_STATE_DIR')
    if not root:return None
    config=Path(root)/'docx-recovery-cohort.json'
    if not config.is_file():return None
    if config.is_symlink() or config.stat().st_size>1024*1024:raise NotReady('DOCX recovery selection is invalid')
    cfg=json.loads(config.read_text())
    if cfg.get('schema')!='argus.docx-recovery-cohort.v1':raise NotReady('DOCX recovery schema is invalid')
    entry=cfg.get('sources',{}).get(str(Path(path).resolve()))
    if entry is None:return None
    if Path(path).suffix.lower()!='.docx' or digest(path)!=entry.get('source_hash'):raise NotReady('DOCX source/hash changed')
    return Path(root),entry

def supported(path, expected_hash):
    try:
        chosen=selection(path)
        return bool(chosen and chosen[1]['source_hash']==expected_hash)
    except (OSError,ValueError,NotReady):return False

def _xml(data):
    if b'<!DOCTYPE' in data or b'<!ENTITY' in data:raise NotReady('DOCX XML entities require review')
    return ET.fromstring(data)

def _inline(paragraph, rels, package, reviews, assets, location):
    parts=[];formats=[];drawings=[]
    for child in paragraph:
        if child.tag==f'{{{W}}}pPr':continue
        if child.tag!=f'{{{W}}}r':raise NotReady('Unsupported DOCX paragraph wrapper: '+child.tag)
        prop=child.find('w:rPr',NS);style={}
        if prop is not None:
            for element in prop:
                key=element.tag.rsplit('}',1)[-1]
                if key in {'vanish','webHidden','strike','dstrike','rPrChange'}:raise NotReady('DOCX hidden/revision text requires review')
                if key in {'b','i','u','vertAlign','highlight','shd','color'}:style[key]=dict(element.attrib)
        run=[]
        for element in child:
            kind=element.tag.rsplit('}',1)[-1]
            if kind=='rPr':continue
            if kind=='t':run.append(element.text or '')
            elif kind=='tab':run.append('\t')
            elif kind=='br':run.append('\n')
            elif kind=='drawing':
                blips=element.findall('.//a:blip',NS)
                if len(blips)!=1:raise NotReady('DOCX drawing identity is ambiguous')
                blip=blips[0]
                if blip.get(f'{{{R}}}link'):raise NotReady('External DOCX image not fetched')
                rid=blip.get(f'{{{R}}}embed');target=rels.get(rid)
                if not target or target['mode']=='External':raise NotReady('DOCX drawing relationship unavailable')
                name=target['part'];data=package.read(name)
                if not (data.startswith(b'\x89PNG\r\n\x1a\n') or data.startswith(b'\xff\xd8\xff')):raise NotReady('DOCX picture format needs separate qualified handling')
                sha=hashlib.sha256(data).hexdigest();review=reviews.get(name)
                if not review or review.get('part_sha256')!=sha:raise NotReady('DOCX image requires exact-part visual review: '+name)
                evidence=assets/review['render_file']
                if Path(review['render_file']).name!=review['render_file'] or evidence.is_symlink() or digest(evidence)!=review.get('render_sha256') or review.get('render_sha256')!=sha:raise NotReady('DOCX image evidence changed')
                if review.get('reviewer_kind')!='codex_visual_asset_review' or not review.get('reviewed_at') or not review.get('text'):raise NotReady('DOCX image provenance missing')
                drawings.append({'text':review['text'],'part':name,'part_sha256':sha,'source_locator':location+' / image '+rid,'content_layer':'source','label':'docx_reviewed_drawing'})
            else:raise NotReady('Unsupported DOCX inline content: '+kind)
        value=''.join(run);start=sum(map(len,parts));parts.append(value)
        if value and style:formats.append({'start':start,'end':start+len(value),'run_properties':style})
    return ''.join(parts),formats,drawings

def extract_selected(path,state=lambda value:None):
    chosen=selection(path)
    if chosen is None:raise NotReady('DOCX recovery requires an exact source/hash selection')
    root,entry=chosen;expected=entry['source_hash'];state('INGESTING');blocks=[];native_parts=[];table_count=0;row_count=0;cell_count=0;drawings_count=0;merge_records=[]
    try:
        with zipfile.ZipFile(path) as package:
            names=package.namelist()
            if len(names)!=len(set(names)) or len(names)>10000:raise NotReady('DOCX package members are ambiguous or oversized')
            if any(info.file_size>32*1024*1024 for info in package.infolist()) or sum(info.file_size for info in package.infolist())>80*1024*1024:raise NotReady('DOCX expanded package exceeds recovery limits')
            if any(n.startswith('/') or '..' in PurePosixPath(n).parts for n in names):raise NotReady('DOCX package path is unsafe')
            document=_xml(package.read('word/document.xml'));
            if 'word/styles.xml' in names and any(x.tag.rsplit('}',1)[-1] in {'vanish','webHidden','strike','dstrike'} for x in _xml(package.read('word/styles.xml')).iter()):raise NotReady('DOCX inherited hidden/revision styling requires review')
            body=document.find('w:body',NS)
            if body is None:raise NotReady('DOCX body missing')
            if any(x.tag.rsplit('}',1)[-1] in {'ins','del','moveFrom','moveTo','altChunk','fldChar','instrText','txbxContent','footnoteReference','endnoteReference','sectPrChange','sdt'} for x in document.iter()):raise NotReady('DOCX revision/field/embedded content requires qualified handling')
            rels={}
            if 'word/_rels/document.xml.rels' in names:
                for item in _xml(package.read('word/_rels/document.xml.rels')):
                    target=item.get('Target','');part=posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'word/'+target)
                    rels[item.get('Id')]={'part':part,'mode':item.get('TargetMode'),'type':item.get('Type','')}
                    if any(word in item.get('Type','').rsplit('/',1)[-1] for word in ['header','footer','footnote','endnote','comments']):raise NotReady('DOCX auxiliary story requires qualified extraction')
            def add(text,items,locator,raw):
                nonlocal drawings_count
                native_parts.append(raw);drawings=[x for x in items if x.get('label')=='docx_reviewed_drawing'];drawings_count+=len(drawings)
                if drawings:text+='\n'+'\n'.join('Embedded source drawing: '+d['text'] for d in drawings)
                if text.strip():blocks.append({'source_format':'docx','source_block':len(blocks)+1,'source_locator':locator,'text':text,'items':items,'processed':True,'quality_state':'verified','extraction_method':'ooxml_native_cells_and_runs+hash_bound_visual_assets'})
            def nested_table(element, locator, depth=0):
                nonlocal table_count,row_count,cell_count
                if depth>8:raise NotReady('DOCX nested table depth exceeds qualified bound')
                table_count+=1;table_number=table_count;lines=[];items=[];raws=[];active_merges={}
                for ri,row in enumerate(element.findall('w:tr',NS),1):
                    row_count+=1
                    if any(n.tag.rsplit('}',1)[-1] not in {'trPr','tc'} for n in row):raise NotReady('Unsupported DOCX row wrapper')
                    rowprop=row.find('w:trPr',NS)
                    if rowprop is not None and any(n.tag.rsplit('}',1)[-1]in {'gridBefore','gridAfter'}and n.get(f'{{{W}}}val','0')!='0'for n in rowprop):raise NotReady('DOCX skipped grid columns need separate qualification')
                    values=[];logical_column=1;next_merges={}
                    for ci,cell in enumerate(row.findall('w:tc',NS),1):
                        cell_count+=1;loc=locator+f' / table {table_number} / row {ri} / cell {ci}';prop=cell.find('w:tcPr',NS)
                        span=1;vertical=None;anchor=None
                        if prop is not None:
                            if any(n.tag.rsplit('}',1)[-1]in {'hMerge','tcPrChange'}for n in prop):raise NotReady('DOCX legacy/revised merge needs separate qualification')
                            horizontal=prop.find('w:gridSpan',NS);vm=prop.find('w:vMerge',NS)
                            if horizontal is not None or vm is not None:
                                if entry.get('merge_policy')!='explicit_grid_and_vertical_v1':raise NotReady('DOCX merged/revised table cell needs qualified handling')
                                if horizontal is not None:
                                    value=horizontal.get(f'{{{W}}}val','')
                                    if not value.isdecimal()or not 1<=int(value)<=128:raise NotReady('DOCX invalid explicit grid span')
                                    span=int(value)
                                if vm is not None:
                                    vertical=vm.get(f'{{{W}}}val','continue')
                                    if vertical not in {'restart','continue'}:raise NotReady('DOCX unknown vertical merge value')
                                    if vertical=='continue':
                                        prior=active_merges.get(logical_column)
                                        if prior is None or prior['span']!=span:raise NotReady('DOCX vertical merge lacks matching explicit anchor')
                                        anchor=prior['anchor']
                                    else:anchor=loc
                                    next_merges[logical_column]={'span':span,'anchor':anchor}
                                cell_merge_rec={'source_locator':loc,'table':table_number,'row':ri,'source_cell_ordinal':ci,'column_start':logical_column,'column_end':logical_column+span-1,'declared_grid_span':span,'vertical_merge':vertical,'merge_anchor':anchor}
                                merge_records.append(cell_merge_rec)
                        texts=[];formats=[];descendants=[];cell_raw_start=len(raws)
                        for child_index,child in enumerate(cell,1):
                            if child.tag==f'{{{W}}}tcPr':continue
                            if child.tag==f'{{{W}}}p':
                                value,fmt,drawings=_inline(child,rels,package,entry.get('images',{}),root/'docx-image-reviews',loc+f' / paragraph child {child_index}')
                                texts.append(value);raws.append(value);formats.append(fmt);descendants+=drawings
                            elif child.tag==f'{{{W}}}tbl':
                                value,nested_items,raw=nested_table(child,loc+f' / nested table child {child_index}',depth+1)
                                texts.append('Nested source table:\n'+value);raws.append(raw);descendants+=nested_items
                            else:raise NotReady('Nested/unsupported DOCX table content')
                        cell_raw=''.join(raws[cell_raw_start:]);literal_repeat=False
                        if vertical=='continue':
                            if descendants:raise NotReady('DOCX continuation cell contains hidden or ambiguous content')
                            if cell_raw.strip():
                                if entry.get('continuation_value_policy')!='preserve_exact_anchor_repetition_v1'or cell_raw!=prior.get('raw'):raise NotReady('DOCX continuation cell contains hidden or ambiguous content')
                                literal_repeat=True
                            next_merges[logical_column]['raw']=prior.get('raw','')
                        elif vertical=='restart':next_merges[logical_column]['raw']=cell_raw
                        if vertical:
                            cell_merge_rec['literal_continuation_repeats_anchor']=literal_repeat
                            cell_merge_rec['literal_cell_text_sha256']=hashlib.sha256(cell_raw.encode()).hexdigest()
                        value='\n'.join(texts);description=f'Columns {logical_column}-{logical_column+span-1}, source cell {ci}'
                        if vertical:description+=f', vertical merge {vertical}, anchor {anchor}'
                        values.append(description+': '+value.replace('|','\\|').replace('\n',' / '))
                        items.append({'text':value,'source_locator':loc,'table':table_number,'row':ri,'column':logical_column,'column_end':logical_column+span-1,'source_cell_ordinal':ci,'declared_grid_span':span,'vertical_merge':vertical,'merge_anchor':anchor,'literal_continuation_repeats_anchor':literal_repeat,'cell_paragraph_run_properties':formats,'cell_properties_xml':ET.tostring(prop,encoding='unicode')if prop is not None else None,'label':'docx_table_cell','content_layer':'source'});items+=descendants;logical_column+=span
                    active_merges=next_merges
                    grid=element.find('w:tblGrid',NS)
                    if grid is not None and len(grid)and logical_column-1!=len(grid):raise NotReady('DOCX row grid coverage differs from declared grid')
                    lines.append(f'Table {table_number}, row {ri} | '+' | '.join(values))
                return '\n'.join(lines),items,''.join(raws)
            for body_index,element in enumerate(body,1):
                kind=element.tag.rsplit('}',1)[-1];locator=f'word/document.xml / body element {body_index}'
                if kind=='sectPr':continue
                if kind=='p':
                    value,fmt,drawings=_inline(element,rels,package,entry.get('images',{}),root/'docx-image-reviews',locator);items=[{'text':value,'source_locator':locator,'label':'docx_paragraph','run_properties':fmt,'content_layer':'source'}]+drawings;add(value,items,locator,value)
                elif kind=='tbl' and entry.get('nested_table_policy')=='source_bound_recursive_cells_v1':
                    value,items,raw=nested_table(element,locator);add(value,items,locator,raw)
                elif kind=='tbl':
                    table_count+=1;table_rows=element.findall('w:tr',NS);lines=[];items=[];raws=[]
                    for ri,row in enumerate(table_rows,1):
                        values=[];cells=row.findall('w:tc',NS);row_count+=1
                        if any(x.tag.rsplit('}',1)[-1] not in {'trPr','tc'} for x in row):raise NotReady('Unsupported DOCX row wrapper')
                        for ci,cell in enumerate(cells,1):
                            cell_count+=1;loc=locator+f' / table {table_count} / row {ri} / cell {ci}';prop=cell.find('w:tcPr',NS)
                            if prop is not None and any(x.tag.rsplit('}',1)[-1] in {'gridSpan','vMerge','hMerge','tcPrChange'} for x in prop):raise NotReady('DOCX merged/revised table cell needs qualified handling')
                            texts=[];formats=[];drawing_items=[]
                            for child in cell:
                                if child.tag==f'{{{W}}}tcPr':continue
                                if child.tag!=f'{{{W}}}p':raise NotReady('Nested/unsupported DOCX table content')
                                value,fmt,drawings=_inline(child,rels,package,entry.get('images',{}),root/'docx-image-reviews',loc);texts.append(value);raws.append(value);formats.append(fmt);drawing_items+=drawings
                            value='\n'.join(texts);values.append(value.replace('|','\\|').replace('\n',' / '));items.append({'text':value,'source_locator':loc,'table':table_count,'row':ri,'column':ci,'cell_paragraph_run_properties':formats,'cell_properties_xml':ET.tostring(prop,encoding='unicode') if prop is not None else None,'label':'docx_table_cell','content_layer':'source'});items+=drawing_items
                        lines.append(f'Table {table_count}, row {ri} | '+' | '.join(f'Column {i}: {value}' for i,value in enumerate(values,1)))
                    add('\n'.join(lines),items,locator,''.join(raws))
                else:raise NotReady('Unsupported DOCX body content: '+kind)
            original=''.join((x.text or '') if x.tag==f'{{{W}}}t' else '\t' if x.tag==f'{{{W}}}tab' else '\n' for run in document.iter(f'{{{W}}}r') for x in run if x.tag in {f'{{{W}}}t',f'{{{W}}}tab',f'{{{W}}}br'})
            if original!=''.join(native_parts):raise NotReady('DOCX native text conservation failed')
            if entry.get('nested_table_policy')=='source_bound_recursive_cells_v1' and not original.strip():raise NotReady('DOCX has no usable native source text','FAILED')
            if not blocks:raise NotReady('DOCX has no usable body content','FAILED')
            if drawings_count!=len(document.findall('.//a:blip',NS)):raise NotReady('DOCX drawing coverage incomplete')
    except (zipfile.BadZipFile,ET.ParseError,KeyError,ValueError,OSError) as exc:raise NotReady('DOCX package extraction failed: '+str(exc)) from exc
    if digest(path)!=expected:raise NotReady('DOCX source changed during recovery')
    manifest={'schema':'argus.docx.blocks.v1','source_format':'docx','source_hash':expected,'source_readable':True,'quality_state':'verified','unit_count':len(blocks),'blocks':blocks,'warnings':[],'native_evidence':{'xml_text_characters':sum(len(x.text or '') for x in document.iter(f'{{{W}}}t')),'flow_text_characters':len(original),'xml_text_sha256':hashlib.sha256(original.encode()).hexdigest(),'text_conservation':True,'tables':table_count,'rows':row_count,'cells':cell_count,'reviewed_drawings':drawings_count},'processing_options':{'engine':'ooxml_native_source_blocks_v1','pagination':'No physical page count or PDF page numbers claimed; original XML block/table/cell locators preserved','source_package_unchanged':True,'semantic_limit':'No inferred missing values; unknown/revised/hidden/merged content fails closed'}}
    if entry.get('nested_table_policy')=='source_bound_recursive_cells_v1'and entry.get('merge_policy')=='explicit_grid_and_vertical_v1':
        manifest['native_evidence']['explicit_merge_records']=merge_records
        manifest['processing_options']['semantic_limit']='Explicit source grid spans and vertical merge anchors retained; no value propagation. Unknown/deprecated/revised/hidden content fails closed.'
    return '\n\n'.join(b['text'] for b in blocks),manifest

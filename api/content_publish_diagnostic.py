"""Dedicated-composer read-only snapshot and conservative structural emptiness.

No input, navigation, reload, closure, upload, browser storage or credentials.
Whitespace/zero-width text alone never authorizes an empty classification.
"""
import json
from pathlib import Path

BODY = 'div.tiptap.ProseMirror.skool-editor[contenteditable="true"]'

def classify(value):
    text=value.get('text_content')
    shape=value.get('shape')
    if not isinstance(text,str) or not isinstance(shape,list):
        return 'unverified'
    if text:
        return 'existing_content_preserve'
    if value.get('media_count',1) != 0:
        return 'existing_content_preserve'
    if not shape:
        return 'structural_empty'
    if len(shape)==1 and shape[0].get('tag')=='p':
        children=shape[0].get('children')
        if children==[] or (isinstance(children,list) and len(children)==1 and children[0].get('tag')=='br' and children[0].get('children')==[]):
            return 'structural_empty'
    return 'existing_structure_preserve'


def read_editor(control):
    return control.evaluate('''e=>{
      const shape=n=>n.nodeType===Node.TEXT_NODE?{tag:'#text',text:n.nodeValue}:({tag:n.tagName.toLowerCase(),classes:n.className,placeholder:n.getAttribute('data-placeholder'),children:Array.from(n.childNodes).map(shape)});
      return {inner_text:e.innerText,text_content:e.textContent,html:e.innerHTML,shape:Array.from(e.childNodes).map(shape),media_count:e.querySelectorAll('img,video,audio,iframe,object,input').length};
    }''')


def snapshot(page,runtime):
    if page.url.rstrip('/')!='https://www.skool.com/aiworkshop':
        raise RuntimeError('Exact dedicated group page required')
    title=page.locator('input[placeholder="Title"]')
    body=page.locator(BODY)
    if title.count()!=1 or body.count()!=1 or not title.is_visible() or not body.is_visible():
        raise RuntimeError('Observed dedicated composer is absent or ambiguous')
    observed=read_editor(body)
    observed.update(title=title.input_value(),inner_text_codepoints=[f'U+{ord(c):04X}' for c in observed['inner_text']],
                    text_content_codepoints=[f'U+{ord(c):04X}' for c in observed['text_content']])
    observed['classification']=classify(observed)
    if observed['title']:
        observed['classification']='existing_content_preserve'
    runtime=Path(runtime);picture=runtime/'composer-diagnostic.png';page.screenshot(path=str(picture),full_page=False,mask=[page.locator('input[type="password"]')]);picture.chmod(0o600)
    path=runtime/'composer-diagnostic.json';path.write_text(json.dumps(observed,indent=2));path.chmod(0o600)
    return {'state':'readonly_composer_diagnostic','classification':observed['classification'],
            'snapshot_reference':str(path),'screenshot_reference':str(picture),'text_entries':0,'uploads':0,'posts':0}

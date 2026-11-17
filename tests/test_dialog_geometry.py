"""Offline layout regression using the real conversation CSS and position owners."""
import json
import os
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get('DIALOG_GEOMETRY_SOURCE', ROOT))
CSS_ROOT = Path(os.environ.get('DIALOG_GEOMETRY_CSS_ROOT', ROOT))
HTML = '''<html><body class="biggy-brand"><div class="layout sidebar-collapsed workspace-panel-collapsed"><main class="main"><div id="mainChat" class="main-view active biggy-brand-iwo biggy-rag-panel-off" style="height:100vh;width:100%;overflow:hidden"><div style="width:calc(100% + 100px);height:1px"></div><section id="biggyArgusConversationLane" class="biggy-argus-conversation-lane"><div class="biggy-argus-conversation-heading">CONVERSATION // LIVE</div><div class="biggy-argus-conversation-turns"><article class="biggy-argus-dialog is-biggy"><div class="biggy-argus-dialog-role">BIGGY</div><div class="biggy-argus-dialog-copy">Response</div></article></div></section></div></main></div><div id="composerWrap" style="position:fixed;top:calc(100vh - 114px);height:114px;width:100%"></div></body></html>'''


def test_conversation_geometry_through_voice_display_transitions():
    pw = pytest.importorskip('playwright.sync_api')
    brand = (SOURCE / 'static/biggy-brand.js').read_text()
    start = brand.index('  function syncArgusConversationLaneBoundary(')
    end = brand.index('  function scheduleArgusConversationLaneBoundary(', start)
    boundary = brand[start:end]
    css = '\n'.join((CSS_ROOT / ('static/' + name)).read_text() for name in ['style.css', 'biggy-brand.css'])
    results = []
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            for width, height in [(1905,1045),(1280,720),(800,600),(390,700)]:
                for scroll, position in [(0,None),(14,None),(80,(-100,-50)),(14,(40,100)),(0,(2500,1800))]:
                    page = browser.new_page(viewport={'width':width,'height':height})
                    try:
                        page.set_content(HTML)
                        page.add_style_tag(content=css)
                        page.add_script_tag(content=boundary)
                        page.evaluate('''([scroll,pos])=>{let host=document.getElementById('mainChat'),lane=document.getElementById('biggyArgusConversationLane');host.scrollLeft=scroll;if(pos){lane.style.left=pos[0]+'px';lane.style.top=pos[1]+'px'}syncArgusConversationLaneBoundary()}''', [scroll,position])
                        initial = page.locator('#biggyArgusConversationLane').bounding_box()
                        page.add_script_tag(content=(SOURCE / 'static/core-monitor.js').read_text())
                        for phase, text in [('speaking','Long response. '*500),('completed','Final response. '*200),('interrupted','Playback interrupted'),('error','Response unavailable')]:
                            for visible in [True,False,False]:
                                page.evaluate('''([text,visible])=>{let lane=document.getElementById('biggyArgusConversationLane'),body=lane.querySelector('.biggy-argus-conversation-turns');lane.querySelector('.biggy-argus-dialog-copy').textContent=text;body.scrollTop=body.scrollHeight;window.__biggyRoundTrip.setVisible(visible);window.dispatchEvent(new Event('resize'));syncArgusConversationLaneBoundary()}''',[text,visible])
                                box = page.locator('#biggyArgusConversationLane').bounding_box()
                                assert box['x'] >= 7 and box['y'] >= 7, (width,scroll,position,phase,box)
                                assert box['x']+box['width'] <= width-7 and box['y']+box['height'] <= height-7, (width,scroll,position,phase,box)
                                assert abs(box['x']-initial['x']) <= 1 and abs(box['y']-initial['y']) <= 1, (phase,visible,initial,box)
                            results.append({'viewport':[width,height],'scroll':scroll,'initial_inline_position':position,'phase':phase,'box':box})
                        # Resize the same document, retaining its inline coordinates.
                        for rw,rh in [(390,700),(1280,720)]:
                            page.set_viewport_size({'width':rw,'height':rh})
                            page.evaluate('syncArgusConversationLaneBoundary()')
                            box=page.locator('#biggyArgusConversationLane').bounding_box()
                            assert box['x']>=7 and box['y']>=7 and box['x']+box['width']<=rw-7 and box['y']+box['height']<=rh-7, box
                    finally:
                        page.close()
        finally:
            browser.close()
    if os.environ.get('DIALOG_GEOMETRY_EVIDENCE'):
        Path(os.environ['DIALOG_GEOMETRY_EVIDENCE']).write_text(json.dumps(results,indent=2))

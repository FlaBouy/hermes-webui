"""Existing owner-auth + CSRF protected route; lease alone never means connected."""
from pathlib import Path
from api.chief_gui_lease import LeaseStore
STORE = LeaseStore(Path(__file__).resolve().parents[1] / 'chief-gui-session-state')
def handle_http(handler, read_json, respond, store=None):
    store = store or STORE
    try:
        if handler.headers.get('Transfer-Encoding'):
            handler.close_connection = True
            return respond({'error':'gui_session_transfer_encoding_refused'},400)
        msg = read_json(handler)
        if not isinstance(msg,dict) or set(msg) - {'op','generation'}:
            raise ValueError('invalid_gui_session_body')
        op=msg.get('op')
        if op == 'status':
            return respond(store.status(msg.get('generation')),200)
        if op not in ('launch','renew','close') or not isinstance(msg.get('generation'),str):
            raise ValueError('invalid_gui_session_operation')
        store.update(op,msg['generation'])
        result=store.status(msg['generation'])
        result['activation_required']='resume_existing_trusted_codex_session'
        return respond(result,200)
    except (ValueError,KeyError,TypeError,OverflowError):
        return respond({'error':'invalid_or_stale_gui_session','connection_state':'disconnected'},409)
    except OSError:
        return respond({'error':'gui_session_store_unavailable','connection_state':'disconnected'},503)

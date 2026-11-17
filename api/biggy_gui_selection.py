"""Server-owned selected Library source for finite Galaxy focus; never caller paths."""
from api.core_document_source import capture_document_selection, validate_document_capability, _file_bytes
from api.smedley_document_route import library_root
from api.argus_world import rag_directory_tree
from api.core_source_contract import canonical_hash
import hashlib,copy

def current_descriptor(session, *, tree_reader=None, root_provider=None):
    tree_reader=tree_reader or rag_directory_tree
    root_provider=root_provider or library_root
    selected=capture_document_selection(session)
    if selected is None or not selected.get('content_sha256'):
        raise ValueError('gui_selected_document_hash_required')
    raw,_=_file_bytes(selected['source'],root_provider())
    if hashlib.sha256(raw).hexdigest()!=selected['content_sha256']:
        raise ValueError('gui_selected_document_content_changed')
    tree=tree_reader();matches=[]
    def visit(node):
        if node.get('kind')=='document' and node.get('path')==selected['source']:matches.append(node)
        for child in node.get('children',[]):visit(child)
    visit(tree['root'])
    revision=tree.get('projection_revision')
    if len(matches)!=1 or not isinstance(revision,str) or len(revision)!=64:
        raise ValueError('gui_selected_document_tree_unavailable')
    return {'source':selected['source'],'content_sha256':selected['content_sha256'],
            'selection_hash':selected['selection_hash'],'tree_revision':revision}

def admitted_descriptor(admission,session,**kwargs):
    caps=[c for c in admission.get('source_capabilities',[]) if c.get('namespace')=='library_document']
    if len(caps)!=1:raise ValueError('gui_document_capability_required')
    validate_document_capability(caps[0])
    if caps[0]['session_id']!=session.session_id or caps[0]['profile']!='biggy' or caps[0]['selected_document']!=capture_document_selection(session):
        raise ValueError('gui_document_admission_selection_changed')
    return current_descriptor(session,**kwargs)

def still_current(session,descriptor,**kwargs):
    try:return current_descriptor(session,**kwargs)==descriptor
    except (ValueError,OSError,KeyError,TypeError):return False

def resolve_biggy_session(session_id):
    """Keep the existing request's profile context; never borrow another one."""
    from api.profiles import get_active_profile_name
    from api.models import get_session
    if get_active_profile_name()!='biggy':raise ValueError('gui_biggy_profile_context_required')
    session=get_session(session_id)
    if session.profile!='biggy' or session.session_id!=session_id or getattr(session,'read_only',False):
        raise ValueError('gui_selected_session_context_changed')
    return session

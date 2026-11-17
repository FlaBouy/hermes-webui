"""Current one-room public writer readiness, never future reply completion."""
import hashlib,json,stat
from pathlib import Path
ROOM='212320ea54408196a7cdc61cb03f148a'
PROTOCOL='chief.single-flight-public.v5'
EXPECTED_BROWSER_PROFILE_HASH='8d2f3db7b78917dfa579396265d931aece30d695413e5787c387f1c0d6cfafac'  # Hash of observed public browser label Rick only; not filesystem profile identity or a permission grant.
EXPECTED_PAGE_PATH='/dots/c429d819-93b9-47f9-bdf6-113edfd3c94e~6abd4bcf4fc88198b3e8d3c9564085bc'  # Actual existing Chief URL path, never constructed from ROOM.
EXPECTED_WRITER_SHA256='21462e09d2c55d7cc9cb793b24cf4d19b95b113d285f5601c327f10374b77666'  # Frozen to the reviewed public source before release.
EXPECTED_CONTROLS_SHA256='11d86ee61eb745a4038594be1784d8e154e7e352df14d262e747c9ef371a207b'
WRITER_PATH=Path.home()/'.hermes/webui/chief-gui/extension/observer-only.js'

def source_current(expected):
    try:
        if not expected or WRITER_PATH.is_symlink():return False
        st=WRITER_PATH.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_size>131072:return False
        controls=WRITER_PATH.with_name('native-controls.js')
        if controls.is_symlink() or not controls.is_file() or controls.stat().st_size>16384:return False
        return (hashlib.sha256(WRITER_PATH.read_bytes()).hexdigest()==expected
                and hashlib.sha256(controls.read_bytes()).hexdigest()==EXPECTED_CONTROLS_SHA256)
    except OSError:return False

def writer_identity(relay, *, now_ms, source_check=source_current):
    snapshot=relay.snapshot or {};value=snapshot.get('writer');observed=getattr(relay,'snapshot_received_at_ms',None)
    keys={'protocol','source_sha256','page_origin','page_path','chief_profile_present','composer_writable','composer_empty','send_control_present','generation_idle','slot_available','page_visible','manual_revision'}
    if not isinstance(value,dict)or set(value)!=keys or value['protocol']!=PROTOCOL:return None
    if value['source_sha256']!=EXPECTED_WRITER_SHA256 or not source_check(EXPECTED_WRITER_SHA256):return None
    if value['page_origin']!='https://chatgpt.com' or not isinstance(value['page_path'],str)or not value['page_path'].startswith('/dots/')or len(value['page_path'])>1024 or not EXPECTED_PAGE_PATH or value['page_path']!=EXPECTED_PAGE_PATH:return None
    flags=keys-{'protocol','source_sha256','page_origin','page_path','manual_revision'}
    if type(value['manual_revision'])is not int or not 0<=value['manual_revision']<=1000000000:return None
    if any(type(value[k])is not bool for k in flags) or value['chief_profile_present']is not True:return None
    if snapshot.get('room')!=ROOM or snapshot.get('writer_protocol')!=PROTOCOL or not relay.owner:return None
    if type(observed)is not int or not 0<=now_ms-observed<=5000:return None
    profile=getattr(relay,'browser_profile_hash',None)
    if not isinstance(profile,str)or len(profile)!=64 or not EXPECTED_BROWSER_PROFILE_HASH or profile!=EXPECTED_BROWSER_PROFILE_HASH:return None
    context={'runtime_host':'SMEDLEY','room':ROOM,'tab':str(relay.owner),'browser_profile_hash':profile,**{k:value[k]for k in ['protocol','source_sha256','page_origin','page_path','manual_revision']}}
    return {'binding_hash':hashlib.sha256(json.dumps(context,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),'context':context}


def writer_readiness(relay, *, now_ms, source_check=source_current,require_slot=True):
    identity=writer_identity(relay,now_ms=now_ms,source_check=source_check)
    if identity is None:return None
    value=relay.snapshot['writer']
    flags={'chief_profile_present','composer_writable','composer_empty','send_control_present','generation_idle'}
    if any(value[k]is not True for k in flags) or require_slot and value['slot_available']is not True:return None
    return identity

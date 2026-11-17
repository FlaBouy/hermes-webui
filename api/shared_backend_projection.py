import base64,hashlib,json
from urllib.parse import quote
from api.shared_backend_contract import canonical

def bounded_result(tool,args,result,*,workspace_view=False):
    """Field-aware native projection. GUI/backend bytes remain complete and untouched."""
    remaining=[10000];omitted=[False]
    def project(value,depth=0,key=''):
        if key in {'png_base64','data_base64'} and isinstance(value,str):
            raw=base64.b64decode(value,validate=True);omitted[0]=True
            return {'binary_omitted':True,'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
        if depth>7 or remaining[0]<=0:
            omitted[0]=True;return {'omitted':True}
        if isinstance(value,str):
            if len(value)>1200 or len(value)>remaining[0]:
                omitted[0]=True;return {'text_omitted':True,'characters':len(value),'sha256':hashlib.sha256(value.encode()).hexdigest()}
            remaining[0]-=len(value);return value
        if isinstance(value,list):
            values=[project(v,depth+1) for v in value[:12]]
            if len(value)>12:omitted[0]=True
            return {'items':values,'total':len(value),'complete':len(value)<=12} if len(value)>12 else values
        if isinstance(value,dict):
            out={}
            for k,v in list(value.items())[:40]:
                remaining[0]-=len(str(k))+8
                out[k]=project(v,depth+1,k)
            if len(value)>40:omitted[0]=True;out['_omitted_dictionary_entries']=len(value)-40
            return out
        return value
    view='/api/biggy/shared/content/view' if tool.startswith('pa_content_') else '/'
    if tool == "pa_workspace_catalog" and workspace_view:
        from api.workspace_catalog_projection import project_catalog
        projected = project_catalog(result)
        omitted[0] = not projected["source_complete"]
    else:
        projected=project(result)
    if len(json.dumps(projected,ensure_ascii=False).encode())>14000:
        omitted[0]=True
        keys={'schema','operation_id','payload_hash','binding','account_id','actor','id','record_id','record_version','revision','version','approval_id','job_id','state','status','error','qualification','resend','kind','ref'}
        def identities(value,depth=0):
            if depth>3 or not isinstance(value,dict):return None
            out={}
            for key in keys:
                v=value.get(key)
                if key not in value:continue
                if isinstance(v,str):out[key]=v if len(v)<=240 else {'omitted':True,'characters':len(v),'sha256':hashlib.sha256(v.encode()).hexdigest()}
                elif isinstance(v,(int,float,bool,type(None))):out[key]=v
                elif key=='ref' and isinstance(v,dict):out[key]={k:v[k] for k in ('namespace','account_id','id','observed_revision','revision') if k in v}
            for key in ('record','result'):
                if isinstance(value.get(key),dict):out[key]=identities(value[key],depth+1)
            return out
        projected={'summary':identities(result),'omitted_fields':True}
    owner_api='/api/biggy/shared/records/export' if tool=='pa_records_export' else '/api/biggy/shared/records/catalog'
    if tool=='pa_rolodex_lookup':owner_api='/api/biggy/pa/planner?rolodex='+quote(str(args.get('name','')),safe='')
    elif tool=='pa_gui_control':owner_api='/api/biggy/gui/browser'
    elif tool=='pa_records_attachment':owner_api='/api/biggy/shared/records/attachment/'+quote(str(args.get('id','')),safe='')+'/'+quote(str(args.get('attachment_id','')),safe='')
    elif tool=='pa_records_get':owner_api='/api/biggy/shared/records/item/'+quote(str(args.get('id','')),safe='')
    elif tool.startswith('pa_workspace_'):owner_api='/api/biggy/shared/tasks/catalog'
    elif tool.startswith('pa_content_'):owner_api='/api/biggy/shared/content/view'
    return {'qualification':'bounded_native_projection','complete':not omitted[0],
            'result':projected,'original_result_sha256':hashlib.sha256(canonical(result).encode()).hexdigest(),
            'owner_view':view,'owner_api':owner_api,'instruction':('Completeness covers the selected Workspace identity/title/status/revision fields only, not every field or the Office namespace. Follow next_call for additional rows.' if tool=='pa_workspace_catalog' and workspace_view else 'Inspect full data through authenticated owner GUI; omitted fields do not change saved source records.')}

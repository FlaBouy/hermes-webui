"""Finite production shared-call catalog. Model declaration never selects capability."""
from __future__ import annotations
import copy,hashlib,json,math,re,uuid

def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False)
def hashed(value):return hashlib.sha256(canonical(value).encode()).hexdigest()
READ_RECORDS={'pa_records_catalog','pa_records_get','pa_records_search','pa_records_view','pa_records_backlinks','pa_records_events','pa_records_attachment','pa_records_export','pa_records_receipt','pa_records_attachment_intents','pa_records_import_intents','pa_records_promotion_intents'}
READ_CONTENT={'content.library','content.read','content.preview','content.job.status'}

def catalog():
    from api.biggy_records_schema import TOOL_SCHEMAS as records
    from api.content_tool_schemas import CONTENT_NATIVE_TOOL_SCHEMAS as content
    # Each namespace advertises only operations accepted by its actual authority.
    # UUID/action/payload are never translated or rewritten after model selection.
    def obj(properties,required):return {'type':'object','additionalProperties':False,'properties':properties,'required':required}
    op={'type':'string','format':'uuid'};binding={'type':'string','pattern':'^(?:workspace|office):[a-f0-9]{32}$'}
    text=lambda limit:{'type':'string','maxLength':limit}
    task_fields={'title':{'type':'string','minLength':1,'maxLength':240},'notes':text(4000),
        'priority':{'enum':['high','normal','low']},'status':{'enum':['open','waiting','done','archived']},
        'due_on':{'type':['string','null'],'maxLength':10},'project_id':{'type':['string','null'],'maxLength':128},
        'scheduled_start':{'type':['string','null'],'maxLength':80},'scheduled_end':{'type':['string','null'],'maxLength':80},'all_day':{'type':'boolean'}}
    project_fields={'name':{'type':'string','minLength':1,'maxLength':200},'notes':text(4000),'status':{'enum':['active','paused','done','archived']}}
    office_fields={'title':{'type':'string','minLength':1,'maxLength':240},'notes':text(5000),'project':text(120),'waiting_on':text(120),
        'priority':{'enum':['high','normal','low']},'status':{'enum':['open','waiting']},'due':text(10),
        'recurrence':{'enum':['none','daily','weekdays','weekly','monthly']},'estimate':{'type':'integer','minimum':5,'maximum':480},'timezone':text(120)}
    variants=[]
    def variant(namespace,action,fields,required_values):
        values=obj(fields,required_values)
        if action=='update':values['anyOf']=[{'required':[key]} for key in fields]
        schema=obj({'operation_id':op,'authority_binding':{'type':'string','pattern':('^office:' if namespace=='office_planner_task' else '^workspace:')+'[a-f0-9]{32}$'},
            'namespace':{'const':namespace},'action':{'const':action},'target_id':{'type':'null'} if action=='create' else {'type':'string','minLength':1,'maxLength':128,'pattern':'^[A-Za-z0-9_-]+$'},
            'expected_revision':{'type':'null'} if action=='create' else {'type':'integer','minimum':1},'values':values},
            ['operation_id','authority_binding','namespace','action','target_id','expected_revision','values'])
        variants.append(schema)
    for namespace,fields,label in [('workspace_task',task_fields,'title'),('workspace_project',project_fields,'name')]:
        variant(namespace,'create',fields,[label]);variant(namespace,'update',fields,[])
    variant('office_planner_task','create',office_fields,['title']);variant('office_planner_task','update',office_fields,[])
    for action in ('complete','reopen','archive','snooze','unsnooze'):
        variant('office_planner_task',action,{'minutes':{'type':'integer','minimum':1,'maximum':43200}} if action=='snooze' else {},['minutes'] if action=='snooze' else [])
    mutation_schema={'description':'Source-qualified original operation envelope. Workspace task/project support CREATE and UPDATE only. For Workspace reopen use update with values.status="open" (task) or "active" (project); complete uses status="done" and archive uses status="archived". Retain exact observed ID/revision. Office lifecycle actions complete/reopen/archive/snooze/unsnooze apply only to office_planner_task. Never translate a retained failed operation or reuse its UUID with changed payload; a corrected request needs a fresh UUID after a qualified no-effect refusal.', 'oneOf':variants}
    task={
     'pa_workspace_catalog':obj({'limit':{'type':'integer','minimum':1,'maximum':200},'offset':{'type':'integer','minimum':0}},[]),
     'pa_workspace_mutate':mutation_schema,
     'pa_workspace_receipt':obj({'operation_id':op,'namespace':{'enum':['workspace_task','workspace_project','office_planner_task']},'payload_hash':{'type':'string','pattern':'^[a-f0-9]{64}$'},'authority_binding':binding},['operation_id','namespace','payload_hash','authority_binding'])}
    values={name:{'tool':name,'dispatch':name,'family':'tasks','access':'write' if name=='pa_workspace_mutate' else 'read','schema':schema} for name,schema in task.items()}
    for name,schema in records.items():values[name]={'tool':name,'dispatch':name,'family':'records','access':'read' if name in READ_RECORDS else 'write','schema':copy.deepcopy(schema)}
    for name,schema in content.items():
        if name in {'content.approve','content.asset.add'}:raise ValueError('Owner approval cannot be model callable')
        public='pa_'+name.replace('.','_');values[public]={'tool':public,'dispatch':name,'family':'content','access':'read' if name in READ_CONTENT else 'write','schema':copy.deepcopy(schema)}
    return values

def validate_schema(value,schema,depth=0):
    if depth>32:raise ValueError('Shared input nesting too deep')
    for alternatives in ('oneOf','anyOf'):
        if alternatives in schema:
            count=0
            for choice in schema[alternatives]:
                try:validate_schema(value,choice,depth+1);count+=1
                except (ValueError,TypeError):pass
            if count<1 or alternatives=='oneOf' and count!=1:raise ValueError('Shared input variant invalid')
    if 'enum' in schema and value not in schema['enum']:raise ValueError('Shared enum invalid')
    if 'const' in schema and value!=schema['const']:raise ValueError('Shared constant invalid')
    kinds=schema.get('type');kinds=[kinds] if isinstance(kinds,str) else kinds
    checks={'object':lambda:isinstance(value,dict),'array':lambda:isinstance(value,list),'string':lambda:isinstance(value,str),'integer':lambda:type(value) is int,'number':lambda:type(value) in {float,int} and math.isfinite(value),'boolean':lambda:type(value) is bool,'null':lambda:value is None}
    if kinds and not any(checks[k]() for k in kinds):raise ValueError('Shared input type invalid')
    if isinstance(value,dict):
        props=schema.get('properties',{});extra=schema.get('additionalProperties',True)
        if any(k not in value for k in schema.get('required',[])) or extra is False and set(value)-set(props):raise ValueError('Shared object fields invalid')
        if len(value)>schema.get('maxProperties',1000):raise ValueError('Shared object too large')
        for key,item in value.items():
            rule=props.get(key,extra if isinstance(extra,dict) else {})
            validate_schema(item,rule,depth+1)
    elif isinstance(value,list):
        if len(value)<schema.get('minItems',0) or len(value)>schema.get('maxItems',10000):raise ValueError('Shared list size invalid')
        if schema.get('uniqueItems') and len({canonical(v) for v in value})!=len(value):raise ValueError('Shared list duplicate')
        for item in value:validate_schema(item,schema.get('items',{}),depth+1)
    elif isinstance(value,str):
        if not schema.get('minLength',0)<=len(value)<=schema.get('maxLength',12*1024*1024):raise ValueError('Shared text size invalid')
        if 'pattern' in schema and not re.search(schema['pattern'],value):raise ValueError('Shared identity invalid')
        if schema.get('format')=='uuid' and str(uuid.UUID(value))!=value:raise ValueError('Canonical shared operation UUID required')
    elif type(value) in {int,float}:
        if not math.isfinite(value) or value<schema.get('minimum',-1e300) or value>schema.get('maximum',1e300):raise ValueError('Shared number invalid')
    return value

def validate_call(value):
    if not isinstance(value,dict) or set(value)!={'tool','access','arguments'} or not isinstance(value['tool'],str):raise ValueError('Finite shared call required')
    entry=catalog().get(value['tool'])
    if entry is None or value['access']!=entry['access']:raise ValueError('Shared capability declaration mismatch')
    if not isinstance(value['arguments'],dict) or set(value['arguments'])&{'profile','actor','account_id','authorized','capability','capabilities','session_id','binding'}:raise ValueError('Model input cannot grant authority')
    validate_schema(value['arguments'],entry['schema'])
    if len(canonical(value).encode())>256000:raise ValueError('Shared native input too large; use owner attachment/import workflow')
    return copy.deepcopy(value)

def call_schema():
    return {'oneOf':[{'type':'object','additionalProperties':False,'properties':{'tool':{'const':name},'access':{'const':entry['access']},'arguments':entry['schema']},'required':['tool','access','arguments']} for name,entry in catalog().items()]}


def validate_capability(capability,*,profile,session_id):
    """Validate server-owned capability at the full native entry boundary."""
    fields={'namespace','qualified','profile','session_id','account_id','actor','workspace_binding','office_binding','catalog_hash','tools'}
    if (not isinstance(capability,dict) or set(capability)!=fields or capability['namespace']!='shared_backend'
            or capability['qualified'] is not True or profile!='biggy' or capability['profile']!=profile
            or not isinstance(session_id,str) or not session_id or capability['session_id']!=session_id
            or capability['actor']!='pa' or not isinstance(capability['account_id'],str)
            or not re.fullmatch('profile:[a-f0-9]{24}',capability['account_id'])
            or not isinstance(capability['workspace_binding'],str) or not re.fullmatch('workspace:[a-f0-9]{32}',capability['workspace_binding'])
            or capability['office_binding'] is not None and (not isinstance(capability['office_binding'],str) or not re.fullmatch('office:[a-f0-9]{32}',capability['office_binding']))):
        raise ValueError('shared_capability_context_invalid')
    tools=[{'name':name,'access':entry['access'],'schema_hash':hashed(entry['schema'])} for name,entry in sorted(catalog().items())]
    if capability['tools']!=tools or capability['catalog_hash']!=hashed(tools):raise ValueError('shared_capability_catalog_invalid')
    return copy.deepcopy(capability)


# Exact previously installed catalogue: qualified retained journal reads only.
LEGACY_SHARED_CATALOG={'mutation_schema': {'type': 'object', 'additionalProperties': False, 'properties': {'operation_id': {'type': 'string', 'format': 'uuid'}, 'authority_binding': {'type': 'string', 'pattern': '^(?:workspace|office):[a-f0-9]{32}$'}, 'namespace': {'enum': ['workspace_task', 'workspace_project', 'office_planner_task']}, 'action': {'enum': ['create', 'update', 'complete', 'reopen', 'archive', 'snooze', 'unsnooze']}, 'target_id': {'type': ['string', 'null'], 'maxLength': 128}, 'expected_revision': {'type': ['integer', 'null'], 'minimum': 1}, 'values': {'type': 'object', 'additionalProperties': False, 'properties': {'title': {'type': 'string', 'maxLength': 240}, 'name': {'type': 'string', 'maxLength': 200}, 'notes': {'type': 'string', 'maxLength': 5000}, 'priority': {'enum': ['high', 'normal', 'low']}, 'status': {'enum': ['open', 'waiting', 'done', 'archived', 'active', 'paused']}, 'due_on': {'type': ['string', 'null'], 'maxLength': 10}, 'project_id': {'type': ['string', 'null'], 'maxLength': 128}, 'scheduled_start': {'type': ['string', 'null'], 'maxLength': 80}, 'scheduled_end': {'type': ['string', 'null'], 'maxLength': 80}, 'all_day': {'type': 'boolean'}, 'project': {'type': 'string', 'maxLength': 120}, 'waiting_on': {'type': 'string', 'maxLength': 120}, 'due': {'type': 'string', 'maxLength': 10}, 'recurrence': {'enum': ['none', 'daily', 'weekdays', 'weekly', 'monthly']}, 'estimate': {'type': 'integer', 'minimum': 5, 'maximum': 480}, 'timezone': {'type': 'string', 'maxLength': 120}, 'minutes': {'type': 'integer', 'minimum': 1, 'maximum': 43200}}, 'required': []}}, 'required': ['operation_id', 'authority_binding', 'namespace', 'action', 'target_id', 'expected_revision', 'values']}, 'tools': [{'name': 'pa_content_brand_save', 'access': 'write', 'schema_hash': '65c3c5e310753d6cf37a78e480f96d776f181347a9014a39be99114a9730e6ae'}, {'name': 'pa_content_compose', 'access': 'write', 'schema_hash': 'ceb089b0ad9e0e649485e1981736db3378c474b4a36fc664e40fd80114310225'}, {'name': 'pa_content_create', 'access': 'write', 'schema_hash': '555e9d8f179996946a7d56b6996fec8b8b1d7c1b06a118abd1b910aecdf3abc8'}, {'name': 'pa_content_export', 'access': 'write', 'schema_hash': 'b8896cf938b7edfda93ffa1f640bc5a8f78353f847ca371d2233cecdcb2099e1'}, {'name': 'pa_content_job_cancel', 'access': 'write', 'schema_hash': 'c4bc170b9fc578452408331d10f12ac73f2ec3b2bd4ed7ae0d697d62ceadf323'}, {'name': 'pa_content_job_run', 'access': 'write', 'schema_hash': 'c4bc170b9fc578452408331d10f12ac73f2ec3b2bd4ed7ae0d697d62ceadf323'}, {'name': 'pa_content_job_status', 'access': 'read', 'schema_hash': '19e7edbcae7aad64a7470afab485dee314c2dd94c8688e56ccc9199b215ed31f'}, {'name': 'pa_content_library', 'access': 'read', 'schema_hash': 'cf463cec3e4ff8c619071aeb26489d6f19168d86824267e90e4a0ad2e0abdfdc'}, {'name': 'pa_content_populate', 'access': 'write', 'schema_hash': 'ceb089b0ad9e0e649485e1981736db3378c474b4a36fc664e40fd80114310225'}, {'name': 'pa_content_preview', 'access': 'read', 'schema_hash': 'a70f02dcb74fb089acd19640aab973bd3789d8cc89c03834baa64550f19207d3'}, {'name': 'pa_content_read', 'access': 'read', 'schema_hash': '7c80cdec02140792af74de8e063d712f0750e9517a9194e61f2a0a9eca80bbdd'}, {'name': 'pa_content_source_adopt', 'access': 'write', 'schema_hash': '3d7314b6abdea61015c119771754d4d099a6eb88cf329e20a432383ba316f3f2'}, {'name': 'pa_content_template_save', 'access': 'write', 'schema_hash': 'ca1d6800e8dccab7be637f2e120ce7e963de655570eff424c0602527641d80fd'}, {'name': 'pa_content_text_update', 'access': 'write', 'schema_hash': 'ddaf692e193403f4d03bcb3cea5fa3a6af9818adaeef0d27df369e9db30c7f18'}, {'name': 'pa_records_attach', 'access': 'write', 'schema_hash': 'e58e76b183923934c7865453ec3c8a7bf8545daa3bdbdb3d324c1151fefc66a1'}, {'name': 'pa_records_attachment', 'access': 'read', 'schema_hash': 'e6e0eeb8932c08c10e79b22bffbdb399ad930298a7fdc92b5c0866dad7494a64'}, {'name': 'pa_records_attachment_intents', 'access': 'read', 'schema_hash': '9284f72895b68d5da186e57484e6016aaea4ebb94234017590759919bde51cc4'}, {'name': 'pa_records_backlinks', 'access': 'read', 'schema_hash': '40bf5e18a5e6fa1983bb82593d178f162502fc7ffb29b928d392cc9e3d5ab75c'}, {'name': 'pa_records_catalog', 'access': 'read', 'schema_hash': '9284f72895b68d5da186e57484e6016aaea4ebb94234017590759919bde51cc4'}, {'name': 'pa_records_events', 'access': 'read', 'schema_hash': '71a9026b242392db90f93424d11fc5947c153c860e29a45c70bb3bd5cfd96d9c'}, {'name': 'pa_records_export', 'access': 'read', 'schema_hash': '9284f72895b68d5da186e57484e6016aaea4ebb94234017590759919bde51cc4'}, {'name': 'pa_records_get', 'access': 'read', 'schema_hash': '83834ce6fe01756c0f87ba91e6124029c913329529cba8437fba262b58c736dd'}, {'name': 'pa_records_import', 'access': 'write', 'schema_hash': '9a238add176bc9ec180182d0d72acf0f6c1b3d8696d306d9fb24a1abd1956449'}, {'name': 'pa_records_import_intents', 'access': 'read', 'schema_hash': '9284f72895b68d5da186e57484e6016aaea4ebb94234017590759919bde51cc4'}, {'name': 'pa_records_mutate', 'access': 'write', 'schema_hash': '3f65425a84fc77b974071237d2d4003bf7b74982d6163ced1e01d328366a97bb'}, {'name': 'pa_records_populate_template', 'access': 'write', 'schema_hash': '0e58fe4ce61427b5bcd322833031e57139c295858f45854af02d2696cf5147b9'}, {'name': 'pa_records_promotion_intents', 'access': 'read', 'schema_hash': '9284f72895b68d5da186e57484e6016aaea4ebb94234017590759919bde51cc4'}, {'name': 'pa_records_receipt', 'access': 'read', 'schema_hash': '845291b2f4eaae6e254390f743d2bf666be57d4a10286018482a831717555375'}, {'name': 'pa_records_reconcile_promotion', 'access': 'write', 'schema_hash': '845291b2f4eaae6e254390f743d2bf666be57d4a10286018482a831717555375'}, {'name': 'pa_records_save_template', 'access': 'write', 'schema_hash': 'd4e1fcc7fda92cf5a30cdf74df75de00b09c90f62e5f8a599d7eb076a20b9208'}, {'name': 'pa_records_search', 'access': 'read', 'schema_hash': '41ab18517b9b3d6136def3a831fb03dfe9bebb8e67844cd7e24e5ed543e34975'}, {'name': 'pa_records_view', 'access': 'read', 'schema_hash': '4fbacbeb8ab1f9a6ddbdf31c0921830ef04cad0136f4215a86d046a78b0b6841'}, {'name': 'pa_records_workflow', 'access': 'write', 'schema_hash': '9379ea122687350d7c99096afa35511e37d4e90b8003ce2aa7afb83a2fc516a0'}, {'name': 'pa_workspace_catalog', 'access': 'read', 'schema_hash': '75865ba47f9f3f54c6154e467f94a76417b71923c568e27eb270d05717928749'}, {'name': 'pa_workspace_mutate', 'access': 'write', 'schema_hash': 'b7da3503c551b34a5bf6f1d67c65075b24916f15df1bad4e97ab615a3e79a48c'}, {'name': 'pa_workspace_receipt', 'access': 'read', 'schema_hash': 'a492bf3022cb0dbe5134ddeda7742bb73732545380592c93277b53aa5d8defe4'}], 'catalog_hash': '344c0053c75de9fd01b75a057af7781efef182e0e84911969fae4ab1fdea7383'}

def validate_retained_capability(capability,*,profile,session_id):
    """Known historical fingerprint; never used by new native admission."""
    try:return validate_capability(capability,profile=profile,session_id=session_id)
    except (ValueError,TypeError):pass
    if not isinstance(capability,dict):raise ValueError('retained_shared_capability_invalid')
    current=copy.deepcopy(capability)
    current['tools']=[{'name':name,'access':entry['access'],'schema_hash':hashed(entry['schema'])} for name,entry in sorted(catalog().items())]
    current['catalog_hash']=hashed(current['tools'])
    validate_capability(current,profile=profile,session_id=session_id) # Same exact context/shape guards.
    if capability.get('tools')!=LEGACY_SHARED_CATALOG['tools'] or capability.get('catalog_hash')!=LEGACY_SHARED_CATALOG['catalog_hash']:raise ValueError('retained_shared_catalog_unknown')
    return copy.deepcopy(capability)

def retained_shared_capability(admission):
    if not isinstance(admission,dict):raise ValueError('Retained server admission required')
    matches=[c for c in admission.get('source_capabilities',[]) if isinstance(c,dict) and c.get('namespace')=='shared_backend']
    if len(matches)!=1:raise ValueError('Retained shared source capability missing')
    return validate_retained_capability(matches[0],profile='biggy',session_id=admission.get('session_id'))

def validate_retained_call(value,*,admission):
    """Read exact known old request without changing any envelope or payload hash."""
    cap=retained_shared_capability(admission)
    try:return validate_call(value)
    except (ValueError,TypeError):pass
    if (cap['tools']!=LEGACY_SHARED_CATALOG['tools'] or cap['catalog_hash']!=LEGACY_SHARED_CATALOG['catalog_hash']
            or not isinstance(value,dict) or set(value)!={'tool','access','arguments'}
            or value['tool']!='pa_workspace_mutate' or value['access']!='write' or not isinstance(value['arguments'],dict)):
        raise ValueError('Retained shared call not qualified')
    validate_schema(value['arguments'],LEGACY_SHARED_CATALOG['mutation_schema'])
    if len(canonical(value).encode())>256000:raise ValueError('Retained shared call oversized')
    return copy.deepcopy(value)

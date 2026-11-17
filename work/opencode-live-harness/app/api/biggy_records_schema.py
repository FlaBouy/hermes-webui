"""Finite native tool inputs. Server authority/profile/actor are never model arguments."""
ID={'type':'string','minLength':1,'maxLength':160,'pattern':'^[A-Za-z0-9_.:-]+$'}
OP={'type':'string','format':'uuid','minLength':36,'maxLength':36}
REV={'type':'integer','minimum':1}
TEXT={'type':'string','maxLength':100000}
NS=['workspace_task','workspace_project','biggy_note','office_planner_task','collection_record']
REFERENCE={'type':'object','additionalProperties':False,'required':['namespace','account_id','id','revision'],'properties':{'namespace':{'type':'string','enum':NS},'account_id':{'type':'string','minLength':1,'maxLength':240},'id':ID,'revision':{'oneOf':[{'type':'integer','minimum':0},{'type':'string','minLength':1,'maxLength':100}]}}}
FIELD={'type':'object','additionalProperties':False,'required':['type'],'properties':{'type':{'type':'string','enum':['text','number','datetime','checkbox','select','multi_select','relation']},'required':{'type':'boolean'},'options':{'type':'array','maxItems':100,'uniqueItems':True,'items':{'type':'string','maxLength':500}},'namespace':{'type':'string','enum':NS}}}
SECTION={'type':'object','additionalProperties':False,'properties':{'title':{'type':'string','maxLength':500},'body':TEXT,'checked':{'type':'boolean'}}}
VALUES={'type':'object','additionalProperties':False,'properties':{'kind':{'type':'string','enum':['collection','record','view','template']},'title':{'type':'string','minLength':1,'maxLength':500},'body':TEXT,'tags':{'type':'array','maxItems':100,'items':{'type':'string','maxLength':100}},'provenance':{'type':'string','enum':['owner_statement','imported','pa_proposal','verified_fact','synthetic_fixture']},'links':{'type':'array','maxItems':100,'items':REFERENCE},'schema':{'type':'object','maxProperties':40,'additionalProperties':FIELD},'collection_id':ID,'fields':{'type':'object','maxProperties':40},'sections':{'type':'array','maxItems':200,'items':SECTION},'children':{'type':'array','maxItems':100,'items':REFERENCE},'layout':{'type':'string','enum':['table','board']},'group_by':ID,'filters':{'type':'object','maxProperties':40},'sort_by':ID,'descending':{'type':'boolean'}}}
def obj(properties=None,required=None):return {'type':'object','additionalProperties':False,'properties':properties or {},'required':required or []}
PAGINATION={'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':100}}
# Packet nested semantics are validated atomically by the portable importer. Arbitrary
# execution/instruction fields are refused there; no imported content grants tools.
PACKET=obj({'format':{'type':'string','enum':['biggy-collections-v1']},'profile':{'type':'string','minLength':1,'maxLength':160},'objects':{'type':'array','maxItems':100,'items':{'type':'object'}},'revisions':{'type':'array','items':{'type':'object'}},'attachments':{'type':'object'}},['format','profile','objects','revisions','attachments'])
TOOL_SCHEMAS={
'pa_records_catalog':obj(),
'pa_records_mutate':obj({'operation_id':OP,'action':{'type':'string','enum':['create','update','archive','restore']},'id':ID,'expected_revision':REV,'values':VALUES},['operation_id','action']),
'pa_records_get':obj({'id':ID,'revision':REV},['id']),
'pa_records_search':obj({'query':{'type':'string','maxLength':1000},'collection_id':ID,**PAGINATION},['query']),
'pa_records_view':obj({'id':ID,**PAGINATION},['id']),
'pa_records_backlinks':obj({'target':REFERENCE},['target']),
'pa_records_events':obj({'after':{'type':'integer','minimum':0},'limit':PAGINATION['limit']}),
'pa_records_attach':obj({'id':ID,'data_base64':{'type':'string','maxLength':12*1024*1024},'filename':{'type':'string','minLength':1,'maxLength':160},'expected_revision':REV,'operation_id':OP},['id','data_base64','filename','expected_revision','operation_id']),
'pa_records_attachment':obj({'id':ID,'attachment_id':{'type':'string','pattern':'^[a-f0-9]{64}$'}},['id','attachment_id']),
'pa_records_export':obj(),
'pa_records_import':obj({'operation_id':OP,'packet':PACKET},['operation_id','packet']),
'pa_records_save_template':obj({'source_id':ID,'expected_revision':REV,'title':{'type':'string','minLength':1,'maxLength':500},'operation_id':OP},['source_id','expected_revision','title','operation_id']),
'pa_records_populate_template':obj({'template_id':ID,'expected_revision':REV,'title':{'type':'string','minLength':1,'maxLength':500},'operation_id':OP,'collection_id':ID},['template_id','expected_revision','title','operation_id']),
'pa_records_receipt':obj({'operation_id':OP},['operation_id']),
'pa_records_attachment_intents':obj(),
'pa_records_import_intents':obj(),
'pa_records_workflow':obj({'id':ID,'state':{'type':'string','enum':['Discuss','Explore','Park','Promote']},'expected_revision':REV,'operation_id':OP,'target_namespace':{'type':'string','enum':['workspace_task','workspace_project']},'title':{'type':'string','minLength':1,'maxLength':500}},['id','state','expected_revision','operation_id']),
'pa_records_promotion_intents':obj(),
'pa_records_reconcile_promotion':obj({'operation_id':OP},['operation_id'])}

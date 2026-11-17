"""Finite native PA schemas; owner-only approval and asset intake excluded.
Separate supplementary integration file; does not modify frozen Content4 bytes.
"""
import copy

def obj(properties, required=None):
    return {'type':'object','properties':properties,'required':list(properties) if required is None else required,'additionalProperties':False}
ID={'type':'string','pattern':'^[a-f0-9]{32}$'}
HASH_ID={'type':'string','pattern':'^[a-f0-9]{64}$'}
UUID={'type':'string','format':'uuid','pattern':'^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'}
VERSION={'type':'integer','minimum':1,'maximum':9007199254740991}
TEXT=lambda maximum: {'type':'string','minLength':1,'maxLength':maximum}
COLOR={'type':'string','pattern':'^#[a-fA-F0-9]{6}$'}
SOURCE=obj({'namespace':{'type':'string','enum':['biggy_note','fixture_note']},'account_id':{'type':'string','pattern':'^profile:[a-f0-9]{24}$'},'id':{'type':'string','pattern':'^[A-Za-z0-9_:.-]{1,128}$'},'observed_revision':{'type':'string','pattern':'^version:[1-9][0-9]{0,14}$'}})
ELEMENT=obj({'name':TEXT(40),'type':{'type':'string','enum':['text','image','shape']},'x':{'type':'integer','minimum':0,'maximum':1599},'y':{'type':'integer','minimum':0,'maximum':1599},'width':{'type':'integer','minimum':1,'maximum':1600},'height':{'type':'integer','minimum':1,'maximum':1600},'order':{'type':'integer','minimum':0,'maximum':100},'visible':{'type':'boolean'},'value':{'type':'string','maxLength':10000},'color':COLOR,'font_size':{'type':'integer','minimum':12,'maximum':96}})
BRAND=obj({'title':TEXT(120),'background':COLOR,'foreground':COLOR,'accent':COLOR,'font':{'type':'string','enum':['sans','serif','mono']}})
TEMPLATE=obj({'title':TEXT(120),'width':{'type':'integer','minimum':320,'maximum':1600},'height':{'type':'integer','minimum':320,'maximum':1600},'brand_id':HASH_ID,'elements':{'type':'array','minItems':1,'maxItems':24,'items':ELEMENT}})
COMPOSE=obj({'id':ID,'version':VERSION,'template_id':HASH_ID,'fields':{'type':'object','maxProperties':24,'additionalProperties':{'type':'string','maxLength':10000}}})
VALUES={
 'content.library':obj({}),
 'content.source.adopt':obj({'id':ID,'version':VERSION,'source_ref':SOURCE}),
 'content.create':obj({'source_ref':SOURCE,'headline':TEXT(160),'body':TEXT(10000)}),
 'content.brand.save':BRAND,
 'content.template.save':TEMPLATE,
 'content.populate':COMPOSE,
 'content.compose':COMPOSE,
 'content.read':obj({'id':ID}),
 'content.text.update':obj({'id':ID,'version':VERSION,'values':obj({'headline':TEXT(160),'body':TEXT(10000)})}),
 'content.preview':obj({'id':ID,'version':VERSION}),
 'content.export':obj({'id':ID,'version':VERSION,'approval_id':ID,'format':{'type':'string','enum':['png','pdf']}}),
 'content.job.run':obj({'job_id':UUID}),
 'content.job.cancel':obj({'job_id':UUID}),
 'content.job.status':obj({'job_id':UUID}),
}
READ_TOOLS={'content.library','content.read','content.preview','content.job.status'}
CONTENT_NATIVE_TOOL_SCHEMAS={name:obj({'operation_id':{'anyOf':[UUID,{'type':'null'}]} if name in READ_TOOLS else UUID,'values':copy.deepcopy(value)}) for name,value in VALUES.items()}

"""Production adapters behind the existing retained native/Core admission boundary."""
from __future__ import annotations
import copy,hashlib
from pathlib import Path
from api.shared_backend_contract import catalog,hashed,validate_call
from api.shared_tasks import Facade,WorkspaceRPC,Unavailable

class SharedBackendRuntime:
    def __init__(self,*,profile,session_id,home,facade=None,active_home=None,admit=True):
        if profile!='biggy' or not session_id:raise PermissionError('Trusted Biggy session required')
        self.home=Path(home);self.profile=profile;self.session_id=session_id;self.actor='pa'
        self.account='profile:'+hashlib.sha256(str(self.home).encode()).hexdigest()[:24]
        self.active_home=active_home;self.facade=facade or Facade(self.home)
        from api.olympus_control import request_ticket
        self.olympus_receiver=request_ticket(session_id)
        from api.biggy_gui_control import request_ticket as gui_ticket
        self.gui_ticket=gui_ticket(session_id)
        self.workspace_binding=self.facade.binding if admit else None
        try:self.office_binding=self.facade.office.binding
        except (ValueError,OSError):self.office_binding=None
        tools=[{'name':n,'access':v['access'],'schema_hash':hashed(v['schema'])} for n,v in sorted(catalog().items())]
        self.capability={'namespace':'shared_backend','qualified':True,'profile':profile,'session_id':session_id,
            'account_id':self.account,'actor':self.actor,'workspace_binding':self.workspace_binding,'office_binding':self.office_binding,
            'catalog_hash':hashed(tools),'tools':tools}
    def check(self):
        if self.active_home is None:
            from api.profiles import get_active_hermes_home,get_hermes_home_for_profile
            actual=Path(get_active_hermes_home());configured=Path(get_hermes_home_for_profile('biggy'))
            if actual!=configured:raise PermissionError('Active Biggy profile changed')
        else:actual=Path(self.active_home())
        if actual!=self.home:raise PermissionError('Shared profile authority changed')
        if self.workspace_binding is not None and self.facade.binding!=self.workspace_binding:raise PermissionError('Shared source authority changed')
    def factories(self):
        def resolver(ref,*,profile,actor):
            if profile!=self.account or actor not in {'owner','pa'}:raise PermissionError('Reference context mismatch')
            self.check();namespace=ref.get('namespace');binding=ref.get('account_id')
            if namespace=='biggy_note':
                from api.content_runtime import NotesSources
                note_ref={k:ref[k] for k in ('namespace','account_id','id')}
                rev=ref.get('revision',ref.get('observed_revision'))
                note_ref['observed_revision']='version:'+str(rev) if type(rev) is int else str(rev).replace('revision:','version:')
                NotesSources(self.home).resolve(note_ref)
                return {'state':'resolved','reference':copy.deepcopy(ref)}
            if namespace not in {'workspace_task','workspace_project','office_planner_task'}:raise ValueError('External namespace unavailable')
            expected=self.office_binding if namespace=='office_planner_task' else self.workspace_binding or self.facade.binding
            if binding!=expected:raise PermissionError('External authority account changed')
            # Existing authority bounded pages, never a latest revision replacement.
            offset=0
            while True:
                if namespace=='office_planner_task':page=self.facade.office.catalog(limit=200,offset=offset);rows=page['rows']
                else:
                    page=self.facade.workspace.catalog(limit=200,offset=offset);rows=page['tasks' if namespace=='workspace_task' else 'projects']
                found=next((r for r in rows if r['ref']['id']==ref.get('id')),None)
                if found:
                    wanted={k:ref[k] for k in ('namespace','account_id','id')}
                    rev=ref.get('revision',ref.get('observed_revision'));wanted['observed_revision']='revision:'+str(rev) if type(rev) is int else str(rev)
                    if found['ref']!=wanted:raise ValueError('External record revision changed')
                    return {'state':'resolved','reference':copy.deepcopy(ref)}
                offset=page['pagination']['next_offset']
                if offset is None:raise ValueError('External record absent')
                if offset>100000:raise Unavailable('External resolution page bound reached')
        def promoter(envelope,*,profile,actor):
            if profile!=self.account or actor not in {'owner','pa'}:raise PermissionError('Promotion context mismatch')
            self.check()
            if envelope.get('authority_binding')!=(self.workspace_binding or self.facade.binding):raise PermissionError('Pinned canonical authority changed')
            return self.facade.mutate(envelope)
        def receipt(op,*,namespace,payload_hash,authority_binding,profile,actor):
            if profile!=self.account or actor not in {'owner','pa'} or authority_binding!=(self.workspace_binding or self.facade.binding):raise PermissionError('Promotion receipt context mismatch')
            self.check();return self.facade.reconcile(op,namespace,payload_hash,authority_binding)
        return {'resolver':resolver,'promoter':promoter,'promotion_receipt':receipt,'promotion_account':lambda:self.workspace_binding or self.facade.binding}
    def dispatch(self,call):
        call=validate_call(call);self.check();entry=catalog()[call['tool']]
        if entry['family']=='gui':raise PermissionError('GUI requires exact retained Core dispatch')
        if entry['family']=='rolodex':
            from api.shared_rolodex_read import lookup
            result=lookup(self.home,copy.deepcopy(call['arguments']))
            self.check()
            return result
        if entry['family']=='tasks':return self.facade.dispatch(entry['dispatch'],copy.deepcopy(call['arguments']))
        if entry['family']=='records':
            from api.biggy_records import RequestContext,production_adapter
            ctx=RequestContext(self.home,'biggy','pa',True,frozenset({'records_read','records_write'}))
            adapter=production_adapter(ctx,**self.factories())
        else:
            from api.content_runtime import adapter_for_home
            adapter=adapter_for_home(self.home,mode='read' if entry['access']=='read' else 'pa',actor='pa')
        return adapter.dispatch(entry['dispatch'],copy.deepcopy(call['arguments']))
    def dispatch_gui(self, call, *, request_id, objective, admission=None):
        from api.biggy_gui_control import dispatch
        self.check()
        return dispatch(call,ticket=self.gui_ticket,session_id=self.session_id,request_id=request_id,objective=objective,admission=admission)

    def dispatch_olympus(self, call, *, request_id, objective):
        from api.olympus_control import BROWSER_COMMANDS, validate_action_for_owner
        self.check()
        call = validate_call(call)
        try:
            if call['tool'] != 'pa_olympus_control':
                raise ValueError('olympus_tool_invalid')
            args = validate_action_for_owner(call['arguments'], objective, operation_id=True, receiver=self.olympus_receiver)
        except ValueError as exc:
            return {'state': 'rejected', 'reason': str(exc)}
        args.pop('operation_id')
        result = BROWSER_COMMANDS.execute(self.olympus_receiver, request_id, args)
        if isinstance(result.get('view'), dict):
            # The existing n8n shared receipt canonicalizer admits integers
            # and strings. Preserve four decimal degrees and integer metres
            # for the readout without adding floats to that wire contract.
            view = result['view']
            result['view'] = {key: format(view[key], '.4f' if key != 'height_m' else '.0f') for key in view}
        return result

    def recover(self,call):
        """Pure source receipt reads only. Missing proof never authorizes replay."""
        call=validate_call(call);self.check();entry=catalog()[call['tool']];args=call['arguments']
        if call['tool']=='pa_workspace_mutate':
            from api.shared_tasks import digest
            return self.facade.reconcile(args['operation_id'],args['namespace'],digest(args),args['authority_binding'])
        if entry['family']=='records':
            from api.biggy_records import RequestContext,production_adapter
            ctx=RequestContext(self.home,'biggy','pa',True,frozenset({'records_read'}))
            adapter=production_adapter(ctx,**self.factories())
            from api.biggy_records_recovery import recover
            proof=recover(adapter,entry['dispatch'],args)
            return proof['result'] if proof.get('state')=='committed' else {'state':'outcome_unknown','resend':False}
        if entry['family']=='content':
            from api.content_runtime import adapter_for_home
            from api.content_recovery import recover
            adapter=adapter_for_home(self.home,mode='read',actor='pa')
            proof=recover(adapter,entry['dispatch'],args,binding_id=self.account)
            return proof['result'] if proof.get('state')=='committed' else {'state':'outcome_unknown','resend':False}
        return {'state':'outcome_unknown','resend':False}

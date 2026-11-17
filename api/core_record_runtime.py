"""Server-bound record executors: local Office SQL and existing Workspace owner proxy."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from api.core_record_sources import RecordSourceBinding, read_records
from api.core_source_contract import canonical_json, describe_record_sources


_FIELDS = ['id','project_id','title','status','priority','notes','revision','created_at','updated_at','provenance','source_key']


def workspace_snapshot_via_existing_proxy(resource="tasks"):
    """Use the existing owner bridge/cookie and redirect policy; never expose secrets."""
    from api import biggy_workspace_embed as embed
    if resource not in {'tasks','projects'}:raise ValueError('workspace_source_resource_invalid')
    origin=embed.load_upstream_origin()
    if not origin:
        raise ValueError('workspace_source_not_configured')
    token=embed._owner_session_token()
    req=embed._proxy_upstream_request(origin+'/api/v1/'+resource,method='GET',
        headers={'Cookie':'biggy_owner_session='+token,'Accept':'application/json'},body=b'')
    with embed._upstream_opener().open(req,timeout=30) as response:
        if response.status!=200:
            raise ValueError('workspace_source_http_unqualified')
        raw=response.read(1048577)
    if len(raw)>1048576:
        raise ValueError('workspace_source_size_limit')
    return json.loads(raw)


def read_workspace_snapshot(binding,request,*,verify_disposition,fetch_snapshot,clock=None):
    allowed={'request_id','session_id','profile','namespace','operation_id','record_id','expected_revision','limit','status'}
    if (binding.qualified is not True or binding.namespace!='workspace_task'
            or not isinstance(request,dict) or set(request)-allowed
            or any(request.get(k)!=getattr(binding,k) for k in ['namespace','profile','session_id'])
            or any(not isinstance(request.get(k),str) or not request[k].strip() for k in ['request_id','operation_id'])):
        raise ValueError('workspace_request_binding_invalid')
    limit=request.get('limit',50);ident=request.get('record_id');revision=request.get('expected_revision');status=request.get('status')
    if (type(limit) is not int or not 1<=limit<=100
            or (ident is not None and (not isinstance(ident,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',ident)
                                      or type(revision) is not int or not 1<=revision<=9007199254740991))
            or (ident is None and revision is not None)
            or (status is not None and status not in {'open','waiting','done','archived'})):
        raise ValueError('workspace_selection_invalid')
    if not callable(verify_disposition) or verify_disposition(dict(request)) is not True:
        raise ValueError('workspace_disposition_unverified')
    snapshot=fetch_snapshot()
    if (not isinstance(snapshot,dict) or set(snapshot)!={'tasks'} or not isinstance(snapshot['tasks'],list)
            or len(snapshot['tasks'])>1000):
        raise ValueError('workspace_source_snapshot_unqualified')
    rows=[];seen=set()
    for value in snapshot['tasks']:
        if not isinstance(value,dict) or value.get('deleted_at') is not None:
            raise ValueError('workspace_source_row_unqualified')
        row={key:value.get(key) for key in _FIELDS};dbid=row['id'];rev=row['revision']
        if (not isinstance(dbid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',dbid) or dbid in seen
                or type(rev) is not int or not 1<=rev<=9007199254740991
                or not isinstance(row['title'],str) or not row['title'].strip()
                or row['status'] not in {'open','waiting','done','archived'}
                or len(canonical_json(row).encode())>32768):
            raise ValueError('workspace_source_row_unqualified')
        seen.add(dbid)
        if ident is not None and dbid!=ident:
            continue
        if ident is not None and revision!=rev:
            raise ValueError('record_revision_conflict')
        if status is not None and row['status']!=status:
            continue
        row.update(source_id=f'workspace_task:{binding.profile}:{dbid}',record_revision=rev,owner_approval_state='unqualified')
        rows.append(row)
    if ident is not None and ident not in seen:
        raise ValueError('record_not_found')
    complete=len(rows)<=limit;rows=rows[:limit]
    observed=(clock or (lambda:datetime.now(timezone.utc)))()
    if not isinstance(observed,datetime) or observed.tzinfo is None:
        raise ValueError('record_clock_unqualified')
    return {'schema':'core.canonical-record-read.v1','namespace':'workspace_task','profile':binding.profile,
            'session_id':binding.session_id,'request_id':request['request_id'],'operation_id':request['operation_id'],
            'source_observed_at':observed.astimezone(timezone.utc).isoformat(),'complete':complete,
            'rows':rows,'gaps':[] if complete else ['row_limit'],'owner_approval_coverage':'not_an_approval_queue',
            'source_revision':hashlib.sha256(canonical_json(rows).encode()).hexdigest()}


class RuntimeRecordSources:
    """Closed server source bindings; the model selects only a declared namespace."""
    def __init__(self,*,profile,session_id,profile_home,state_root,workspace_origin=None,workspace_fetcher=None,document_source=None,brief_source=None,catalog_factory=None,retained_factory=None,lesson_factory=None,original_factory=None,registry_factory=None,brief_only=False):
        if (not isinstance(profile,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',profile)
                or not isinstance(session_id,str) or not session_id
                or not isinstance(profile_home,Path) or not profile_home.is_absolute()
                or profile_home.name!=profile or state_root!=profile_home/'webui-state'):
            raise ValueError('runtime_record_profile_unqualified')
        self.bindings = {}
        if brief_only:
            if brief_source is None or any(value is not None for value in (
                    workspace_origin, workspace_fetcher, document_source, catalog_factory, retained_factory, lesson_factory,
                    original_factory, registry_factory)):
                raise ValueError('runtime_brief_only_sources_invalid')
        else:
            self.bindings['office_planner'] = RecordSourceBinding('office_planner',profile,session_id,state_root/'office-planner/tasks.sqlite',True)
            self.bindings['biggy_notes'] = RecordSourceBinding('biggy_notes',profile,session_id,state_root/'biggy-notes/notes.sqlite',True)
        self.workspace_fetcher=workspace_fetcher
        self.document_source=document_source
        self.brief_source=brief_source
        self.native_state_dir=state_root/'biggy-gpt'
        self.lesson_factory=lesson_factory
        self.lesson_binding=None
        self.retained_factory=retained_factory
        self.retained_binding=None
        self.catalog_factory=catalog_factory
        self.catalog_binding=None
        self.original_factory=original_factory
        self.original_binding=None
        self.registry_factory=registry_factory
        self.registry_binding=None
        if registry_factory is not None:
            from api.original_v8_registry_contract import capability
            from types import SimpleNamespace
            if not callable(registry_factory):raise ValueError('runtime_registry_factory_invalid')
            self.registry_binding=SimpleNamespace(profile=profile,session_id=session_id)
            self.bindings={}
            self.document_source=self.brief_source=self.catalog_factory=self.original_factory=None
            self.capabilities=[capability(profile,session_id)]
            return
        if original_factory is not None:
            from api.original_v8_directory import Binding,describe_capability
            if not callable(original_factory):raise ValueError('runtime_original_factory_invalid')
            self.original_binding=Binding(profile,session_id,True)
            self.bindings={}
            self.document_source=self.brief_source=self.catalog_factory=None
            self.capabilities=[describe_capability(self.original_binding)]
            return
        if workspace_origin is not None:
            from api.biggy_workspace_embed import load_upstream_origin
            if load_upstream_origin({'HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM':workspace_origin})!=workspace_origin.rstrip('/'):
                raise ValueError('runtime_workspace_origin_unqualified')
            if not callable(workspace_fetcher):
                raise ValueError('runtime_workspace_transport_missing')
            # Remote database path describes the known existing provider, never a local read target.
            self.bindings['workspace_task']=RecordSourceBinding('workspace_task',profile,session_id,Path('/var/lib/biggy-workspace/workspace.sqlite3'),True)
        self.capabilities=describe_record_sources(self.bindings.values(),profile=profile,session_id=session_id)
        if document_source is not None:
            from api.core_document_source import validate_document_capability
            cap=document_source.capability
            validate_document_capability(cap)
            if cap['profile'] != profile or cap['session_id'] != session_id:
                raise ValueError('runtime_document_profile_unqualified')
            self.capabilities=sorted([*self.capabilities,cap],key=lambda c:c['namespace'])

        if brief_source is not None:
            from api.core_brief_source import validate_brief_capability
            cap=brief_source.capability
            validate_brief_capability(cap)
            if cap['profile'] != profile or cap['session_id'] != session_id:
                raise ValueError('runtime_brief_profile_unqualified')
            self.capabilities=sorted([*self.capabilities,cap],key=lambda c:c['namespace'])

        if lesson_factory is not None:
            from api.profile_lesson_source import capability
            from types import SimpleNamespace
            if not callable(lesson_factory):raise ValueError('runtime_lesson_factory_invalid')
            self.lesson_binding=SimpleNamespace(profile=profile,session_id=session_id)
            self.capabilities=sorted([*self.capabilities,capability(profile,session_id)],key=lambda c:c['namespace'])

        if retained_factory is not None:
            from api.core_retained_source import capability
            from types import SimpleNamespace
            if not callable(retained_factory):raise ValueError('runtime_retained_factory_invalid')
            self.retained_binding=SimpleNamespace(profile=profile,session_id=session_id)
            self.capabilities=sorted([*self.capabilities,capability(profile,session_id)],key=lambda c:c['namespace'])

        if catalog_factory is not None:
            from api.tool_armory import CatalogBinding, describe_capability
            if not callable(catalog_factory):
                raise ValueError('runtime_catalog_factory_invalid')
            self.catalog_binding=CatalogBinding(profile,session_id,True)
            cap=describe_capability(self.catalog_binding)
            self.capabilities=sorted([*self.capabilities,cap],key=lambda c:c['namespace'])

    def read(self,request,*,verify_disposition,admitted_core_capabilities=None,read_reservation=None):
        namespace=request.get('namespace') if isinstance(request,dict) else None
        if namespace == 'original_armory_registry':
            return self._read_registry(request,verify_disposition=verify_disposition,admitted_core_capabilities=admitted_core_capabilities,read_reservation=read_reservation)
        if namespace == 'original_armory':
            return self._read_original(request,verify_disposition=verify_disposition,
                admitted_core_capabilities=admitted_core_capabilities,read_reservation=read_reservation)
        if namespace == 'profile_lessons':
            return self._read_lesson(request,verify_disposition=verify_disposition,admitted_core_capabilities=admitted_core_capabilities,read_reservation=read_reservation)
        if namespace == 'paperclip_retained':
            return self._read_retained(request,verify_disposition=verify_disposition,admitted_core_capabilities=admitted_core_capabilities,read_reservation=read_reservation)
        if namespace == 'tool_catalog':
            return self._read_catalog(request,verify_disposition=verify_disposition,admitted_core_capabilities=admitted_core_capabilities,read_reservation=read_reservation)
        if namespace == 'task_sources':
            return self._read_task_sources(request, verify_disposition=verify_disposition)
        if namespace == 'daily_brief' and self.brief_source is not None:
            return self.brief_source.read(request,verify_disposition=verify_disposition)
        if namespace == 'library_document' and self.document_source is not None:
            return self.document_source.read(request,verify_disposition=verify_disposition)
        if namespace not in self.bindings:
            raise ValueError('runtime_source_not_registered')
        binding=self.bindings[namespace]
        if namespace in {'office_planner','biggy_notes'}:
            return read_records(binding,request,verify_disposition=verify_disposition)
        return read_workspace_snapshot(binding,request,verify_disposition=verify_disposition,fetch_snapshot=self.workspace_fetcher)


    def _read_task_sources(self, request, *, verify_disposition):
        from api.core_source_contract import (
            canonical_hash, source_packet_envelope, task_sources_child_requests,
            validate_task_sources_packet, validate_task_sources_request)
        from api.core_disposition_journal import _validate_packet

        request = copy.deepcopy(request)
        validate_task_sources_request(request, self.capabilities)
        children = task_sources_child_requests(request)

        class AuthorizationChanged(RuntimeError):
            pass

        def authorize(child=None):
            # Never downgrade a missing/changed journal or capability to partial source data.
            try:
                validate_task_sources_request(request, self.capabilities)
                if (child is not None and child not in children) or not callable(verify_disposition):
                    raise ValueError('task_sources_disposition_unverified')
                if verify_disposition(copy.deepcopy(request)) is not True:
                    raise ValueError('task_sources_disposition_unverified')
            except Exception as exc:
                raise AuthorizationChanged('task_sources_authorization_changed') from exc
            return True

        authorize()
        entries = []
        for child in children:
            authorize(child)
            namespace = child['namespace']
            # Binding/capability absence is an admission failure, not source unavailability.
            binding = self.bindings.get(namespace)
            if (binding is None or binding.qualified is not True
                    or binding.profile != request['profile'] or binding.session_id != request['session_id']):
                raise ValueError('task_sources_binding_changed')
            evidence = None
            failure = None
            try:
                packet = self.read(child, verify_disposition=lambda selected: authorize(selected))
                evidence = source_packet_envelope(packet)
                _validate_packet(evidence, child)
            except (OSError, TimeoutError):
                failure = 'source_unavailable'
            except sqlite3.DatabaseError:
                failure = 'source_read_failed'
            except json.JSONDecodeError:
                failure = 'source_unqualified'
            except ValueError as exc:
                known = {
                    'workspace_source_not_configured', 'workspace_source_http_unqualified',
                    'workspace_source_size_limit', 'workspace_source_snapshot_unqualified',
                    'workspace_source_row_unqualified', 'record_database_invalid',
                    'record_snapshot_required', 'record_schema_unqualified', 'record_payload_invalid',
                    'record_payload_identity_mismatch', 'record_row_bounds_invalid',
                    'record_revision_or_fields_unqualified', 'record_revision_conflict',
                    'record_not_found', 'record_clock_unqualified', 'record_database_identity_changed'}
                if str(exc) not in known:
                    raise
                evidence = None
                failure = 'source_unqualified'
            entries.append({'namespace': namespace, 'source_request': child,
                            'source_evidence': evidence, 'failure': failure})
        authorize()
        gaps = sorted({entry['namespace'] + ':' + gap for entry in entries
                       for gap in ([entry['failure']] if entry['failure'] is not None
                                   else entry['source_evidence']['source_packet']['gaps'])})
        packet = {'schema': 'core.task-sources-read.v1', 'namespace': 'task_sources',
                  **{key: request[key] for key in ('profile', 'session_id', 'request_id',
                      'operation_id', 'source_capabilities_hash')},
                  'source_observed_at': datetime.now(timezone.utc).isoformat(),
                  'complete': not gaps, 'rows': entries, 'gaps': gaps,
                  'owner_approval_coverage': 'not_an_approval_queue',
                  'source_revision': canonical_hash(entries)}
        return validate_task_sources_packet(packet, request, validate_child=_validate_packet)


    def _read_lesson(self, request, *, verify_disposition, admitted_core_capabilities, read_reservation):
        from api.profile_lesson_source import validate_request, validate_envelope
        from api.core_source_contract import canonical_hash, source_packet_envelope
        request, admitted = copy.deepcopy((request, admitted_core_capabilities))
        if self.lesson_binding is None or not callable(self.lesson_factory):
            raise ValueError('runtime_lesson_not_registered')
        cap = validate_request(request, admitted)
        if read_reservation is None:
            raise ValueError('runtime_lesson_read_reservation_required')
        from api.core_disposition_journal import get_scoped_source_request
        def lesson():
            decision = get_scoped_source_request(request,
                conversation_scope=request['profile'] + ':' + request['session_id'],
                state_dir=self.native_state_dir, read_reservation=read_reservation)
            if canonical_hash(decision['source_capabilities']) != canonical_hash(admitted):
                raise ValueError('runtime_lesson_admitted_set_not_lesson')
            return decision
        lesson_decision = lesson()
        if canonical_hash(admitted) != canonical_hash(self.capabilities):
            raise ValueError('runtime_lesson_admitted_capabilities_changed')
        if not callable(verify_disposition) or verify_disposition(copy.deepcopy(request)) is not True:
            raise ValueError('runtime_lesson_disposition_unverified')
        # Orchestration owns record_source_read before reaching this first factory access.
        source = self.lesson_factory(binding=self.lesson_binding,
                                      admitted_core_capabilities=copy.deepcopy(admitted))
        if source.capability != cap:
            raise ValueError('runtime_lesson_factory_binding_changed')
        packet = source.read(request, verify_disposition=verify_disposition)
        validate_envelope(source_packet_envelope(packet), request, admitted)
        if verify_disposition(copy.deepcopy(request)) is not True or lesson() != lesson_decision:
            raise ValueError('runtime_lesson_disposition_changed_during_capture')
        return packet

    def _read_retained(self, request, *, verify_disposition, admitted_core_capabilities, read_reservation):
        from api.core_retained_source import validate_request, validate_envelope
        from api.core_source_contract import canonical_hash, source_packet_envelope
        request, admitted = copy.deepcopy((request, admitted_core_capabilities))
        if self.retained_binding is None or not callable(self.retained_factory):
            raise ValueError('runtime_retained_not_registered')
        cap = validate_request(request, admitted)
        if read_reservation is None:
            raise ValueError('runtime_retained_read_reservation_required')
        from api.core_disposition_journal import get_scoped_source_request
        def retained():
            decision = get_scoped_source_request(request,
                conversation_scope=request['profile'] + ':' + request['session_id'],
                state_dir=self.native_state_dir, read_reservation=read_reservation)
            if canonical_hash(decision['source_capabilities']) != canonical_hash(admitted):
                raise ValueError('runtime_retained_admitted_set_not_retained')
            return decision
        retained_decision = retained()
        if canonical_hash(admitted) != canonical_hash(self.capabilities):
            raise ValueError('runtime_retained_admitted_capabilities_changed')
        if not callable(verify_disposition) or verify_disposition(copy.deepcopy(request)) is not True:
            raise ValueError('runtime_retained_disposition_unverified')
        # Orchestration owns record_source_read before reaching this first factory access.
        source = self.retained_factory(binding=self.retained_binding,
                                      admitted_core_capabilities=copy.deepcopy(admitted))
        if source.capability != cap:
            raise ValueError('runtime_retained_factory_binding_changed')
        packet = source.read(request, verify_disposition=verify_disposition)
        validate_envelope(source_packet_envelope(packet), request, admitted)
        if verify_disposition(copy.deepcopy(request)) is not True or retained() != retained_decision:
            raise ValueError('runtime_retained_disposition_changed_during_capture')
        return packet

    def _read_catalog(self, request, *, verify_disposition, admitted_core_capabilities, read_reservation):
        from api.core_tool_catalog import validate_catalog_request, validate_catalog_envelope
        from api.core_source_contract import canonical_hash, source_packet_envelope
        request, admitted = copy.deepcopy((request, admitted_core_capabilities))
        if self.catalog_binding is None or not callable(self.catalog_factory):
            raise ValueError('runtime_catalog_not_registered')
        cap = validate_catalog_request(request, admitted)
        if read_reservation is None:
            raise ValueError('runtime_catalog_read_reservation_required')
        from api.core_disposition_journal import get_scoped_source_request
        def retained():
            decision = get_scoped_source_request(request,
                conversation_scope=request['profile'] + ':' + request['session_id'],
                state_dir=self.native_state_dir, read_reservation=read_reservation)
            if canonical_hash(decision['source_capabilities']) != canonical_hash(admitted):
                raise ValueError('runtime_catalog_admitted_set_not_retained')
            return decision
        retained_decision = retained()
        if canonical_hash(admitted) != canonical_hash(self.capabilities):
            raise ValueError('runtime_catalog_admitted_capabilities_changed')
        if not callable(verify_disposition) or verify_disposition(copy.deepcopy(request)) is not True:
            raise ValueError('runtime_catalog_disposition_unverified')
        # Orchestration owns record_source_read before reaching this first factory access.
        source = self.catalog_factory(binding=self.catalog_binding,
                                      admitted_core_capabilities=copy.deepcopy(admitted))
        if source.capability != cap:
            raise ValueError('runtime_catalog_factory_binding_changed')
        packet = source.read(request, verify_disposition=verify_disposition)
        validate_catalog_envelope(source_packet_envelope(packet), request, admitted)
        if verify_disposition(copy.deepcopy(request)) is not True or retained() != retained_decision:
            raise ValueError('runtime_catalog_disposition_changed_during_capture')
        return packet

    def _read_original(self,request,*,verify_disposition,admitted_core_capabilities,read_reservation):
        from api.core_original_armory import validate_original_request
        from api.core_disposition_journal import get_scoped_source_request
        from api.core_source_contract import canonical_hash
        request,admitted=copy.deepcopy((request,admitted_core_capabilities))
        if self.original_binding is None or not callable(self.original_factory):raise ValueError('runtime_rea_not_registered')
        cap=validate_original_request(request,admitted)
        if read_reservation is None:raise ValueError('runtime_rea_reservation_required')
        def retained():
            decision=get_scoped_source_request(request,conversation_scope=request['profile']+':'+request['session_id'],
                state_dir=self.native_state_dir,read_reservation=read_reservation)
            if canonical_hash(decision['source_capabilities'])!=canonical_hash(admitted):raise ValueError('runtime_rea_caps_not_retained')
            return decision
        decision=retained()
        if canonical_hash(admitted)!=canonical_hash(self.capabilities):raise ValueError('runtime_rea_caps_changed')
        if not callable(verify_disposition) or verify_disposition(copy.deepcopy(request)) is not True:raise ValueError('runtime_rea_disposition_unverified')
        source=self.original_factory(binding=self.original_binding,admitted_core_capabilities=copy.deepcopy(admitted))
        if source.capability!=cap:raise ValueError('runtime_original_factory_binding_changed')
        def verify(req,caps,reservation):
            return (req==request and canonical_hash(caps)==canonical_hash(admitted) and reservation==read_reservation
                    and retained()==decision and verify_disposition(copy.deepcopy(req)) is True)
        return source.read(request,admitted_capabilities=admitted,read_reservation=read_reservation,
                           verify_retained=verify)

    def _read_registry(self,request,*,verify_disposition,admitted_core_capabilities,read_reservation):
        from api.core_original_registry import validate_registry_request
        from api.core_disposition_journal import get_scoped_source_request
        from api.core_source_contract import canonical_hash
        request,admitted=copy.deepcopy((request,admitted_core_capabilities))
        if self.registry_binding is None or not callable(self.registry_factory):raise ValueError('runtime_registry_not_registered')
        cap=validate_registry_request(request,admitted)
        if read_reservation is None:raise ValueError('runtime_registry_reservation_required')
        def retained():
            decision=get_scoped_source_request(request,conversation_scope=request['profile']+':'+request['session_id'],
                state_dir=self.native_state_dir,read_reservation=read_reservation)
            if canonical_hash(decision['source_capabilities'])!=canonical_hash(admitted):raise ValueError('runtime_registry_caps_not_retained')
            return decision
        decision=retained()
        if canonical_hash(admitted)!=canonical_hash(self.capabilities):raise ValueError('runtime_registry_caps_changed')
        if not callable(verify_disposition) or verify_disposition(copy.deepcopy(request)) is not True:raise ValueError('runtime_registry_disposition_unverified')
        source=self.registry_factory(binding=self.registry_binding,admitted_core_capabilities=copy.deepcopy(admitted))
        if source.capability!=cap:raise ValueError('runtime_registry_factory_binding_changed')
        def verify(req,caps,reservation):
            return (req==request and canonical_hash(caps)==canonical_hash(admitted) and reservation==read_reservation
                    and retained()==decision and verify_disposition(copy.deepcopy(req)) is True)
        return source.read(request,admitted_capabilities=admitted,read_reservation=read_reservation,
                           verify_retained=verify)

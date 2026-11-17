"""Durable, operator-owned settings for the Biggy cockpit."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from threading import RLock
from typing import Any


_SETTINGS_PATH = Path.home() / ".config" / "argus" / "biggy-operator-settings.json"
_LOCK = RLock()
_DEFAULTS = {"speech_sync_gain": 1.1, "speech_sync_lead_ms": 80}


def _clamp_number(value: Any, *, low: float, high: float, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = fallback
    return max(low, min(high, number))


def _normalized(payload: dict[str, Any] | None) -> dict[str, Any]:
    source = payload if isinstance(payload, dict) else {}
    return {
        "schema": "biggy.operator_settings.v1",
        "speech_sync_gain": _clamp_number(
            source.get("speech_sync_gain"), low=0.5, high=2.0,
            fallback=_DEFAULTS["speech_sync_gain"],
        ),
        "speech_sync_lead_ms": int(round(_clamp_number(
            source.get("speech_sync_lead_ms"), low=-250, high=300,
            fallback=_DEFAULTS["speech_sync_lead_ms"],
        ))),
    }


def read_operator_settings() -> dict[str, Any]:
    """Read the durable settings, returning bounded defaults on any damage."""
    with _LOCK:
        try:
            payload = json.loads(_SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            payload = {}
        return _normalized(payload)



# Shared by both WebUI processes and both writers; GET never creates this lock.
from contextlib import contextmanager
import fcntl
import hashlib
import re

_VISUAL = "workspace_calendar_visuals"
_MAX_STORE = 1024 * 1024
class VisualConflict(ValueError):
    pass
class SettingsUnavailable(RuntimeError):
    pass

def _strict_settings():
    try:
        raw = _SETTINGS_PATH.read_bytes()
    except FileNotFoundError:
        return {}
    if len(raw) > _MAX_STORE:
        raise SettingsUnavailable("Settings are too large; nothing was changed")
    try:
        value = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise SettingsUnavailable("Settings are damaged; nothing was changed") from exc
    if not isinstance(value, dict):
        raise SettingsUnavailable("Settings are damaged; nothing was changed")
    _visual_scopes(value)
    return value

def _ident(value, maximum=512):
    if not isinstance(value, str) or not value or len(value)>maximum or any(ord(c)<32 for c in value):
        raise ValueError("Invalid visual identity")
    return value

def _color(value):
    if not isinstance(value,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",value):
        raise ValueError("Choose a valid color")
    return value.lower()

def _visual_scopes(value):
    scopes=value.get(_VISUAL,{})
    if not isinstance(scopes,dict) or len(scopes)>16:raise SettingsUnavailable("Visual settings are damaged")
    try:
        for key,scope in scopes.items():
            if not re.fullmatch(r"[a-f0-9]{64}",key) or not isinstance(scope,dict) or set(scope)!={'binding_id','account_id','revision','calendars','masters'}:raise ValueError()
            _ident(scope['binding_id']);_ident(scope['account_id'])
            if type(scope['revision']) is not int or scope['revision']<0:raise ValueError()
            if key!=_scope_key(scope):raise ValueError()
            for name,limit in (('calendars',128),('masters',512)):
                entries=scope[name]
                if not isinstance(entries,dict) or len(entries)>limit:raise ValueError()
                for ident,color in entries.items():
                    if name=='calendars':_ident(ident)
                    else:
                        pair=json.loads(ident)
                        if not isinstance(pair,list) or len(pair)!=2:raise ValueError()
                        for part in pair:_ident(part)
                        if ident!=json.dumps(pair,separators=(',',':'),ensure_ascii=False):raise ValueError()
                    _color(color)
    except (ValueError,TypeError,KeyError) as exc:raise SettingsUnavailable("Visual settings are damaged") from exc
    return scopes

def _scope_key(context):
    return hashlib.sha256(json.dumps([context['binding_id'],context['account_id']],separators=(',',':')).encode()).hexdigest()

@contextmanager
def _write_guard():
    with _LOCK:
        _SETTINGS_PATH.parent.mkdir(parents=True,exist_ok=True)
        lock_path=_SETTINGS_PATH.with_name(_SETTINGS_PATH.name+'.lock')
        fd=os.open(lock_path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)

def _atomic_settings(value):
    raw=(json.dumps(value,indent=2,sort_keys=True)+'\n').encode()
    if len(raw)>_MAX_STORE:raise ValueError("Visual settings limit reached")
    fd,temporary=tempfile.mkstemp(prefix='.biggy-operator-settings-',suffix='.json',dir=_SETTINGS_PATH.parent)
    try:
        with os.fdopen(fd,'wb') as handle:handle.write(raw);handle.flush();os.fsync(handle.fileno())
        os.replace(temporary,_SETTINGS_PATH)
        directory=os.open(_SETTINGS_PATH.parent,os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:
        try:os.unlink(temporary)
        except FileNotFoundError:pass

def write_operator_settings(payload):
    """Legacy speech contract, with a fresh shared-lock read preserving visuals."""
    if not isinstance(payload,dict):raise ValueError('Invalid settings')
    with _write_guard():
        current=_strict_settings()
        speech=_normalized({**current,**{k:v for k,v in payload.items() if k in _DEFAULTS}})
        _atomic_settings({**current,**speech})
        return speech

def read_calendar_visual_settings(context):
    for key in ('binding_id','account_id','generation'):_ident(context[key])
    scopes=_visual_scopes(_strict_settings())
    scope=scopes.get(_scope_key(context),{'binding_id':context['binding_id'],'account_id':context['account_id'],'revision':0,'calendars':{},'masters':{}})
    return {'schema':'biggy.workspace.calendar-visuals.v1',**{k:context[k] for k in ('binding_id','account_id','generation','calendar_ids')},**scope}

def write_calendar_visual_settings(payload,context,*,still_bound,verify_created):
    if not isinstance(payload,dict) or set(payload)!={'schema','expected','action','calendar_id','color','created'} or payload['schema']!='biggy.workspace.calendar-visual-update.v1':raise ValueError('Invalid visual settings request')
    expected=payload['expected']
    if not isinstance(expected,dict) or set(expected)!={'binding_id','account_id','generation','revision'} or type(expected['revision']) is not int or expected['revision']<0:raise ValueError('Visual revision is required')
    if any(expected[k]!=context[k] for k in ('binding_id','account_id','generation')):raise PermissionError('Calendar account changed; refresh colors')
    calendar=_ident(payload['calendar_id'])
    if calendar not in context['calendar_ids']:raise PermissionError('Calendar is no longer available')
    action=payload['action']
    if action not in ('set_calendar','reset_calendar','set_created_appointment'):raise ValueError('Invalid visual action')
    color=None if action=='reset_calendar' else _color(payload['color'])
    if action=='reset_calendar' and payload['color'] is not None:raise ValueError('Invalid reset')
    if action=='set_created_appointment':
        created=verify_created(payload['created'],calendar)  # Provider READ before flock.
        event=_ident(created)
    elif payload['created'] is not None:raise ValueError('Invalid created appointment')
    with _write_guard():
        current=_strict_settings();scopes=dict(_visual_scopes(current));key=_scope_key(context)
        scope=dict(scopes.get(key,{'binding_id':context['binding_id'],'account_id':context['account_id'],'revision':0,'calendars':{},'masters':{}}))
        if scope['revision']!=expected['revision']:raise VisualConflict('Colors changed on another screen; refresh before saving')
        scope['calendars']=dict(scope['calendars']);scope['masters']=dict(scope['masters'])
        if action=='reset_calendar':scope['calendars'].pop(calendar,None)
        elif action=='set_calendar':scope['calendars'][calendar]=color
        else:scope['masters'][json.dumps([calendar,event],separators=(',',':'),ensure_ascii=False)]=color
        scope['revision']+=1;scopes[key]=scope;updated={**current,_VISUAL:scopes};_visual_scopes(updated)
        still_bound()  # Local credential/profile fence only; no network under flock.
        _atomic_settings(updated)
    return {'schema':'biggy.workspace.calendar-visuals.v1',**{k:context[k] for k in ('generation','calendar_ids')},**scope}

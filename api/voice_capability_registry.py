"""Explicit fixed-capability registry; no dynamic import or model-selected URL."""
import re
from types import MappingProxyType
class CapabilityRefused(ValueError):pass
class CapabilityRegistry:
 def __init__(self,entries):
  if not isinstance(entries,dict) or not entries or len(entries)>32:raise CapabilityRefused('capability_registry_invalid')
  verified={}
  for key,adapter in entries.items():
   if (not isinstance(key,tuple) or len(key)!=2 or not isinstance(key[0],str) or not re.fullmatch(r'[a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*){1,5}',key[0]) or type(key[1]) is not int or not 1<=key[1]<=99 or not callable(adapter)):raise CapabilityRefused('capability_registry_invalid')
   verified[key]=adapter
  self._entries=MappingProxyType(verified)
 def supports(self,capability_id,adapter_version):
  return isinstance(capability_id,str) and type(adapter_version) is int and (capability_id,adapter_version) in self._entries
 def __call__(self,call):
  if not isinstance(call,dict) or call.get('schema')!='biggy.voice-core-call.v1':raise CapabilityRefused('capability_contract_invalid')
  key=(call.get('capability_id'),call.get('adapter_version'))
  if not isinstance(key[0],str) or type(key[1]) is not int or key not in self._entries:raise CapabilityRefused('capability_unavailable')
  return self._entries[key](call)

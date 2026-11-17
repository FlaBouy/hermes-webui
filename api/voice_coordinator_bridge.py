"""Private n8n callback contract. No listener or auth exemption is installed.

The deployment must supply verified direct peer addresses and a dedicated
secret. Forwarded headers, cookies and client-supplied result data are never
accepted as provenance. Unknown outcomes are not retried.
"""
import hmac,ipaddress,re
class BridgeRefused(ValueError):pass
class InternalBridge:
 def __init__(self,admission,*,secret,peer_addresses):
  if not isinstance(secret,str) or len(secret)<32 or not isinstance(peer_addresses,(tuple,list,set)) or not peer_addresses:raise BridgeRefused('bridge_configuration_unavailable')
  try:self.peers=frozenset(ipaddress.ip_address(addr) for addr in peer_addresses)
  except (ValueError,TypeError):raise BridgeRefused('bridge_configuration_unavailable') from None
  if any(addr.is_unspecified or addr.is_multicast for addr in self.peers):raise BridgeRefused('bridge_configuration_unavailable')
  self.admission=admission;self.secret=secret
 def handle(self,operation,*,peer,authorization,body):
  try:address=ipaddress.ip_address(peer)
  except (ValueError,TypeError):raise BridgeRefused('bridge_denied') from None
  if address not in self.peers or not isinstance(authorization,str) or not hmac.compare_digest(authorization,'Bearer '+self.secret):raise BridgeRefused('bridge_denied')
  if operation not in {'claim','dispatch'} or not isinstance(body,dict) or set(body)!={'turn_ref'} or not isinstance(body['turn_ref'],str) or not re.fullmatch(r'v_[a-z0-9]{28}',body['turn_ref']):raise BridgeRefused('invalid_reference')
  try:
   return self.admission.claim(body['turn_ref'],self.secret) if operation=='claim' else self.admission.dispatch(body['turn_ref'],self.secret)
  except Exception:raise BridgeRefused('turn_unavailable_or_unknown') from None

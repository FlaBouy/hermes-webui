"""Bounded real-time ordering; never tolerates future approval or extends expiry.
No caller clock injection, clock offset, NTP/settings change or approval issuance.
The original independent_eligible predicate must still run after this helper.
"""
import time
MAX_WAIT_SECONDS=0.250
def await_approval_time(approved,request_id):
 approval=(approved.get('independent_transport_approvals')or{}).get(request_id,{})
 issued,expires=approval.get('approved_at_ms'),approval.get('expires_at_ms')
 if type(issued)is not int or type(expires)is not int or issued>=expires:
  raise ValueError('canonical_approval_time_shape')
 actual=int(time.time()*1000)
 if actual>=expires:raise ValueError('canonical_approval_expired')
 if issued-actual>int(MAX_WAIT_SECONDS*1000):raise ValueError('canonical_clock_order_exceeds_bounded_wait')
 deadline=time.monotonic()+MAX_WAIT_SECONDS
 while int(time.time()*1000)<issued and time.monotonic()<deadline:
  remaining=issued-int(time.time()*1000)
  time.sleep(min(0.010,max(0.001,remaining/1000)))
 actual=int(time.time()*1000)
 if not issued<=actual<expires:raise ValueError('canonical_approval_not_current')
 return {'approved_at_ms':issued,'checked_local_at_ms':actual,'expires_at_ms':expires}

"""Bounded local observation of one existing REA job; never starts work."""
import time

class ReaWatchRefused(ValueError):pass
def watch(*,principal,commit_report,on_terminal,stop,clock=time.monotonic,wait_seconds=1,timeout=420):
 if not all(callable(x) for x in (getattr(principal,'observe_status',None),commit_report,on_terminal,getattr(stop,'wait',None),clock)) or not 0<wait_seconds<=5 or not 0<timeout<=420:raise ReaWatchRefused('watch_configuration_invalid')
 try:return _observe(principal,commit_report,on_terminal,stop,clock,wait_seconds,timeout)
 finally:
  close=getattr(principal,'close',None)
  if callable(close):close()
def _observe(principal,commit_report,on_terminal,stop,clock,wait_seconds,timeout):
 deadline=clock()+timeout
 while clock()<deadline:
  try:status=principal.observe_status()
  except Exception:
   on_terminal({'state':'observation_unconfirmed','final_answer':False,'replay_allowed':False});return
  state=status.get('status') if isinstance(status,dict) else None
  if state in {'completed','partial'}:
   try:result=commit_report()
   except Exception:
    on_terminal({'state':'report_unconfirmed','job_status':state,'final_answer':False,'replay_allowed':False});return
   on_terminal({'state':'report_linked','job_status':state,'result':result,'final_answer':False,'replay_allowed':False});return
  if state in {'error','cancelled','interrupted','cleanup_uncertain'}:
   on_terminal({'state':'analysis_terminal','job_status':state,'final_answer':False,'replay_allowed':False});return
  if state not in {'authorizing','running','writing','cancelling'}:
   on_terminal({'state':'observation_unconfirmed','final_answer':False,'replay_allowed':False});return
  if stop.wait(wait_seconds):return
 on_terminal({'state':'observation_expired','final_answer':False,'replay_allowed':False})

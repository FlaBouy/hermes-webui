"""Build a Core read request from the exact verified Realtime tool result.

Caller supplies the already-authenticated owner authority; this module neither
creates an owner grant nor invokes a tool, provider, calendar, or network.
"""
import copy,datetime,logging,re
from zoneinfo import ZoneInfo
from api.realtime_tool_plan import validate

class SelectedReadRefused(ValueError):pass

# Only an unqualified owner-supplied tomorrow may be deferred to Core's
# verified whole-day resolver. Never infer a clock time, timezone, or event date.
def _unqualified_tomorrow(text,now=None):
 if len(re.findall(r'\btomorrow\b',text,re.I))!=1:return False
 if re.search(r'\b(?:not|never|or|through|overnight|today|tonight|yesterday|next|this|week|weekend|days?|morning|afternoon|evening|night|early|late|noon|lunchtime|midnight|sunrise|sunset|before|after|until|between|except|hours?|minutes?|timezone|time\s+zone|local\s+time|eastern|pacific|mountain|central|utc|gmt|est|edt|pst|pdt|mst|mdt|cst|cdt|et|pt|mt|ct|monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|march|april|may|june|july|august|september|october|november|december)\b',text,re.I):return False
 if re.search(r'\b\d{1,2}:\d{2}\b|\b\d{1,2}\s*(?:a\.?m\.?|p\.?m\.?)\b|\b\d{1,4}[/-]\d{1,2}(?:[/-]\d{1,4})?\b|\b(?:tomorrow|at|by|around|from)\s+(?:at\s+)?\d{1,2}\b|\b(?:at|by|around|from)\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b|\bo[\'’]?clock\b',text,re.I):return False
 local=(now or datetime.datetime.now(datetime.timezone.utc)).astimezone(ZoneInfo('America/Chicago'))
 # Do not resolve a relative date while this turn could cross local midnight.
 minute=local.hour*60+local.minute
 return 5<=minute<1430

def _unqualified_today(text,now=None):
 # Reuse the same conservative qualifier and midnight checks as tomorrow.
 # Replacing only this exact owner-supplied word must not broaden a request
 # that already includes a different date, a clock time, or a timezone.
 if len(re.findall(r'\btoday\b',text,re.I))!=1 or re.search(r'\btomorrow\b',text,re.I):return False
 return _unqualified_tomorrow(re.sub(r'\btoday\b','tomorrow',text,count=1,flags=re.I),now=now)

_NEXT_WEEKDAY=re.compile(r'\bnext\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',re.I)

def _next_weekday_window(text,now=None):
 # A single explicit weekday selects a day, not an event/kickoff time.
 # Reuse existing conservative clock/date/alternative and midnight exclusions.
 matches=list(_NEXT_WEEKDAY.finditer(text))
 if len(matches)!=1:return None
 match=matches[0]
 if not _unqualified_tomorrow(text[:match.start()]+'tomorrow'+text[match.end():],now=now):return None
 zone=ZoneInfo('America/Chicago')
 local=(now or datetime.datetime.now(datetime.timezone.utc)).astimezone(zone)
 weekday=['monday','tuesday','wednesday','thursday','friday','saturday','sunday'].index(match.group(1).lower())
 day=local.date()+datetime.timedelta(days=(weekday-local.weekday())%7 or 7)
 start=datetime.datetime.combine(day,datetime.time.min,tzinfo=zone)
 end=datetime.datetime.combine(day+datetime.timedelta(days=1),datetime.time.min,tzinfo=zone)
 return {'time_min':start.isoformat(),'time_max':end.isoformat(),'timezone':'America/Chicago','expression':'next '+match.group(1).capitalize()}

def _owner_bound_plan(raw,owner_text):
 plan=copy.deepcopy(raw)
 tools=plan.get('allowed_read_tools')
 route=bool(re.search(r'\b(?:map|maps|route|directions|drive|driving)\b',owner_text,re.I))
 calendar=bool(re.search(r'\b(?:calendar|schedule|conflicts?)\b',owner_text,re.I))
 if (route and calendar and isinstance(tools,list) and all(isinstance(tool,str) for tool in tools) and {'maps_read','calendar_read'}<=set(tools)
     and plan.get('calendar_window_resolution') is None and _unqualified_tomorrow(owner_text)):
  # The Core already resolves this exact owner-supplied day in Chicago and
  # the result projector independently requires full-day calendar coverage.
  plan.pop('calendar_window',None)
  plan['calendar_window_resolution']='event_or_travel_date'
 elif (route and calendar and isinstance(tools,list) and all(isinstance(tool,str) for tool in tools)
       and {'maps_read','calendar_read'}<=set(tools) and _unqualified_today(owner_text)):
  # Bind an unqualified owner-supplied local day before hashing the plan.
  # Local midnights independently handle 23/25 hour daylight-saving days.
  zone=ZoneInfo('America/Chicago')
  day=datetime.datetime.now(datetime.timezone.utc).astimezone(zone).date()
  start=datetime.datetime.combine(day,datetime.time.min,tzinfo=zone)
  end=datetime.datetime.combine(day+datetime.timedelta(days=1),datetime.time.min,tzinfo=zone)
  plan.pop('calendar_window_resolution',None)
  plan['calendar_window']={'time_min':start.isoformat(),'time_max':end.isoformat(),
                           'timezone':'America/Chicago','expression':'today'}
 if (route and calendar and isinstance(tools,list) and all(isinstance(tool,str) for tool in tools)
     and {'maps_read','calendar_read'}<=set(tools)):
  weekday_window=_next_weekday_window(owner_text)
  if weekday_window:
   plan.pop('calendar_window_resolution',None)
   plan['calendar_window']=weekday_window
 return plan,plan!=raw

def build(*,session,turn_id,request_id,owner_text,verified_result,authority):
 if (getattr(session,'profile',None)!='biggy' or not isinstance(getattr(session,'session_id',None),str)
     or not isinstance(turn_id,str) or not isinstance(request_id,str) or not isinstance(owner_text,str)
     or not owner_text.strip() or owner_text!=owner_text.strip() or not isinstance(authority,str)
     or not authority.startswith('owner_') or not isinstance(verified_result,dict)
     or verified_result.get('session_id')!=session.session_id or verified_result.get('turn_id')!=turn_id
     or verified_result.get('kind')!='tool'):
  raise SelectedReadRefused('read_request_authority_invalid')
 args=verified_result.get('tool_arguments')
 if not isinstance(args,dict) or set(args)!={'read_plan'} or not isinstance(args['read_plan'],dict):raise SelectedReadRefused('selected_read_plan_required')
 candidate,normalized=_owner_bound_plan(args['read_plan'],owner_text)
 try:plan=validate(candidate,owner_text)
 except ValueError as error:
  # Keep the failing field contract without retaining tool arguments, owner
  # text, calendar contents, credentials, or arbitrary exception messages.
  reasons={'read_objective_invalid','structured_intent_missing','structured_intent_kind_invalid',
   'structured_intent_needs_evidence_invalid','structured_intent_write_invalid','structured_intent_write_requested_true',
   'allowed_read_tools_missing','allowed_read_tool_not_allowlisted','delivery_presentation_invalid',
   'weather_operation_invalid','weather_parameters_invalid','weather_operation_required','weather_parameters_required',
   'route_parameters_required','route_parameters_without_maps','calendar_window_missing','calendar_window_invalid',
   'clock_parameters_invalid','clock_timezone_invalid','clock_parameters_without_clock'}
  shapes={'Unexpected read-plan fields.':'unexpected_fields',
   'Realtime tool plans are read-only; use the existing scoped native action path.':'not_read_only',
   'Read tools must be named explicitly.':'read_tools_shape',
   'Event calendar resolution requires maps plus calendar and no invented window.':'deferred_calendar_shape',
   'This source requires its existing scoped selection.':'scoped_source_required',
   'Invalid responding assistant.':'responding_assistant_invalid',
   'Invalid bounded mail query.':'mail_parameters_invalid',
   'Mail parameters without a mail read.':'mail_without_read'}
  reason=str(error) if str(error) in reasons else shapes.get(str(error),'unavailable')
  safe_turn=turn_id if re.fullmatch(r'v_[a-z0-9]{28}',turn_id) else 'invalid'
  safe_request=request_id if re.fullmatch(r'h_[a-z0-9]{28}',request_id) else 'invalid'
  logging.getLogger('biggy.voice.diagnostic').warning('voice_selected_plan_invalid request_id=%s turn_id=%s reason=%s',safe_request,safe_turn,reason)
  raise SelectedReadRefused('selected_read_plan_invalid') from None
 if normalized:
  safe_turn=turn_id if re.fullmatch(r'v_[a-z0-9]{28}',turn_id) else 'invalid'
  logging.getLogger('biggy.voice.diagnostic').warning('voice_owner_bindings turn_id=%s calendar_normalized=1',safe_turn)
 return {'session_id':session.session_id,'objective':owner_text,'correlation_id':request_id,'idempotency_key':request_id,'authority':authority,'realtime_read_plan':plan}

"""Bound projection of a correlated Core map/calendar result, with honest gaps.

No tool call, fresh read, inference, or external materialization occurs here.
All retained artifacts come from the same already-correlated Core result.
"""
import copy,datetime,math,re,unicodedata
from zoneinfo import ZoneInfo

class CompoundResultRefused(ValueError):pass

def _text(value):return value.strip() if isinstance(value,str) else ''
def _same(a,b):return re.sub(r'\s+',' ',_text(a)).casefold()==re.sub(r'\s+',' ',_text(b)).casefold()
def _time(value):
 try:
  value=datetime.datetime.fromisoformat(str(value).replace('Z','+00:00'))
  return value if value.tzinfo is not None else None
 except (TypeError,ValueError):return None

def _street_destination_unqualified(result,plan):
 params=plan.get('route_parameters') if isinstance(plan.get('route_parameters'),dict) else {}
 model=result.get('map_view_model');dest=model.get('destination') if isinstance(model,dict) else {}
 query=_text(params.get('destination'));label=_text(dest.get('label')) if isinstance(dest,dict) else ''
 # A named-place query resolving only to an unrelated numbered street is not
 # evidence of that place. Explicit addresses and recognizable labels remain.
 if not query or not re.match(r'^\d+\w?\s',label):return False
 def words(value):
  value=''.join(c for c in unicodedata.normalize('NFKD',value.casefold()) if not unicodedata.combining(c))
  aliases={'st':'street','rd':'road','ave':'avenue','blvd':'boulevard','ln':'lane','dr':'drive'}
  return {aliases.get(word,word) for word in re.findall(r'[^\W_]+',value)}
 requested=words(query)-{'the','a','an','at','in','near','to','of'}
 return bool(requested and not requested.issubset(words(label)))

def _destination_clarification(result,plan):
 if not _street_destination_unqualified(result,plan):return ''
 return 'I could not verify the named destination at the returned street address. Which city or exact place do you mean?'

def _verified_map(result,plan):
 params=plan.get('route_parameters') if isinstance(plan.get('route_parameters'),dict) else {}
 model=result.get('map_view_model');contract=result.get('route_contract')
 origin=(model.get('origin') or {}) if isinstance(model,dict) else {};dest=(model.get('destination') or {}) if isinstance(model,dict) else {}
 map_ok=bool(result.get('ok') is True and result.get('response_status')=='COMPLETED' and isinstance(model,dict) and model.get('schema') in {'argus.map_view_model.v1','jarvis.map_view_model.v1'}
  and model.get('emitted_by') in {'A.R.G.U.S. PA Tool','3 AI Agent','Jarvis II PA Tool'} and model.get('available') is not False
  and isinstance(origin,dict) and _text(origin.get('label')) and isinstance(dest,dict) and _text(dest.get('label'))
  and isinstance(contract,dict) and _text(contract.get('status')).upper()=='VERIFIED' and _text(contract.get('authority')).lower()=='n8n_pa_core'
  and _same(contract.get('origin_query'),params.get('origin')) and _same(contract.get('destination_query'),params.get('destination')))
 return map_ok and not _street_destination_unqualified(result,plan),model,contract,dest

from api.travel_category_policy import _TRAVEL_CATEGORIES,excluded_travel_categories

def _travel_cards(result,owner_text,map_ok):
 # The result is already bound to the selected Core receipt by the caller.
 # Accept only the existing PA trip and recommendation contracts for this map.
 excluded=excluded_travel_categories(owner_text)
 requested=set(_TRAVEL_CATEGORIES)-excluded
 trip=result.get('trip_plan_view_model') if map_ok else None
 if not isinstance(trip,dict) or trip.get('schema') not in {'argus.trip_plan_view_model.v1','jarvis.trip_plan_view_model.v1'} or trip.get('emitted_by') not in {'A.R.G.U.S. PA Tool','Jarvis II PA Tool'} or not isinstance(trip.get('categories'),list):
  return None,sorted(requested)
 accepted={}
 for model in trip['categories']:
  if not isinstance(model,dict):continue
  category=model.get('category')
  if category not in requested or category in accepted:continue
  if model.get('schema') not in {'argus.recommendation_view_model.v1','jarvis.recommendation_view_model.v1','argus.lodging_view_model.v1','jarvis.lodging_view_model.v1'} or model.get('emitted_by') not in {'A.R.G.U.S. PA Tool','Jarvis II PA Tool','3 AI Agent'}:continue
  accepted[category]=copy.deepcopy(model)
 missing=sorted(category for category in requested if category not in accepted or accepted[category].get('available') is False or not isinstance(accepted[category].get('options'),list) or not accepted[category]['options'])
 selected=copy.deepcopy(trip);selected['categories']=[accepted[k] for k in _TRAVEL_CATEGORIES if k in accepted]
 return selected,missing

def _honest_travel_speech(spoken,owner_text,missing):
 if not missing and not excluded_travel_categories(owner_text):return spoken
 # Core may describe unfiltered categories. Never claim they were displayed.
 spoken=re.sub(r'\s*I put public [^.!?]* options on the screen\.', '', spoken, flags=re.I)
 if missing:spoken+=' Some requested travel options were unavailable.'
 return spoken.strip()

_STANDARD_ROUTE_NOTICE='Mapbox route and temporary public POIs only; verify road conditions and availability before travel.'

def _verified_drive_summary(model,destination,owner_text,source_speech):
 route=model.get('route') if isinstance(model,dict) else None
 label=re.sub(r', United States$','',re.sub(r'\s+',' ',_text(destination.get('label'))))
 if (not isinstance(route,dict) or route.get('mode')!='driving' or not label
     or len(label)>160 or re.search(r'[<>\x00-\x1f\x7f]',label)):return None
 if (re.search(r'\b(?:detailed|in detail|step[ -]by[ -]step|turn[ -]by[ -]turn|full (?:route|directions|answer)|every (?:turn|step)|narrate|directions)\b',owner_text,re.I)
     or _text(model.get('notice')) not in {'',_STANDARD_ROUTE_NOTICE}
     or any(item.get(key) for item in (model,route,model.get('navigation') or {}) if isinstance(item,dict)
            for key in ('warning','warnings','alerts','restrictions'))
     or re.search(r'\b(?:clos(?:ed|ure|ures)|detour|hazard|restricted|ferry|tolls?|alternate route)\b',source_speech,re.I)):return None
 distance=route.get('distance_m');minutes=route.get('duration_min')
 if (type(distance) not in (int,float) or type(minutes) not in (int,float)
     or not math.isfinite(distance) or not math.isfinite(minutes)
     or not 0<distance<=20_000_000 or not 0<minutes<=20_000):return None
 miles=distance/1609.344
 hours,remainder=divmod(max(1,round(minutes)),60)
 duration=f'{remainder} minute' + ('s' if remainder!=1 else '') if remainder else ''
 if hours:
  duration=f'{hours} hour' + ('s' if hours!=1 else '') + (' and '+duration if duration else '')
 return f'The drive to {label} is about {miles:.1f} miles and {duration}.'

def project_map(result,plan,owner_text):
 if not isinstance(result,dict) or not isinstance(plan,dict) or set(plan.get('allowed_read_tools') or [])!={'maps_read'}:
  raise CompoundResultRefused('map_plan_invalid')
 map_ok,model,contract,dest=_verified_map(result,plan)
 spoken=_text(result.get('spoken_text'))
 if map_ok and not spoken:raise CompoundResultRefused('core_spoken_result_missing')
 if not map_ok:spoken=_destination_clarification(result,plan) or 'I could not verify the route.'
 trip,missing=_travel_cards(result,owner_text,map_ok)
 if map_ok:spoken=_honest_travel_speech(_verified_drive_summary(model,dest,owner_text,spoken) or spoken,owner_text,missing)
 gaps=([] if map_ok else ['route_unverified'])+['travel_'+category+'_unavailable' for category in missing]
 return {'spoken_text':spoken,'read_status':'partial' if gaps else 'completed',
  'read_gaps':gaps,'trip_plan_view_model':trip,
  'map_view_model':copy.deepcopy(model) if map_ok else None,
  'route_contract':copy.deepcopy(contract) if map_ok else None,'calendar_evidence':None,
  'citations':copy.deepcopy(result.get('citations')) if isinstance(result.get('citations'),list) else []}

def project(result,plan,owner_text,*,now=None):
 if not isinstance(result,dict) or not isinstance(plan,dict):raise CompoundResultRefused('compound_result_invalid')
 tools=set(plan.get('allowed_read_tools') or [])
 if not {'maps_read','calendar_read'}<=tools:raise CompoundResultRefused('compound_plan_incomplete')
 map_ok,model,contract,dest=_verified_map(result,plan)
 calendar=result.get('calendar_evidence');window=(calendar.get('window') or {}) if isinstance(calendar,dict) else {}
 start=_time(window.get('start') or window.get('time_min')) if isinstance(window,dict) else None
 end=_time(window.get('end') or window.get('time_max')) if isinstance(window,dict) else None
 coverage=calendar.get('coverage') if isinstance(calendar,dict) else None
 cal_ok=bool(result.get('ok') is True and result.get('response_status')=='COMPLETED' and isinstance(calendar,dict) and calendar.get('schema')=='argus.pa.calendar_evidence.v1' and calendar.get('ok') is True
  and calendar.get('outcome') in {'clear','conflicts'} and isinstance(coverage,dict) and coverage.get('complete') is True
  and start and end and start<end and end-start<=datetime.timedelta(days=31))
 from api.voice_selected_read_request import _unqualified_today,_next_weekday_window
 today_whole_day=_unqualified_today(owner_text,now=now)
 weekday_window=_next_weekday_window(owner_text,now=now)
 weekday_requested=bool(weekday_window)
 if cal_ok and weekday_requested:
  # Recheck the owner day independently of model/Core prose and reject a
  # missing/partial/wrong-day window. A day does not establish a trip time.
  cal_ok=bool(weekday_window and start<=_time(weekday_window['time_min']) and end>=_time(weekday_window['time_max']))
 if cal_ok and (re.search(r'\btomorrow\b',owner_text,re.I) or today_whole_day):
  local=(now or datetime.datetime.now(datetime.timezone.utc)).astimezone(ZoneInfo('America/Chicago'))
  expected=local.date()+datetime.timedelta(days=0 if today_whole_day else 1)
  day_start=datetime.datetime.combine(expected,datetime.time.min,tzinfo=ZoneInfo('America/Chicago'))
  day_end=datetime.datetime.combine(expected+datetime.timedelta(days=1),datetime.time.min,tzinfo=ZoneInfo('America/Chicago'))
  # A partial or endpoint-only intersection cannot substantiate 'no conflicts'.
  cal_ok=start<=day_start and end>=day_end
 gaps=[]
 if not map_ok:gaps.append('route_unverified')
 if not cal_ok:gaps.append('calendar_unavailable')
 spoken=_text(result.get('spoken_text'))
 if not spoken and not gaps:raise CompoundResultRefused('core_spoken_result_missing')
 if map_ok and cal_ok and calendar['outcome']=='clear':
  summary=_verified_drive_summary(model,dest,owner_text,spoken)
  if summary:spoken=summary+' Your calendar was clear in the checked window.'
 if gaps:
  if map_ok:spoken='The route is available, but I could not verify your calendar for the trip.'
  elif cal_ok:spoken=('Your calendar has conflicts in the checked window, but I could not verify the route.' if calendar['outcome']=='conflicts' else 'Your calendar is clear for the checked window, but I could not verify the route.')
  else:spoken='I could not verify the route or your calendar for the trip.'
 if plan.get('calendar_window_resolution')=='event_or_travel_date':
  from api.voice_selected_read_request import _unqualified_tomorrow
  if _unqualified_tomorrow(owner_text,now=now):
   # Do not repeat unverified game details or infer an overlap from a busy
   # day when no departure or event time was supplied.
   if map_ok:
    label=re.sub(r'\s+',' ',_text(dest.get('label')))
    # Name the resolved destination so an ambiguous place is visible in the
    # spoken answer too. Do not claim it proves the owner's intended place.
    spoken=('I found a route to '+label+'.') if len(label)<=180 and not re.search(r'[<>\x00-\x1f\x7f]',label) else 'I found a route to the destination shown on the map.'
   else:spoken='I could not verify the route.'
   if not cal_ok:spoken+=' I could not verify your calendar for tomorrow.'
   elif calendar['outcome']=='conflicts':spoken+=' Your calendar has events tomorrow, but I cannot determine conflicts without a trip or event time.'
   else:spoken+=' Your calendar is clear tomorrow.'
 if re.search(r'\btomorrow\b',owner_text,re.I):
  if cal_ok:spoken+=' I checked your calendar for the whole day tomorrow, Central time.'
  if re.search(r'\b(?:game|match)\b',owner_text,re.I):spoken+=' I have not independently verified the game.'
 elif today_whole_day:
  if cal_ok and calendar['outcome']=='conflicts':
   spoken=('The route is available.' if map_ok else 'I could not verify the route.')+' Your calendar has events today, but I cannot determine conflicts without a trip or event time.'
  if cal_ok:spoken+=' I checked your calendar for the whole day today, Central time.'
  if re.search(r'\b(?:game|match)\b',owner_text,re.I):spoken+=' I have not independently verified the game.'
 if weekday_requested:
  spoken='The route is available.' if map_ok else 'I could not verify the route.'
  if not cal_ok:spoken+=' I could not verify your calendar for the requested day.'
  else:
   day=_time(weekday_window['time_min']).strftime('%A, %B %d, %Y')
   spoken+=' I checked your calendar for the whole day '+day+', Central time.'
   if calendar['outcome']=='conflicts':spoken+=' Your calendar has events, but I cannot determine conflicts without a trip or event time.'
   else:spoken+=' Your calendar is clear for that day.'
  if re.search(r'\b(?:game|match)\b',owner_text,re.I):spoken+=' I have not independently verified the game.'
 clarification=_destination_clarification(result,plan)
 if clarification:
  # Keep independently checked calendar facts but never show this route/cards.
  spoken=spoken.replace('I could not verify the route.',clarification,1)
  if not spoken.startswith(clarification):spoken=clarification+' '+spoken
 trip,missing=_travel_cards(result,owner_text,map_ok)
 if map_ok:spoken=_honest_travel_speech(spoken,owner_text,missing)
 gaps.extend('travel_'+category+'_unavailable' for category in missing)
 return {'spoken_text':spoken,'read_status':'partial' if gaps else 'completed','read_gaps':gaps,'trip_plan_view_model':trip,
  'map_view_model':copy.deepcopy(model) if map_ok else None,'route_contract':copy.deepcopy(contract) if map_ok else None,
  'calendar_evidence':copy.deepcopy(calendar) if cal_ok else {'schema':'argus.pa.calendar_evidence.v1','ok':False,'outcome':'unavailable'},
  'citations':copy.deepcopy(result.get('citations')) if isinstance(result.get('citations'),list) else []}

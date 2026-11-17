"""One account-qualified Health read model, source clocks and versioned formulas."""
from datetime import date, datetime, timedelta, timezone
from math import atan2, cos, hypot, isfinite, log, pi, sin, sqrt
from statistics import mean, median, pstdev
from zoneinfo import ZoneInfo

SCHEMA_SHA = "235e5f2f762756fc37ea24a894d184a4cdb92743c7d2b909b13ace924bd8a73d"
SECTIONS = {
    "sleep": ("daily_sleep","sleep","sleep_time","rest_mode_period"),
    "recovery": ("daily_readiness","sleep","heartrate","daily_resilience"),
    "oxygen": ("daily_spo2","sleep"),
    "activity": ("daily_activity","workout"),
    "stress": ("daily_stress","daily_resilience","tag","enhanced_tag","session"),
    "heart": ("daily_cardiovascular_age","vO2_max"),
    "devices": ("ring_configuration","ring_battery_level"),
}
COLLECTIONS = frozenset(name for names in SECTIONS.values() for name in names) | {"personal_info"}
LABELS = {
    "daily_sleep":"Daily sleep", "sleep":"Sleep periods", "sleep_time":"Bedtime guidance",
    "rest_mode_period":"Rest mode", "daily_readiness":"Daily readiness", "heartrate":"Oura heart rate",
    "daily_resilience":"Resilience", "daily_spo2":"Oura blood oxygen", "daily_activity":"Daily activity",
    "workout":"Workouts", "daily_stress":"Daily stress", "tag":"Tags", "enhanced_tag":"Enhanced tags",
    "session":"Sessions", "daily_cardiovascular_age":"Cardiovascular age", "vO2_max":"VO₂ max",
    "ring_configuration":"Ring configuration", "ring_battery_level":"Ring battery", "personal_info":"Oura profile",
}
_METRICS = {
    "sleep_score":("daily_sleep","score","score / 100"),
    "readiness_score":("daily_readiness","score","score / 100"),
    "sleep_duration":("sleep","total_sleep_duration","s"),
    "lowest_sleeping_hr":("sleep","lowest_heart_rate","bpm"),
    "average_sleeping_hr":("sleep","average_heart_rate","bpm"),
    "hrv":("sleep","average_hrv","ms"),
    "respiration":("sleep","average_breath","breaths/min"),
    "temperature":("daily_readiness","temperature_deviation","°C"),
    "temperature_trend":("daily_readiness","temperature_trend_deviation","°C"),
    "spo2":("daily_spo2","spo2_percentage.average","%"),
    "bdi":("daily_spo2","breathing_disturbance_index","index"),
    "stress_high":("daily_stress","stress_high","s"),
    "recovery_high":("daily_stress","recovery_high","s"),
    "steps":("daily_activity","steps","steps"),
    "active_calories":("daily_activity","active_calories","kcal"),
    "total_calories":("daily_activity","total_calories","kcal"),
    "vascular_age":("daily_cardiovascular_age","vascular_age","years"),
    "pwv":("daily_cardiovascular_age","pulse_wave_velocity","m/s"),
}
_STATES={"available","empty","partial","stale","error","missing_scope","access_unverified","rate_limited","disconnected","pending"}


def date_key(value):
    try:
        return date.fromisoformat(value) if date.fromisoformat(value).isoformat()==value else None
    except (ValueError, TypeError):
        return None


def time_key(value):
    try:
        result=datetime.fromisoformat(value.replace("Z","+00:00"))
        return result if result.utcoffset() is not None else None
    except (ValueError, TypeError, AttributeError):
        return None


def path_value(fields, path):
    for part in path.split("."):
        fields=fields.get(part) if isinstance(fields,dict) else None
    return fields


def numeric(value, lower=None, upper=None):
    try:
        return (type(value) in (int,float) and isfinite(value) and
                (lower is None or lower<=value) and (upper is None or value<=upper))
    except OverflowError:
        return False


def valid_metric(field,value):
    bounds={
        "score":(0,100), "lowest_heart_rate":(1,300), "average_heart_rate":(1,300),
        "average_hrv":(0,1000), "average_breath":(1,100), "spo2_percentage.average":(0,100),
        "breathing_disturbance_index":(0,100), "pulse_wave_velocity":(0,100),
        "temperature_deviation":(-50,50), "temperature_trend_deviation":(-50,50),
    }
    return numeric(value,*bounds.get(field,(0,None)))


def canonical_snapshot(value,now):
    if (not isinstance(value,dict) or value.get("schema")!="biggy.oura-full.v2" or
            value.get("schema_sha256")!=SCHEMA_SHA or value.get("provider")!="oura" or
            not isinstance(value.get("authorization_generation"),str) or
            not isinstance(value.get("collections"),dict) or set(value["collections"])-COLLECTIONS):
        raise ValueError("private Oura snapshot contract")
    published=time_key(value.get("published_at"))
    if not published or published>now+timedelta(seconds=10):
        raise ValueError("private Oura snapshot clock")
    for collection, lane in value["collections"].items():
        if not isinstance(lane,dict) or lane.get("state") not in _STATES or not isinstance(lane.get("records"),list):
            raise ValueError("private Oura lane contract")
        if len(lane["records"])>2000:
            raise ValueError("private Oura records bound")
        for row in lane["records"]:
            if (not isinstance(row,dict) or row.get("collection")!=collection or
                    not isinstance(row.get("document_id"),str) or not isinstance(row.get("revision"),str) or
                    not isinstance(row.get("fields"),dict) or not time_key(row.get("retrieved_at"))):
                raise ValueError("private Oura record contract")
    return value


def row_day(row):
    known=date_key(row.get("provider_day"))
    if known:
        return known
    at=time_key(row.get("measurement_at") or row.get("period_start_at") or row.get("provider_at"))
    return at.astimezone(ZoneInfo("America/Chicago")).date() if at else None


def rows_unique_day(rows,field):
    grouped={}
    for row in rows:
        day=date_key(row.get("provider_day"))
        value=path_value(row["fields"],field)
        if day and valid_metric(field,value):
            grouped.setdefault(day,[]).append((value,row))
    # Disagreeing same-day document revisions stay out of the daily trend.
    return {day:items[0] for day,items in grouped.items() if len({value for value,_ in items})==1}


def main_sleep(rows):
    candidates={}
    for row in rows:
        fields=row["fields"]
        day=date_key(row.get("provider_day"))
        start,end=time_key(row.get("period_start_at")),time_key(row.get("period_end_at"))
        duration=fields.get("total_sleep_duration")
        if day and fields.get("type")=="long_sleep" and start and end and start<end and numeric(duration,0,172800):
            candidates.setdefault(day,[]).append((duration,end,row["document_id"],row))
    selected={}
    for day,items in candidates.items():
        by_id={}
        for item in items:
            by_id.setdefault(item[2],set()).add(item[3]["revision"])
        qualified=[item for item in items if len(by_id[item[2]])==1]
        if qualified:
            selected[day]=max(qualified,key=lambda item:item[:3])[3]
    return selected


def series(records,start,end):
    main=main_sleep(records.get("sleep",[]))
    output={}
    for name,(collection,field,unit) in _METRICS.items():
        raw=({d:(path_value(row["fields"],field),row) for d,row in main.items()} if collection=="sleep"
             else rows_unique_day(records.get(collection,[]),field))
        all_points=[{"day":day.isoformat(),"value":value,"revision":row["revision"],"collection":collection,
                     "field":field,"source":"oura","retrieved_at":row["retrieved_at"],"period_end_at":row.get("period_end_at")}
                    for day,(value,row) in sorted(raw.items()) if day<=end and valid_metric(field,value)]
        visible=[row for row in all_points if row["day"]>=start.isoformat()]
        prior=[row for row in all_points if (end-timedelta(days=30)).isoformat()<=row["day"]<end.isoformat()]
        coverage=(end-start).days+1
        current=next((point for point in reversed(visible) if point["day"]==end.isoformat()),None)
        baseline=median([point["value"] for point in prior]) if len(prior)>=14 else None
        output[name]={"unit":unit,"points":visible,"coverage":{"valid":len(visible),"days":coverage},
                      "trend": {"method":"median","version":"daily-median-v1","value":median([point["value"] for point in visible])}
                          if len(visible)>=coverage*.7 else None,
                      "baseline":{"value":baseline,"valid":len(prior),"window_days":30,"method":"prior-median-v1",
                                  "delta":current["value"]-baseline if current and baseline is not None else None,
                                  "percentage_delta":(current["value"]-baseline)/baseline*100
                                      if current and baseline not in (None,0) else None}}
    return output


def stage_runs(value, interval):
    if not isinstance(value,str) or not value or len(value)>5760 or set(value)-set("1234"):
        return []
    labels={"1":"deep","2":"light","3":"rem","4":"awake"}
    runs=[]
    for i,stage in enumerate(value):
        if runs and runs[-1]["stage"]==labels[stage]:
            runs[-1]["duration_s"]+=interval
        else:
            runs.append({"stage":labels[stage],"offset_s":i*interval,"duration_s":interval})
    return runs


def samples(value):
    if not isinstance(value,dict):
        return []
    start=time_key(value.get("timestamp")); interval=value.get("interval"); items=value.get("items")
    if not start or not numeric(interval,.1,3600) or not isinstance(items,list) or len(items)>10000:
        return []
    return [{"at":(start+timedelta(seconds=i*interval)).isoformat(),"value":item if numeric(item) else None}
            for i,item in enumerate(items)]


def sleep_detail(row):
    fields=row["fields"]
    total,in_bed=fields.get("total_sleep_duration"),fields.get("time_in_bed")
    parts={key:fields.get(key+"_sleep_duration") for key in ("deep","light","rem")}
    awake=fields.get("awake_time")
    percent=lambda numerator,denominator: numerator/denominator*100 if numeric(numerator,0) and numeric(denominator,1) else None
    return {"version":"sleep-period-v1","stages": {"30 seconds":stage_runs(fields.get("sleep_phase_30_sec"),30),
            "5 minutes":stage_runs(fields.get("sleep_phase_5_min"),300)},
            "stage_shares":{key:percent(value,total) for key,value in parts.items()},
            "awake_share":percent(awake,in_bed),"efficiency_derived":percent(total,in_bed),
            "quality":{"stage_total_disagrees":all(numeric(v,0) for v in (*parts.values(),total)) and abs(sum(parts.values())-total)>60,
                       "sleep_and_awake_disagrees":all(numeric(v,0) for v in (total,awake,in_bed)) and abs(total+awake-in_bed)>60}}


def consistency(rows,start,end):
    usable=[row for day,row in main_sleep(rows).items() if start<=day<=end]
    def circular(key):
        clocks=[time_key(row.get(key)) for row in usable]
        angles=[(x.hour*3600+x.minute*60+x.second)/86400*2*pi for x in clocks if x]
        if len(angles)<2:
            return None
        r=hypot(mean(cos(x) for x in angles),mean(sin(x) for x in angles))
        return min(86400,sqrt(max(0,-2*log(max(r,1e-9))))*86400/(2*pi))
    durations=[row["fields"]["total_sleep_duration"] for row in usable]
    return {"version":"local-circular-v1","valid_nights":len(usable),"bedtime_variability_s":circular("period_start_at"),
            "wake_variability_s":circular("period_end_at"),"duration_sd_s":pstdev(durations) if len(durations)>=2 else None,
            "offset_changes":len({time_key(row["period_start_at"]).utcoffset() for row in usable})>1}


def daily_sleep_total(rows,day):
    """Main sleep plus valid distinct naps. Overlapping representations stay excluded."""
    grouped={}
    for row in rows:
        if date_key(row.get("provider_day"))==day:
            grouped.setdefault(row["document_id"],[]).append(row)
    candidates=[]
    for copies in grouped.values():
        if len({row["revision"] for row in copies})!=1:
            continue
        row=copies[0]
        f=row["fields"]
        start,end=time_key(row.get("period_start_at")),time_key(row.get("period_end_at"))
        duration=f.get("total_sleep_duration")
        if (f.get("type") in {"long_sleep","sleep","late_nap"} and start and end and
                start<end and numeric(duration,0,(end-start).total_seconds()+60)):
            candidates.append((f["type"]!="long_sleep",-duration,start,end,row))
    picked=[]
    revisions=[]
    total=0
    for _,neg,start,end,row in sorted(candidates,key=lambda item:item[:4]):
        if any(start<b and end>a for a,b in picked):
            continue
        picked.append((start,end))
        revisions.append(row["revision"])
        total-=neg
    return {"version":"daily-sleep-nonoverlap-v1","duration_s":total if picked else None,
            "valid_periods":len(picked),"excluded_periods":len(grouped)-len(picked),"revisions":revisions}


def nightly_difference(left,right,minimum_overlap=.5):
    if not isinstance(left,dict) or not isinstance(right,dict):
        return None
    if (left.get("metric"),left.get("unit"),left.get("context"))!=(right.get("metric"),right.get("unit"),right.get("context")):
        return None
    if not all(left.get(key) for key in ("metric","unit","context")):
        return None
    a,b=time_key(left.get("start")),time_key(left.get("end"))
    c,d=time_key(right.get("start")),time_key(right.get("end"))
    if not all((a,b,c,d)) or b<=a or d<=c or not numeric(left.get("value")) or not numeric(right.get("value")):
        return None
    fraction=max(0,(min(b,d)-max(a,c)).total_seconds())/(max(b,d)-min(a,c)).total_seconds()
    if fraction<minimum_overlap:
        return None
    return {"version":"qualified-night-overlap-v1","left":left["value"],"right":right["value"],
            "difference":left["value"]-right["value"],"unit":left["unit"],"overlap_fraction":fraction}


def session_changes(session,heart_rate):
    start,end=time_key(session.get("period_start_at")),time_key(session.get("period_end_at"))
    if not start or not end or end<=start:
        return None
    groups={"rest":([],[]),"awake":([],[])}
    for row in heart_rate:
        clock=time_key(row.get("measurement_at"))
        metric=row["fields"].get("bpm")
        context=row["fields"].get("source")
        if not clock or context not in groups or not numeric(metric,1,300):
            continue
        if start-timedelta(minutes=10)<=clock<start:
            groups[context][0].append(metric)
        elif end<clock<=end+timedelta(minutes=10):
            groups[context][1].append(metric)
    for context,(before,after) in groups.items():
        if min(len(before),len(after))>=3:
            return {"version":"session-nearby-median-v1","context":context,"before_n":len(before),
                    "after_n":len(after),"delta_bpm":median(after)-median(before)}
    return None


def duration(a,b):
    start,end=time_key(a),time_key(b)
    return (end-start).total_seconds() if start and end and end>start else None


def therapy_overlap(sleep,therapy):
    sa,sb=map(time_key,sleep); ta,tb=map(time_key,therapy)
    if not all((sa,sb,ta,tb)) or sb<=sa or tb<=ta:
        return None
    return {"version":"interval-overlap-v1","fraction":max(0,(min(sb,tb)-max(sa,ta)).total_seconds())/(sb-sa).total_seconds(),
            "confidence":"time_overlap"}


def match_heart(left,right,tolerance=60):
    pairs=[]
    used=set()
    ordered=sorted((time_key(row.get("at")), index,row) for index,row in enumerate(right)
                   if time_key(row.get("at")) and row.get("context") and numeric(row.get("value"),1,300))
    for row in sorted(left,key=lambda item:item.get("at","")):
        clock=time_key(row.get("at")); context=row.get("context")
        if not clock or not context or not numeric(row.get("value"),1,300):
            continue
        candidates=[(abs((at-clock).total_seconds()),i,other) for at,i,other in ordered
                    if i not in used and context==other["context"] and abs((at-clock).total_seconds())<=tolerance]
        if candidates:
            delta,i,other=min(candidates,key=lambda item:item[:2])
            used.add(i)
            pairs.append({"left_at":row["at"],"right_at":other["at"],"seconds_apart":delta,
                          "left":row["value"],"right":other["value"],"difference":row["value"]-other["value"]})
    diff=[row["difference"] for row in pairs]
    return {"version":"nearest-same-context-v1","pairs":pairs,"matched":len(pairs),
            "excluded_left":len(left)-len(pairs),"excluded_right":len(right)-len(pairs),
            "median_difference":median(diff) if diff else None,"mean_absolute_difference":mean(map(abs,diff)) if diff else None}


def cohort(tagged,untagged):
    if min(len(tagged),len(untagged))<10 or not all(numeric(v) for v in tagged+untagged):
        return None
    return {"version":"tag-association-median-v1","tagged_n":len(tagged),"untagged_n":len(untagged),
            "median_delta":median(tagged)-median(untagged),"exploratory":True}


def project(snapshot,now,selected=None,days=7,*,profile=False):
    today=now.astimezone(ZoneInfo("America/Chicago")).date()
    if days not in (7,30,90) or selected and (date_key(selected) is None or date_key(selected)>today):
        raise ValueError("Health date or range")
    lanes=(snapshot or {}).get("collections",{})
    latest=[row_day(row) for item in lanes.values() for row in item.get("records",[])]
    latest_days=[day for day in latest if day and day<=today]
    day=date_key(selected) if selected else max(latest_days,default=today)
    start=day-timedelta(days=days-1)
    rows={name:item["records"] for name,item in lanes.items() if name in COLLECTIONS and name!="personal_info"}
    publication=(snapshot or {}).get("published_at")
    account_responding=any(lane.get("state") in ("available","partial","empty") and lane.get("last_http_ok_at") for lane in lanes.values())
    output={}
    for name in COLLECTIONS:
        lane=lanes.get(name,{})
        state=lane.get("state","pending")
        if state=="disconnected" and lane.get("http_status")==401 and account_responding:
            state="access_unverified"
        success=time_key(lane.get("last_http_ok_at"))
        if success and state in ("available","partial") and now-success>timedelta(hours=2):
            state="stale"
        selected_rows=[]
        if name in rows or name=="personal_info" and profile:
            for row in lane.get("records",[]):
                observed=row_day(row)
                if name not in {"personal_info","ring_configuration"} and (not observed or not start<=observed<=day):
                    continue
                if name=="sleep" and observed!=day:
                    continue
                bound=40 if name in {"heartrate","ring_battery_level"} else 40 if name in {"tag","enhanced_tag","session","workout"} else 30
                if len(selected_rows)>=bound:
                    break
                fields={**row["fields"]}
                if name=="vO2_max":fields.pop("vo2_max",None)  # Unit/method needs live qualification before a value label.
                if name=="personal_info":
                    fields.pop("weight",None); fields.pop("height",None)
                result={**row,"fields":fields}
                if name=="sleep":result["derived"]=sleep_detail(row)
                if name in {"workout","session"}:
                    result["derived"]={"duration_seconds":duration(row.get("period_start_at"),row.get("period_end_at")),"version":"elapsed-utc-v1"}
                    if name=="session":
                        result["derived"]["heart_rate_change"]=session_changes(row,rows.get("heartrate",[]))
                selected_rows.append(result)
        output[name]={"state":state,"label":LABELS[name],"attempted_at":lane.get("attempted_at"),
                      "retrieved_at":lane.get("last_http_ok_at"),"published_at":publication,
                      "newest":lane.get("newest"),"coverage_days":lane.get("coverage_days"),
                      "complete":lane.get("coverage_complete",False),"records":selected_rows,
                      "quality":lane.get("quality",[])}
    trends=series(rows,start,day)
    return {"schema":"biggy.health-full.v2","date":day.isoformat(),"range_days":days,
            "timezone":"America/Chicago","published_at":publication,"collections":output,
            "sections":SECTIONS,"series":trends,"derived":{"sleep_consistency":consistency(rows.get("sleep",[]),start,day),
                                            "daily_sleep_total":daily_sleep_total(rows.get("sleep",[]),day)},
            "oura_permissions":{"missing_collections":[name for name in sorted(output) if output[name]["state"]=="missing_scope"]},
            "comparison":{"state":"incomparable","reason":"same_context_and_intervals_required"},
            "cpap":{"state":"source_required","reason":"qualified_therapy_export_required"}}

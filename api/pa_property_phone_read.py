"""On-demand named property dashboard OCR. Local bytes only; no phone input."""
import datetime
import hashlib
import re
import subprocess
import json
import os
from pathlib import Path

APPS={'reolink':'com.mcu.reolink','ecobee':'com.ecobee.athenamobile','b-hyve':'com.orbit.orbitsmarthome'}
OCR=Path(__file__).with_name('property_ocr')
OCR_SHA256='fadaa94b99a763be098547acdfe33355e56c5ecf2a9b899a83d0295eb92f2799'
def target(query):
 q=str(query or '').casefold()
 matches=[v for k,v in APPS.items() if (k in q or (k=='b-hyve' and re.search(r'\bb[ -]?hyve\b',q)))]
 return matches[0] if len(matches)==1 else None

def foreground(device):
 from api.pa_phone_device import run
 raw=run(['-s',device,'shell','dumpsys','activity','activities'])
 return set(re.findall(r'topResumedActivity=ActivityRecord\{[^\n}]*\bu0 ([A-Za-z0-9_.]+)/',raw))

def lock_state(device):
 from api.pa_phone_device import run
 state=run(['-s',device,'shell','dumpsys','window','policy'])
 if re.search(r'\bisKeyguardShowing=true\b',state):return 'locked'
 if re.search(r'\bisKeyguardShowing=false\b',state):return 'unlocked'
 block=state.partition('KeyguardServiceDelegate\n')[2].splitlines()[:12]
 if any(re.fullmatch(r'\s+(?:showing|inputRestricted)=true',line) for line in block):return 'locked'
 if block and any(re.fullmatch(r'\s+showing=false',line) for line in block) and any(re.fullmatch(r'\s+inputRestricted=false',line) for line in block):return 'unlocked'
 return 'unknown'

def unlocked(device):
 return lock_state(device)=='unlocked'

def check_lock(device):
 state=lock_state(device)
 if state=='locked':raise PermissionError('phone_locked')
 if state!='unlocked':raise ValueError('lock_state_unverified')

def ocr(data):
 st=OCR.stat()
 if st.st_uid!=os.getuid() or st.st_mode&0o022 or hashlib.sha256(OCR.read_bytes()).hexdigest()!=OCR_SHA256:
  raise ValueError('local_ocr_source_drift')
 r=subprocess.run([str(OCR)],input=data,capture_output=True,timeout=8,check=False)
 if r.returncode or len(r.stdout)>32000:raise ValueError('local_ocr_unavailable')
 rows=json.loads(r.stdout)
 if not isinstance(rows,list):raise ValueError('local_ocr_shape')
 return [x for x in rows if isinstance(x,dict) and isinstance(x.get('text'),str) and x.get('confidence',0)>=0.7]

def safe_lines(text):
 lines=[' '.join(s.split()) for s in str(text).splitlines() if s.strip()]
 # A credential/session/setup page is never passed on for model interpretation.
 if any(re.search(r'\b(password|passcode|sign.?in|log.?in|verification code|one.time|two.factor|multi.factor|authenticator|MFA|2FA|pairing|account number|secret|PIN|OTP|security code|passkey|verify identity)\b',s,re.I) for s in lines):
  return ['The named property app is showing account or setup content. Rick handles sign-in and setup. No dashboard reading was taken.']
 return [s for s in lines if len(s)<=200 and not re.search(r'@|https?:|://|/[A-Za-z_]|\\|\b[A-Za-z0-9_-]{20,}\b|\b(?:UID|serial|token|MAC|account|email|identifier|device.?id|security.?code|OTP|PIN)\b|\b\d{4,8}\b',s,re.I)][:100]

def read(device,query):
 expected=target(query)
 if not expected:return None
 from api import pa_phone_agent,pa_phone_screen
 pa_phone_agent.check_stop()
 check_lock(device)
 if foreground(device)!={expected}:
  return {'property_answer':'The requested property app is not in the foreground. No screenshot or reading was taken.', 'labels':['The requested property app is not the foreground app. No screenshot or property reading was taken.'],'property_read':{'ok':False,'code':'foreground_mismatch'}}
 from api.pa_phone_screen import native_screenshot
 data,width,height=native_screenshot(device)
 if foreground(device)!={expected}:
  return {'property_answer':'The foreground app changed. No reading was taken.', 'labels':['The foreground app changed during capture. No property reading was taken.'],'property_read':{'ok':False,'code':'foreground_changed'}}
 pa_phone_agent.check_stop()
 check_lock(device)
 at=datetime.datetime.now(datetime.timezone.utc).isoformat();rows=ocr(data)
 pa_phone_agent.check_stop()
 check_lock(device)
 if foreground(device)!={expected}:raise ValueError('foreground_changed')
 labels=safe_lines('\n'.join(r['text'] for r in rows));auth_blocked=bool(labels and labels[0].startswith('The named property app is showing'));digest=hashlib.sha256(data).hexdigest()
 del data
 answer,verified,detail=extract(expected,rows,labels)
 code='account_setup_content' if auth_blocked else '' if verified else 'dashboard_unrecognized'
 return {'labels':[],'property_answer':answer,'property_read':{'ok':verified,'code':code,'schema':'biggy.property-phone-read.v1','observed_at':at,'foreground':expected,'frame_sha256':digest,'width':width,'height':height,'source':'local screenshot OCR','image_retained':False,**detail}}


def summarize(app,rows,labels):
 return extract(app,rows,labels)[0]

def dashboard_verified(app,rows,labels):
 return extract(app,rows,labels)[1]

def extract(app,rows,labels):
 """Finite source-backed fields. No semantic role or completeness guesses."""
 if labels and labels[0].startswith('The named property app is showing'):
  return labels[0],False,{}
 allowed=set(labels);rows=[r for r in rows if r['text'] in allowed];texts=[r['text'] for r in rows]
 if app==APPS['ecobee']:
  headings=[r for r in rows if re.search(r'\b(?:room|thermostat)\b',r['text'],re.I)]
  if not headings:return 'The ecobee screenshot did not yield a verified thermostat card. No reading was verified.',False,{}
  if len(headings)>1:return 'More than one thermostat heading is visible. Select one thermostat before a scoped reading; no values were assigned across cards.',False,{'partial':True}
  heading=headings[0];card=[r for r in rows if .13<r.get('y',0)<heading.get('y',0)]
  room=re.sub(r'[^\w -]','',heading['text']).strip()[:60]
  explicit=[]
  pattern=r'(?i)\b(current temperature|temperature|cool(?:ing)? setpoint|heat(?:ing)? setpoint|setpoint|humidity)\s*[:=]?\s*(-?\d{1,3}(?:\.\d+)?\s*(?:°\s*[CF]|[CF]|%)?)'
  for r in card:
   m=re.search(pattern,r['text'])
   if m:explicit.append(m.group(1)+' '+m.group(2).strip())
  percentages=[r['text'] for r in card if re.fullmatch(r'\d{1,3}\s*%',r['text'])]
  modes=[r['text'] for r in card if r['text'].casefold() in ('cool','heat','auto','off')]
  nums=sorted([r for r in card if re.fullmatch(r'\d{1,3}(?:\.\d+)?',r['text'])],key=lambda r:r.get('h',0),reverse=True)
  pieces=[room+' dashboard']
  if modes:pieces.append('mode '+modes[0])
  pieces.extend(explicit)
  if percentages:pieces.append('displayed percentage '+percentages[0])
  if nums:
   pieces.append('large displayed value '+nums[0]['text'])
   if len(nums)>1:pieces.append('smaller displayed value '+nums[1]['text'])
  verified=bool(modes or explicit or percentages or nums)
  return '; '.join(pieces)+'. Only explicitly displayed labels and units were used. Unlabeled numeric roles remain unverified; the app reading timestamp was not read.',verified,{'partial':True}
 if app==APPS['b-hyve']:
  device=next((t for t in texts if re.search(r'\btimer\b',t,re.I)),None)
  connected=any(t.casefold().strip('~ -•')=='connected' for t in texts)
  joined='\n'.join(texts)
  m=re.search(r'(?im)^([A-Za-z][A-Za-z0-9 -]{0,35}) will begin\s+watering\s+([A-Za-z0-9 ,./-]{1,40}?)\s+at\s+(\d{1,2}:\d{2}\s*[AP]M)\.?',joined)
  parts=[(device or 'B-hyve timer')+(' reports Connected' if connected else ': connection state was not verified')]
  if m:parts.append('Displayed schedule: '+m.group(1)+' will begin watering '+' '.join(m.group(2).split())+' at '+' '.join(m.group(3).split())+'.')
  else:parts.append('A next-watering time was not reliably read.')
  return '. '.join(parts)+' The app reading timestamp was not read. This is a schedule, not proof that water is flowing.',bool(device and (connected or m)),{'partial':not bool(m)}
 if app==APPS['reolink']:
  hubs=[r for r in rows if re.search(r'\bhub\b',r['text'],re.I)]
  if len(hubs)>1:
   names=', '.join(r['text'].rstrip(' >') for r in hubs[:5])
   return 'Multiple Reolink hub labels are visible: '+names+'. Select one hub before attributing child cameras; no camera list or feed was verified.',False,{'partial':True,'multiple_hubs':True}
  hub=hubs[0]['text'].rstrip(' >') if hubs else None
  empty=any('no devices found' in t.casefold() for t in texts)
  if hub and empty:return 'Reolink shows '+hub+' and No Devices Found beneath it. The hub card is visible; no camera or live video was verified. The app reading timestamp was not read.',True,{'partial':True,'visible_camera_labels':[]}
  # Vendor reference: hub detail has Storage/Network/Scenes/Event History + Device section.
  detail=(any(t.casefold()=='scenes' for t in texts) and any(t.casefold()=='event history' for t in texts)) or (any(t.casefold()=='storage' for t in texts) and any(t.casefold()=='network' for t in texts))
  anchors=[r for r in rows if r['text'].strip(' >').casefold() in ('device','devices','camera list','cameras')]
  names=[]
  if detail and len(anchors)==1:
   anchor=anchors[0]
   controls={'home','explore','me','settings','add','add device','add devices','share','play','playback','live','preview','network','storage','scenes','event history','no events','no devices found'}
   for r in rows:
    t=r['text'].rstrip(' >')
    if 0.03<r.get('y',0)<anchor.get('y',0) and t.casefold() not in controls and re.search(r'[A-Za-z]',t) and len(t)>=3 and len(t)<=64:
     names.append(t)
  # Explicit semantic row labels can be read even when the hub detail anchor is offscreen.
  for t in texts:
   m=re.fullmatch(r'(?i)(?:camera|channel\s*\d+)\s*[:=-]\s*(.{1,64})',t)
   if m:names.append(m.group(1))
  names=list(dict.fromkeys(names))[:12]
  if names:
   subject=hub or 'a hub detail page (hub name not visible)'
   return 'Reolink shows '+subject+'. Visible Device-list labels: '+', '.join(names)+'. Truncated labels stay partial. These are listed items, not verified live feeds; the visible list may be incomplete. No camera stream was requested.',True,{'partial':True,'visible_camera_labels':names,'complete_inventory':False}
  if hub:return 'Reolink shows '+hub+', but no child-camera names were reliably read. Open that hub and show its Device list for a scoped inventory. No camera stream was requested.',True,{'partial':True,'visible_camera_labels':[],'complete_inventory':False}
  return 'The Reolink dashboard did not yield a verified hub or Device list. No camera stream was requested.',False,{'partial':True}
 return 'No named property dashboard reading was verified.',False,{}

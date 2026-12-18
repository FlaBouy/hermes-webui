"""VULCAN bridge helpers: VulcanPrint (OctoPrint) on the GMKtec K8 Plus. Server only.

2026-12-14 11:30: the page itself is api/vulcan_controls.py; this keeps the address, key, job state and K8 power.

2026-12-14 (Rick 10:06): the printer is VULCAN and its server VulcanPrint, on k8-print at 192.168.0.127:5000 (Wi-Fi).
The address defaults to that; HEPH_OCTOPRINT_URL overrides it. The API key is Rick's: he creates it in VulcanPrint and
saves it himself to KEY_FILE (owner-only file); HEPH_OCTOPRINT_KEY overrides it. The key is never logged or returned.
No print actions until the owner commissions the bridge (HEPH_ENDER_CONTROLS=commissioned)."""
import json, time
import os
import threading
from urllib import request, parse, error

# One lock for every command that changes VULCAN or its host, so a power action and a print cannot interleave.
CMD_LOCK=threading.Lock()

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

DEFAULT_URL='http://192.168.0.127:5000'
KEY_FILE=os.path.expanduser('~/.config/biggy/vulcanprint.key')

def base_url():
    return (os.environ.get('HEPH_OCTOPRINT_URL') or DEFAULT_URL).rstrip('/')

def api_key():
    key=os.environ.get('HEPH_OCTOPRINT_KEY','')
    if key:
        return key.strip()
    try:
        st=os.stat(KEY_FILE)
        if st.st_mode & 0o077:          # readable by others: refuse rather than use a key that may have leaked
            return ''
        with open(KEY_FILE,encoding='utf-8') as fh:
            return fh.read(200).strip()
    except OSError:
        return ''

def octo(path,body=None):
    base=base_url()
    key=api_key()
    u=parse.urlsplit(base)
    if not key or u.scheme not in ('http','https') or not u.hostname or u.username or u.query or u.fragment:
        raise ValueError('Unconfigured')
    req=request.Request(base+'/api/'+path,headers={'X-Api-Key':key,'Content-Type':'application/json'},
                        data=None if body is None else json.dumps(body).encode())
    opener=request.build_opener(request.ProxyHandler({}),NoRedirect)
    with opener.open(req,timeout=3) as reply:
        return json.loads(reply.read(1000000)) if body is None else {}


HOST='flabouy@192.168.0.127'
KNOWN_HOSTS=os.path.expanduser('~/.config/biggy/k8_known_hosts')

def remote_power(action,deadline,force,check_gcode=False,force_heat=False):
    """The command run on the K8, right before systemctl. Uncommissioned (check_gcode): the event subscriptions the
    running VulcanPrint loaded (its Shutdown handlers) and, for a restart, the saved connect scripts, hello command and
    events (the next start) must send no G-code; anything unreadable refuses. Then the job state is read last, and
    nothing is done after the window (seconds, measured on the K8's own monotonic clock from the script's start, review
    102: never Smedley's wall clock against the K8's). The API key arrives on stdin, never on a command line.
    Exit 3: too late, 4: not idle, 5: G-code would run; otherwise systemctl's own exit code."""
    import shlex
    code=("import sys,json,time,urllib.request,urllib.error,subprocess\n"
          "k=sys.stdin.readline().strip()\n"
          "DL,FORCE,CHECK,RESTART,FORCE_HEAT=%r,%r,%r,%r,%r\n"
          "DL=time.monotonic()+DL\n"
          "if time.monotonic()>DL: sys.exit(3)\n"
          "class NoRedir(urllib.request.HTTPRedirectHandler):\n"
          "  def redirect_request(self,*a): return None\n"
          "OP=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedir)\n"
          "def get(p): return json.load(OP.open(urllib.request.Request('http://127.0.0.1:5000'+p,headers={'X-Api-Key':k}),timeout=2))\n"
          "def gev(ev):\n"
          "  if not isinstance(ev,dict): return True\n"
          "  en=ev.get('enabled',True)\n"
          "  if en is False: return False\n"
          "  if en is not True: return True\n"
          "  subs=ev.get('subscriptions',[])\n"
          "  if not isinstance(subs,list): return True\n"
          "  return any((not isinstance(x,dict)) or x.get('enabled',True) is not False for x in subs)\n"
          "def addons_ok():\n"
          "  import os\n"
          "  from importlib.metadata import entry_points\n"
          "  ep=set(x.name for x in entry_points(group='octoprint.plugin'))\n"
          "  import yaml\n"
          "  def pdir(c):\n"
          "    f=c.get('folder') if isinstance(c,dict) else None\n"
          "    v=f.get('plugins') if isinstance(f,dict) else None\n"
          "    if v is None or v=='': return os.path.expanduser('~/.octoprint/plugins')\n"
          "    if not isinstance(v,str) or not os.path.isabs(v): raise ValueError('relative')\n"
          "    return v\n"
          "  try: ds={os.path.expanduser('~/.octoprint/plugins'),pdir(yaml.safe_load(open('/run/vulcan/config-at-start.yaml'))),pdir(yaml.safe_load(open(os.path.expanduser('~/.octoprint/config.yaml'))))}\n"
          "  except Exception: return False\n"
          "  fl=set()\n"
          "  for pd in ds:\n"
          "    if os.path.isdir(pd): fl|=set(n for n in os.listdir(pd) if n!='__pycache__')\n"
          "  return ep<=set(%r) and fl<=set(%r)\n"
          "if CHECK:\n"
          "  act=subprocess.run(['systemctl','is-active','octoprint'],capture_output=True,text=True).stdout.strip()\n"
          "  try:\n"
          "    OP.open(urllib.request.Request('http://127.0.0.1:5000/api/version',headers={'X-Api-Key':k}),timeout=2).read(1000); answers=True\n"
          "  except urllib.error.HTTPError: answers=True\n"
          "  except urllib.error.URLError as e: answers=not isinstance(getattr(e,'reason',None),ConnectionRefusedError)\n"
          "  except Exception: answers=True\n"
          "  running=act not in ('inactive','failed') or answers\n"
          "  if (running or RESTART) and not addons_ok(): sys.exit(5)\n"
          "  if running:\n"
          "    try:\n"
          "      import yaml\n"
          "      d=yaml.safe_load(open('/run/vulcan/config-at-start.yaml'))\n"
          "      de=d.get('events',{}) if isinstance(d,dict) else None\n"
          "      bad=(not isinstance(d,dict)) or (not d) or gev(d.get('events',{})) or (isinstance(de,dict) and bool(set(de)-{'enabled','subscriptions'})) or ('events' in (d.get('system') or {}))\n"
          "    except Exception: bad=True\n"
          "    if bad: sys.exit(5)\n"
          "  if RESTART:\n"
          "    try:\n"
          "      import yaml,os\n"
          "      y=yaml.safe_load(open(os.path.expanduser('~/.octoprint/config.yaml')))\n"
          "      if not isinstance(y,dict) or not y: sys.exit(5)\n"
          "      ye=y.get('events',{})\n"
          "      if gev({'enabled':ye.get('enabled',True),'subscriptions':ye.get('subscriptions',[])} if isinstance(ye,dict) else None): sys.exit(5)\n"
          "      for yh in (((y.get('plugins') or {}).get('serial_connector') or {}).get('helloCommand','M110 N0'),(y.get('serial') or {}).get('helloCommand','M110 N0')):\n"
          "        if not isinstance(yh,str) or yh.strip().upper() not in ('M110 N0','M110',''): sys.exit(5)\n"
          "      if ((y.get('plugins') or {}).get('pluginmanager') or {}).get('hidden'): sys.exit(5)\n"
          "      if isinstance(ye,dict) and set(ye)-{'enabled','subscriptions'}: sys.exit(5)\n"
          "      if 'events' in (y.get('system') or {}): sys.exit(5)\n"
          "      ys=y.get('scripts')\n"
          "      if ys is not None:\n"
          "        yg=ys.get('gcode') if isinstance(ys,dict) else None\n"
          "        if not isinstance(yg,dict) or any(str(yg.get(n) or '').strip() for n in ('afterPrinterConnected','beforePrinterDisconnected')): sys.exit(5)\n"
          "      yf=y.get('folder') if isinstance(y.get('folder'),dict) else {}\n"
          "      sds={os.path.expanduser('~/.octoprint/scripts')}\n"
          "      sp=yf.get('scripts')\n"
          "      if sp is not None and sp!='':\n"
          "        if not isinstance(sp,str) or not os.path.isabs(sp): sys.exit(5)\n"
          "        sds.add(sp)\n"
          "      for sd in sds:\n"
          "        for n in ('afterPrinterConnected','beforePrinterDisconnected'):\n"
          "          fp=os.path.join(sd,'gcode',n)\n"
          "          if os.path.exists(fp) and open(fp,errors='replace').read().strip(): sys.exit(5)\n"
          "    except SystemExit: raise\n"
          "    except Exception: sys.exit(5)\n"
          "    try: s=get('/api/settings')\n"
          "    except Exception: sys.exit(5)\n"
          "    g=(s.get('scripts') or {}).get('gcode')\n"
          "    if not isinstance(g,dict) or any(g.get(n,'') is None or str(g.get(n,'')).strip() for n in ('afterPrinterConnected','beforePrinterDisconnected')): sys.exit(5)\n"
          "    h=((s.get('plugins') or {}).get('serial_connector') or {}).get('helloCommand',(s.get('serial') or {}).get('helloCommand'))\n"
          "    if not isinstance(h,str) or h.strip().upper() not in ('M110 N0','M110',''): sys.exit(5)\n"
          "    if gev((s.get('system') or {}).get('events')): sys.exit(5)\n"

          "try: st=get('/api/job').get('state') or ''\n"
          "except urllib.error.HTTPError: sys.exit(4)\n"
          "except OSError: st='Unreachable'\n"
          "except Exception: sys.exit(4)\n"
          "ok=st in ('Operational','Offline','Closed') or st.startswith(('Error','Offline after error')) or (st=='Unreachable' and FORCE)\n"
          "if not ok: sys.exit(4)\n"
          "# Heaters: 6 = a target is on (cool down first); 7 = unknown (only an explicit force_heat goes ahead).\n"
          "# Asked even when the job endpoint did not answer; the printer state in this same reply is checked again.\n"
          "# Zero targets count only when the printer's own reports since the last target change carry them.\n"
          "unknown=(st=='Unreachable')\n"
          "try:\n"
          "  pr=get('/api/printer?exclude=sd&history=true&limit=12')\n"
          "  ps=pr.get('state') if isinstance(pr,dict) else None\n"
          "  if not isinstance(ps,dict): unknown=True\n"
          "  else:\n"
          "    pt=ps.get('text') or ''\n"
          "    pf=ps.get('flags') if isinstance(ps.get('flags'),dict) else {}\n"
          "    if any(pf.get(f) for f in ('printing','paused','pausing','cancelling','resuming','finishing','starting')): sys.exit(4)\n"
          "    if not (pt in ('Operational','Offline','Closed') or pt.startswith(('Error','Offline after error'))): sys.exit(4)\n"
          "  tt=(pr.get('temperature') or {}) if isinstance(pr,dict) else {}\n"
          "  num=lambda v: isinstance(v,dict) and type(v.get('target')) in (int,float)\n"
          "  names=set(['tool0','bed'])|set(n for n,v in tt.items() if isinstance(v,dict) and 'target' in v)\n"
          "  if any(num(tt.get(n)) and tt[n]['target']!=0 for n in names): sys.exit(6)\n"
          "  if not all(num(tt.get(n)) for n in names): unknown=True\n"
          "  rows=sorted((h for h in (tt.get('history') or []) if isinstance(h,dict) and type(h.get('time')) in (int,float)),key=lambda h:h['time'])\n"
          "  tg=lambda h:((h.get('tool0') or {}).get('target'),(h.get('bed') or {}).get('target'))\n"
          "  now=time.time()\n"
          "  if not rows: unknown=True\n"
          "  else:\n"
          "    if any(type(x) in (int,float) and x!=0 for x in tg(rows[-1])): sys.exit(6)\n"
          "    k=len(rows)-1\n"
          "    while k>0 and tg(rows[k-1])==tg(rows[-1]): k-=1\n"
          "    rep=[h for h in rows[k+1:] if 0<=now-h['time']<=16]\n"
          "    live=(len(rep)>=3 and rep[-1]['time']-rep[0]['time']>=3.5 and now-rep[-1]['time']<=7\n"
          "          and tg(rows[-1])==(0,0) and not any(h['time']>now for h in rows))\n"
          "    if not live: unknown=True\n"
          "except SystemExit: raise\n"
          "except Exception: unknown=True\n"
          "if unknown and not FORCE_HEAT: sys.exit(7)\n"
          "if time.monotonic()>DL: sys.exit(3)\n"
          "print('READY',flush=True)\n"
          "if sys.stdin.readline().strip()!='GO': sys.exit(8)\n"
          "# review 104: the job and the printer flags are asked again after GO, just before the command\n"
          "try: st2=get('/api/job').get('state') or ''\n"
          "except Exception: st2='Unreachable'\n"
          "if st2!=st and not (st2=='Unreachable' and FORCE): sys.exit(4)\n"
          "# review 105: flags must be read (none read is not clear) and heater targets must still be 0; a printer that\n"
          "# cannot be read (409 Offline) goes ahead only with the same force or force_heat the first check accepted\n"
          "# review 107: each unknown has its own confirmation: unknown targets need force_heat, whatever else is forced\n"
          "try: pr2=get('/api/printer?exclude=sd')\n"
          "except Exception: pr2=None\n"
          "ps2=pr2.get('state') if isinstance(pr2,dict) else None\n"
          "f2=ps2.get('flags') if isinstance(ps2,dict) else None\n"
          "tt2=pr2.get('temperature') if isinstance(pr2,dict) and isinstance(pr2.get('temperature'),dict) else {}\n"
          "if any(isinstance(v,dict) and type(v.get('target')) in (int,float) and v['target']!=0 for v in tt2.values()): sys.exit(6)\n"
          "if isinstance(f2,dict) and any(f2.get(f) for f in ('printing','paused','pausing','cancelling','resuming','finishing','starting')): sys.exit(4)\n"
          "# review 108: the printer's own state text must be idle too, and flags count as read only with 'printing' in them\n"
          "pt2=ps2.get('text') if isinstance(ps2,dict) else None\n"
          "if isinstance(pt2,str) and pt2 and not (pt2 in ('Operational','Offline','Closed') or pt2.startswith(('Error','Offline after error'))): sys.exit(4)\n"
          "# review 109: read means a state text and a real printing flag; anything less is unread (force needed)\n"
          "if not (isinstance(f2,dict) and type(f2.get('printing')) is bool and isinstance(pt2,str) and pt2): f2=None\n"
          "if not all(isinstance(tt2.get(n),dict) and type(tt2[n].get('target')) in (int,float) for n in ('tool0','bed')) and not FORCE_HEAT: sys.exit(7)\n"
          "if not (isinstance(f2,dict) and f2) and not (FORCE or FORCE_HEAT): sys.exit(4)\n"
          "# review 106: Smedley decides again (Lockout, cutoff) after these reads, immediately before the command\n"
          "print('CHECKED',flush=True)\n"
          "if sys.stdin.readline().strip()!='GO': sys.exit(8)\n"
          "if time.monotonic()>DL: sys.exit(3)\n"
          "sys.exit(subprocess.call(['sudo','systemctl',%r,'--no-block']))\n")%(deadline,bool(force),bool(check_gcode),action!='shutdown',bool(force_heat),('file_check','firmware_check','pi_support','vulcanorb'),('vulcanprint_brand',),'poweroff' if action=='shutdown' else 'reboot')
    return '/home/flabouy/OctoPrint/venv/bin/python -c '+shlex.quote(code)


def _power_run(cmd,key,timeout,still_ok):
    """Run the K8 command in two steps (review 94): send the key, wait for READY (its checks done), then answer GO
    only if still_ok() holds now, else NO. Returns an object with returncode, stdout, stderr."""
    import subprocess,selectors,types,os
    end=time.monotonic()+timeout
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        p.stdin.write((key+'\n').encode()); p.stdin.flush()
        sel=selectors.DefaultSelector(); sel.register(p.stdout,selectors.EVENT_READ)
        out=b''
        fd=p.stdout.fileno()
        def _wait(token):
            nonlocal out
            while token not in out:
                left=end-time.monotonic()
                if left<=0:
                    raise subprocess.TimeoutExpired(cmd,timeout)
                if not sel.select(left):
                    continue
                chunk=os.read(fd,4096)            # review 95: whatever arrived, never a blocking readline
                if not chunk:
                    return False                   # the K8 exited first: its exit code says why
                out+=chunk
            return True

        def _answer():
            try:
                p.stdin.write(b'GO\n' if still_ok() else b'NO\n'); p.stdin.flush()
            except (BrokenPipeError,OSError):
                pass
        # review 106: asked twice, after the K8's first checks (READY) and after its last reads (CHECKED)
        if _wait(b'READY\n'):
            _answer()
            if _wait(b'CHECKED\n'):
                _answer()
        rest,err=p.communicate(timeout=max(0.5,end-time.monotonic()))
        return types.SimpleNamespace(returncode=p.returncode,stdout=(out+(rest or b'')).decode(errors='replace'),stderr=(err or b'').decode(errors='replace'))
    except subprocess.TimeoutExpired:
        p.kill()
        raise


def host_power(handler,method,respond):
    """POST {"action":"shutdown"|"restart","confirm":true}: power the K8 (k8-print) down or restart it.
    Refused while a job is running. The command is fixed here; nothing from the request reaches the shell."""
    import subprocess
    t0=time.monotonic()                   # from arrival: the page gives up at 25 s; nothing is sent after 15 s
    from api import vulcan_controls as _vc0  # late import: vulcan_controls imports this module
    epoch0=_vc0._cutoff_epoch[0]           # review 97: taken on arrival, before any lock wait or check
    if method!='POST':
        return respond(handler,{'error':'Unsupported method.'},status=405)
    try:
        size=int(handler.headers.get('Content-Length','0'))
        if not 1<=size<=512 or handler.headers.get_content_type()!='application/json':
            return respond(handler,{'error':'Invalid request.'},status=400)
        body=json.loads(handler.rfile.read(size))
        action=body.get('action')
        if action not in ('shutdown','restart') or body.get('confirm') is not True:
            return respond(handler,{'error':'Invalid request.'},status=400)
        # The state is read from the same machine the command goes to.
        if parse.urlsplit(base_url()).hostname!=HOST.split('@',1)[1]:
            return respond(handler,{'error':'VulcanPrint address is not the K8. Nothing was sent.'},status=409)
        # Fail closed (GPT review 2026-12-14): only a known idle state allows power actions. When VulcanPrint does not
        # answer at all the job state is unknown; Rick must confirm that case explicitly (force).
        from api import vulcan_controls as vc       # late import: vulcan_controls imports this module
        if not CMD_LOCK.acquire(timeout=max(0.0,min(10.0,15-(time.monotonic()-t0)))):
            return respond(handler,{'error':'Another VULCAN command is running. Try again.'},status=409)
        if not vc._inflight.acquire(timeout=max(0.0,15-(time.monotonic()-t0))):   # a VULCAN write still on the wire
            CMD_LOCK.release()
            return respond(handler,{'error':'A VULCAN command is still being answered. Try again.'},status=409)
        if not vc._files_lock.acquire(timeout=max(0.0,15-(time.monotonic()-t0))):  # an upload still streaming
            vc._inflight.release(); CMD_LOCK.release()
            return respond(handler,{'error':'A file upload is running. Try again when it finishes.'},status=409)
        def read_state():
            try:
                return (octo('job') or {}).get('state') or '' if api_key() else 'Not configured'
            except error.HTTPError:
                return None
            except (error.URLError,OSError):
                return 'Unreachable'
            except Exception:
                return None
        idle=lambda st: st in ('Operational','Offline','Closed') or st.startswith(('Error','Offline after error'))
        import threading
        class _Late(Exception):
            pass
        def within(fn):
            """Run a pre-check, giving up 14 s after arrival so the refusal or the K8 call still beats the page's 25 s."""
            box={}
            def run():
                try:
                    box['v']=fn()
                except BaseException as e:      # handed back below
                    box['e']=e
            th=threading.Thread(target=run,daemon=True)
            th.start()
            th.join(max(0.0,t0+14-time.monotonic()))
            if th.is_alive():
                raise _Late()
            if 'e' in box:
                raise box['e']
            return box['v']
        try:
            state=within(read_state)
            if state is None:
                return respond(handler,{'error':'VulcanPrint state unknown. Nothing was sent.'},status=503)
            if state=='Unreachable':
                if body.get('force') is not True:
                    return respond(handler,{'error':'VulcanPrint is not answering, so the job state is unknown.','needs_force':'job'},status=409)
            elif not idle(state):
                return respond(handler,{'error':'VULCAN is '+(state.lower() or 'in an unknown state')+'. Finish or cancel the job first.'},status=409)
            from api import vulcan_controls as vc       # late import: vulcan_controls imports this module
            if not vc.armed():
                if action!='shutdown' and state=='Unreachable':
                    return respond(handler,{'error':'VulcanPrint is not answering, so its connect G-code cannot be checked. Restart is locked until commissioned; Shut down is available.'},status=403)
                # Restart: the new start runs connect G-code and the saved events; both: the running VulcanPrint's
                # Shutdown handlers as it exits (what it loaded at start).
                if state!='Unreachable' and within(vc._connection_scripts if action!='shutdown' else vc._gcode_events):
                    return respond(handler,{'error':'VulcanPrint runs G-code on connect or events; locked until commissioned.'},status=403)
                # Not answering on the API does not mean VulcanPrint is down: its loaded Shutdown handlers still count.
                if state=='Unreachable' and within(vc._loaded_events):
                    return respond(handler,{'error':'VulcanPrint may still be running with G-code events; locked until commissioned.'},status=403)
            again=within(read_state)     # read again right before the command: a print may have started meanwhile
            if again is None or (again=='Unreachable')!=(state=='Unreachable') or (again!='Unreachable' and not idle(again)):
                return respond(handler,{'error':'VULCAN state changed. Nothing was sent.'},status=409)
            # The K8 gets a window long enough for ssh plus its API reads (each 2 s); the whole call still ends
            # before the page gives up (25 s from its click).
            rem=22-(time.monotonic()-t0)
            if rem<8:
                return respond(handler,{'error':'Took too long. Nothing was sent.'},status=409)
            win=min(10.0,rem-2)
            checked=not vc.armed()                # review 95: read once; the K8 is told exactly this
            cmd=['/usr/bin/ssh','-o','BatchMode=yes','-o','ConnectTimeout=3','-o','StrictHostKeyChecking=yes',
                 '-o','UserKnownHostsFile='+KNOWN_HOSTS,HOST,remote_power(action,win-1.0,body.get('force') is True,checked,body.get('force_heat') is True)]
            # review 94: two steps. The K8 runs its checks and says READY; only then is Lockout read again here, and
            # GO is sent only if the checks it ran still cover the state (G-code checked, or still enabled).
            try:
                def job_idle():                   # final check: each answer also reads the job state itself, just before
                    try:
                        st=(octo('job') or {}).get('state') or ''
                    except Exception:
                        st=None                           # unknown: only Rick's force covers it, and heaters are still read
                    if st is None and body.get('force') is not True:
                        return False
                    if st is not None and not (st in ('Operational','Offline','Closed') or st.startswith(('Error','Offline after error'))):
                        return False
                    try:                                  # final check 2/3: every readable heater target must still be 0
                        tt=(octo('printer?exclude=sd,state') or {}).get('temperature') or {}
                        tg=[(v or {}).get('target') for k,v in tt.items() if isinstance(v,dict) and 'target' in v]
                    except Exception:
                        tg=None
                    if tg:                                # a target that can be read decides, whatever was confirmed
                        return all(type(x) in (int,float) and x==0 for x in tg)
                    return body.get('force_heat') is True or (st or '').startswith(('Offline','Closed','Error'))
                r=_power_run(cmd,api_key() or '',win+2,lambda: (checked or vc.armed()) and vc._cutoff_epoch[0]==epoch0 and job_idle())
            except subprocess.TimeoutExpired:
                return respond(handler,{'error':'The K8 did not answer in time; the command may have gone out. Check VULCAN.'},status=502)
        except _Late:
            return respond(handler,{'error':'The checks took too long. Nothing was sent.'},status=409)
        finally:
            vc._files_lock.release()
            vc._inflight.release()
            CMD_LOCK.release()
        if r.returncode==3:
            return respond(handler,{'error':'Took too long to reach the K8. Nothing was sent.'},status=409)
        if r.returncode==8:
            return respond(handler,{'error':'VULCAN was locked out, or its heaters were cut off, during the checks. Nothing was done.'},status=409)
        if r.returncode==5:
            return respond(handler,{'error':'VulcanPrint runs G-code on connect or events; locked until commissioned. Nothing was sent.'},status=403)
        if r.returncode==7:
            return respond(handler,{'error':'The heater targets cannot be confirmed (printer not connected, or not reporting temperatures).','needs_force':'heat'},status=409)
        if r.returncode==6:
            return respond(handler,{'error':'A heater target is on. Turn the heaters off (Cool down) and try again.'},status=409)
        if r.returncode==4:
            return respond(handler,{'error':'VULCAN state changed. Nothing was sent.'},status=409)
        if r.returncode==255:            # ssh itself failed: the link may have dropped after the K8 took the command
            return respond(handler,{'error':'The connection to the K8 dropped; the command may have gone out. Check VULCAN.'},status=502)
        if r.returncode!=0:              # --no-block returns before the K8 goes down, so only 0 means it was taken
            return respond(handler,{'error':'The K8 did not accept the command.'},status=502)
        return respond(handler,{'accepted':True,'action':action})
    except (OSError,ValueError,subprocess.SubprocessError):
        return respond(handler,{'error':'The K8 could not be reached.'},status=503)

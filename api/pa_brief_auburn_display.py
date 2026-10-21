"""Independent public ESPN Auburn display read. No Core/HAL writes or provider configuration."""
import concurrent.futures, hashlib, json, os, re, subprocess, sys, threading, time
from datetime import datetime, timezone, timedelta
from fractions import Fraction
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from urllib.request import Request, HTTPRedirectHandler, build_opener
SCHEMA = 'pa.brief.auburn-display.v1'
AUTHORITY = 'current-public-sports-display-only-not-Core-receipt'
BASE = 'https://site.web.api.espn.com/apis/site/v2/sports/football/college-football/'
STAND = 'https://site.api.espn.com/apis/v2/sports/football/college-football/standings'
ROOT = Path('/Users/rick/hermes-webui')
GATE = threading.Lock()
MAX_BYTES = 1048576

class NoRedirect(HTTPRedirectHandler):

    def redirect_request(self, *args):
        raise ValueError('sports redirect rejected')

def stamp(v):
    if not isinstance(v, str):
        raise ValueError('clock required')
    d = datetime.fromisoformat(v.replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise ValueError('aware clock required')
    return d.astimezone(timezone.utc)

def text(v, n=200):
    if not isinstance(v, str) or not v or len(v) > n or any((ord(c) < 32 for c in v)):
        raise ValueError('bounded sports text')
    return v

def ident(v):
    if not isinstance(v, str) or not re.fullmatch('\\d{1,12}', v):
        raise ValueError('sports identity')
    return v

def season_for(now):
    return now.year - 1 if now.month < 3 else now.year

def allowed_url(url, year):
    p = urlsplit(url)
    q = parse_qs(p.query)
    if p.scheme != 'https' or p.username or p.password or p.port or p.fragment:
        raise ValueError('sports URL authority')
    prefix = '/apis/site/v2/sports/football/college-football/'
    good = p.hostname == 'site.web.api.espn.com' and (p.path == prefix + 'teams/2/schedule' and q == {'season': [str(year)]} or (p.path == prefix + 'summary' and set(q) == {'event'} and (len(q['event']) == 1) and re.fullmatch('\\d{1,12}', q['event'][0])) or (p.path == prefix + 'rankings' and (not q)) or (p.path == prefix + 'news' and q == {'team': ['2'], 'limit': ['5']})) or (p.hostname == 'site.api.espn.com' and p.path == '/apis/v2/sports/football/college-football/standings' and (q == {'season': [str(year)], 'group': ['8']}))
    if not good:
        raise ValueError('sports endpoint rejected')

def fetch(url, deadline, year):
    allowed_url(url, year)
    if time.monotonic() >= deadline:
        raise TimeoutError()
    with build_opener(NoRedirect).open(Request(url, headers={'User-Agent': 'BiggyDailyBrief/1.0', 'Accept': 'application/json'}), timeout=min(1.2, max(0.05, deadline - time.monotonic()))) as response:
        raw = bytearray()
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError()
            chunk = response.read1(min(65536, MAX_BYTES + 1 - len(raw)))
            if time.monotonic() >= deadline:
                raise TimeoutError()
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > MAX_BYTES:
                raise ValueError('sports response bound')
    return (json.loads(raw), {'url': url, 'fetched_at': datetime.now(timezone.utc).isoformat(), 'sha256': hashlib.sha256(raw).hexdigest()})

def teams(comp):
    rows = comp.get('competitors')
    if not (isinstance(rows, list) and len(rows) == 2):
        raise ValueError('sports source contract rejected')
    ids = [str(c.get('team', {}).get('id')) for c in rows]
    if not (len(set(ids)) == 2 and '2' in ids):
        raise ValueError('sports source contract rejected')
    return (next((c for c in rows if str(c['team']['id']) == '2')), next((c for c in rows if str(c['team']['id']) != '2')))

def schedule(raw, now):
    year = season_for(now)
    if not (raw.get('season', {}).get('year') == year and raw.get('team', {}).get('id') == '2'):
        raise ValueError('sports source contract rejected')
    record = text(raw['team'].get('recordSummary'), 15)
    if not re.fullmatch('\\d{1,2}-\\d{1,2}(?:-\\d{1,2})?', record):
        raise ValueError('sports source contract rejected')
    events = raw.get('events')
    if not (isinstance(events, list) and len(events) <= 100):
        raise ValueError('sports source contract rejected')
    upcoming = []
    finals = []
    seen = set()
    for e in events:
        eid = ident(e.get('id'))
        if not eid not in seen:
            raise ValueError('sports source contract rejected')
        seen.add(eid)
        if not e.get('season', {}).get('year') == year:
            raise ValueError('sports source contract rejected')
        comps = e.get('competitions')
        if not (isinstance(comps, list) and len(comps) == 1):
            raise ValueError('sports source contract rejected')
        c = comps[0]
        au, opp = teams(c)
        date = stamp(e.get('date'))
        status = c.get('status', {}).get('type', {})
        game = {'id': eid, 'date': date.isoformat(), 'opponent_id': ident(str(opp['team']['id'])), 'opponent': text(opp['team'].get('location') or opp['team'].get('displayName')), 'url': 'https://www.espn.com/college-football/game/_/gameId/' + eid, 'matchup': 'at' if au.get('homeAway') == 'away' and c.get('neutralSite') is False else 'vs'}
        if status.get('completed') is True and status.get('name') == 'STATUS_FINAL' and (date <= now):

            def score(comp):
                value = comp.get('score', {}).get('displayValue')
                if not (isinstance(value, str) and re.fullmatch('\\d{1,3}', value)):
                    raise ValueError('sports source contract rejected')
                return int(value)
            finals.append(dict(game, auburn_score=score(au), opponent_score=score(opp)))
        elif status.get('completed') is False and status.get('state') == 'pre' and (date >= now):
            game['time_confirmed'] = c.get('timeValid') is True
            venue = c.get('venue', {})
            address = venue.get('address', {})
            game['venue'] = text(venue['fullName']) if venue.get('fullName') else None
            game['city'] = ', '.join((text(address[k], 80) for k in ['city', 'state'] if address.get(k))) or None
            nets = [v for b in c.get('broadcasts', []) for v in [b.get('media', {}).get('shortName') or b.get('shortName')] + (b.get('names') or []) if isinstance(v, str) and v and (len(v) < 80)]
            game['network'] = ' / '.join(dict.fromkeys(nets)) or None
            upcoming.append(game)
    result = {'record': record}
    if upcoming:
        result['next_game'] = min(upcoming, key=lambda g: g['date'])
    if finals:
        result['last_game'] = max(finals, key=lambda g: g['date'])
    return result

def ap_poll(raw, now):
    polls = [p for p in raw.get('rankings', []) if p.get('type') == 'ap']
    if not len(polls) == 1:
        raise ValueError('sports source contract rejected')
    p = polls[0]
    if not p.get('season', {}).get('year') == season_for(now):
        raise ValueError('sports source contract rejected')
    issued = stamp(p.get('date'))
    if not timedelta(0) <= now - issued <= timedelta(days=8):
        raise ValueError('sports source contract rejected')
    ranks = p.get('ranks')
    others = p.get('others')
    if not (isinstance(ranks, list) and len(ranks) == 25 and isinstance(others, list) and (len(others) <= 150)):
        raise ValueError('sports source contract rejected')
    if not all(type(v.get('current')) is int for v in ranks) or not sorted((v.get('current') for v in ranks)) == list(range(1, 26)):
        raise ValueError('sports source contract rejected')
    ids = [ident(str(v.get('team', {}).get('id'))) for v in ranks + others]
    if not len(ids) == len(set(ids)):
        raise ValueError('sports source contract rejected')
    matches = [v for v in ranks + others if str(v.get('team', {}).get('id')) == '2']
    if not matches:
        return {'rank': None, 'points': None, 'issued_at': issued.isoformat(), 'label': 'Unranked'}
    if not len(matches) == 1:
        raise ValueError('sports source contract rejected')
    a = matches[0]
    rank = a.get('current')
    if not (type(rank) is int and 0 <= rank <= 25):
        raise ValueError('sports source contract rejected')
    points = a.get('points')
    if not (type(points) in (int, float) and 0 <= points <= 3000 and (int(points) == points)):
        raise ValueError('sports source contract rejected')
    return {'rank': rank or None, 'points': int(points), 'issued_at': issued.isoformat(), 'label': '#' + str(rank) if rank else 'Unranked'}

def sec_standing(raw, now):
    if not (raw.get('id') == '8' and raw.get('season', {}).get('year') == season_for(now)):
        raise ValueError('sports source contract rejected')
    entries = raw.get('standings', {}).get('entries')
    if not (isinstance(entries, list) and len(entries) == 16):
        raise ValueError('sports source contract rejected')
    records = []
    seen = set()
    for entry in entries:
        tid = ident(str(entry.get('team', {}).get('id')))
        if not tid not in seen:
            raise ValueError('sports source contract rejected')
        seen.add(tid)
        stats = [s for s in entry.get('stats', []) if s.get('type') == 'vsconf' and s.get('name') == 'vs. Conf.']
        if not len(stats) == 1:
            raise ValueError('sports source contract rejected')
        value = stats[0].get('summary')
        if not (isinstance(value, str) and re.fullmatch('\\d{1,2}-\\d{1,2}', value)):
            raise ValueError('sports source contract rejected')
        win, loss = map(int, value.split('-'))
        if not win + loss > 0:
            raise ValueError('sports source contract rejected')
        records.append((tid, Fraction(win, win + loss), value))
    if seen != {'61','96','2633','145','333','57','99','142','344','2','251','245','201','2579','8','238'}:raise ValueError('incomplete SEC membership')
    auburn_entry=next(e for e in entries if str(e.get('team',{}).get('id'))=='2')
    overall=[s.get('summary')for s in auburn_entry.get('stats',[])if s.get('type')=='total'and s.get('name')=='overall']
    if len(overall)!=1 or not isinstance(overall[0],str)or not re.fullmatch(r'\d{1,2}-\d{1,2}',overall[0]):raise ValueError('SEC overall record missing')
    au = next((r for r in records if r[0] == '2'))
    place = 1 + sum((r[1] > au[1] for r in records))
    tied = sum((r[1] == au[1] for r in records)) > 1
    return {'place': place, 'tied': tied, 'conference_record': au[2], 'overall_record':overall[0], 'method': 'conference winning percentage; tiebreakers not applied'}

def game_stats(raw, last, now):
    h = raw.get('header', {})
    if not (h.get('id') == last['id'] and h.get('season', {}).get('year') == season_for(now)):
        raise ValueError('sports source contract rejected')
    competitions=h.get('competitions')
    if not isinstance(competitions,list)or len(competitions)!=1:raise ValueError('summary competition identity')
    c=competitions[0]
    au,opp=teams(c)
    if str(opp.get('team',{}).get('id'))!=last['opponent_id']:raise ValueError('summary opponent mismatch')
    if str(au.get('score'))!=str(last['auburn_score']) or str(opp.get('score'))!=str(last['opponent_score']):raise ValueError('summary score revision mismatch')
    if not (stamp(c.get('date')) == stamp(last['date']) and c.get('status', {}).get('type', {}).get('completed') is True):
        raise ValueError('sports source contract rejected')
    box = raw.get('boxscore', {}).get('teams')
    if not (isinstance(box, list) and len(box) == 2):
        raise ValueError('sports source contract rejected')
    expected = {'2', last['opponent_id']}
    if not {str(v.get('team', {}).get('id')) for v in box} == expected:
        raise ValueError('sports source contract rejected')
    names = [('totalYards', 'Total yards'), ('netPassingYards', 'Passing'), ('rushingYards', 'Rushing'), ('firstDowns', 'First downs'), ('turnovers', 'Turnovers'), ('thirdDownEff', '3rd downs'), ('possessionTime', 'Possession')]
    data = {}
    for team in box:
        stats = team.get('statistics')
        if not isinstance(stats, list):
            raise ValueError('sports source contract rejected')
        keys = [v.get('name') for v in stats]
        if not len(keys) == len(set(keys)):
            raise ValueError('sports source contract rejected')
        data[str(team['team']['id'])] = {v['name']: v.get('displayValue') for v in stats}
    rows = []
    for key, label in names:
        values = [data[tid].get(key) for tid in ['2', last['opponent_id']]]
        if any((not isinstance(v, str) for v in values)):
            continue
        pattern = '\\d{1,2}:\\d{2}' if key == 'possessionTime' else '\\d{1,2}-\\d{1,2}' if key == 'thirdDownEff' else '\\d{1,4}'
        if not all((re.fullmatch(pattern, v) for v in values)):
            continue
        if key == 'possessionTime' and (not all((int(v.split(':')[1]) < 60 for v in values))):
            continue
        rows.append({'label': label, 'auburn': values[0].replace('-', '/') if key == 'thirdDownEff' else values[0], 'opponent': values[1].replace('-', '/') if key == 'thirdDownEff' else values[1]})
    if not rows:
        raise ValueError('sports source contract rejected')
    return rows

def news(raw, now):
    articles = raw.get('articles')
    if not (isinstance(articles, list) and len(articles) <= 20):
        raise ValueError('sports source contract rejected')
    out = []
    seen = set()
    for a in articles:
        try:
            if not any((c.get('type') == 'team' and str(c.get('teamId')) == '2' and (str(c.get('sportId')) == '23') for c in a.get('categories', []))):
                continue
            published = stamp(a.get('published'))
            if not timedelta(0) <= now - published <= timedelta(days=7):
                continue
            title = text(a.get('headline'), 400)
            url = text(a.get('links', {}).get('web', {}).get('href'), 1000)
            u = urlsplit(url)
            if u.scheme != 'https' or u.hostname != 'www.espn.com' or u.username or u.password or u.port or u.fragment or (not (u.path.startswith('/college-football/story/') or u.path.startswith('/video/clip/'))):
                continue
            if url in seen:
                continue
            seen.add(url)
            out.append({'title': title, 'url': url, 'published_at': published.isoformat(), 'publisher': 'ESPN'})
        except (ValueError, TypeError):
            continue
    return sorted(out, key=lambda x: x['published_at'], reverse=True)[:5]

def collect(now=None, reader=fetch):
    now = now or datetime.now(timezone.utc)
    year = season_for(now)
    deadline = time.monotonic() + 5.5
    urls = {'schedule': BASE + 'teams/2/schedule?season=' + str(year), 'ap': BASE + 'rankings', 'sec': STAND + '?season=' + str(year) + '&group=8', 'stories': BASE + 'news?team=2&limit=5'}
    result = {'schema': SCHEMA, 'authority': AUTHORITY, 'profile': 'biggy', 'season': year, 'read_at': now.isoformat(), 'components': {}, 'provenance': {}}
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
    jobs = {k: pool.submit(reader, url, deadline, year) for k, url in urls.items()}

    def take(k, normalizer):
        try:
            raw, provenance = jobs[k].result(timeout=max(0.001, deadline - time.monotonic()))
            value = normalizer(raw, now)
            result['components'][k] = value
            result['provenance'][k] = provenance
        except Exception:
            pass
    try:
        take('schedule', schedule)
        last = result['components'].get('schedule', {}).get('last_game')
        if last and time.monotonic() < deadline:
            jobs['stats'] = pool.submit(reader, BASE + 'summary?event=' + last['id'], deadline, year)
        take('ap', ap_poll)
        take('sec', sec_standing)
        if result['components'].get('sec')and result['components'].get('schedule')and result['components']['sec']['overall_record']!=result['components']['schedule']['record']:
            result['components'].pop('sec');result['provenance'].pop('sec')
        take('stories', news)
        if 'stats' in jobs:
            take('stats', lambda raw, clock: game_stats(raw, last, clock))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return result

def read_auburn_display(config):
    config.validate()
    if config.profile != 'biggy' or Path(config.profile_home) != Path('/Users/rick/.hermes/profiles/biggy'):
        raise ValueError('sports profile binding')
    empty = {'schema': SCHEMA, 'authority': AUTHORITY, 'profile': 'biggy', 'components': {}, 'read_at': datetime.now(timezone.utc).isoformat()}
    if not GATE.acquire(blocking=False):
        return empty
    try:
        try:
            p = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--read'], cwd=ROOT, capture_output=True, timeout=6, check=False)
            if p.returncode or not 0 < len(p.stdout) <= 65536:
                return empty
            value = json.loads(p.stdout)
            return value if value.get('schema') == SCHEMA and value.get('authority') == AUTHORITY else empty
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return empty
    finally:
        GATE.release()
if __name__ == '__main__':
    try:
        print(json.dumps(collect()), flush=True)
        os._exit(0)
    except Exception:
        os._exit(1)

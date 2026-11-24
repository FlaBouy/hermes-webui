"""Use the app that is open on Rick's phone, for the governed voice and typed lane.

Read what the screen shows, scroll it, scroll until a named item is visible, and tap an item by its label.
Tapping is LOCKED unless the owner unlock file exists; Biggy cannot create that file and no spoken or typed
request can. Nothing here types text, enters a PIN or opens an app (pa_phone_agent.open_app does that).

The answer about what is on screen is written by the local model on this Mac (LM Studio, loopback only), so the
text on the phone screen is not sent to a cloud model by this module. If the local model does not answer in
time, Biggy says the first things on screen instead.
"""
import http.client
import json
import time
from pathlib import Path

from api import pa_phone_agent as agent

ACTIONS = ('phone_read', 'phone_scroll', 'phone_find', 'phone_tap')
TAP_UNLOCK = Path('/Users/rick/.hermes/profiles/biggy/phone-tap-unlocked')
MODEL = 'qwen/qwen3.5-35b-a3b'
_DIRECTIONS = {'down': 'swipe_up', 'more': 'swipe_up', 'next': 'swipe_up', 'further': 'swipe_up', 'on': 'swipe_up',
               'up': 'swipe_down', 'back': 'swipe_down', 'top': 'swipe_down',
               'left': 'swipe_right', 'right': 'swipe_left'}
_PROMPT = ("You are Biggy, Rick's dry-witted assistant, speaking aloud. Rick asked about what his phone is showing. "
           "You are given the visible text on the phone screen, top to bottom. Answer his question in at most three "
           "short spoken sentences, using only that text. Name the specific items, prices or offers that answer it. "
           "If the screen does not show the answer, say so plainly and offer to scroll. No lists, no markdown, "
           "no reading out of menus, buttons or status-bar text.")


class TapLocked(PermissionError):
    """Tapping has not been unlocked by the owner."""


def tap_unlocked() -> bool:
    return TAP_UNLOCK.is_file()


def _labels(device: str) -> list[str]:
    seen, out = set(), []
    for row in agent._nodes(device):
        label = ' '.join(str(row['label']).split())
        key = label.casefold()
        if label and key not in seen:
            seen.add(key)
            out.append(label)
    return out[:120]


def _direction(query: str) -> str:
    words = agent._norm(query).split()
    return next((word for word in words if word in _DIRECTIONS), 'down')


def _match(labels: list[str], name: str) -> str:
    plain = lambda value: agent._norm(str(value or '').replace("'", '').replace('’', ''))   # Marco's == marcos
    want = plain(name)
    words = want.split()
    tight = want.replace(' ', '')
    normal = [(label, plain(label)) for label in labels]
    for test in (lambda n: n == want, lambda n: want in n, lambda n: bool(words) and all(w in n.split() for w in words),
                 lambda n: len(tight) >= 5 and tight in n.replace(' ', '')):
        hit = next((label for label, n in normal if test(n)), '')
        if hit:
            return hit
    # Rick says "Sonny's Barbecue", the app prints "Sonny's BBQ": the name's first word must be there, and at least
    # half of what he said. The reply names the label that was found, so a near miss is visible, not silent.
    if len(words) >= 2 and len(words[0]) >= 4:
        need = (len(words) + 1) // 2
        for label, n in normal:
            have = n.split()
            if words[0] in have and sum(1 for w in words if w in have) >= need:
                return label
    return ''


def run(action: str, query: str = '', *, budget: float = 13.0) -> dict:
    """Carry out one action on the phone. Raises TapLocked, LookupError, PermissionError (phone locked) or ValueError."""
    if action not in ACTIONS:
        raise ValueError('phone_action_unknown')
    if action == 'phone_tap' and not tap_unlocked():
        raise TapLocked('phone_tap_locked')            # before the phone is touched at all
    device = agent._device()
    agent._ready(device)
    agent.note({'phone_read': 'Read the screen', 'phone_scroll': 'Scroll ' + (_direction(query) if action == 'phone_scroll' else ''),
                'phone_find': 'Find ' + str(query or '')[:60], 'phone_tap': 'Tap ' + str(query or '')[:60]}[action])
    if action == 'phone_read':
        from api import pa_property_phone_read
        if pa_property_phone_read.target(query):
            try:
                return pa_property_phone_read.read(device, query)
            except (agent.PhoneStopped, PermissionError):
                raise
            except Exception:
                return {'property_answer': 'The named property dashboard visual read is unavailable. No current reading was verified.',
                        'labels': [],
                        'property_read': {'ok': False, 'code': 'visual_read_unavailable'}}
        return {'labels': _labels(device)}
    if action == 'phone_scroll':
        direction = _direction(query)
        for _ in range(2):                              # two swipes is close to one screenful
            agent.check_stop()
            agent.act(_DIRECTIONS[direction])
            time.sleep(0.3)
        return {'direction': 'down' if _DIRECTIONS[direction] == 'swipe_up' else direction}
    if not agent._norm(query):
        raise ValueError('phone_target_required')
    if action == 'phone_tap':
        row = agent._find(agent._nodes(device), query)  # LookupError when nothing on screen has that label
        agent.act('tap', target=row['label'])
        return {'label': ' '.join(str(row['label']).split())[:80]}
    # phone_find. Reading the screen costs about 2 s, so each look covers most of a screen: two short swipes
    # (0.84 of the screen together, so nothing between two looks is skipped), sent straight to the phone.
    # 2026-11-12 12:04: going through act() for every swipe left time for only two looks in a turn.
    from api.pa_phone_screen import dimensions
    width, height = dimensions(device)
    phone = agent._phone()
    swipe = ['-s', device, 'shell', 'input', 'swipe', str(round(.5 * width)), str(round(.72 * height)),
             str(round(.5 * width)), str(round(.30 * height)), '180']
    started, last, screens = time.monotonic(), None, 0
    while True:
        agent.check_stop()                              # Rick's Stop ends a long search between looks
        labels = _labels(device)
        hit = _match(labels, query)
        if hit:
            return {'found': True, 'label': hit[:80], 'swipes': screens}
        if labels == last:
            return {'found': False, 'end': True, 'swipes': screens}
        if screens >= 8 or time.monotonic() - started > budget:
            return {'found': False, 'end': False, 'swipes': screens}
        last = labels
        for _ in range(2):
            phone.run(swipe)
            time.sleep(0.2)
        screens += 1
        time.sleep(0.3)


_FRONT_WORDS = {'it', 'this', 'that', 'current', 'running', 'one', 'front', 'whatever', 'is', 'in', 'thats', 'whats', 'showing', 'up'}


def close_app(query: str = '') -> dict:
    """Close an app on the phone itself: the one Rick named, or the one in front when he named none.
    Raises LookupError with a reason code. Only third-party apps in front are stopped; home and system screens stay."""
    device = agent._device()
    agent._ready(device)
    agent.note('Close ' + (str(query or '').strip()[:60] or 'the app in front'))
    words = [w for w in agent._norm(query).split() if w not in agent._FILLER and w not in _FRONT_WORDS]
    if words:
        package, candidates = agent.resolve_app(' '.join(words), agent._launcher_packages(device))
        if not package:
            raise LookupError('phone_app_ambiguous' if candidates else 'phone_app_not_found')
        agent._phone().run(['-s', device, 'shell', 'am', 'force-stop', package])
        return {'closed': agent._guess_name(package)}
    from api import pa_phone_screen
    if pa_phone_screen.close_foreground_app(device) != 'App closed on the phone.':
        raise LookupError('phone_no_app_to_close')
    return {'closed': ''}


def answer(question: str, labels: list[str], *, timeout: float = 9.0) -> str:
    """Biggy's spoken answer about the screen, from the local model. Falls back to the first things on screen."""
    labels = [label for label in labels if label][:120]
    if not labels:
        return "The phone screen isn't showing any text I can read."
    plain = 'On the phone I see ' + ', '.join(label[:60] for label in labels[:8]) + '.'
    payload = {
        'model': MODEL, 'temperature': 0.4, 'max_tokens': 200,
        'reasoning_effort': 'none', 'chat_template_kwargs': {'enable_thinking': False},
        'messages': [{'role': 'system', 'content': _PROMPT},
                     {'role': 'user', 'content': 'Question: ' + (str(question or '').strip()[:200] or 'What is on my phone screen?')
                      + '\n\nScreen text, top to bottom:\n' + '\n'.join('- ' + label[:160] for label in labels)}],
    }
    conn = http.client.HTTPConnection('127.0.0.1', 1234, timeout=timeout)   # literal loopback only
    try:
        conn.request('POST', '/v1/chat/completions', json.dumps(payload), {'Content-Type': 'application/json'})
        response = conn.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            return plain
        text = str(json.loads(raw)['choices'][0]['message'].get('content') or '')
        text = ' '.join(text.replace('*', '').replace('#', '').split())
        return text[:700] if len(text) >= 8 else plain
    except Exception:
        return plain
    finally:
        conn.close()


def reply(action: str, query: str, looked) -> str:
    """The sentence Biggy says after one of these actions was confirmed on screen."""
    said = str(query or '').strip()[:60] or 'that'
    looked = looked if isinstance(looked, dict) else {}
    if action == 'phone_read':
        if isinstance(looked.get('property_answer'), str):
            return looked['property_answer']
        return answer(query, looked.get('labels') or [])
    if action == 'phone_scroll':
        return 'Scrolled ' + str(looked.get('direction') or 'down') + '.'
    if action == 'phone_tap':
        return 'Tapped ' + str(looked.get('label') or said) + '.'
    if looked.get('found'):
        return str(looked.get('label') or said) + ' is on screen now.'
    if looked.get('end'):
        return "I reached the end of the list and didn't see " + said + '.'
    return ("I scrolled " + str(looked.get('swipes') or 'a few') + " screens and haven't found " + said
            + ' yet. Say keep looking and I will.')

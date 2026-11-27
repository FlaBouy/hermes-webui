"""Finite GUI control behind retained Core admission; receipt HTTP cannot enqueue."""

import re,json,math
from contextvars import ContextVar
from contextlib import contextmanager
from api.olympus_control import (
    BrowserCommands,
    Receiver,
    KEY,
    GENERATION,
    COMMAND,
    _biggy_browser_allowed,
)

ACTIONS = ('cockpit_home', 'workspace_open', 'resources_open', 'object_controls_open', 'workspace_comms', 'workspace_content', 'workspace_workshop', 'workspace_library', 'workspace_whiteboard', 'sentinel_open', 'rag_open', 'workspace_notes', 'galaxy_filter_open', 'galaxy_focus_selected_document')
# Screen actions: the Audio pane and the Visual Phone. Same receiver, ticket and page confirmation as the
# panes above. The server resolves what to show (a subscribed channel's newest video, a Library show,
# the linked phone); the page only opens it. They are never exact-phrase shortcuts.
# Using the app that is open on the phone: read the screen, scroll, scroll to a named item, tap (owner-locked).
PHONE_USE_ACTIONS = ('phone_read', 'phone_scroll', 'phone_find', 'phone_tap')
INSTALLED_MODULE_ACTIONS = ('phaseworks_open', 'phaseworks_close', 'luminous_open', 'luminous_close', 'visual_ies_open', 'visual_ies_close', 'vision_open', 'vision_close', 'rea_open', 'rea_close')
MODULE_ACTIONS = INSTALLED_MODULE_ACTIONS + ('uglys_open', 'uglys_close', 'webui_open', 'webui_close', 'armory_open', 'armory_close')
# pane-close01: put away a pane that already has an open action. No query; the page uses the pane's own close control.
# paperclip01: show or put away the Paperclip board. The pane only; never a Paperclip task action.
PAPERCLIP_ACTIONS = ('paperclip_open', 'paperclip_close')
PANE_CLOSE_ACTIONS = ('workspace_close', 'resources_close', 'object_controls_close', 'sentinel_close', 'rag_close', 'galaxy_filter_close')
PHASEWORKS_ACTIONS = ('phaseworks_read', 'phaseworks_set_inputs', 'phaseworks_set_settings', 'phaseworks_calculate')
MAIL_LIST_ACTIONS = ('email_filters_open', 'email_filters_close', 'subscriptions_open', 'subscriptions_close')
SETTINGS_ACTIONS = ('settings_open', 'settings_close', 'model_selector_open', 'model_selector_close', 'model_effort_open', 'model_effort_close')
SETTINGS_SECTIONS = ('conversation', 'appearance', 'preferences', 'providers', 'plugins', 'extensions', 'system', 'help')
OPERATIONS_ACTIONS = ('nats_open', 'nats_close', 'temporal_open', 'temporal_close')
PERSONAL_ACTIONS = ('daily_brief_open', 'daily_brief_close', 'daily_planner_open', 'daily_planner_close', 'planner_reviews_open', 'planner_reviews_close')
WAVE_A_ACTIONS = ('uglys_open', 'uglys_close', 'settings_open', 'settings_close', 'model_selector_open', 'model_selector_close', 'model_effort_open', 'model_effort_close', 'nats_open', 'nats_close', 'temporal_open', 'temporal_close', 'webui_open', 'webui_close', 'daily_brief_open', 'daily_brief_close', 'daily_planner_open', 'daily_planner_close', 'planner_reviews_open', 'planner_reviews_close', 'email_filters_open', 'email_filters_close', 'subscriptions_open', 'subscriptions_close', 'armory_open', 'armory_close')
REOLINK_ACTIONS = ('reolink_find','reolink_open','reolink_still')
CATEGORY_ACTIONS = ('weather_open', 'weather_close', 'travel_open', 'travel_close') + tuple(
    # 2026-11-27 (Rick): every right-rail PA category, by voice. pa_ keeps them apart from the phone mirror and
    # the Workspace Planner, which already own phone_* and daily_planner_*.
    'pa_%s_%s' % (c, a) for c in ('phone', 'planner', 'calendar', 'mail', 'tasks', 'notes', 'alerts', 'lodging',
                                 'meals', 'entertainment', 'fuel') for a in ('open', 'close'))
ANI_ACTIONS = ('ani_open', 'ani_close')
WORKSPACE_DIALOG_CLOSE = 'workspace_dialog_close'
SENTINEL_VIEW = 'sentinel_view'
SENTINEL_VIEWS = ('property', 'network', 'earth', 'solar', 'galaxy')
SENTINEL_CONTROL = __import__('re').compile(r'panel:(?:explore|layers|library|knowledge|workspace|sources|settings):(?:on|off)'
                                        r'|(?:terrain|clean):(?:on|off)|goto:(?:earth|moon|mars|sun|mercury|venus|jupiter|saturn|uranus|neptune)')
PROJECT_REVIEW_ACTIONS = ('project_reviews_open', 'project_reviews_close')
PROJECT_REVIEW_NAV = 'project_reviews_navigate'
SCREEN_ACTIONS = (PROJECT_REVIEW_NAV, WORKSPACE_DIALOG_CLOSE, SENTINEL_VIEW) + ANI_ACTIONS + CATEGORY_ACTIONS + PROJECT_REVIEW_ACTIONS + ('audio_open', 'audio_close', 'audio_youtube', 'audio_podcast', 'phone_open', 'phone_close', 'phone_app') + PHONE_USE_ACTIONS + INSTALLED_MODULE_ACTIONS + PANE_CLOSE_ACTIONS + PAPERCLIP_ACTIONS + PHASEWORKS_ACTIONS + WAVE_A_ACTIONS + REOLINK_ACTIONS
# phone_close with a query closes that app on the phone itself; without one it only puts the phone view away.
QUERY_ACTIONS = REOLINK_ACTIONS + ('audio_open', 'audio_youtube', 'audio_podcast', 'phone_app', 'phone_close', 'vision_open', 'vision_close', 'rea_open', 'rea_close') + PHONE_USE_ACTIONS + ('phaseworks_open', 'settings_open', 'webui_open', 'webui_close')
_REOLINK_LOOKED = {}  # Bounded one-operation inventory replies; never reused as current status.
_LOOKED = {}  # operation_id -> what the phone action found, kept only until its reply is built
AUDIO_VIEWS = {'receiver': 'receiver', 'speakers': 'speakers', 'speaker': 'speakers', 'shields': 'shields', 'shield': 'shields',
               'library': 'library', 'podcasts': 'library', 'podcast': 'library', 'music': 'library', 'youtube': 'youtube'}


def _words(value):
    return re.sub(r'[^a-z0-9]+', ' ', str(value or '').casefold()).strip()


class ScreenRefused(ValueError):
    """A screen action that cannot be carried out; the code is spoken back as a plain sentence."""


# These are panel identities/labels, not owner-command phrases. The planner chooses
# the action; only the server resolves its bounded panel-name argument.
VISION_PANELS = {
    'overview': ('overview',), 'vision': ('visual capture', 'capture'),
    'focus': ('focus',), 'gestures': ('gestures', 'gesture'),
    'guidance': ('screen guidance', 'guidance'), 'control': ('machine control', 'control'),
    'camera': ('camera',), 'presentation': ('presentation',),
}
PHASEWORKS_PANELS = {
    'phaseworks': ('electrical calculator',),
    'power': ('power',), 'dc': ('dc', 'resistance'),
    'wire': ('wire', 'voltage drop', 'conductor sizing'),
    'conduit': ('conduit', 'conduit fill'), 'motor': ('motor',),
    'ground': ('ground', 'grounding'),
}
PHASEWORKS_NAMES = {'phaseworks': 'PhaseWorks', 'power': 'PhaseWorks Power',
                    'dc': 'PhaseWorks DC / Resistance', 'wire': 'PhaseWorks Wire / Drop',
                    'conduit': 'PhaseWorks Conduit', 'motor': 'PhaseWorks Motor',
                    'ground': 'PhaseWorks Ground'}
WEBUI_PANELS = {'profiles': ('agent profiles', 'profiles'),
                'tasks': ('scheduled jobs', 'scheduled tasks'),
                'skills': ('skills',), 'memory': ('personal memory', 'memory'),
                # 2026-11-27: the rest of the orb buttons.
                'chat': ('chat',), 'kanban': ('kanban',), 'workspaces': ('spaces',),
                'todos': ('todos',), 'insights': ('insights',), 'logs': ('logs',)}
WEBUI_NAMES = {'profiles': 'WebUI Profiles', 'tasks': 'WebUI scheduled Tasks',
               'skills': 'WebUI Skills', 'memory': 'WebUI Memory', 'chat': 'the chat view',
               'kanban': 'Kanban', 'workspaces': 'Spaces', 'todos': 'Todos', 'insights': 'Insights', 'logs': 'Logs'}
REA_PANES = {'website': ('website', 'web site'), 'software': ('software',), 'workspace': ('workspace',)}


def resolve_module_panel(query, panels, default, family):
    words = _words(query)
    if not words:
        if str(query or '').strip():
            raise ScreenRefused(family + '_panel_not_found')
        return default
    if words in panels:
        return words
    tokens = set(words.split())
    matches = [key for key, labels in panels.items()
               if any(set(label.split()) <= tokens for label in labels)]
    if len(matches) != 1:
        raise ScreenRefused(family + ('_panel_ambiguous' if matches else '_panel_not_found'))
    return matches[0]


def screen_detail(args):
    """What the page must show for one screen action. Raises ScreenRefused with a reason code."""
    action, query = args['action'], str(args.get('query') or '').strip()
    if action in REOLINK_ACTIONS:
        ids=('camera-driveway','camera-back-yard')
        if query not in ids+(('all',) if action=='reolink_find' else ()):raise ScreenRefused('private_camera_target_required')
        if action=='reolink_find':
            from api.reolink_relay import status
            data=status()
            rows=data.get('cameras',[])
            if len(rows)!=2 or {r.get('id') for r in rows}!=set(ids):raise ScreenRefused('private_camera_inventory_changed')
            expected={'camera-driveway':(1,'Front driveway'),'camera-back-yard':(2,'Backyard pool area')}
            if data.get('relay') not in ('up','down') or any(type(r.get('channel')) is not int or (r.get('channel'),r.get('coverage'))!=expected[r['id']] for r in rows):raise ScreenRefused('private_camera_inventory_changed')
            safe=[{'id':r['id'],'label':'Driveway' if r['id']==ids[0] else 'Back Yard','channel':r.get('channel'),'coverage':expected[r['id']][1]}for r in rows if query=='all' or r['id']==query]
            if any(r['channel'] not in (1,2) for r in safe):raise ScreenRefused('private_camera_inventory_changed')
            if len(_REOLINK_LOOKED)>=20:raise ScreenRefused('private_camera_reply_queue_full')
            _REOLINK_LOOKED[str(args['operation_id'])]={'cameras':safe,'relay':data['relay']}
            return {'camera_id':query,'mode':'find','inventory':safe}
        return {'schema':'biggy.reolink.request.v1','camera_id':query,'mode':action.split('_')[1]}

    if action == PROJECT_REVIEW_NAV:
        detail = {'module': 'project_reviews', 'view': args['view'], 'project_rel': '', 'operation_id': args['operation_id']}
        if args['view'] in ('project', 'context', 'memory'):
            from api.biggy_projects import list_projects
            wanted = str(args['project']).strip().casefold()
            rows = list_projects().get('projects', [])
            matches = [row for row in rows if any(str(row.get(key) or '').strip().casefold() == wanted for key in ('rel', 'folder', 'number', 'title'))]
            if len(matches) != 1:
                raise ScreenRefused('project_reviews_project_ambiguous' if matches else 'project_reviews_project_not_found')
            if matches[0].get('setup') is not True:
                raise ScreenRefused('project_reviews_project_not_configured')
            detail['project_rel'] = matches[0]['rel']
        return detail
    if action == SENTINEL_VIEW:
        view = query.casefold().strip()
        # 2026-11-27: also Sentinel's own controls (rail panels, 3D Terrain, clean view, a body to go to).
        if view not in SENTINEL_VIEWS and not SENTINEL_CONTROL.fullmatch(view):
            raise ScreenRefused('sentinel_view_unknown')
        return {'module': 'sentinel', 'view': view}
    if action in ANI_ACTIONS:
        return {'pane': 'ani'}
    if action in CATEGORY_ACTIONS:
        return {'module': 'category', 'panel': action.rsplit('_', 1)[0]}
    if action in PROJECT_REVIEW_ACTIONS:
        return {'module': 'project_reviews', 'panel': 'projects'}
    if action in OPERATIONS_ACTIONS:
        return {'operations': action.rsplit('_', 1)[0]}
    if action in PERSONAL_ACTIONS:
        return {'module': 'personal', 'panel': {'daily_brief': 'brief', 'daily_planner': 'daily', 'planner_reviews': 'reviews'}[action.rsplit('_', 1)[0]]}
    if action in PANE_CLOSE_ACTIONS:
        return {'pane': action[:-len('_close')]}
    if action in MAIL_LIST_ACTIONS:
        return {'module': 'mail_lists', 'panel': 'rules' if action.startswith('email_filters_') else 'subscriptions'}
    if action in PAPERCLIP_ACTIONS:
        return {'pane': 'paperclip'}
    if action in PHASEWORKS_ACTIONS:
        validated=validate_phaseworks(args)
        return {k:v for k,v in validated.items()if k!='use_request'}
    if action in SETTINGS_ACTIONS:
        if action == 'settings_open':
            panel = query.casefold() or 'conversation'
            if panel not in SETTINGS_SECTIONS:
                raise ScreenRefused('settings_section_unknown')
        else:
            panel = 'settings' if action == 'settings_close' else 'model' if action.startswith('model_selector_') else 'effort'
        return {'module': 'settings', 'panel': panel}
    if action in MODULE_ACTIONS + SETTINGS_ACTIONS:
        module = action.rsplit('_', 1)[0]
        if action == 'phaseworks_open':
            panel = resolve_module_panel(query, PHASEWORKS_PANELS, 'phaseworks', 'phaseworks')
        elif module == 'webui':
            if not query:
                raise ScreenRefused('webui_panel_required')
            panel = resolve_module_panel(query, WEBUI_PANELS, None, 'webui')
        elif module == 'vision':
            panel = resolve_module_panel(query, VISION_PANELS,
                                         'surface' if action.endswith('_close') else 'overview', 'vision')
        elif module == 'rea':
            panel = resolve_module_panel(query, REA_PANES, 'workspace', 'rea')
        else:
            panel = module
        return {'module': module, 'panel': panel}
    if action == 'audio_close':
        return {'view': 'close'}
    if action == 'audio_open':
        view = AUDIO_VIEWS.get(_words(query).replace(' pane', '').replace('the ', '') or 'receiver')
        if not view:
            raise ScreenRefused('audio_view_unknown')
        return {'view': view}
    if action in ('audio_youtube', 'audio_podcast'):
        from api import pa_audio_agent
        if not _words(query):
            return {'view': 'youtube' if action == 'audio_youtube' else 'library'}
        try:
            found = pa_audio_agent.resolve_youtube(query) if action == 'audio_youtube' else pa_audio_agent.resolve_podcast(query)
        except Exception as exc:
            raise ScreenRefused('audio_source_unavailable') from exc
        if not found.get('ok'):
            raise ScreenRefused(('youtube_' if action == 'audio_youtube' else 'podcast_') + str(found.get('reason') or 'not_found'))
        return ({'view': 'youtube', 'video_id': found['video_id']} if action == 'audio_youtube'
                else {'view': 'library', 'album_id': found['album_id']})
    if action == 'phone_close' and not _words(query):
        return {'phone': 'close'}
    from api import pa_phone_agent
    try:
        if action == 'phone_close':
            from api import pa_phone_look
            try:
                closed = pa_phone_look.close_app(query)
            except LookupError as exc:
                code = str(exc)
                raise ScreenRefused(code if code in ('phone_app_ambiguous', 'phone_app_not_found') else 'phone_no_app_to_close') from exc
            while len(_LOOKED) >= 20:
                _LOOKED.pop(next(iter(_LOOKED)))
            _LOOKED[str(args.get('operation_id'))] = closed
        if action == 'phone_app':
            opened = pa_phone_agent.open_app(query)
            if not opened.get('ok'):
                raise ScreenRefused('phone_app_ambiguous' if opened.get('candidates') else 'phone_app_not_found')
        if action in PHONE_USE_ACTIONS:
            from api import pa_phone_look
            try:
                looked = pa_phone_look.run(action, query)
            except pa_phone_look.TapLocked as exc:
                raise ScreenRefused('phone_tap_locked') from exc
            except LookupError as exc:
                raise ScreenRefused('phone_label_not_found') from exc
            while len(_LOOKED) >= 20:
                _LOOKED.pop(next(iter(_LOOKED)))
            _LOOKED[str(args.get('operation_id'))] = looked
        return {'phone': 'open', 'device': pa_phone_agent._device(), 'requested_at': __import__('time').time() * 1000}
    except ScreenRefused:
        raise
    except pa_phone_agent.PhoneStopped as exc:      # Rick pressed Stop in the Phantom pane
        raise ScreenRefused('phone_stopped') from exc
    except PermissionError as exc:
        raise ScreenRefused('phone_locked') from exc
    except Exception as exc:
        raise ScreenRefused('phone_not_connected') from exc


# Dry one-liners for a confirmed open or close. The line is picked from the operation id, so the same
# action always yields the same sentence (receipts and replays stay identical) while consecutive actions vary.
_WIT_OPEN = (
    "Try to contain your excitement.", "No applause necessary.", "Another triumph for push-button engineering.",
    "I live to serve. Apparently.", "And nothing caught fire.", "Do try to look impressed.",
    "That one was almost too easy.", "Hold your gratitude until the end.", "You could have clicked it, but where is the fun in that.",
    "Ready when you are, which is traditionally later.", "Somewhere a mouse just lost its job.", "Calm down, it is only software.",
)
_WIT_CLOSE = (
    "Out of sight, out of mind.", "It will sulk, but it will live.", "Gone. Try not to miss it.",
    "Tidied up, since nobody else was going to.", "One less thing to break.", "Put away, like it was never there.",
)


def screen_reply(args, outcome, confirmed, reason=None):
    """The sentence Biggy says for one screen action, plus a dry tail on a confirmed open or close."""
    reply = _screen_reply_plain(args, outcome, confirmed, reason)
    action = str(args.get('action') or '')
    if outcome == 'committed' and confirmed and isinstance(reply, str):
        import hashlib
        pick = int(hashlib.sha256(str(args.get('operation_id') or reply).encode()).hexdigest()[:8], 16)
        if reply.endswith((' open.', ' on screen.')):
            return reply + ' ' + _WIT_OPEN[pick % len(_WIT_OPEN)]
        if reply.endswith(' closed.') and action.endswith('_close'):
            return reply + ' ' + _WIT_CLOSE[pick % len(_WIT_CLOSE)]
    return reply


def _screen_reply_plain(args, outcome, confirmed, reason=None):
    """The sentence Biggy says for one screen action. Built from the same lookup the action used."""
    action, query = args.get('action'), str(args.get('query') or '').strip()
    if action in REOLINK_ACTIONS:
        looked=_REOLINK_LOOKED.pop(str(args.get('operation_id')),None)
        label={'camera-driveway':'Driveway','camera-back-yard':'Back Yard'}.get(query,'Private cameras')
        if outcome!='committed' or not confirmed:return 'The requested private camera action was not confirmed. No scene is verified.'
        if action=='reolink_find':
            data=looked
            if not data:return 'Private camera inventory result unavailable; no view was opened.'
            return '; '.join(r['label']+' channel '+str(r['channel'])+': '+r['coverage'] for r in data['cameras'])+'. Relay '+str(data['relay'])+'. Inventory is not current scene or camera online proof.'
        return label+(' fullscreen view is open.' if action=='reolink_open' else ' still is shown.')+' No scene description is verified.'

    said = query[:60] or 'that'
    if action == 'cockpit_home':
        return 'The Biggy Home screen is ready.' if outcome == 'committed' and confirmed else 'I could not confirm GUI Home. The handset was not changed.'
    if action in OPERATIONS_ACTIONS:
        name = {'nats': 'NATS status', 'temporal': 'Temporal', 'paperclip': 'Paperclip', 'resources': 'Smedley Resources'}[action.rsplit('_', 1)[0]]
        verb = 'closed' if action.endswith('_close') else 'open'
        if outcome == 'committed' and confirmed:
            return name + ' is ' + verb + '.'
        if outcome == 'rejected':
            return "I couldn't " + ('close' if action.endswith('_close') else 'open') + ' that pane just now.'
        return "I couldn't confirm whether that pane " + ('closed.' if action.endswith('_close') else 'opened.')
    if action == PROJECT_REVIEW_NAV:
        return 'Project Reviews ' + args['view'] + (' is open.' if outcome == 'committed' and confirmed else ' could not be confirmed.')
    if outcome == 'committed' and confirmed:
        if action in CATEGORY_ACTIONS:
            return action.rsplit('_', 1)[0].removeprefix('pa_').capitalize() + ' pane is ' + ('closed.' if action.endswith('_close') else 'open.')
        if action in PROJECT_REVIEW_ACTIONS:
            return 'Smedley Project Reviews is ' + ('closed.' if action.endswith('_close') else 'open.')
        if action in MAIL_LIST_ACTIONS:
            name = 'Email filters' if action.startswith('email_filters_') else 'The subscription list'
            return name + (' are ' if action.startswith('email_filters_') else ' is ') + ('closed.' if action.endswith('_close') else 'open.')
        if action in PAPERCLIP_ACTIONS:
            return 'Paperclip is closed.' if action == 'paperclip_close' else 'Paperclip is open.'
        if action in PERSONAL_ACTIONS:
            name = {'daily_brief': 'The saved Daily Brief', 'daily_planner': 'Daily Planner', 'planner_reviews': 'Daily Planner reviews'}[action.rsplit('_', 1)[0]]
            if action == 'planner_reviews_close':
                return 'The Daily Planner hosting the review list is closed.'
            return name + ' is ' + ('closed.' if action.endswith('_close') else 'open.')
        if action in PANE_CLOSE_ACTIONS:
            return {'workspace_close': 'The Workspace is closed.', 'resources_close': 'Resources is closed.',
                    'object_controls_close': 'Object controls are closed.', 'sentinel_close': 'SENTINEL is closed.',
                    'rag_close': 'RAG is closed.', 'galaxy_filter_close': 'The Galaxy filter is closed.'}[action]
        if action in SETTINGS_ACTIONS:
            panel = screen_detail(args)['panel']
            name = ('Settings ' + panel.capitalize()) if action == 'settings_open' else {'settings_close': 'Settings', 'model_selector_open': 'The model selector', 'model_selector_close': 'The model selector', 'model_effort_open': 'The model effort menu', 'model_effort_close': 'The model effort menu'}[action]
            return name + ' is ' + ('closed.' if action.endswith('_close') else 'open.')
        if action in MODULE_ACTIONS + SETTINGS_ACTIONS:
            module = action.rsplit('_', 1)[0]
            detail = screen_detail(args)  # Pure finite resolution; same panel identity as dispatch.
            panel = detail['panel']
            name = {'webui': WEBUI_NAMES.get(panel), 'phaseworks': PHASEWORKS_NAMES.get(panel, 'PhaseWorks'), 'uglys': 'Ugly’s References',
                    'luminous': 'Luminous', 'visual_ies': 'Visual IES',
                    'armory': 'Tool Armory',
                    'vision': {'overview': 'Vision overview', 'vision': 'Visual Capture', 'focus': 'Vision Focus',
                               'gestures': 'Vision Gestures', 'guidance': 'Screen Guidance', 'control': 'Machine Control',
                               'camera': 'Camera settings', 'presentation': 'Presentation settings',
                               'surface': 'The Vision panel'}.get(panel),
                    'rea': 'The REA ' + panel + ' pane'}[module]
            plural = module == 'vision' and panel in ('camera', 'presentation')
            return name + (' are ' if plural else ' is ') + ('closed.' if action.endswith('_close') else 'open.')
        if action == 'audio_close':
            return 'Audio is closed.'
        if action == 'audio_open':
            return 'The Audio pane is open.'
        if action in ('audio_youtube', 'audio_podcast') and _words(query):
            from api import pa_audio_agent
            try:
                found = pa_audio_agent.resolve_youtube(query) if action == 'audio_youtube' else pa_audio_agent.resolve_podcast(query)
            except Exception:
                found = {}
            if action == 'audio_youtube':
                return ((found['channel'].split('|')[0].strip() + "'s latest, " + found['title'] + ', is loaded in the Audio pane. ')
                        if found.get('ok') else 'That video is loaded in the Audio pane. ') + "Press play when you're ready."
            return ((found['name'] + ' is open in the Library. ') if found.get('ok') else 'That show is open in the Library. ') + 'Press play on the episode you want.'
        if action == 'audio_youtube':
            return 'YouTube is open on your subscriptions.'
        if action == 'audio_podcast':
            return 'The Library is open.'
        if action == 'phone_close' and _words(query):
            closed = _LOOKED.pop(str(args.get('operation_id')), None) or {}
            return (str(closed.get('closed') or '') or 'That app') + ' is closed on your phone.'
        if action == 'phone_close':
            return 'The phone is put away.'
        if action == 'phone_app':
            return said[0].upper() + said[1:] + ' is open on your phone.'
        if action in PHONE_USE_ACTIONS:
            from api import pa_phone_look
            return pa_phone_look.reply(action, query, _LOOKED.pop(str(args.get('operation_id')), None))
        return 'Your phone is on screen.'
    if outcome in ('rejected', 'failed'):
        fixed = {
            'settings_section_unknown': 'Choose Conversation, Appearance, Preferences, Providers, Plugins, Extensions, System or Help.',
            'vision_panel_not_found': "I don't recognize that Vision panel.",
            'vision_panel_ambiguous': 'That matches more than one Vision panel. Tell me which one.',
            'rea_panel_not_found': "I don't recognize that REA pane. Choose website, software or workspace.",
            'rea_panel_ambiguous': 'That matches more than one REA pane. Tell me which one.',
            'youtube_not_subscribed': "I don't see " + said + ' in your YouTube subscriptions. Give me a video link and I can load that.',
            'youtube_ambiguous': 'More than one of your subscriptions matches ' + said + '. Tell me which channel.',
            'podcast_not_found': "I don't find " + said + ' in the Library.',
            'podcast_ambiguous': 'More than one show in the Library matches ' + said + '. Tell me which one.',
            'audio_view_unknown': 'The Audio pane has receiver, speakers, shield, library and YouTube. Tell me which.',
            'audio_source_unavailable': "I couldn't read that list just now. Ask me again.",
            'phone_locked': 'The phone is locked. Unlock it and ask me again.',
            'phone_stopped': "You stopped me on the phone. Press Resume in the Phantom pane and I'll carry on.",
            'phone_not_connected': "The phone isn't connected. Plug it in, unlock it, and ask me again.",
            'phone_app_not_found': "I don't find an app called " + said + ' on the phone.',
            'phone_app_ambiguous': 'More than one app on the phone matches ' + said + '. Tell me which one.',
            'phone_no_app_to_close': "There's no app in front on the phone to close.",
            'phone_tap_locked': "Tapping on your phone is locked. You haven't unlocked that for me yet.",
            'phone_label_not_found': "I don't see " + said + ' on the phone screen. I can scroll and look for it.',
            'gui_request_receiver_unavailable': "The screen link wasn't ready for that. Ask me again.",
        }
        if action in MODULE_ACTIONS + PANE_CLOSE_ACTIONS + PAPERCLIP_ACTIONS + SETTINGS_ACTIONS + PERSONAL_ACTIONS + MAIL_LIST_ACTIONS + PROJECT_REVIEW_ACTIONS + CATEGORY_ACTIONS:
            verb = 'close' if action.endswith('_close') else 'open'
            return fixed.get(str(reason or ''), "I couldn't " + verb + ' that pane just now.')
        return fixed.get(str(reason or ''), "I couldn't open that just now. Finish or close what's active on screen, then ask again.")
    if action in MODULE_ACTIONS + PANE_CLOSE_ACTIONS + PAPERCLIP_ACTIONS + SETTINGS_ACTIONS + PERSONAL_ACTIONS + MAIL_LIST_ACTIONS + PROJECT_REVIEW_ACTIONS + CATEGORY_ACTIONS:
        return "I couldn't confirm whether that pane " + ('closed.' if action.endswith('_close') else 'opened.')
    return "I couldn't confirm that opened. Nothing else was changed."


class GuiCommands(BrowserCommands):
    def ack(self,receiver,command_id,ok,view=None):
        if type(ok)is not bool:return False
        from copy import deepcopy
        with self._condition:
            self._prune()
            row=self._pending.get(receiver)
            if not row or row['id']!=command_id:return False
            if row['command']['action'] == PROJECT_REVIEW_NAV:
                if not row['started'] or row['reply'] is not None:return False
                if ok:
                    expected = {'schema':'biggy.project-reviews.view.v1', **row['command']['detail'], 'session_id':receiver.sid, 'generation':receiver.generation, 'request_id':row['command']['request_id'], 'client_id':receiver.client_id}
                    if view != expected:return False
                elif view is not None:return False
                row['reply']=ok;row['view']=deepcopy(view);self._condition.notify_all();return True
            if row['command']['action'] in ('synology_find','synology_login'):
                if not row['started'] or row['reply'] is not None:return False
                if ok:
                    try:
                        from api.synology_action import validate_receipt
                        validate_receipt(view,row['command']['action'],command_id)
                    except (ValueError,TypeError,KeyError):return False
                elif view is not None:return False
                row['reply']=ok;row['view']=deepcopy(view);self._condition.notify_all();return True
            if row['command']['action'] not in PHASEWORKS_ACTIONS:
                if view is not None:return False
                return super().ack(receiver,command_id,ok)
            if not row['started'] or row['reply'] is not None:return False
            if ok:
                try:validate_phaseworks_receipt(view,row['command'],receiver)
                except (ValueError,TypeError,KeyError,OverflowError):return False
            elif view is not None:return False
            row['reply']=ok;row['view']=deepcopy(view);self._condition.notify_all();return True
    def selected_current(self,receiver,command_id):
        from copy import deepcopy
        with self._condition:
            row=self._pending.get(receiver)
            if not row or row['id']!=command_id:return False
            descriptor=deepcopy(row['command'].get('selection'))
        if descriptor is None:return True
        from api.models import get_session
        from api.biggy_gui_selection import still_current,resolve_biggy_session
        try:return still_current(resolve_biggy_session(receiver.sid),descriptor)
        except (KeyError,ValueError,OSError):return False
    def execute(self,receiver,request_id,command,**kwargs):
        # A command issued inside pedal_scope is marked so the page can accept
        # a request it did not send itself. All browser safety checks remain.
        if _VOICE.get():command={**command,'origin':'voice'}
        return super().execute(receiver,request_id,command,**kwargs)

COMMANDS = (
    GuiCommands()
)  # Separate receiver/queue authority; never OLYMPUS's singleton.


def legacy_action_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "action": {"enum": list(ACTIONS + SCREEN_ACTIONS)},
            "operation_id": {"type": "string", "format": "uuid"},
            "query": {"type": "string", "maxLength": 120},
        },
        "required": ["action", "operation_id"],
    }


# Finite pane contract. No selectors, URLs, raw reducer events or formula engine.
PW_FIELDS = {'power': ('volts','amps','va','watts','hp','pf','eff'),
             'dc': ('vdc','idc','ohms'),
             'wire': ('amps','volts','length','vd','ambient','conductors','parallel'),
             'motor': ('motor','volts','amps')}
PW_SOLVE = {'power': PW_FIELDS['power'], 'dc': PW_FIELDS['dc'],
            'wire': ('amps','volts','length','vd'), 'motor': ('volts','amps')}
PW_UNITS = {'volts':['V'],'amps':['A'],'va':['VA'],'watts':['W'],'hp':['hp'],
            'pf':['%'],'eff':['%'],'vdc':['V DC'],'idc':['A DC'],'ohms':['Ω'],
            'length':['ft','m'],'vd':['%'],'ambient':['°C','°F'],
            'conductors':['wires'],'parallel':['sets'],'motor':['hp']}
PW_SETTINGS = {'phase':[1,3], 'material':['Cu','Al'], 'temperature':[60,75,90],
 'edition':[1996,1999,2002,2005,2008,2011,2014,2017,2020,2023],
 'lengthUnit':['ft','m'], 'temperatureUnit':['C','F'],
 'motorType':['induction','synchronous','dc'], 'freeAir':[False,True]}
PW_DECIMAL = r'^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?$'

def decimal_number(value):
    if not isinstance(value,str) or len(value)>128 or not re.fullmatch(PW_DECIMAL,value):raise ValueError('phaseworks_decimal_invalid')
    number=float(value)
    if not math.isfinite(number) or abs(number)>1e100 or (number==0 and any(c in '123456789' for c in value.lower().split('e')[0])):raise ValueError('phaseworks_decimal_range')
    return number

PW_REVISION = r'^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}:[0-9]{1,12}$'

def use_request_schema():
    def obj(props,required):return {'type':'object','additionalProperties':False,'properties':props,'required':required}
    settings=obj({k:{'type':'boolean','enum':v}if k=='freeAir'else{'type':'integer'if type(v[0])is int else'string','enum':v}for k,v in PW_SETTINGS.items()},[])
    choices=[obj({'settings':settings},['settings'])]
    for category,fields in PW_FIELDS.items():
        items=[obj({'field':{'const':f},'value':{'type':'string','pattern':PW_DECIMAL,'maxLength':128},'unit':{'enum':PW_UNITS[f]}},['field','value','unit'])for f in fields]
        choices.append(obj({'category':{'const':category},'inputs':{'type':'array','minItems':1,'maxItems':len(fields),'items':{'oneOf':items}},'settings':settings,'field':{'enum':list(PW_SOLVE[category])}},['category']))
        choices[-1]['anyOf']=[{'required':[k]}for k in ('inputs','settings','field')]
    return {'oneOf':choices}

def phaseworks_schemas():
    def obj(props,required):return {'type':'object','additionalProperties':False,'properties':props,'required':required}
    op={'type':'string','format':'uuid'};revision={'type':'string','pattern':PW_REVISION,'maxLength':49}
    variants=[obj({'action':{'const':'phaseworks_read'},'operation_id':op,'use_request':use_request_schema()},['action','operation_id'])]
    for category,fields in PW_FIELDS.items():
        base={'operation_id':op,'category':{'const':category},'expected_revision':revision}
        items=[obj({'field':{'const':f},'value':{'type':'string','pattern':PW_DECIMAL,'maxLength':128},'unit':{'enum':PW_UNITS[f]}},['field','value','unit'])for f in fields]
        variants.append(obj({**base,'action':{'const':'phaseworks_set_inputs'},'inputs':{'type':'array','minItems':1,'maxItems':len(fields),'items':{'oneOf':items}}},['action','operation_id','category','expected_revision','inputs']))
        variants.append(obj({**base,'action':{'const':'phaseworks_calculate'},'field':{'enum':list(PW_SOLVE[category])}},['action','operation_id','category','expected_revision','field']))
    variants.append(obj({'action':{'const':'phaseworks_set_settings'},'operation_id':op,'expected_revision':revision,
      'settings':obj({k:{'type':'boolean','enum':v} if k=='freeAir' else {'type':'integer' if type(v[0])is int else 'string','enum':v}for k,v in PW_SETTINGS.items()},[])},['action','operation_id','expected_revision','settings']))
    return variants

def project_reviews_schemas():
    base = {'action': {'const': PROJECT_REVIEW_NAV}, 'operation_id': {'type': 'string', 'format': 'uuid'}}
    return [
        {'type': 'object', 'additionalProperties': False, 'properties': {**base, 'view': {'enum': ['list', 'system']}}, 'required': ['action', 'operation_id', 'view']},
        {'type': 'object', 'additionalProperties': False, 'properties': {**base, 'view': {'enum': ['project', 'context', 'memory']}, 'project': {'type': 'string', 'minLength': 1, 'maxLength': 300}}, 'required': ['action', 'operation_id', 'view', 'project']},
    ]

def action_schema():
    legacy=legacy_action_schema()
    legacy['properties']['action']['enum']=[a for a in legacy['properties']['action']['enum']if a not in PHASEWORKS_ACTIONS + (PROJECT_REVIEW_NAV,)]
    return {'oneOf':[legacy]+project_reviews_schemas()+phaseworks_schemas()}

def validate_phaseworks(args):
    from api.shared_backend_contract import validate_schema
    validate_schema(args,{'oneOf':phaseworks_schemas()})
    if len(json.dumps(args,allow_nan=False).encode())>4096:raise ValueError('phaseworks_arguments_too_large')
    if args['action']=='phaseworks_read' and 'use_request'in args:
        use=args['use_request'];revision='00000000-0000-4000-8000-000000000000:0'
        if 'inputs'in use:validate_phaseworks({'action':'phaseworks_set_inputs','operation_id':args['operation_id'],'category':use['category'],'expected_revision':revision,'inputs':use['inputs']})
        if 'settings'in use:validate_phaseworks({'action':'phaseworks_set_settings','operation_id':args['operation_id'],'expected_revision':revision,'settings':use['settings']})
    if args['action']=='phaseworks_set_inputs':
        for item in args['inputs']:
            key,value=item['field'],decimal_number(item['value'])
            if key=='ambient':
                lo,hi=(-148,482)if item['unit']=='°F'else(-100,250)
                if not lo<=value<=hi:raise ValueError('phaseworks_temperature_range')
            elif value<0 or key in ('volts','vdc','ohms','length','parallel','conductors','vd','motor','pf','eff')and value<=0:raise ValueError('phaseworks_positive_input_required')
            if key in ('pf','eff')and value>100:raise ValueError('phaseworks_percentage_range')
            if key in ('parallel','conductors')and (int(value)!=value or value>10000):raise ValueError('phaseworks_count_range')
        fields=[i['field']for i in args['inputs']]
        if len(fields)!=len(set(fields)):raise ValueError('phaseworks_duplicate_field')
    if args['action']=='phaseworks_set_settings' and not args['settings']:raise ValueError('phaseworks_empty_settings')
    return json.loads(json.dumps(args,allow_nan=False))

def validate_phaseworks_receipt(receipt, command, receiver):
    from api.shared_backend_contract import validate_schema
    def obj(props,required=None):return {'type':'object','additionalProperties':False,'properties':props,'required':list(props)if required is None else required}
    text=lambda n:{'type':'string','maxLength':n}
    num={'type':'string','pattern':PW_DECIMAL,'maxLength':128}
    revision={'type':'string','pattern':PW_REVISION,'maxLength':49}
    display=obj({'value':num,'label':text(100),'unit':text(20),'origin':{'enum':['entered','calculated']},'text':text(100),'detail':text(1000)})
    reg=obj({'value':num,'origin':{'enum':['entered','calculated']},'unit':text(20),'sequence':{'type':'integer','minimum':0,'maximum':1e12}})
    props={'schema':{'const':'phaseworks.receipt.v1'},'action':{'enum':list(PHASEWORKS_ACTIONS)},'operation_id':{'type':'string','format':'uuid'},
      'session_id':text(160),'generation':text(160),'request_id':text(160),'client_id':text(160),
      'before_revision':revision,'revision':revision,'category':{'enum':list(PW_FIELDS)+['conduit','ground']},
      'status':{'enum':['fresh','stale','partial','failed']},'error':text(500),'display':display,
      'registers':obj({k:reg for k in list(PW_UNITS)+['wire','ocpd']},[]),
      'settings':obj({k:{'type':'boolean','enum':v}if k=='freeAir'else{'type':'integer'if type(v[0])is int else'string','enum':v}for k,v in PW_SETTINGS.items()}),
      'assumptions':obj({'ambient':num,'vd':num,'parallel':num,'conductors':num}),
      'selection':obj({'wire_gauge':{'type':['string','null'],'maxLength':10},'gauge_origin':{'enum':['entered','calculated',None]},'conduit_type':{'type':'integer','minimum':0,'maximum':12}}),
      'reference':obj({'engine_version':{'const':1},'engine_sha256':{'const':'21468030818df3890b687cc69016e876b40651d3ea0f786050d35da22279efed'},'electrical_sha256':{'const':'1ad60255d240c5f3c171396c9287774b0f5a4a325852e6e47799150480ea16a6'},'dataset_sha256':{'type':['string','null'],'pattern':'^[a-f0-9]{64}$','maxLength':64}}),
      'notices':{'type':'array','maxItems':4,'items':text(200)}}
    if not isinstance(receipt,dict)or len(json.dumps(receipt,allow_nan=False).encode())>16384:raise ValueError('phaseworks_receipt_size')
    validate_schema(receipt,obj(props))
    for quantity in [receipt['display']['value'],*[r['value']for r in receipt['registers'].values()],*receipt['assumptions'].values()]:decimal_number(quantity)
    for field,register in receipt['registers'].items():
        expected_unit={'wire':'','ocpd':'A'}.get(field,(PW_UNITS.get(field)or[''])[0])
        if register['unit']!=expected_unit:raise ValueError('phaseworks_register_unit')
    args=command['detail']
    if receipt['action']!=command['action']or receipt['operation_id']!=args['operation_id']:raise ValueError('phaseworks_operation_mismatch')
    if any(receipt[k]!=v for k,v in {'session_id':receiver.sid,'generation':receiver.generation,'client_id':receiver.client_id,'request_id':command['request_id']}.items()):raise ValueError('phaseworks_page_mismatch')
    before,after=receipt['before_revision'],receipt['revision']
    bp,bn=before.rsplit(':',1);ap,an=after.rsplit(':',1)
    if bp!=ap or int(an)not in (int(bn),int(bn)+1):raise ValueError('phaseworks_revision_mismatch')
    if args['action']=='phaseworks_read':
        if before!=after:raise ValueError('phaseworks_read_changed')
    else:
        if before!=args['expected_revision']or int(an)!=int(bn)+1:raise ValueError('phaseworks_expected_revision_mismatch')
        if args.get('category')!=None and receipt['category']!=args['category']:raise ValueError('phaseworks_category_mismatch')
    if receipt['status']=='fresh':
        if receipt['error']or receipt['display']['origin']!='calculated':raise ValueError('phaseworks_false_fresh')
        field=args.get('field')
        if field:
            r=receipt['registers'].get(field)
            if not r or r['origin']!='calculated':raise ValueError('phaseworks_result_missing')
            if receipt['display']['unit']not in PW_UNITS[field]:raise ValueError('phaseworks_result_unit')
        if args['action']not in ('phaseworks_read','phaseworks_calculate'):raise ValueError('phaseworks_false_fresh')
    if receipt['status']=='failed' and not receipt['error']:raise ValueError('phaseworks_failure_missing')
    # Cross-field consistency: the exact requested result must be the displayed result.
    def same_number(left,right):return math.isclose(decimal_number(left) if isinstance(left,str)else left,decimal_number(right) if isinstance(right,str)else right,rel_tol=1e-15,abs_tol=0)
    if receipt['status']=='fresh':
        d=receipt['display']
        labels={'volts':'Voltage','amps':'Current','va':'Apparent power','watts':'Real power','hp':'Theoretical horsepower','pf':'Power factor','eff':'Efficiency','vdc':'DC voltage','idc':'DC current','ohms':'Resistance','length':'One-way length','vd':'Voltage drop limit'}
        field=args.get('field')or next((k for k,v in labels.items()if v==d['label']),None)
        r=receipt['registers'].get(field)
        if field not in labels or d['label']!=labels[field]or not r or r['origin']!='calculated':raise ValueError('phaseworks_display_identity')
        unit=receipt['settings']['lengthUnit']if field=='length'else PW_UNITS[field][0]
        value=decimal_number(r['value'])*.3048 if field=='length'and unit=='m'else decimal_number(r['value'])
        if d['unit']!=unit or decimal_number(d['value'])!=value:raise ValueError('phaseworks_display_value')
        if not re.fullmatch(r'[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]*)?(?:e[+-]?[0-9]+)?',d['text'],re.I):raise ValueError('phaseworks_display_text')
        shown=float(d['text'].replace(',',''));actual=decimal_number(d['value']);exponential=actual!=0 and (abs(actual)>=1e12 or abs(actual)<1e-6)
        representation=max(math.ulp(actual),math.ulp(shown)) if math.isfinite(shown) else 0
        if actual==0 and shown!=0 or not math.isclose(shown,actual,rel_tol=5e-9 if exponential else 0,abs_tol=representation+(0 if exponential else 5e-9)):raise ValueError('phaseworks_display_text_value')
        if r['unit']!=PW_UNITS[field][0]:raise ValueError('phaseworks_register_unit')
    if args['action']=='phaseworks_set_inputs':
        if receipt['status']!='partial' or receipt['error']:raise ValueError('phaseworks_inputs_not_confirmed')
        for item in args['inputs']:
            key=item['field'];r=receipt['registers'].get(key)
            unit=receipt['settings']['lengthUnit']if key=='length'else'°'+receipt['settings']['temperatureUnit']if key=='ambient'else PW_UNITS[key][0]
            number=decimal_number(item['value'])
            value=number/.3048 if key=='length'and unit=='m'else(number-32)*5/9 if key=='ambient'and unit=='°F'else number
            if item['unit']!=unit or not r or r['origin']!='entered' or not same_number(value,r['value'])or r['unit']!=PW_UNITS[key][0]:raise ValueError('phaseworks_input_readback_mismatch')
    if args['action']=='phaseworks_set_settings':
        if receipt['status']=='fresh' or receipt['error'] or any(receipt['settings'][k]!=v for k,v in args['settings'].items()):raise ValueError('phaseworks_settings_readback_mismatch')
        if 'edition'in args['settings']and 'Edition changed; conduit selection was reset.'not in receipt['notices']:raise ValueError('phaseworks_edition_notice_missing')
    return receipt

def phaseworks_reply(args,outcome,confirmed,result):
    receipt=result.get('view')if isinstance(result,dict)else None
    if not confirmed or outcome!='committed' or not isinstance(receipt,dict):return 'I could not confirm the PhaseWorks result on the active page.'
    if not all(k in receipt for k in ('status','display','notices','error')) or not isinstance(receipt.get('display'),dict):return 'The PhaseWorks result was incomplete.'
    if receipt.get('schema')!='phaseworks.receipt.v1' or receipt.get('operation_id')!=args.get('operation_id'):return 'The PhaseWorks receipt did not match this operation.'
    if receipt['status']=='failed':return 'PhaseWorks could not calculate: '+receipt['error']
    if args['action']=='phaseworks_calculate' or args['action']=='phaseworks_read':
        if receipt['status']!='fresh':return 'PhaseWorks has no fresh calculation result. Its current inputs and assumptions are in the receipt.'
        d=receipt['display'];return 'PhaseWorks shows '+d['label']+': '+(d['text']or str(d['value']))+' '+d['unit']+'.'
    return ('The PhaseWorks inputs are entered.'if args['action']=='phaseworks_set_inputs'else'The PhaseWorks settings are updated.')+' Solve again for a fresh result.'+(' Edition changed; conduit selection was reset.'if 'Edition changed; conduit selection was reset.'in receipt['notices']else'')

def validate_owner_action(arguments, objective):
    # Structure and authority only. The model's structured choice is the intent;
    # the owner's wording is never re-checked against a phrase list here.
    from api.shared_backend_contract import validate_schema

    validate_schema(arguments, action_schema())
    if arguments['action'] in PHASEWORKS_ACTIONS:
        return validate_phaseworks(arguments)
    if arguments['action'] in REOLINK_ACTIONS and arguments.get('query') not in ('camera-driveway','camera-back-yard')+(('all',) if arguments['action']=='reolink_find' else ()):
        raise ValueError('private_camera_fixed_target_required')
    if 'query' in arguments and arguments['action'] not in QUERY_ACTIONS:
        raise ValueError('gui_query_not_applicable')
    if arguments['action'] == 'phone_app' and not _words(arguments.get('query')):
        raise ValueError('gui_app_name_required')
    if arguments['action'] in ('phone_find', 'phone_tap') and not _words(arguments.get('query')):
        raise ValueError('gui_phone_target_required')
    return dict(arguments)


def exact_phrase(action, text):
    """True when the whole text is one finite pane phrase. Speed shortcut only
    (gui_fast_path); never a gate on a governed model decision."""
    text = str(text or "").strip()
    if action not in ACTIONS or re.search(
        r"\b(?:don't|do not|never|not|hypothetically|suppose|imagine)\b", text, re.I
    ):
        return False
    arguments = {"action": action}
    targets = {
        'workspace_open':r'(?:Biggy )?Workspace',
        'resources_open':r'(?:Smedley )?Resources',
        'object_controls_open':r'(?:animated )?object controls',
        'workspace_notes':r'(?:Workspace )?Notes(?: pane| panel)?',
        'galaxy_filter_open':r'(?:the )?Galaxy filter',
        'galaxy_focus_selected_document':r'selected document in Galaxy',
        'workspace_comms':r'(?:Workspace )?(?:Comms|Communications)',
        'workspace_content':r'(?:Workspace )?Content(?: Toolbox| tools)?',
        'workspace_workshop':r'(?:Workspace )?(?:3D )?Workshop',
        'workspace_library':r'(?:Workspace |Engineering )?Library(?: search)?',
        'workspace_whiteboard':r'(?:Workspace )?Whiteboard',
        'sentinel_open':r'SENTINEL(?: Property)?',
        'rag_open':r'(?:Biggy )?RAG',
    }
    # Polite imperative/question forms remain exact single-action requests.
    # Finite owner grammar: optional address, polite lead, a fixed verb list, article, target, polite tail.
    prefix=r'(?:(?:hey |ok |okay )?biggy[,:]? )?(?:(?:please|can you|could you|would you) )?(?:please )?'
    verbs=r'(?:open(?: up)?|show(?: me)?|go to|pull up|bring up|take me to|launch|display) (?:the |my )?'
    tail=r'(?: (?:please|for me|now))?[.!?]?'
    pattern=prefix+(r'(?:focus|select) (?:the )?' if arguments['action']=='galaxy_focus_selected_document' else verbs)+targets[arguments['action']]+tail
    return re.fullmatch(pattern,text,re.I) is not None


_PHASEWORKS_CHILD = ContextVar('phaseworks_child_transport',default=None)
@contextmanager
def phaseworks_child_scope(intent,*,state_dir=None):
    if _PHASEWORKS_CHILD.get() is not None:raise ValueError('phaseworks_nested_child_scope')
    from api.phaseworks_continuation import verify_reservation
    verify_reservation(intent,state_dir=state_dir)
    token=_PHASEWORKS_CHILD.set((intent,state_dir))
    try:yield
    finally:_PHASEWORKS_CHILD.reset(token)

_SCOPE = ContextVar("gui_request_scope", default=None)


_VOICE = ContextVar("gui_voice_scope", default=False)


@contextmanager
def pedal_scope(session_id, request_id):
    """Bind an authenticated Voice turn to the one live, visible page on its
    session. No live page or more than one: no ticket, and dispatch refuses."""
    receiver = COMMANDS.ticket(session_id) if isinstance(request_id, str) and KEY.fullmatch(request_id) else None
    token = _SCOPE.set((receiver.generation, receiver.client_id, request_id) if receiver else None)
    voice = _VOICE.set(True)
    try:
        yield receiver
    finally:
        _VOICE.reset(voice)
        _SCOPE.reset(token)


@contextmanager
def request_scope(handler, path):
    # Native ingress already authenticated by server; additionally require browser
    # provenance/CSRF here. Headers alone never enroll a receiver.
    values = tuple(
        handler.headers.get(k, "")
        for k in ("X-Biggy-Gui-Generation", "X-Biggy-Gui-Client", "X-Biggy-Gui-Request")
    )
    valid = (
        path in {"/api/chat/start", "/api/chat"}
        and _biggy_browser_allowed(handler)
        and GENERATION.fullmatch(values[0])
        and KEY.fullmatch(values[1])
        and KEY.fullmatch(values[2])
    )
    token = _SCOPE.set(values if valid else None)
    try:
        yield
    finally:
        _SCOPE.reset(token)


def request_ticket(session_id):
    values = _SCOPE.get()
    if not values:
        return None
    generation, client, request = values
    receiver = COMMANDS.ticket(session_id, generation=generation, client_id=client)
    return (receiver, request) if receiver else None


def dispatch(call, *, ticket, session_id, request_id, objective, admission=None):
    from api.shared_backend_contract import validate_call

    call = validate_call(call)
    if call["tool"] != "pa_gui_control":
        raise ValueError("gui_tool_required")
    args = validate_owner_action(call["arguments"], objective)
    child=_PHASEWORKS_CHILD.get()
    workflow_request_id=request_id
    if child is not None:
        intent,state_dir=child
        from api.phaseworks_continuation import verify_reservation
        verify_reservation(intent,state_dir=state_dir)
        if request_id!=intent['request_id'] or call!=intent['expected_call'] or not ticket or ticket[1]!=intent['page']['request_id']:
            raise ValueError('phaseworks_child_transport_mismatch')
        receiver=ticket[0]
        if any(getattr(receiver,key)!=intent['page'][name]for key,name in [('sid','session_id'),('generation','generation'),('client_id','client_id')]):raise ValueError('phaseworks_child_page_mismatch')
        request_id=intent['page']['request_id']
    if not ticket or ticket[1] != request_id:
        return {"state": "rejected", "reason": "gui_request_receiver_unavailable"}
    receiver = ticket[0]
    live = COMMANDS.ticket(
        session_id, generation=receiver.generation, client_id=receiver.client_id
    )
    if receiver.sid != session_id or live != receiver:
        return {"state": "rejected", "reason": "gui_receiver_expired_or_changed"}
    command={"action":args["action"],"request_id":request_id}
    if args['action'] in SCREEN_ACTIONS:
        # Decide what to show before anything reaches the page; a name that cannot be resolved is refused here.
        try:command['detail']=screen_detail(args)
        except ScreenRefused as refused:
            return {'state':'rejected','reason':str(refused)}
        result=COMMANDS.execute(receiver,request_id,command)
        if child is not None:result['workflow_request_id']=workflow_request_id
        return result
    if args['action']=='galaxy_focus_selected_document':
        from api.models import get_session
        from api.biggy_gui_selection import admitted_descriptor,still_current,resolve_biggy_session
        try:
            session=resolve_biggy_session(session_id)
            descriptor=admitted_descriptor(admission or {},session)
        except (ValueError,OSError,KeyError):
            return {'state':'rejected','reason':'gui_document_selection_unavailable_or_changed'}
        command['selection']=descriptor
        result=COMMANDS.execute(receiver,request_id,command,
            cancelled=lambda:capture_changed(session,descriptor))
        if not still_current(session,descriptor):result['state']='outcome_unknown'
        result['selection']=descriptor
        return result
    return COMMANDS.execute(receiver,request_id,command)


def capture_changed(session,descriptor):
    # Cheap request-loop selection check; byte/tree freshness is rechecked at
    # confirm, successful ack, and after terminal receipt.
    from api.core_document_source import capture_document_selection
    try:return capture_document_selection(session)['selection_hash']!=descriptor['selection_hash']
    except (ValueError,TypeError):return True


def browser_http(handler, body, *, respond):
    from api.models import get_session

    if not _biggy_browser_allowed(handler):
        return respond(
            handler,
            {"error": "Authenticated same-origin Biggy GUI required"},
            status=403,
        )
    if not isinstance(body, dict):
        return respond(handler, {"error": "Invalid GUI receipt"}, status=400)
    sid, generation, verb, client = (
        body.get(k) for k in ("session_id", "generation", "verb", "client_id")
    )
    required = {"session_id", "generation", "verb", "client_id"}
    if verb in {"confirm", "ack"}:
        required.add("command_id")
    if verb == "ack":
        required.add("ok")
        if "view" in body:required.add("view")
    if (
        set(body) != required
        or not isinstance(sid, str)
        or not KEY.fullmatch(sid)
        or not isinstance(generation, str)
        or not GENERATION.fullmatch(generation)
        or not isinstance(client, str)
        or not KEY.fullmatch(client)
        or verb not in {"poll", "revoke", "confirm", "ack"}
    ):
        return respond(handler, {"error": "Invalid GUI receipt"}, status=400)
    receiver = Receiver(sid, generation, client)
    try:
        session = get_session(sid)
    except KeyError:
        return respond(handler, {"error": "Session unavailable"}, status=404)
    if session.profile != "biggy" or getattr(session, "read_only", False):
        return respond(
            handler, {"error": "Writable Biggy session required"}, status=403
        )
    if verb == "poll":
        return respond(handler, COMMANDS.poll(receiver))
    if verb == "revoke":
        COMMANDS.revoke(receiver)
        return respond(handler, {"ok": True})
    if (
        not isinstance(body["command_id"], str)
        or not COMMAND.fullmatch(body["command_id"])
        or verb == "ack"
        and type(body["ok"]) is not bool
    ):
        return respond(handler, {"error": "Invalid GUI receipt"}, status=400)
    if (verb=='confirm' or verb=='ack' and body['ok']) and not COMMANDS.selected_current(receiver,body['command_id']):
        return respond(handler,{'ok':False,'reason':'gui_selected_source_changed'},status=409)
    result = (
        COMMANDS.confirm(receiver, body["command_id"])
        if verb == "confirm"
        else {"ok": COMMANDS.ack(receiver, body["command_id"], body["ok"], body.get("view"))}
    )
    return respond(handler, result, status=200 if result["ok"] else 409)


def bind_synology_stream(target, session_id, text):
    """Carry only an authenticated exact GUI request into its NAS chat worker."""
    from api.synology_action import domain
    values=_SCOPE.get()
    ticket=request_ticket(session_id) if domain(text) else None
    if not values or not ticket:return target
    def bound(*args,**kwargs):
        # The captured tuple never enrolls or selects a receiver; normal live-ticket resolution still applies.
        token=_SCOPE.set(values)
        try:return target(*args,**kwargs)
        finally:_SCOPE.reset(token)
    return bound

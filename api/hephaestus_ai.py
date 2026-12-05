"""HEPHAESTUS > ROSPIDER SOFTWARE pane: module dialog with the local model (owner 2026-12-05 15:48).

  POST /api/hephaestus/ai   {"module": "<node>", "params": [...], "messages": [{"role", "content"}, ...]}
                            -> {"ok": true, "reply": "...", "model": "..."}

Local only (C6): Strata through the Biggy model gateway on Smedley (127.0.0.1:8097, route td-heavy: TD Strata,
falling back to Prometheus Strata when TD is down; owner 15:55 "Local model will be Strata"). The model sees the
module's role and its current parameters and only advises: it cannot change anything. Changes are made by the operator
in the pane, through the robot supervisor's SW_SET (token, MANUAL, robot idle, logged).
"""
import json
import re
import urllib.error
import urllib.request

GATEWAY = 'http://127.0.0.1:8097'
ROUTE = 'td-heavy'
TIMEOUT = 180
MAX_PARAMS_CHARS = 12000

ROLES = {
    'hep_supervisor': 'Hephaestus supervisor: modes, command token, watchdogs, STOP, limits; the one command door. Safety layer: read-only from the GUI.',
    'hep_interlock': 'Hephaestus interlock: passes servo writes only while the supervisor permits motion; holds servos otherwise. Safety layer: read-only.',
    'ros_robot_controller': 'Hephaestus STM32 board driver (RRC link, 1 Mbaud /dev/rrc): bus servos, IMU, battery, keys, buzzer, LED, OLED, gamepad receiver.',
    'step_controller': 'Hiwonder hexapod gait generator: step period, step height, gait type, pose transforms.',
    'controller': 'Hiwonder motion controller (move_controller): cmd_vel to gait, body pose, built-in poses.',
    'arm_kinematics': 'Hiwonder 5-DOF arm inverse/forward kinematics (pulse <-> Cartesian).',
    'perform_actions': 'Hiwonder action routines (dances, twist) played from action files.',
    'servo_manager': 'Hiwonder servo manager: joint name to servo id mapping, limits.',
    'joint_control': 'Hiwonder joint control bridge.',
    'controller_manager': 'Hiwonder controller manager.',
    'lidar_controller': 'Hiwonder lidar app: avoid / follow / guard modes (attended, hold-to-run).',
    'self_balancing': 'Hiwonder IMU self-balancing app (attended, hold-to-run).',
    'hand_gesture': 'Hiwonder hand-gesture app (camera + MediaPipe).',
    'hand_trajectory': 'Hiwonder hand-trajectory app (camera + MediaPipe hand landmarker).',
    'rosbridge_websocket': 'rosbridge server the GUI talks through (allow-listed topics/services). Read-only.',
    'stm32_board': 'STM32 bus-servo settings (EEPROM): angle offsets, position limits, voltage and temperature limits, per servo 1-24. Shown read-only in this build.',
}

SYSTEM = """You are the HEPHAESTUS tuning assistant for Rick's Hiwonder ROSpider hexapod (Jetson Orin Nano, ROS 2 Humble,
18 leg servos + 6-DOF arm on Hiwonder bus servos driven by an STM32 board). You are talking with Rick, an experienced
controls engineer. You are looking at one software module and its live parameters.

Rules:
- You advise only. You cannot change anything. Rick changes a value himself in the pane (the supervisor applies it only
  with the command token, in MANUAL, with the robot idle, and logs it).
- Be specific: name the parameter, the current value, the value you suggest, units, and why. One change at a time.
- Say plainly when you are not sure what a parameter does, or when a node may only read it at start-up.
- Safety layer (hep_supervisor, hep_interlock) and the bridge are read-only; do not suggest bypassing them.
- Keep answers short. Plain text: no markdown headings, tables or bold."""


_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open     # loopback: never through a proxy


def _served_by():
    """Which Strata host the gateway is using for the route right now (TD, or Prometheus on fallback)."""
    try:
        with _open(f'{GATEWAY}/gateway/status', timeout=5) as r:
            st = json.load(r)
    except (OSError, ValueError):
        return None
    act = (st.get('active') or {}).get(ROUTE) or {}
    route = (st.get('routes') or {}).get(act.get('route') or ROUTE) or {}
    return route.get('label') or act.get('host')


def handle(handler, body, respond):
    if not isinstance(body, dict):
        return respond(handler, {'ok': False, 'error': 'bad request'}, status=400)
    module = str(body.get('module') or '')[:80]
    params = body.get('params') or []
    msgs = [m for m in (body.get('messages') or []) if isinstance(m, dict) and m.get('role') in ('user', 'assistant')][-12:]
    if not msgs or msgs[-1]['role'] != 'user':
        return respond(handler, {'ok': False, 'error': 'no question'}, status=400)
    ptxt = json.dumps(params)[:MAX_PARAMS_CHARS]
    context = f"Module: {module}\nRole: {ROLES.get(module, 'Hiwonder / ROS 2 node (role not documented here).')}\nParameters (live): {ptxt}"
    payload = {'model': ROUTE, 'temperature': 0.3, 'max_tokens': 1200, 'stream': False,
               'messages': [{'role': 'system', 'content': SYSTEM}, {'role': 'system', 'content': context}]
               + [{'role': m['role'], 'content': str(m.get('content', ''))[:4000]} for m in msgs]}
    req = urllib.request.Request(f'{GATEWAY}/v1/chat/completions', data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    try:
        with _open(req, timeout=TIMEOUT) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        return respond(handler, {'ok': False, 'error': f'model error {e.code}'}, status=502)
    except (OSError, ValueError) as e:
        return respond(handler, {'ok': False, 'error': f'Strata not answering (TD and Prometheus): {e}'}, status=504)
    text = ((out.get('choices') or [{}])[0].get('message') or {}).get('content') or ''
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()
    return respond(handler, {'ok': True, 'reply': text or '(no answer)', 'model': _served_by() or ROUTE})

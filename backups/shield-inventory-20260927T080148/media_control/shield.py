"""Paired Android TV remote; reconnect transport, never replay commands."""
import asyncio
import concurrent.futures
import json
import threading
from pathlib import Path

KEYS = {'up': 'DPAD_UP', 'down': 'DPAD_DOWN', 'left': 'DPAD_LEFT',
        'right': 'DPAD_RIGHT', 'select': 'DPAD_CENTER', 'back': 'BACK',
        'home': 'HOME', 'play': 'MEDIA_PLAY', 'pause': 'MEDIA_PAUSE',
        'stop': 'MEDIA_STOP', 'next': 'MEDIA_NEXT', 'previous': 'MEDIA_PREVIOUS',
        'play-pause': 'MEDIA_PLAY_PAUSE', 'rewind': 'MEDIA_REWIND',
        'fast-forward': 'MEDIA_FAST_FORWARD', 'menu': 'MENU', 'settings': 'SETTINGS',
        'wake': 'WAKEUP', 'sleep': 'SLEEP', 'volume-up': 'VOLUME_UP',
        'volume-down': 'VOLUME_DOWN', 'mute': 'VOLUME_MUTE', 'enter': 'ENTER', 'delete': 'DEL'}

# Owner-shown shortcuts, not an installed-app inventory. Package names are
# publisher Google Play identifiers; clients cannot supply arbitrary targets.
APPS = {
    'netflix': ('Netflix', 'com.netflix.ninja'),
    'youtube-tv': ('YouTube TV', 'com.google.android.youtube.tvunplugged'),
    'paramount': ('Paramount+', 'com.cbs.ott'),
    'pandora': ('Pandora', 'com.pandora.android.atv'),
    'youtube': ('YouTube', 'com.google.android.youtube.tv'),
    'hulu': ('Hulu', 'com.hulu.livingroom'),
    'play-store': ('Google Play', 'com.android.vending'),
    'downloader': ('Downloader', 'com.esaba.downloader'),
    'prime-video': ('Prime Video', 'com.amazon.amazonvideo.livingroom'),
}


# Documented deep links avoid the Play Store package-launch dependency.
APP_LINKS = {'youtube': 'https://www.youtube.com', 'netflix': 'netflix://',
             'prime-video': 'https://app.primevideo.com'}
DEVICE_NAMES = {'living-room': 'Living Room', 'bedroom': 'Master Bedroom'}


class Shields:
    def __init__(self, controller, config, factory=None):
        if factory is None:
            from androidtvremote2 import AndroidTVRemote
            factory = AndroidTVRemote
        self.device_id = config.get('id', 'living-room')
        if self.device_id not in DEVICE_NAMES:
            raise ValueError('Unsupported SHIELD device')
        self.name = DEVICE_NAMES[self.device_id]
        self.controller = controller
        self.config = config
        self.factory = factory
        self.remote = None
        self.connected = False
        self.state = 'Connecting'
        self.command_lock = threading.Lock()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True, name='shield-remote')
        self.thread.start()
        self.startup = asyncio.run_coroutine_threadsafe(self._connect(), self.loop)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _available(self, available):
        self.connected = available
        self.state = 'Connected' if available else 'Disconnected · reconnecting'

    async def _connect(self):
        delay = 2
        while True:
            try:
                if not all(Path(self.config[k]).is_file() for k in ('certfile', 'keyfile')):
                    self.state = 'Pairing required'
                    return
                self.remote = self.factory('Argus ' + self.name, self.config['certfile'],
                                           self.config['keyfile'], self.config['host'], enable_voice=False)
                self.remote.add_is_available_updated_callback(self._available)
                await asyncio.wait_for(self.remote.async_connect(), 10)
                info = self.remote.device_info or {}
                if info.get('manufacturer', '').upper() != 'NVIDIA' or 'SHIELD' not in info.get('model', '').upper():
                    self.remote.disconnect()
                    self.state = 'Unexpected device · controls disabled'
                    return
                self._available(True)
                self.remote.keep_reconnecting(lambda: self._pairing_required())
                return
            except Exception as exc:
                if self.remote:
                    self.remote.disconnect()
                self.connected = False
                if type(exc).__name__ == 'InvalidAuth':
                    self.state = 'Pairing required'
                    return
                self.state = 'Disconnected · reconnecting'
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    def _pairing_required(self):
        self.connected = False
        self.state = 'Pairing required'

    async def _snapshot(self):
        enabled = self.connected and self.controller.client.allow_writes and self.controller.journal is not None
        return {'devices': [
            {'id': self.device_id, 'name': self.name, 'connected': self.connected,
             'controls_enabled': bool(enabled), 'status': self.state,
             'is_on': self.remote.is_on if self.connected else None,
             'current_app': getattr(self.remote, 'current_app', None) if self.connected else None,
             'apps': [{'id': key, 'name': value[0], 'package': value[1]} for key, value in APPS.items()]},
            {'id': 'bedroom', 'name': 'Master Bedroom', 'connected': False,
             'controls_enabled': False, 'status': 'Not paired'}]}

    def snapshot(self):
        return self._call(self._snapshot())

    def _call(self, coroutine):
        future = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        try:
            return future.result(timeout=3)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise RuntimeError('SHIELD response timed out. Outcome unknown; do not retry automatically.') from None

    async def _send(self, action, value=None):
        if not self.connected:
            raise RuntimeError('SHIELD disconnected. No command sent.')
        if not self.controller.client.allow_writes or self.controller.journal is None:
            raise ValueError('SHIELD controls disabled')
        record = {'device_id': self.device_id, 'action': action, 'transport': 'android-tv-remote'}
        if action == 'launch':
            record['app_id'] = value
        # Never put typed text (which can contain private data) in the journal.
        self.controller._record({**record, 'outcome': 'pending'})
        try:
            if action == 'launch':
                self.remote.send_launch_app_command(APP_LINKS.get(value, APPS[value][1]))
            elif action == 'text':
                self.remote.send_text(value)
            else:
                self.remote.send_key_command(KEYS[action])
            # The protocol has no per-key acknowledgement. Allow the buffered write
            # to run; report sent, never physical execution or verified playback.
            await asyncio.sleep(0.15)
            if not self.connected:
                raise RuntimeError('SHIELD disconnected during command')
            self.controller._record({**record, 'outcome': 'sent'})
            return {'outcome': 'sent', 'action': action, 'retry': False}
        except Exception:
            self.controller._record({**record, 'outcome': 'unknown'})
            raise RuntimeError('SHIELD command outcome unknown. Check the screen before retrying.') from None

    def control(self, data):
        if not isinstance(data, dict) or data.get('device_id') != self.device_id:
            raise ValueError('Choose a paired SHIELD and a supported action')
        action = data.get('action')
        if not isinstance(action, str) or action not in {*KEYS, 'launch', 'text'}:
            raise ValueError('Choose a supported SHIELD action')
        value = data.get('app_id') if action == 'launch' else data.get('text')
        if action == 'launch' and (not isinstance(value, str) or value not in APPS):
            raise ValueError('Choose a supported SHIELD app')
        if action == 'text' and (not isinstance(value, str) or not 1 <= len(value) <= 500
                                 or any(ord(char) < 32 for char in value)):
            raise ValueError('Enter 1–500 characters without control characters')
        if not self.command_lock.acquire(blocking=False):
            raise RuntimeError('A SHIELD command is already in progress')
        try:
            return self._call(self._send(action, value))
        finally:
            self.command_lock.release()

    def close(self):
        async def shutdown():
            if self.remote:
                self.remote.disconnect()
            for task in asyncio.all_tasks():
                if task is not asyncio.current_task():
                    task.cancel()
        self._call(shutdown())
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=3)
        self.loop.close()


class ShieldFleet:
    def __init__(self, controller, configs, factory=None):
        ids = [config.get('id') for config in configs]
        if not configs or len(ids) != len(set(ids)) or any(device not in DEVICE_NAMES for device in ids):
            raise ValueError('SHIELD configuration requires unique known device IDs')
        self.devices = {config['id']: Shields(controller, config, factory) for config in configs}

    def snapshot(self):
        rows = {device: remote.snapshot()['devices'][0] for device, remote in self.devices.items()}
        return {'devices': [rows.get(device, {'id': device, 'name': name, 'connected': False,
                                             'controls_enabled': False, 'status': 'Not paired'})
                            for device, name in DEVICE_NAMES.items()]}

    def control(self, data):
        device = data.get('device_id') if isinstance(data, dict) else None
        if not isinstance(device, str) or device not in self.devices:
            raise ValueError('Choose a paired SHIELD')
        return self.devices[device].control(data)

    def close(self):
        for device in self.devices.values():
            device.close()


def configured_shields(controller, config_path):
    if not config_path:
        return None
    config = json.loads(Path(config_path).read_text())
    if 'devices' in config:
        return ShieldFleet(controller, config['devices'])
    return Shields(controller, config)

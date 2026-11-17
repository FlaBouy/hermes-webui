"""Bounded ADB access for owner-authorized SHIELD app inventory and launching."""
import asyncio
import os
import re
from pathlib import Path

PACKAGE = re.compile(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+')
COMPONENT = re.compile(r'([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)/([A-Za-z0-9_.$]+)')


def validated_apps(rows):
    if not isinstance(rows, list) or len(rows) > 300:
        raise ValueError('Invalid SHIELD app inventory')
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Invalid SHIELD app entry')
        ident, name, package, component = (row.get(k, '') for k in ('id', 'name', 'package', 'component'))
        if (not all(isinstance(v, str) for v in (ident, name, package, component))
                or not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}', ident)
                or not 1 <= len(name) <= 100 or ident in result
                or not PACKAGE.fullmatch(package)):
            raise ValueError('Invalid SHIELD app entry')
        if component and (not COMPONENT.fullmatch(component) or component.split('/')[0] != package):
            raise ValueError('Invalid SHIELD launch component')
        result[ident] = {'id': ident, 'name': name, 'package': package, 'component': component}
    return result


class ShieldApps:
    def __init__(self, binary, host):
        if host not in {'192.168.0.74', '192.168.0.100'} or not Path(binary).is_file():
            raise ValueError('SHIELD app access requires the configured local ADB and known device')
        self.binary = binary
        self.serial = host + ':5555'
        self.current_app = None
        self.connected = False

    async def run(self, *args):
        process = await asyncio.create_subprocess_exec(
            self.binary, '-s', self.serial, *args,
            env={**os.environ, 'ADB_LIBUSB': '1'},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), 2)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                process.kill()
            await process.communicate()
            raise
        if process.returncode or len(stdout) > 2 * 1024 * 1024:
            raise RuntimeError('SHIELD app connection unavailable')
        return stdout.decode('utf-8', errors='replace')

    async def monitor(self):
        while True:
            try:
                data = await self.run('shell', 'dumpsys', 'activity', 'activities')
                match = re.search(r'(?:topResumedActivity|mResumedActivity)[^\n]*?\bu\d+\s+([A-Za-z0-9_.]+)/', data)
                self.current_app = match.group(1) if match else None
                self.connected = True
            except (OSError, RuntimeError, asyncio.TimeoutError):
                self.current_app = None
                self.connected = False
            await asyncio.sleep(3)

    async def launch(self, app):
        component = app['component']
        if not self.connected or not COMPONENT.fullmatch(component):
            raise ValueError('This app needs an authorized SHIELD app connection')
        result = await self.run('shell', 'am', 'start', '-n', component)
        if re.search(r'(?im)^\s*(?:Error|Exception|SecurityException)', result):
            raise RuntimeError('SHIELD refused the app launch')

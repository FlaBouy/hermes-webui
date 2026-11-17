"""Reuse installed fleet_comms; no stream bootstrap, listener or credential changes."""
import asyncio

from .adapter import ID
from .catalog import status_recipient


class ExistingFleetTransport:
    def __init__(self, bus, client):
        self.bus, self.client = bus, client

    @classmethod
    async def connect(cls, config_path):
        # Optional runtime dependency already installed with FleetComms.
        # Configuration paths are explicit server inputs, never browser input.
        import nats
        from fleet_comms.bus import FleetBus
        from fleet_comms.client import FleetClient
        from fleet_comms.settings import load_settings
        settings = load_settings(str(config_path))
        async def quiet_error(error):
            pass
        nc = await nats.connect(settings.url, connect_timeout=5,
                                max_reconnect_attempts=0, allow_reconnect=False,
                                error_cb=quiet_error)
        bus = FleetBus(nc)
        return cls(bus, FleetClient(bus, settings.node))

    async def send_status(self, intent):
        if (intent.get('sender') != self.client.node or intent.get('action') != 'get_system_status'
                or status_recipient(intent.get('role')) != intent.get('recipient')
                or not isinstance(intent.get('correlation_id'),str) or not ID.fullmatch(intent['correlation_id'])
                or not isinstance(intent.get('message_id'),str) or not ID.fullmatch(intent['message_id'])):
            raise PermissionError('configured_identity_or_action_mismatch')
        from fleet_comms.model import LifecycleEvent, Task, TaskState, utc_now
        task = Task(intent['message_id'], intent['correlation_id'], intent['sender'],
                    intent['recipient'], 'get_system_status', utc_now(), True, {})
        await self.bus.publish_event(LifecycleEvent.create(task_id=task.task_id, sender=task.sender,
                                     recipient=task.recipient, state=TaskState.CREATED))
        await self.bus.publish_task(task)
        await self.bus.publish_event(LifecycleEvent.create(task_id=task.task_id, sender=task.sender,
                                     recipient=task.recipient, state=TaskState.QUEUED))

    async def trace(self, correlation_id):
        return await self.client.trace(correlation_id)

    async def ping(self):
        await self.bus.nc.flush(timeout=2)

    async def close(self):
        async with asyncio.timeout(5):
            await self.bus.close()

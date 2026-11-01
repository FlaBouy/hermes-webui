"""Pure fixture model for foreground capture; not Android recorder code."""
from dataclasses import dataclass
import uuid


@dataclass
class Capture:
    generation: int = 0
    state: str = "idle"
    request_id: str | None = None
    playback_active: bool = False

    def press(self, *, foreground, permission, phone_available):
        if self.state != "idle" or not (foreground and permission and phone_available):
            return None
        self.generation += 1
        self.request_id = str(uuid.uuid4())
        self.playback_active = False
        self.state = "starting"
        return self.generation

    def recorder_started(self, generation):
        if generation == self.generation and self.state == "starting":
            self.state = "recording"
            return True
        return False

    def interrupt(self):
        # Call/pointer-cancel/background/permission-loss/error all invalidate
        # callbacks and discard a local capture. After submission use backend
        # cancellation/reconciliation rather than claiming a local undo.
        if self.state in {"starting", "recording", "awaiting_send"}:
            self.generation += 1
            self.state, self.request_id = "idle", None

    def finish(self, generation, duration_ms, *, limit_reached=False):
        if generation != self.generation or self.state != "recording":
            return None
        if type(duration_ms) is not int or not 250 <= duration_ms <= 30000:
            self.interrupt()
            return None
        if limit_reached or duration_ms == 30000:
            self.state = "awaiting_send"
            return None
        self.state = "submitting"
        return self.request_id

    def explicit_send(self):
        if self.state != "awaiting_send":
            return None
        self.state = "submitting"
        return self.request_id

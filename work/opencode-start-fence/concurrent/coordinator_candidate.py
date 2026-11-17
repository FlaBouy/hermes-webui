"""Staged server-only coordination; caller must enforce authenticated scope."""
class Coordinator:
    def __init__(self,fence,recovery):
        self.fence,self.recovery=fence,recovery

    def prepare(self, profile, session, request, digest):
        return self.fence.prepare(profile,session,request,digest)

    def admit(self, profile, session, request, digest, stream, workspace):
        # Consuming the durable admission first fails closed if the process
        # crashes before the existing native recovery reservation is made.
        self.fence.start(profile,session,request,digest,stream)
        if not self.recovery.reserve(profile,session,stream,workspace):
            raise RuntimeError('native_recovery_reservation_failed_hold')

    def finish(self, profile, session, request, stream, native_client):
        # Never accept a caller-supplied terminal boolean: native recovery checks
        # the parent, descendants, tools and terminal message before returning.
        if not self.recovery.finish(profile,stream,native_client,session_id=session):
            return False
        self.fence.settle(profile,request,stream,True)
        return True

    def cancel_prepared(self, profile, session, request, digest):
        self.fence.cancel_prepared(profile,session,request,digest)

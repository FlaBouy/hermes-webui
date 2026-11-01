"""Transport facts for the exact admitted watch turn. No capability/permission grant."""
from pathlib import Path
import sqlite3
from contextlib import closing

CONTEXT = '''This is a new watch push-to-talk conversation turn, not a continuation of a prior programming task. Answer the latest owner utterance on its own intent. A greeting, microphone check or conversational question needs a short direct answer, not filesystem/configuration searches. Do not resume earlier interrupted tasks unless the latest utterance explicitly requests that work. For actual new actions, retain all existing tool authorization and approval requirements. The watch receives your returned text and separately attempts local offline speech. Receiving or transcribing speech does not prove reply playback or that the owner heard it. Never claim audible watch output is operational from model knowledge alone. Describe only returned runtime evidence; do not confuse Browser Voice, phone relay, watch speech input and watch speaker output.'''

def for_stream(profile, session_id, stream_id, *, fence_path, ingress_path):
    if profile != 'biggy' or not all(isinstance(x,str) and x for x in (session_id,stream_id)):
        return None
    def open_ro(path):
        p=Path(path)
        if p.is_symlink() or not p.is_file():raise ValueError('unqualified context store')
        c=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)
        c.row_factory=sqlite3.Row
        return c
    try:
        with closing(open_ro(fence_path)) as f:
            rows=f.execute("SELECT request_id FROM reservations WHERE profile=? AND session_id=? AND stream_id=? AND state IN ('starting_guarded','started')",(profile,session_id,stream_id)).fetchall()
        if len(rows)!=1:return None
        rid=rows[0]['request_id']
        with closing(open_ro(ingress_path)) as c:
            rows=c.execute("SELECT b.profile,b.conversation,b.http_start_seen,b.chat_digest,r.state FROM watch_binding b JOIN requests r ON r.owner=b.owner AND r.rid=b.rid WHERE b.rid=? AND b.profile=? AND b.conversation=?",(rid,profile,session_id)).fetchall()
        if len(rows)!=1:return None
        row=rows[0]
        if row['http_start_seen']!=1 or not row['chat_digest'] or row['state'] not in ('dispatch_intent','uncertain'):
            return None
        return CONTEXT
    except (OSError,ValueError,sqlite3.Error):
        return None

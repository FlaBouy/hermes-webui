"""Bounded original-receipt maintenance only. No grant/model/audio/control code."""
ACTIVE=('accepted','dispatch_intent','uncertain','cancel_requested')
BINDING=('owner','rid','profile','epoch','audio_hash','chat_digest','peer','conversation','native_input_hash','native_thread_id','native_turn_id','http_start_seen')
def reconcile_terminal_receipts(db,*,owner,profile,peer,exclude_request,observe_terminal):
    """Caller first authenticates current owner/peer and validates new manifest/audio.
    Metadata observer separately authorizes EACH original conversation; old epoch
    is receipt identity only. Unknown/missing/changed proof never releases busy.
    """
    db.execute('BEGIN IMMEDIATE')
    try:
        rows=db.execute('''SELECT r.fingerprint,r.state,r.sequence,b.* FROM requests r
          JOIN watch_binding b ON r.owner=b.owner AND r.rid=b.rid
          WHERE r.owner=? AND r.device=? AND b.profile=? AND b.peer=? AND r.rid!=?
          AND r.conversation=b.conversation AND r.state IN (?,?,?,?) LIMIT 3''',
          (owner,peer,profile,peer,exclude_request,*ACTIVE)).fetchall()
        # More than two active rows violates the single-flight invariant. Fail closed.
        if len(rows)>2:db.execute('COMMIT');return 0
        settled=0
        for raw in rows:
            row=dict(raw)
            if not row['chat_digest']:continue
            try:terminal=observe_terminal(row)
            except Exception:continue
            if terminal not in {'complete','failed','cancelled'}:continue
            current=db.execute('SELECT '+','.join(BINDING)+' FROM watch_binding WHERE owner=? AND rid=?',(owner,row['rid'])).fetchone()
            if not current or any(current[k]!=row[k] for k in BINDING):continue
            settled+=db.execute('''UPDATE requests SET state=?,sequence=sequence+1
              WHERE owner=? AND rid=? AND device=? AND conversation=? AND fingerprint=?
              AND state=? AND sequence=?''',(terminal,owner,row['rid'],peer,row['conversation'],row['fingerprint'],row['state'],row['sequence'])).rowcount
        db.execute('COMMIT');return settled
    except BaseException:
        if db.in_transaction:db.execute('ROLLBACK')
        raise

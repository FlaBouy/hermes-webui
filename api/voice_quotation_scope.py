"""Quotation membership follows a verified model scope, never owner keywords."""
from api.voice_source_scope import selected_scope

def eligible(*, objective, verified_arguments, engineering_question=None, normalize_question=None):
    # Legacy callable parameters are retained for callers; neither may select a lane.
    # This is a shape check only. Current admission/provider custody grants authority.
    try:
        return selected_scope(verified_arguments,owner_text=objective)=='engineering_quotation'
    except ValueError:
        return False

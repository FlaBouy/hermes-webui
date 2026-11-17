"""Pinned independent verifier for this one retained completed operation.
Original execution package and source archive are immutable and hash checked.
"""
from pathlib import Path
import hashlib
from .exact_task_adapter import Refused
EXPECTED_VERIFIER_SHA = '68adc8311a598b695dc0ea01413487850824b1ef2ffb1f32b29afd999905317b'

def _verifier():
 path=Path(__file__).with_name('paperclip_retained_verification_v2.py')
 if hashlib.sha256(path.read_bytes()).hexdigest()!=EXPECTED_VERIFIER_SHA:raise Refused('pinned_retained_verifier_source_required')
 from . import paperclip_retained_verification_v2
 return paperclip_retained_verification_v2

def prepare_verification_data(request_id,operation_id):
 return _verifier().prepare_verification_data(request_id,operation_id)

def qualify_verification(call,witness):
 return _verifier().qualify_verification(call,witness)

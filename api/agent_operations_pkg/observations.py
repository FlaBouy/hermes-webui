"""Versioned local proposal export compatible with the lifecycle owner's boundary."""
from .registry import digest, identifier


def proposal(*, observation_id, observer, subject, request_id, expected_revision,
             source_reference, source_sha256, observed_at, result, uncertainty,
             evidence_class, receipt_id=None, native_task_id=None, job_key=None):
    identifier(observation_id); identifier(observer); identifier(subject); identifier(request_id)
    if evidence_class not in {'synthetic', 'historical', 'fresh_read_only'}:
        raise ValueError('invalid_evidence_class')
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError('invalid_revision')
    if not isinstance(uncertainty, list):
        raise ValueError('invalid_uncertainty')
    from datetime import datetime
    from .registry import SHA
    date = datetime.fromisoformat(observed_at.replace('Z', '+00:00'))
    if date.utcoffset() is None or date.utcoffset().total_seconds() != 0:
        raise ValueError('UTC_required')
    if not SHA.fullmatch(source_sha256) or not source_reference:
        raise ValueError('invalid_source')
    p = dict(schema='agent.operations.observation.v1', observation_id=observation_id,
             observed_at=observed_at, observer=observer, subject=subject,
             native_task_id=native_task_id, job_key=job_key, request_id=request_id,
             expected_revision=expected_revision, source_reference=source_reference,
             source_sha256=source_sha256, result=result, uncertainty=uncertainty,
             receipt_id=receipt_id, evidence_class=evidence_class,
             authority='review_proposal_only', live_acceptance='unexecuted')
    return dict(p, proposal_sha256=digest(p))

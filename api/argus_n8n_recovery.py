"""Recover a completed PA result when n8n closes a webhook with an empty body."""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


DEFAULT_HOST = "http://127.0.0.1:5680"
DEFAULT_WORKFLOW_ID = "cD6uUqpzXQl3n3iU"
DEFAULT_KEY_FILE = "/Users/rick/biggy-pa-core/.n8n-api-key"


def _api_key() -> str:
    direct = str(os.environ.get("ARGUS_N8N_API_KEY") or "").strip()
    if direct:
        return direct
    path = Path(os.environ.get("ARGUS_N8N_API_KEY_FILE", DEFAULT_KEY_FILE))
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


TERMINAL_NODE = "Return PA Response"


def _matching_result(execution: dict[str, Any], correlation_id: str, *,
                     expected_identity: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Only the configured webhook terminal's exact output can complete a read."""
    if execution.get('finished') is not True or execution.get('status') != 'success':
        return None
    data = execution.get('data')
    result_data = data.get('resultData') if isinstance(data, dict) else None
    run_data = result_data.get('runData') if isinstance(result_data, dict) else None
    runs = run_data.get(TERMINAL_NODE) if isinstance(run_data, dict) else None
    if not isinstance(runs, list):
        return None
    candidates = []
    for run in runs:
        if not isinstance(run, dict) or run.get('error'):
            continue
        run_output = run.get('data')
        outputs = run_output.get('main') if isinstance(run_output, dict) else None
        if not isinstance(outputs, list):
            continue
        for branch in outputs:
            if not isinstance(branch, list):
                continue
            for output in branch:
                item = output.get('json') if isinstance(output, dict) else None
                if not isinstance(item, dict):
                    continue
                if str(item.get('correlationId') or item.get('correlation_id') or '') != correlation_id:
                    continue
                if str(item.get('status') or '').upper() in {'', 'PENDING', 'RUNNING', 'ACCEPTED'} or not any(item.get(k) is not None for k in ('spokenText', 'answer', 'map_view_model')):
                    continue
                if any(str(item.get(k) or '') != str(v) for k, v in (expected_identity or {}).items()):
                    continue
                candidates.append(item)
    # Repeated identical terminal observations are harmless; competing results aren't.
    unique = {json.dumps(item, sort_keys=True): item for item in candidates}
    return dict(next(iter(unique.values()))) if len(unique) == 1 else None


def recover_pa_result(
    correlation_id: str,
    *,
    expected_execution_id: str | None = None,
    expected_identity: dict[str, str] | None = None,
    attempts: int = 5,
    delay_s: float = 0.35,
    request_timeout_s: float = 8.0,
) -> dict[str, Any] | None:
    """Poll recent completed executions; never re-execute the workflow."""
    corr = str(correlation_id or "").strip()
    key = _api_key()
    if not corr or not key:
        return None
    host = os.environ.get("ARGUS_N8N_HOST", DEFAULT_HOST).rstrip("/")
    workflow_id = os.environ.get("ARGUS_N8N_PA_WORKFLOW_ID", DEFAULT_WORKFLOW_ID)
    query = urllib.parse.urlencode(
        {"workflowId": workflow_id, "limit": 12, "includeData": "true"}
    )
    url = f"{host}/api/v1/executions?{query}"
    for attempt in range(max(1, attempts)):
        try:
            request = urllib.request.Request(
                url,
                headers={"X-N8N-API-KEY": key, "Accept": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=request_timeout_s) as response:
                payload = json.loads(response.read().decode("utf-8"))
            matches = []
            executions = payload.get('data', []) if isinstance(payload, dict) else []
            if not isinstance(executions, list):
                executions = []
            for execution in executions:
                if not isinstance(execution, dict) or not execution.get('id') or str(execution.get('workflowId') or '') != workflow_id:
                    continue
                if expected_execution_id is not None and str(execution['id']) != str(expected_execution_id):
                    continue
                found = _matching_result(execution, corr, expected_identity=expected_identity)
                if found:
                    found["recovered_from_execution_id"] = str(execution.get("id") or "")
                    found['recovered_from_terminal_node'] = TERMINAL_NODE
                    matches.append(found)
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                return None  # No order-based guess between executions sharing correlation.
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        if attempt + 1 < max(1, attempts):
            time.sleep(max(0.0, delay_s))
    return None

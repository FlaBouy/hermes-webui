"""Existing authenticated/CSRF-protected router integration for Email rules."""

def handle(handler, parsed, *, post=False):
    from api.routes import j, _read_json_request_body
    from api.email_subscriptions import runtime
    try:
        if parsed.query: raise ValueError('No query parameters accepted')
        service = runtime()
        if not post:
            if parsed.path != '/api/biggy/pa/email-automations': return j(handler, {'error': 'Unknown rule route'}, status=404)
            return j(handler, service.snapshot())
        body = _read_json_request_body(handler, max_bytes=16384)
        if not isinstance(body, dict): raise ValueError('Object required')
        if parsed.path == '/api/biggy/pa/email-automations/usps-configure':
            if set(body) != {'config', 'revision'}: raise ValueError('Exact USPS configuration required')
            return j(handler, service.configure_usps(**body))
        if parsed.path == '/api/biggy/pa/email-automations/usps-review':
            if set(body) != {'id', 'revision', 'correction'}: raise ValueError('Exact USPS correction required')
            return j(handler, service.review_usps(body['id'], body['revision'], body['correction']))
        if parsed.path == '/api/biggy/pa/email-automations/configure':
            if set(body) != {'enabled', 'revision'}: raise ValueError('Exact rule configuration required')
            return j(handler, service.configure(**body))
        if parsed.path == '/api/biggy/pa/email-automations/review':
            if set(body) != {'id', 'revision', 'changes', 'operation_id'}: raise ValueError('Exact subscription review required')
            return j(handler, service.review(body['id'], body['revision'], body['changes'], body['operation_id']))
        return j(handler, {'error': 'Unknown rule action'}, status=404)
    except BlockingIOError:
        return j(handler, {'error': 'Email intake is running. Refresh after it finishes.'}, status=409)
    except PermissionError:
        return j(handler, {'error': 'Email automation profile, account or permissions unavailable.'}, status=403)
    except (ValueError, KeyError, TypeError):
        return j(handler, {'error': 'Subscription or rule changed. Refresh before saving.'}, status=409)
    except Exception:
        return j(handler, {'error': 'Email automation unavailable. Saved records remain retained.'}, status=503)

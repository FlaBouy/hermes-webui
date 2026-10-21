#!/usr/bin/env python3
"""Existing Hermes no-agent scheduler: local, read-only email intake/rule tick."""
from pathlib import Path
from _prime_webui_path import prime
from _bootstrap_cron_webui_env import apply_cron_subprocess_webui_env

def main():
    prime(__file__)
    home, _state = apply_cron_subprocess_webui_env()
    from api.profiles import cron_profile_context_for_home, set_request_profile, clear_request_profile, get_hermes_home_for_profile
    if Path(home).resolve() != Path(get_hermes_home_for_profile('biggy')).resolve():
        raise PermissionError('Subscription tick requires its configured Biggy profile')
    # Cron's home isolation does not set request TLS. Qualify both explicitly.
    set_request_profile('biggy')
    try:
        with cron_profile_context_for_home(str(home)):
            from api.email_subscriptions import runtime
            result = runtime().run(force=True)
    finally:
        clear_request_profile()
    # Routine polls stay quiet. Status/details are available in Workspace.
    if result.get('error'): print('Subscription email intake needs attention; review Workspace Email filters.')
    return 0 if not result.get('error') else 1

if __name__ == '__main__': raise SystemExit(main())

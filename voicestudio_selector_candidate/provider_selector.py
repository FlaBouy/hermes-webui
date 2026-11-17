"""Provider selector prototype for isolated testing.

This module demonstrates how to select a speech‑to‑text provider without modifying the main
production code base.  The selection is driven by an environment variable
``VOICESTUDIO_PROVIDER`` or a simple ``config.json`` file placed next to this module.
The default provider is ``elevenlabs``.

Usage:
    from provider_selector import get_provider
    provider = get_provider()  # returns the chosen provider string
"""
import json
import os
from pathlib import Path

# Allowed providers for the prototype – extend as needed.
ALLOWED_PROVIDERS = {"elevenlabs", "anotherprovider"}
DEFAULT_PROVIDER = "elevenlabs"

CONFIG_FILE = Path(__file__).with_name("config.json")


def _load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover - defensive
            raise RuntimeError(f"Failed to parse {CONFIG_FILE}: {exc}")
    return {}


def get_provider() -> str:
    """Return the provider chosen for this invocation.

    Priority order:
    1. Environment variable ``VOICESTUDIO_PROVIDER``
    2. ``config.json`` entry ``provider``
    3. Default ``elevenlabs``

    Raises a ValueError if an unknown provider is requested.
    """
    env_val = os.getenv("VOICESTUDIO_PROVIDER")
    if env_val:
        candidate = env_val.strip().lower()
    else:
        cfg = _load_config()
        candidate = cfg.get("provider", DEFAULT_PROVIDER).strip().lower()

    if candidate not in ALLOWED_PROVIDERS:
        raise ValueError(
            f"Provider '{candidate}' is unknown. Allowed: {sorted(ALLOWED_PROVIDERS)}"
        )
    return candidate

# Simple demo when run as a script.
if __name__ == "__main__":  # pragma: no cover - manual test helper
    try:
        print(f"Selected provider: {get_provider()}")
    except Exception as e:
        print(e)
        exit(1)

# Provider Selector Prototype

This directory contains a minimal, isolated implementation of the Biggy provider selection logic.

## Contents
- `provider_selector.py` – selector module.
- `config.json` (optional) – JSON file with a single key `"provider"`.
- `README.md` – this file.

## Build / Run
No build step is required; the code is pure Python 3.11+.

```bash
# Install any dependencies if needed (none for the prototype)
python -m pip install --quiet -r requirements.txt  # optional
```

### Example usage
```bash
export VOICESTUDIO_PROVIDER=anotherprovider   # or leave unset to use default
python voicestudio_selector_candidate/provider_selector.py
# Output: Selected provider: anotherprovider
```

If the requested provider is not in `ALLOWED_PROVIDERS`, a clear error will be raised.

## Hashes
SHA‑256 of `provider_selector.py`: 743d2bf4c3d72f2aaedf6478e428de55a89a1f9f3b2ef633caef531f99b7d0e0

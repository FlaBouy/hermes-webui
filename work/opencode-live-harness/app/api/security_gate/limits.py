"""Shared, bounded local inspection budgets; no silent truncation."""
import json
from pathlib import Path
LIMITS=json.loads(Path(__file__).with_name("inspection_limits.json").read_text())

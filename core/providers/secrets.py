"""
core/providers/secrets.py
=========================
Minimal secret lookup: process environment first, then the repo-root ``.env`` (git-ignored).
Never log or return secret values in error messages.
"""
import os
from pathlib import Path
from typing import Optional

_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
_cache: dict = {}


def get_secret(name: str) -> Optional[str]:
    val = os.environ.get(name)
    if val:
        return val.strip()
    if not _cache and _ENV_FILE.exists():
        for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                _cache[k.strip()] = v.strip().strip('"').strip("'")
    return _cache.get(name) or None

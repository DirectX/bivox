"""Bus protocol: NDJSON over a Unix socket (D-002). One JSON object per line."""
from __future__ import annotations

import json
import os
import pathlib

SOCK_ENV = "BIVOX_SOCK"


def sock_path() -> pathlib.Path:
    env = os.environ.get(SOCK_ENV)
    if env:
        return pathlib.Path(env).expanduser()
    base = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
    return pathlib.Path(base) / "bivox" / "bus.sock"


def line(obj: dict) -> bytes:
    return (json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def parse(raw) -> dict | None:
    if isinstance(raw, bytes):
        try:
            raw = raw.decode()
        except UnicodeDecodeError:
            return None
    try:
        obj = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    return obj if isinstance(obj, dict) and "t" in obj else None


def m(t: str, **kw) -> dict:
    return {"t": t, **kw}

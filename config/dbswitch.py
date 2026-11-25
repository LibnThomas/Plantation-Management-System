"""
Which PostgreSQL database the app uses: the one in .env, or another one chosen in App Settings > Database.

The choice cannot live in the database itself (the app must know the database before it can read
anything), so it is kept in a small file next to the project: database.local.json (never committed,
readable only by the app's user). No file = the .env database.

At start the chosen database is tried for a few seconds; if it cannot be reached the app starts on the
.env database instead (so a wrong password never locks anybody out) and App Settings says why.
Plain Python only: this runs while the Django settings are being read.
"""

import contextlib
import json
import os
from pathlib import Path

FILE_NAME = "database.local.json"
KEYS = ("NAME", "USER", "PASSWORD", "HOST", "PORT")


def path(base_dir):
    return Path(base_dir) / FILE_NAME


def load(base_dir):
    """The chosen database {NAME, USER, PASSWORD, HOST, PORT} or None (= use .env)."""
    p = path(base_dir)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("NAME"):
        return None
    return {k: str(data.get(k) or "") for k in KEYS}


def save(base_dir, cfg):
    """Write the choice (owner-only file); the running app picks it up when it restarts."""
    p = path(base_dir)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: str(cfg.get(k) or "") for k in KEYS}, indent=1))
    with contextlib.suppress(OSError):  # e.g. a file system without permissions
        os.chmod(tmp, 0o600)
    tmp.replace(p)


def clear(base_dir):
    """Back to the .env database."""
    with contextlib.suppress(FileNotFoundError):
        path(base_dir).unlink()


def connect(cfg, timeout=5):
    """Open a plain connection (psycopg) - raises on failure. The caller closes it."""
    import psycopg

    return psycopg.connect(
        dbname=cfg["NAME"],
        user=cfg.get("USER") or None,
        password=cfg.get("PASSWORD") or None,
        host=cfg.get("HOST") or None,
        port=cfg.get("PORT") or None,
        connect_timeout=timeout,
    )


def check(cfg, timeout=5):
    """(True, "") when the database answers, else (False, the reason in one line)."""
    try:
        conn = connect(cfg, timeout)
    except Exception as exc:  # noqa: BLE001 - any failure means "not usable"
        lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
        text = " ".join(dict.fromkeys(lines))  # the same reason once (it is often given for each address)
        return False, (text or type(exc).__name__)[:300]
    conn.close()
    return True, ""

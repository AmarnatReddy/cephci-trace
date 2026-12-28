"""Config loader with env expansion."""
from __future__ import annotations
import os, re, pathlib, yaml

_ENV_RE = re.compile(r"\$\{([^}:]+)(?::-(.*?))?\}")

def _expand_env(v: str) -> str:
    def repl(m):
        key, default = m.group(1), m.group(2)
        return os.environ.get(key, default if default is not None else "")
    if isinstance(v, str):
        return _ENV_RE.sub(repl, v)
    return v

def _expand(obj):
    if isinstance(obj, dict):
        return {k: _expand(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand(x) for x in obj]
    if isinstance(obj, str):
        return _expand_env(obj)
    return obj

def load_config(path: str | pathlib.Path | None = None) -> dict:
    if path is None:
        # search order
        candidates = [
            pathlib.Path("config/trace.yaml"),
            pathlib.Path("config/trace.example.yaml"),
            pathlib.Path("/home/amk/cephci-trace/config/trace.example.yaml"),
            pathlib.Path(__file__).parent.parent / "config" / "trace.example.yaml",
        ]
        for c in candidates:
            if c.exists():
                path = c
                break
        else:
            return {}
    p = pathlib.Path(path)
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text()) or {}
    return _expand(data)

def get(data: dict, dotted: str, default=None):
    cur = data
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur

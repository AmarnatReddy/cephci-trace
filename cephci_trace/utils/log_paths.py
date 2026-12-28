"""Resolve cephci test logs under /mnt/cephci and http://…/logs."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

# version prefix → IBM stream folder under /mnt/cephci/IBM/<stream>/
_STREAM_BY_PREFIX = (
    ("21.", "10.0"),
    ("20.2.2", "9.2"),
    ("20.2.1", "9.1"),
    ("20.2.", "9.2"),
    ("20.1.", "9.0"),
    ("19.", "8.1"),
)

_DEFAULT_JOB_KINDS = ("sanity", "bvt", "regression", "extended_regression", "executor", "released")
_DEFAULT_RHELS = ("rhel-10", "rhel-9")

# ordered matching for job-name / path inference
_JOB_KIND_ALIASES = (
    ("extended_regression", ("extended_regression", "extended-regression", "ext-regression")),
    ("regression", ("regression",)),
    ("sanity", ("sanity",)),
    ("bvt", ("bvt", "smoke")),
    ("executor", ("executor",)),
    ("released", ("released",)),
)


def infer_job_kind(job_name: str = "", path: str = "", default: str = "sanity") -> str:
    """Infer mount folder kind (sanity|bvt|regression|...) from job name or log path."""
    blob = f"{job_name} {path}".lower().replace("\\", "/")
    # Prefer path segments: /sanity/21.x or /bvt/…
    for kind, aliases in _JOB_KIND_ALIASES:
        for alias in aliases:
            if f"/{alias}/" in f"/{blob.strip('/')}/" or f"/{alias}/" in blob:
                return kind
    for kind, aliases in _JOB_KIND_ALIASES:
        for alias in aliases:
            if alias in blob.replace("-", "_") or alias in blob:
                return kind
    return default


def stream_for_version(version: str) -> str:
    v = (version or "").strip()
    for prefix, stream in _STREAM_BY_PREFIX:
        if v.startswith(prefix):
            return stream
    return "10.0"


def split_test_name(test_name: str) -> tuple[str, str]:
    """Return (suite_dir, test_leaf) from 'Suite/Test name'."""
    if "/" in test_name:
        suite, leaf = test_name.split("/", 1)
        return suite.strip(), leaf.strip()
    return "", test_name.strip()


def sanitize_test_filename(test_leaf: str) -> str:
    """Match cephci log naming: spaces → _, keep parentheses."""
    return re.sub(r"\s+", "_", test_leaf.strip())


def candidate_err_names(test_leaf: str) -> list[str]:
    safe = sanitize_test_filename(test_leaf)
    return [
        f"{safe}_0.err",
        f"{safe}.err",
        f"{safe}_0.log",
        f"{safe}.log",
    ]


def parse_build_id(build: str) -> tuple[str, str]:
    """Parse '21.1.1-28/22' or '20.2.2-392/nfs-ganesha/167' → (version, rest)."""
    b = (build or "").strip().strip("/")
    if "/" in b:
        ver, run = b.split("/", 1)
        return ver.strip(), run.strip()
    return b, ""


def normalize_log_url(url: str) -> str:
    """Collapse duplicate slashes after the scheme (…/logs//IBM → …/logs/IBM)."""
    u = (url or "").strip()
    if not u:
        return ""
    if "://" in u:
        scheme, rest = u.split("://", 1)
        while "//" in rest:
            rest = rest.replace("//", "/")
        return f"{scheme}://{rest}".rstrip("/")
    while "//" in u:
        u = u.replace("//", "/")
    return u.rstrip("/")


def parse_ibm_logs_url(url: str) -> dict | None:
    """Parse an IBM cephci logs URL or path into stream/kind/version/run/component.

    Supports:
      …/IBM/<stream>/<rhel>/<sanity|bvt>/…/<ver>/<run>/logs
      …/IBM/<stream>/<rhel>/regression/<ver>/<component>/<run>/logs
    Also accepts a path that stops at the run dir (no trailing /logs).
    """
    u = normalize_log_url(url)
    if not u:
        return None
    path = urlparse(u).path if "://" in u else u
    path = path.replace("\\", "/")
    m = re.search(
        r"/IBM/(?P<stream>[^/]+)/(?P<rhel>rhel-\d+)/(?P<kind>[^/]+)/(?P<ver>[^/]+)/(?P<rest>.+)$",
        path,
        re.I,
    )
    if not m:
        return None
    rest = m.group("rest").strip("/")
    parts = [p for p in rest.split("/") if p and p != "logs"]
    # drop trailing "logs" already stripped; if user passed …/logs/Suite keep only run path
    # rest may be: <run>, <run>/logs/<suite>, <component>/<run>, <component>/<run>/logs/…
    kind = m.group("kind").lower()
    component = ""
    run = ""
    if kind in ("regression", "extended_regression") and len(parts) >= 2:
        component, run = parts[0], parts[1]
    elif parts:
        run = parts[0]
        if len(parts) >= 2 and not parts[1][0:1].isdigit() and kind == "regression":
            # unusual: treat as component/run when second isn't clearly a suite dir left
            component, run = parts[0], parts[1]
    if not run:
        return None
    mount_run = (
        Path("/mnt/cephci")
        / "IBM"
        / m.group("stream")
        / m.group("rhel")
        / m.group("kind")
        / m.group("ver")
    )
    if component:
        mount_run = mount_run / component / run
        build_id = f"{m.group('ver')}/{component}/{run}"
    else:
        mount_run = mount_run / run
        build_id = f"{m.group('ver')}/{run}"
    if "://" in u:
        parsed = urlparse(u)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        # path up through /logs host root
        logs_root = "/logs"
        pi = parsed.path.find("/logs")
        if pi >= 0:
            # keep …/logs as HTTP root prefix before /IBM
            logs_root = parsed.path[: pi + len("/logs")]
        http_prefix = f"{origin}{logs_root}"
    else:
        http_prefix = "http://9.11.121.102/logs"
    rel = (
        f"IBM/{m.group('stream')}/{m.group('rhel')}/{m.group('kind')}/{m.group('ver')}/"
        + (f"{component}/{run}/logs" if component else f"{run}/logs")
    )
    return {
        "stream": m.group("stream"),
        "rhel": m.group("rhel"),
        "job_kind": m.group("kind"),
        "version": m.group("ver"),
        "component": component,
        "run": run,
        "build_id": build_id,
        "mount_run": mount_run,
        "mount_logs": mount_run / "logs",
        "http_logs": normalize_log_url(f"{http_prefix.rstrip('/')}/{rel}"),
    }


def ibm_url_to_mount(url: str, mount_root: str | Path = "/mnt/cephci") -> Path | None:
    """Map http://…/logs/IBM/… → /mnt/cephci/IBM/…"""
    u = normalize_log_url(url)
    if not u:
        return None
    path = urlparse(u).path if "://" in u else u
    idx = path.find("/IBM/")
    if idx < 0:
        return None
    return Path(mount_root) / path[idx + 1 :].lstrip("/")


def find_run_root(
    build: str,
    *,
    mount_root: str | Path = "/mnt/cephci",
    job_kind: str = "sanity",
    rhel: str = "rhel-10",
) -> Path | None:
    """Locate /mnt/cephci/IBM/<stream>/<rhel>/<job_kind>/<ver>/<run>."""
    ver, run = parse_build_id(build)
    if not ver:
        return None
    root = Path(mount_root) / "IBM"
    stream = stream_for_version(ver)
    job_kinds = (job_kind,) + tuple(k for k in _DEFAULT_JOB_KINDS if k != job_kind)
    rhels = (rhel,) + tuple(r for r in _DEFAULT_RHELS if r != rhel)

    candidates: list[Path] = []
    for st in (stream,):
        for rh in rhels:
            for jk in job_kinds:
                base = root / st / rh / jk / ver
                if run:
                    candidates.append(base / run)
                else:
                    candidates.append(base)
    # also search other streams if primary missing
    for st_dir in sorted(root.glob("*")):
        if not st_dir.is_dir() or st_dir.name == stream:
            continue
        for rh in rhels:
            for jk in job_kinds:
                base = st_dir / rh / jk / ver
                if run:
                    candidates.append(base / run)
                else:
                    candidates.append(base)

    for c in candidates:
        if c.is_dir():
            return c
    return None


def find_test_log(
    test_name: str,
    build: str,
    *,
    mount_root: str | Path = "/mnt/cephci",
    cache_roots: Iterable[str | Path] | None = None,
    job_kind: str = "sanity",
) -> Path | None:
    """Find the .err (preferred) or .log file for a test in a given build."""
    suite, leaf = split_test_name(test_name)
    names = candidate_err_names(leaf)

    search_dirs: list[Path] = []
    run_root = find_run_root(build, mount_root=mount_root, job_kind=job_kind)
    if run_root:
        if suite:
            search_dirs.append(run_root / "logs" / suite)
        search_dirs.append(run_root / "logs")

    ver, run = parse_build_id(build)
    for cr in cache_roots or ():
        crp = Path(cr)
        if run and (crp / run / "logs").is_dir():
            base = crp / run / "logs"
        elif (crp / "logs").is_dir():
            base = crp / "logs"
        else:
            base = crp
        if suite:
            search_dirs.append(base / suite)
        search_dirs.append(base)

    for d in search_dirs:
        if not d.is_dir():
            continue
        for name in names:
            p = d / name
            if p.is_file():
                return p
        # fuzzy: leaf prefix in filename
        needle = sanitize_test_filename(leaf)[:40].lower()
        if needle:
            for p in sorted(d.glob("*.err")) + sorted(d.glob("*.log")):
                if needle in p.name.lower():
                    return p
    return None


def http_url_for_path(
    path: Path | None,
    *,
    mount_root: str | Path = "/mnt/cephci",
    log_base: str = "http://9.11.121.102/logs",
) -> str:
    """Map /mnt/cephci/IBM/... → http://9.11.121.102/logs/IBM/..."""
    if not path:
        return ""
    try:
        rel = path.resolve().relative_to(Path(mount_root).resolve())
    except Exception:
        return ""
    return f"{log_base.rstrip('/')}/{rel.as_posix()}"


def http_url_for_build(
    build: str,
    test_name: str = "",
    *,
    mount_root: str | Path = "/mnt/cephci",
    log_base: str = "http://9.11.121.102/logs",
    job_kind: str = "sanity",
) -> str:
    """Best-effort HTTP URL for a timeline build (test .err if possible, else run root)."""
    if test_name:
        p = find_test_log(test_name, build, mount_root=mount_root, job_kind=job_kind)
        url = http_url_for_path(p, mount_root=mount_root, log_base=log_base)
        if url:
            return url
    run_root = find_run_root(build, mount_root=mount_root, job_kind=job_kind)
    if run_root:
        url = http_url_for_path(run_root, mount_root=mount_root, log_base=log_base)
        if url:
            return url.rstrip("/") + "/"
    # constructed fallback even if mount missing
    ver, run = parse_build_id(build)
    if not ver:
        return ""
    stream = stream_for_version(ver)
    base = f"{log_base.rstrip('/')}/IBM/{stream}/rhel-10/{job_kind}/{ver}"
    if run:
        base = f"{base}/{run}"
    if test_name:
        suite, leaf = split_test_name(test_name)
        if suite:
            return f"{base}/logs/{suite}/{candidate_err_names(leaf)[0]}"
    return base + "/"


def read_full_log(path: Path | None, max_chars: int = 200_000) -> str:
    if not path or not path.is_file():
        return ""
    try:
        text = path.read_text(errors="replace")
    except Exception:
        return ""
    if len(text) > max_chars:
        return text[: max_chars // 2] + "\n\n… [truncated middle] …\n\n" + text[-(max_chars // 2) :]
    return text

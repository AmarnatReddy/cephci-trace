"""Heuristic log parser — env vs product vs script signals."""
from __future__ import annotations
import re

# Environment signals (setup phase)
ENV_PATTERNS = {
    "repo": [
        r"Failed to download.*\.repo",
        r"404 Not Found.*repo",
        r"Repository.*not found",
        r"yum.*failed.*repo",
        r"dnf.*failed",
        r"Unable to fetch.*repo",
        r"repo.*unreachable",
        r"Connection refused.*repo",
    ],
    "image_pull": [
        r"ImagePullBackOff",
        r"ErrImagePull",
        r"Failed to pull image",
        r"manifest unknown",
        r"unauthorized.*image",
        r"Image.*not found",
        r"podman pull.*failed",
        r"docker pull.*failed",
        r"image.*pull.*error",
    ],
    "infra": [
        r"SSH.*timeout",
        r"Connection timed out",
        r"No route to host",
        r"node.*NotReady",
        r"ceph.*health.*ERR",
        r"infra.*failure",
        r"Jenkins.*agent.*offline",
        r"disk.*full",
        r"No space left",
    ],
    "network": [
        r"DNS.*fail",
        r"Temporary failure in name resolution",
        r"Network is unreachable",
        r"proxy.*error",
    ],
    "setup": [
        r"cluster.*deployment.*failed",
        r"cephadm.*failed",
        r"bootstrap.*failed",
        r"setup.*failed.*exit",
        r"pre-requisite.*failed",
    ],
}

# Script / harness signals
SCRIPT_PATTERNS = {
    "harness_bug": [
        r"Traceback \(most recent call last\)",
        r"AttributeError.*cephci",
        r"KeyError.*cephci",
        r"TypeError.*cephci",
        r"ImportError",
        r"ModuleNotFoundError",
        r"NameError",
        r"IndentationError",
        r"SyntaxError",
    ],
    "assertion": [
        r"AssertionError",
        r"assert.*failed",
    ],
    "timeout": [
        r"TimeoutError",
        r"timed out.*test",
        r"Test.*timeout",
    ],
}

PRODUCT_PATTERNS = [
    r"AssertionError.*expected",
    r"ceph.*health.*WARN",
    r"pg.*stuck",
    r"osd.*down",
    r"rados.*failed",
]

def classify_log(log: str, stage: str="") -> dict:
    """Return {env: {matched, subreason}, script: bool, product_hint: bool}"""
    log_low = log.lower() if log else ""
    log_full = log or ""

    # env check (prioritized if stage==setup)
    for sub, patterns in ENV_PATTERNS.items():
        for pat in patterns:
            if re.search(pat, log_full, re.I):
                return {"category":"environment", "subreason": sub, "evidence": [f"Matched env pattern: {pat}", f"Stage: {stage}"], "confidence": 0.85 if stage=="setup" else 0.65}

    # script harness check
    for sub, patterns in SCRIPT_PATTERNS.items():
        for pat in patterns:
            if re.search(pat, log_full, re.I):
                # but distinguish if it's inside cephci src vs test assertion
                # harness bugs often mention cephci file paths
                if "cephci" in log_low or "utils/" in log_low:
                    return {"category":"script", "subreason":"harness_bug", "evidence": [f"Matched script pattern: {pat}"], "confidence": 0.75}
                if sub=="assertion":
                    # could be product assertion - defer
                    pass
                else:
                    return {"category":"script", "subreason": sub, "evidence": [f"Matched script pattern: {pat}"], "confidence": 0.7}

    # generic env keywords in setup stage
    if stage=="setup" and any(k in log_low for k in ["failed to pull","imagepull","repo","infra"]):
        return {"category":"environment", "subreason":"setup", "evidence": ["Setup stage failure with infra keywords"], "confidence": 0.7}

    return {"category":"unknown", "subreason": None, "evidence": [], "confidence": 0.0}

def extract_error_snippet(log: str, max_lines: int=40) -> str:
    if not log:
        return ""
    lines = log.splitlines()
    # find last traceback or error — keep enough for the popup (not the table cell)
    for i, l in enumerate(lines):
        if "Traceback" in l or "ERROR" in l or "FAILED" in l:
            start = max(0, i-2)
            return "\n".join(lines[start:start+max_lines])[:2500]
    return "\n".join(lines[-max_lines:])[:2500]

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime

@dataclass
class CephPR:
    number: int
    title: str
    url: str
    state: str
    merged_at: datetime | None
    author: str
    labels: list[str] = field(default_factory=list)
    base_branch: str = ""
    head_sha: str = ""
    files_changed: list[str] = field(default_factory=list)
    body: str = ""
    # scoring
    component: str = ""   # rgw/rbd/cephfs etc
    risk_score: float = 0.0

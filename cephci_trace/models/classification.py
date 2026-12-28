from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

class FailureCategory(str, Enum):
    PRODUCT = "product"
    ENVIRONMENT = "environment"
    SCRIPT = "script"
    UNKNOWN = "unknown"

class SubReason(str, Enum):
    # env
    REPO = "repo"
    IMAGE_PULL = "image_pull"
    INFRA = "infra"
    NETWORK = "network"
    SSH = "ssh"
    SETUP = "setup"
    # script
    NEW_TEST = "new_test"
    FLAKY = "flaky"
    HARNESS_BUG = "harness_bug"
    # product
    REGRESSION = "regression"
    KNOWN_ISSUE = "known_issue"

@dataclass
class Classification:
    test_name: str
    category: FailureCategory
    subreason: Optional[SubReason] = None
    confidence: float = 0.0
    evidence: list[str] = field(default_factory=list)
    # product
    suspect_prs: list[dict] = field(default_factory=list)  # {number, title, url, confidence, component}
    # env
    rerun_triggered: bool = False
    rerun_build: str = ""
    # script
    is_new_test: bool = False
    owner: str = ""
    history_pass_rate: float | None = None
    history_timeline: list = field(default_factory=list)  # [{build, status, date, version}]
    history_total_runs: int = 0
    # general
    log_snippet: str = ""
    log_url: str = ""
    trace_src: str = ""  # relative path under report dir, e.g. traces/000.txt
    suggested_action: str = ""

@dataclass
class ClassificationResult:
    build_job: str
    build_number: int | str
    classifications: list[Classification] = field(default_factory=list)
    build_info: dict = field(default_factory=dict)
    generated_at: str = ""
    reruns: list[dict] = field(default_factory=list)

    def by_category(self, cat: FailureCategory) -> list[Classification]:
        return [c for c in self.classifications if c.category == cat]

    def summary(self) -> dict:
        from collections import Counter
        cats = Counter(c.category.value for c in self.classifications)
        subs = Counter(c.subreason.value if c.subreason else "none" for c in self.classifications)
        return {"total_failures": len(self.classifications), "by_category": dict(cats), "by_subreason": dict(subs)}

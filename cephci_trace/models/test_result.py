from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime

@dataclass
class BuildInfo:
    job_name: str
    build_number: int | str
    build_url: str = ""
    version: str = ""          # e.g. 20.2.2-395
    channel: str = "nightly"   # nightly/stable/rc
    manifest_url: str = ""
    repo_url: str = ""         # rhel repo pulled
    images: dict = field(default_factory=dict)
    prev_build: Optional["BuildInfo"] = None
    timestamp: Optional[datetime] = None

@dataclass
class TestResult:
    """Single test case result from Jenkins / Polarion / JUnit."""
    name: str
    suite: str = ""            # e.g. sanity, bvt
    classname: str = ""
    status: str = "UNKNOWN"    # PASSED / FAILED / SKIPPED / ERROR
    duration: float = 0
    stage: str = ""            # setup / test / teardown
    log_excerpt: str = ""
    log_url: str = ""
    polarity: str = ""         # polarion id if any
    owner: str = ""            # git author for new tests

    # enriched
    error_type: str = ""
    error_message: str = ""

@dataclass
class TestSuiteResult:
    job_name: str
    build_number: int | str
    build_info: Optional[BuildInfo] = None
    results: list[TestResult] = field(default_factory=list)
    raw_jenkins_data: dict = field(default_factory=dict)

    @property
    def failures(self) -> list[TestResult]:
        return [r for r in self.results if r.status in ("FAILED","FAILURE","ERROR","REGRESSION")]

    @property
    def passed(self) -> list[TestResult]:
        return [r for r in self.results if r.status in ("PASSED","PASS","SUCCESS")]

    @property
    def total(self) -> int: return len(self.results)

"""Script Analyzer — new vs flaky determination via history."""
from __future__ import annotations
from ..models.test_result import TestResult
from ..models.classification import Classification, FailureCategory, SubReason
from .log_parser import extract_error_snippet
import re

HARNESS_PATH_MARKERS = ["cephci/", "cephci\\", "utils/ceph", "common/utils", "qe/"]
HARD_IMPORT_ERRORS = ["ImportError", "ModuleNotFoundError", "SyntaxError", "IndentationError"]

def _is_harness_log(log: str) -> tuple[bool, str]:
    """Distinguish harness bug from product assertion.
    Returns (is_harness, reason)
    """
    if not log:
        return False, ""
    low = log.lower()
    # Hard import/syntax errors are always script (even without path)
    for k in HARD_IMPORT_ERRORS:
        if k in log:
            return True, f"Hard import error: {k}"
    # Check for harness path markers
    has_harness_path = any(m in low for m in HARNESS_PATH_MARKERS)
    # AttributeError/KeyError/TypeError + harness path => harness
    if has_harness_path and any(k in log for k in ["AttributeError", "KeyError", "TypeError", "NameError", "Traceback"]):
        # extra check: if file path points to cephci vs test suite
        # e.g. File "cephci/utils/ceph.py" vs File "tests/rgw/..."
        if "cephci" in low:
            return True, "Harness path cephci/ with exception"
        if "utils/ceph" in low:
            return True, "Harness path utils/ceph with exception"
    # For NameError without path but in harness code, still flag if cephci appears anywhere
    # Otherwise treat as product assertion (e.g. tests/rgw/test_buckets.py AssertionError)
    return False, ""

class ScriptAnalyzer:
    name="script"

    def __init__(self, history_store=None, new_threshold_runs: int=5):
        self.history = history_store
        self.new_threshold = new_threshold_runs

    def analyze(self, tr: TestResult) -> Classification|None:
        log = (tr.log_excerpt or tr.error_message or "")
        is_harness, reason = _is_harness_log(log)
        is_new = False
        pass_rate=None
        total_runs=0
        timeline=[]
        owner = tr.owner or ""

        if self.history:
            meta = self.history.lookup(tr.name)
            if meta:
                total = meta.get("total_runs",0)
                passes = meta.get("passes",0)
                total_runs = total
                pass_rate = passes/max(total,1)
                if total < self.new_threshold:
                    is_new = True
                    owner = owner or meta.get("owner","")
                try:
                    timeline = self.history.timeline(tr.name, n=5)
                except Exception:
                    timeline = []
            else:
                is_new = True
                try:
                    timeline = self.history.timeline(tr.name, n=5)
                except Exception:
                    timeline = []

        # If harness traceback and new -> script:new_test
        if is_harness and is_new:
            return Classification(
                test_name=tr.name,
                category=FailureCategory.SCRIPT,
                subreason=SubReason.NEW_TEST,
                confidence=0.85,
                evidence=[f"Harness signal: {reason}", f"Test new: <{self.new_threshold} runs (pass_rate={pass_rate:.0%} total={total_runs})" if pass_rate is not None else f"Test new: <{self.new_threshold} runs"],
                log_snippet=extract_error_snippet(log),
                is_new_test=True,
                owner=owner,
                history_pass_rate=pass_rate,
                history_timeline=timeline,
                history_total_runs=total_runs,
                suggested_action=f"Notify owner {owner or 'unknown'}: new test needs validation. Create AI."
            )

        # if harness but old and previously passing -> flaky/harness_bug with rerun
        if is_harness and not is_new:
            return Classification(
                test_name=tr.name,
                category=FailureCategory.SCRIPT,
                subreason=SubReason.HARNESS_BUG,
                confidence=0.7,
                evidence=[f"Harness signal: {reason}", f"History pass_rate={pass_rate:.0%} ({total_runs} runs)" if pass_rate is not None else "History pass_rate n/a"],
                log_snippet=extract_error_snippet(log),
                is_new_test=False,
                owner=owner,
                history_pass_rate=pass_rate,
                history_timeline=timeline,
                history_total_runs=total_runs,
                suggested_action="Rerun: old test with harness error may be flaky. If rerun fails, file script bug."
            )

        # Also handle pure new script without harness signal but history shows new and no product signals
        # We don't want to hijack product assertion failures that are also 'new' in history
        # So we return None to let product analyzer handle them; enrichment will annotate
        return None

    def enrich_new_flag(self, classification: Classification, tr: TestResult) -> Classification:
        """Post-enrichment hook: annotate if test is new but classified as product/env."""
        if self.history:
            meta = self.history.lookup(tr.name)
            try:
                timeline = self.history.timeline(tr.name, n=5)
                classification.history_timeline = timeline
                if meta:
                    classification.history_total_runs = meta.get("total_runs",0)
                    classification.history_pass_rate = meta.get("passes",0)/max(meta.get("total_runs",1),1)
            except Exception:
                pass
            if classification.category != FailureCategory.SCRIPT:
                if meta is None or meta.get("total_runs",0)==0:
                    classification.evidence.append("Test not found in history (possible new test)")
                elif meta.get("total_runs",0) < self.new_threshold:
                    pass
        return classification

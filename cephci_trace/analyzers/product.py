"""Product Analyzer — PR correlation."""
from __future__ import annotations
from ..models.test_result import TestResult
from ..models.classification import Classification, FailureCategory, SubReason
from .log_parser import extract_error_snippet

class ProductAnalyzer:
    name="product"

    def __init__(self, pr_collector=None, prs_cache: list|None=None):
        self.pr_collector = pr_collector
        self.prs_cache = prs_cache or []

    def analyze(self, tr: TestResult) -> Classification|None:
        log = tr.log_excerpt or tr.error_message or ""
        # Default: if env/script analyzers didn't claim it, consider product
        # But we score based on: log contains ceph health/assertion, and PR correlation
        suspect=[]
        confidence=0.55  # base product confidence
        evidence=[f"Test stage={tr.stage or 'test'}", f"Status={tr.status}"]

        if self.pr_collector and self.prs_cache:
            scored = self.pr_collector.correlate(tr.name, self.prs_cache, log)
            suspect = scored
            if scored:
                confidence = max(scored[0]["confidence"], confidence)
                evidence.append(f"PR correlation: {len(scored)} suspect PR(s)")
                for s in scored[:2]:
                    evidence.append(f"  #{s['number']} ({s['component']}) conf={s['confidence']}: {s['title'][:80]}")
            else:
                evidence.append("No PR correlation found (0 suspect)")

        # refine confidence by log signals
        log_low = log.lower()
        if any(k in log_low for k in ["pg stuck","osd down","ceph health","rados","assertion failed","expected"]):
            confidence = min(confidence+0.15, 0.95)
            evidence.append("Log contains Ceph health/assertion signal")

        return Classification(
            test_name=tr.name,
            category=FailureCategory.PRODUCT,
            subreason=SubReason.REGRESSION,
            confidence=confidence,
            evidence=evidence,
            suspect_prs=suspect,
            log_snippet=extract_error_snippet(log),
            suggested_action="Check suspect PRs; if confirmed, file BZ and block promotion."
        )

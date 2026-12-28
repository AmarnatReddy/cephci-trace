"""Product Analyzer — Ceph product PR correlation (ceph/ceph)."""
from __future__ import annotations
from ..models.test_result import TestResult
from ..models.classification import Classification, FailureCategory, SubReason
from .log_parser import extract_error_snippet

PRODUCT_LOG_SIGNALS = [
    "pg stuck", "osd down", "ceph health", "rados", "assertion failed",
    "expected", "daemon crash", "ceph_assert", "monmap", "permission denied",
    "nfs", "ganesha", "mds ", "health_err", "health_warn",
]


class ProductAnalyzer:
    name = "product"

    def __init__(self, pr_collector=None, prs_cache: list | None = None):
        self.pr_collector = pr_collector
        self.prs_cache = prs_cache or []

    def analyze(self, tr: TestResult) -> Classification | None:
        log = tr.log_excerpt or tr.error_message or ""
        suspect = []
        confidence = 0.55
        evidence = [f"Test stage={tr.stage or 'test'}", f"Status={tr.status}"]

        if self.pr_collector and self.prs_cache:
            scored = self.pr_collector.correlate(tr.name, self.prs_cache, log)
            # only keep ceph product PRs here (source!=cephci)
            suspect = [s for s in scored if s.get("source", "ceph") != "cephci"]
            if suspect:
                confidence = max(suspect[0]["confidence"], confidence)
                evidence.append(f"ceph/ceph PR correlation: {len(suspect)} suspect PR(s)")
                for s in suspect[:2]:
                    evidence.append(
                        f"  #{s['number']} ({s['component']}) conf={s['confidence']}: {s['title'][:80]}"
                    )
            else:
                evidence.append("No correlated merged ceph/ceph PR for this component/window")

        log_low = log.lower()
        if any(k in log_low for k in PRODUCT_LOG_SIGNALS):
            confidence = min(confidence + 0.15, 0.95)
            evidence.append("Log contains Ceph product/IO failure signal")

        # IO assertion failures from tests (Permission denied, CommandFailed) often product
        if any(k in log for k in ["Permission denied", "CommandFailed", "OperationFailedError", "AssertionError"]):
            confidence = min(confidence + 0.05, 0.95)
            evidence.append("Test observed product-side command/IO failure")

        action = (
            "Check suspect ceph/ceph PRs; if confirmed, file BZ and block promotion."
            if suspect
            else "No strong ceph/ceph PR match — triage manually (component logs / upstream tracker)."
        )
        return Classification(
            test_name=tr.name,
            category=FailureCategory.PRODUCT,
            subreason=SubReason.REGRESSION,
            confidence=confidence,
            evidence=evidence,
            suspect_prs=suspect,
            log_snippet=extract_error_snippet(log),
            suggested_action=action,
        )

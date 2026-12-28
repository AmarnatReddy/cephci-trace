"""Environment Analyzer"""
from __future__ import annotations
from .log_parser import classify_log, extract_error_snippet
from ..models.classification import Classification, FailureCategory, SubReason
from ..models.test_result import TestResult

STAGE_ENV = {"setup","deploy","bootstrap","install"}

class EnvironmentAnalyzer:
    name="environment"

    def analyze(self, tr: TestResult) -> Classification|None:
        stage = (tr.stage or "").lower()
        log = tr.log_excerpt or tr.error_message or ""

        # Heuristic 1: explicit setup failure
        res = classify_log(log, stage)
        if res["category"] == "environment":
            sub = res["subreason"]
            try:
                subreason = SubReason(sub)
            except ValueError:
                subreason = SubReason.SETUP
            return Classification(
                test_name=tr.name,
                category=FailureCategory.ENVIRONMENT,
                subreason=subreason,
                confidence=res["confidence"],
                evidence=res["evidence"] + [f"Error: {tr.error_message[:200]}"],
                log_snippet=extract_error_snippet(log),
                suggested_action=f"Auto-rerun: {sub} failure likely transient. Check infra/repo/image."
            )

        # Heuristic 2: stage field says setup even if log ambiguous
        if stage in STAGE_ENV and tr.status in ("FAILED","ERROR","FAILURE"):
            return Classification(
                test_name=tr.name,
                category=FailureCategory.ENVIRONMENT,
                subreason=SubReason.SETUP,
                confidence=0.65,
                evidence=[f"Stage={stage} failed", f"Status={tr.status}"],
                log_snippet=extract_error_snippet(log),
                suggested_action="Rerun setup phase; verify repo/image reachability."
            )
        return None

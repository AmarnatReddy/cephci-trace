"""Script Analyzer — cephci traceback + git history driven."""
from __future__ import annotations

from ..models.test_result import TestResult
from ..models.classification import Classification, FailureCategory, SubReason
from .log_parser import extract_error_snippet

HARNESS_PATH_MARKERS = ["cephci/", "cephci\\", "tests/", "/cli/", "utility/"]
HARD_IMPORT_ERRORS = ["ImportError", "ModuleNotFoundError", "SyntaxError", "IndentationError"]


def _is_harness_log(log: str) -> tuple[bool, str]:
    if not log:
        return False, ""
    low = log.lower()
    for k in HARD_IMPORT_ERRORS:
        if k in log:
            return True, f"Hard import error: {k}"
    has_tb = "traceback" in low
    has_cephci_file = "/cephci/" in low or "file \"tests/" in low or 'file "tests/' in low
    if has_tb and has_cephci_file and any(k in log for k in [
        "AttributeError", "KeyError", "TypeError", "NameError",
        "ImportError", "ModuleNotFoundError", "OperationFailedError", "CommandFailed",
    ]):
        # Exception originating in cephci tree — may still be product if only IO assert
        return True, "Traceback inside cephci checkout"
    if has_tb and any(m in low for m in HARNESS_PATH_MARKERS) and any(
        k in log for k in ["AttributeError", "KeyError", "TypeError", "NameError"]
    ):
        return True, "Harness path with exception"
    return False, ""


class ScriptAnalyzer:
    name = "script"

    def __init__(self, history_store=None, new_threshold_runs: int = 5, cephci_git=None):
        self.history = history_store
        self.new_threshold = new_threshold_runs
        self.cephci_git = cephci_git

    def _history_meta(self, tr: TestResult):
        is_new = False
        pass_rate = None
        total_runs = 0
        timeline = []
        owner = tr.owner or ""
        if self.history:
            meta = self.history.lookup(tr.name)
            if meta:
                total_runs = meta.get("total_runs", 0)
                passes = meta.get("passes", 0)
                pass_rate = passes / max(total_runs, 1)
                if total_runs < self.new_threshold:
                    is_new = True
                    owner = owner or meta.get("owner", "")
            else:
                is_new = True
            try:
                timeline = self.history.timeline(tr.name, n=6)
            except Exception:
                timeline = []
        return is_new, pass_rate, total_runs, timeline, owner

    def _cephci_evidence(self, tr: TestResult) -> dict:
        if not self.cephci_git:
            return {}
        log = tr.log_excerpt or tr.error_message or ""
        try:
            return self.cephci_git.analyze_log(log, test_name=tr.name)
        except Exception:
            return {}

    def analyze(self, tr: TestResult) -> Classification | None:
        log = tr.log_excerpt or tr.error_message or ""
        is_harness, reason = _is_harness_log(log)
        is_new, pass_rate, total_runs, timeline, owner = self._history_meta(tr)
        cg = self._cephci_evidence(tr)

        # Prefer owner from primary cephci TEST file, not harness lib
        if cg.get("owner"):
            # only override with test-file author when available
            primary = cg.get("primary") or {}
            if primary.get("is_test") or not owner:
                owner = cg["owner"]

        evidence = []
        if reason:
            evidence.append(f"Harness signal: {reason}")
        evidence.extend(cg.get("evidence") or [])

        suspect = list(cg.get("suspect_prs") or [])

        # Strong script: recent change on the TEST module that appears in traceback
        if cg.get("lean_script") and (is_harness or is_new):
            sub = SubReason.NEW_TEST if is_new else SubReason.HARNESS_BUG
            conf = 0.88 if is_new else 0.78
            primary = cg.get("primary") or {}
            evidence.insert(
                0,
                f"cephci script signal: recent change to {primary.get('path','test file')} "
                f"({primary.get('age_days','?')}d ago by {primary.get('author','unknown')})",
            )
            if pass_rate is not None:
                evidence.append(f"History: {total_runs} runs pass_rate={pass_rate:.0%}")
            else:
                evidence.append(f"History: new/unknown (<{self.new_threshold} runs)")
            return Classification(
                test_name=tr.name,
                category=FailureCategory.SCRIPT,
                subreason=sub,
                confidence=conf,
                evidence=evidence[:8],
                suspect_prs=suspect,
                log_snippet=extract_error_snippet(log),
                is_new_test=bool(is_new),
                owner=owner,
                history_pass_rate=pass_rate,
                history_timeline=timeline,
                history_total_runs=total_runs,
                suggested_action=(
                    f"Notify owner {owner or 'unknown'}: cephci test/harness recently changed "
                    f"({primary.get('path','')}). Validate script before product BZ."
                ),
            )

        # Classic harness + new without git lean — still script but lower conf if harness-only recent
        if is_harness and is_new and not cg.get("lean_product"):
            if cg.get("recent_harness_only"):
                # Don't over-claim script when only ceph/ceph.py changed
                evidence.append("Recent harness-only change — classification deferred to product unless stronger script signal")
                return None
            evidence.append(
                f"Test new: <{self.new_threshold} runs"
                + (f" (pass_rate={pass_rate:.0%} total={total_runs})" if pass_rate is not None else "")
            )
            return Classification(
                test_name=tr.name,
                category=FailureCategory.SCRIPT,
                subreason=SubReason.NEW_TEST,
                confidence=0.72,
                evidence=evidence[:8],
                suspect_prs=suspect,
                log_snippet=extract_error_snippet(log),
                is_new_test=True,
                owner=owner,
                history_pass_rate=pass_rate,
                history_timeline=timeline,
                history_total_runs=total_runs,
                suggested_action=f"Notify owner {owner or 'unknown'}: new test needs validation.",
            )

        if is_harness and not is_new and cg.get("lean_script"):
            return Classification(
                test_name=tr.name,
                category=FailureCategory.SCRIPT,
                subreason=SubReason.HARNESS_BUG,
                confidence=0.7,
                evidence=evidence[:8] + [
                    f"History pass_rate={pass_rate:.0%} ({total_runs} runs)" if pass_rate is not None else "History n/a"
                ],
                suspect_prs=suspect,
                log_snippet=extract_error_snippet(log),
                is_new_test=False,
                owner=owner,
                history_pass_rate=pass_rate,
                history_timeline=timeline,
                history_total_runs=total_runs,
                suggested_action="Rerun: harness/test change may be flaky. If rerun fails, file script bug.",
            )

        return None

    def enrich_new_flag(self, classification: Classification, tr: TestResult) -> Classification:
        """Attach cephci evidence/PRs even when category stayed product/env."""
        if self.history:
            meta = self.history.lookup(tr.name)
            try:
                timeline = self.history.timeline(tr.name, n=6)
                classification.history_timeline = timeline
                if meta:
                    classification.history_total_runs = meta.get("total_runs", 0)
                    classification.history_pass_rate = meta.get("passes", 0) / max(meta.get("total_runs", 1), 1)
            except Exception:
                pass
            if classification.category != FailureCategory.SCRIPT:
                if meta is None or meta.get("total_runs", 0) == 0:
                    classification.evidence.append("Test not found in history (possible new test)")

        cg = self._cephci_evidence(tr)
        for line in cg.get("evidence") or []:
            if line not in classification.evidence:
                classification.evidence.append(line)
        # Attach cephci PRs alongside product PRs (tagged source=cephci)
        existing = {p.get("number") for p in classification.suspect_prs}
        for pr in cg.get("suspect_prs") or []:
            if pr.get("number") not in existing:
                classification.suspect_prs.append(pr)
        if not classification.owner and cg.get("owner"):
            classification.owner = cg["owner"]
        # Cap evidence length for report readability
        classification.evidence = classification.evidence[:10]
        return classification

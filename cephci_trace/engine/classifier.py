"""Core classification engine orchestrating analyzers — now with LLM hybrid."""
from __future__ import annotations
from datetime import datetime, timezone
from ..models.test_result import TestSuiteResult, TestResult
from ..models.classification import Classification, ClassificationResult, FailureCategory
from ..analyzers.environment import EnvironmentAnalyzer
from ..analyzers.script import ScriptAnalyzer
from ..analyzers.product import ProductAnalyzer

class TraceEngine:
    def __init__(self, config: dict|None=None, pr_collector=None, prs_cache: list|None=None, history_store=None, use_llm: bool=False, cephci_git=None, run_timeline=None):
        self.config = config or {}
        self.pr_collector = pr_collector
        self.prs_cache = prs_cache or []
        self.history = history_store
        self.use_llm = use_llm
        self.run_timeline = run_timeline
        self.timeline_n = int((config or {}).get("history", {}).get("timeline_runs", 6))

        new_thr = (config.get("history",{}).get("new_threshold_runs",5) if config else 5)
        if cephci_git is None:
            try:
                from ..collectors.cephci_git import CephciGitCollector
                gh = (config or {}).get("github", {})
                cephci_git = CephciGitCollector(
                    repo=gh.get("cephci_repo", "red-hat-storage/cephci"),
                    repo_path=gh.get("cephci_path"),
                    github_token=gh.get("token", ""),
                    api_base=gh.get("api_base", "https://api.github.com"),
                    recent_days=int((config or {}).get("classification", {}).get("cephci_recent_days", 45)),
                )
            except Exception:
                cephci_git = None
        self.cephci_git = cephci_git
        self.env_analyzer = EnvironmentAnalyzer()
        self.script_analyzer = ScriptAnalyzer(history_store=history_store, new_threshold_runs=new_thr, cephci_git=cephci_git)
        self.product_analyzer = ProductAnalyzer(pr_collector=pr_collector, prs_cache=self.prs_cache)

        # lazy LLM — only init if enabled
        self.llm_analyzer = None
        if use_llm:
            try:
                from ..analyzers.llm import LLMAnalyzer
                self.llm_analyzer = LLMAnalyzer(config=config, history_store=history_store)
            except Exception:
                self.llm_analyzer = None

    def classify_suite(self, suite: TestSuiteResult, progress_cb=None) -> ClassificationResult:
        out = ClassificationResult(
            build_job=suite.job_name,
            build_number=suite.build_number,
            build_info={"job": suite.job_name, "number": suite.build_number, "version": getattr(suite.build_info,"version",""), "url": getattr(suite.build_info,"build_url","")},
            generated_at=datetime.now(timezone.utc).isoformat(),
        )
        # Prefer full version/run id for timeline anchoring when available
        bi = suite.build_info
        self._current_build = str(suite.build_number or "")
        if bi and getattr(bi, "version", "") and "/" not in self._current_build:
            # e.g. version=21.1.1-28, number=22 → 21.1.1-28/22
            ver = str(bi.version)
            num = str(suite.build_number)
            if num and not num.startswith(ver):
                self._current_build = f"{ver}/{num}" if "/" not in ver else ver
            elif "/" in ver:
                self._current_build = ver
        failures = suite.failures if suite.results else []
        total = len(failures)
        for i, tr in enumerate(failures, 1):
            if progress_cb:
                try:
                    model = ""
                    if self.use_llm and self.llm_analyzer:
                        model = f" · {getattr(self.llm_analyzer, 'model', 'llm')}"
                    progress_cb("classify", f"{i}/{total}: {tr.name}{model}", i - 1, total)
                except Exception:
                    pass
            c = self._classify_one(tr)
            # Always attach log link + ensure timeline enrichment for HTML report
            if not c.log_url:
                c.log_url = getattr(tr, "log_url", "") or ""
            if not c.log_snippet:
                from ..analyzers.log_parser import extract_error_snippet
                c.log_snippet = extract_error_snippet(tr.log_excerpt or tr.error_message or "")
            # Prefer xunit-backed last-N real runs over synthetic/NOT_FOUND history
            c.history_timeline = self._timeline_for(tr, c)
            if c.history_timeline:
                passes = sum(1 for h in c.history_timeline if (h.get("status") or "").upper() == "PASS")
                c.history_total_runs = len(c.history_timeline)
                c.history_pass_rate = passes / max(len(c.history_timeline), 1)
            elif self.history:
                try:
                    meta = self.history.lookup(tr.name)
                    if meta and c.history_total_runs == 0:
                        c.history_total_runs = meta.get("total_runs", 0)
                        c.history_pass_rate = meta.get("passes", 0) / max(meta.get("total_runs", 1), 1)
                except Exception:
                    pass
            out.classifications.append(c)
            if progress_cb:
                try:
                    progress_cb("classify", f"{i}/{total}: {tr.name}", i, total)
                except Exception:
                    pass
        return out

    def _timeline_for(self, tr: TestResult, c: Classification) -> list:
        n = self.timeline_n
        build = str(getattr(self, "_current_build", "") or "")
        # build number often on classification result; fall back to empty
        if self.run_timeline:
            try:
                return self.run_timeline.timeline_for(
                    tr.name,
                    n=n,
                    include_current_build=build or None,
                    current_status="FAIL",
                )
            except Exception:
                pass
        if c.history_timeline:
            from ..collectors.run_timeline import sanitize_timeline
            return sanitize_timeline(c.history_timeline, n=n)
        if self.history:
            try:
                return self.history.timeline(tr.name, n=n)
            except Exception:
                pass
        return []

    def _classify_one(self, tr: TestResult) -> Classification:
        # Priority: clear env → clear harness script → LLM (when enabled) → heuristics
        c = self.env_analyzer.analyze(tr)
        if c and c.confidence >= 0.85:
            c = self.script_analyzer.enrich_new_flag(c, tr)
            c.evidence = [f"classifier: environment"] + list(c.evidence or [])
            return c

        c2 = self.script_analyzer.analyze(tr)
        # Only skip LLM for strong harness-bug signals; new_test alone is still ambiguous
        if (
            c2
            and c2.confidence >= 0.85
            and c2.subreason
            and c2.subreason.value == "harness_bug"
            and not self.use_llm
        ):
            c2.evidence = [f"classifier: script"] + list(c2.evidence or [])
            return c2
        if (
            c2
            and c2.confidence >= 0.9
            and c2.subreason
            and c2.subreason.value == "harness_bug"
        ):
            c2.evidence = [f"classifier: script"] + list(c2.evidence or [])
            return c2

        if self.use_llm and self.llm_analyzer:
            llm_c = self.llm_analyzer.analyze(tr, suspect_prs=self._get_suspect_for_llm(tr))
            if llm_c and llm_c.confidence >= 0.55:
                llm_c.evidence = [f"classifier: llm ({self.llm_analyzer.model})"] + list(
                    llm_c.evidence or []
                )
                self._llm_hits = getattr(self, "_llm_hits", 0) + 1
                return self.script_analyzer.enrich_new_flag(llm_c, tr)
            self._llm_misses = getattr(self, "_llm_misses", 0) + 1

        if c2 and c2.confidence >= 0.75:
            c2.evidence = [f"classifier: script"] + list(c2.evidence or [])
            return c2
        if c:
            c = self.script_analyzer.enrich_new_flag(c, tr)
            c.evidence = [f"classifier: environment"] + list(c.evidence or [])
            return c

        c3 = self.product_analyzer.analyze(tr)
        c3 = self.script_analyzer.enrich_new_flag(c3, tr)
        c3.evidence = [f"classifier: product"] + list(c3.evidence or [])
        return c3

    def _get_suspect_for_llm(self, tr: TestResult) -> list[dict]:
        out = []
        if self.pr_collector and self.prs_cache:
            try:
                out.extend(self.pr_collector.correlate(tr.name, self.prs_cache, tr.log_excerpt or ""))
            except Exception:
                pass
        if self.cephci_git:
            try:
                cg = self.cephci_git.analyze_log(tr.log_excerpt or tr.error_message or "", test_name=tr.name)
                out.extend(cg.get("suspect_prs") or [])
            except Exception:
                pass
        return out

    def summarize(self, result: ClassificationResult) -> dict:
        s = result.summary()
        rerun_env = result.by_category(FailureCategory.ENVIRONMENT)
        rerun_script_flaky = [c for c in result.by_category(FailureCategory.SCRIPT) if c.subreason and c.subreason.value in ("flaky","harness_bug")]
        llm_labeled = sum(
            1
            for c in result.classifications
            if any(str(e).startswith("classifier: llm") for e in (c.evidence or []))
        )
        return {
            **s,
            "rerun_candidates": [c.test_name for c in rerun_env + rerun_script_flaky],
            "new_tests": [c.test_name for c in result.classifications if c.is_new_test],
            "product_suspects": sum(len(c.suspect_prs) for c in result.classifications),
            "llm_used": self.use_llm and self.llm_analyzer is not None,
            "llm_classified": llm_labeled,
            "llm_hits": getattr(self, "_llm_hits", 0),
            "llm_misses": getattr(self, "_llm_misses", 0),
        }

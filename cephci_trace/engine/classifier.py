"""Core classification engine orchestrating analyzers — now with LLM hybrid."""
from __future__ import annotations
from datetime import datetime, timezone
from ..models.test_result import TestSuiteResult, TestResult
from ..models.classification import Classification, ClassificationResult, FailureCategory
from ..analyzers.environment import EnvironmentAnalyzer
from ..analyzers.script import ScriptAnalyzer
from ..analyzers.product import ProductAnalyzer

class TraceEngine:
    def __init__(self, config: dict|None=None, pr_collector=None, prs_cache: list|None=None, history_store=None, use_llm: bool=False):
        self.config = config or {}
        self.pr_collector = pr_collector
        self.prs_cache = prs_cache or []
        self.history = history_store
        self.use_llm = use_llm

        new_thr = (config.get("history",{}).get("new_threshold_runs",5) if config else 5)
        self.env_analyzer = EnvironmentAnalyzer()
        self.script_analyzer = ScriptAnalyzer(history_store=history_store, new_threshold_runs=new_thr)
        self.product_analyzer = ProductAnalyzer(pr_collector=pr_collector, prs_cache=self.prs_cache)

        # lazy LLM — only init if enabled
        self.llm_analyzer = None
        if use_llm:
            try:
                from ..analyzers.llm import LLMAnalyzer
                self.llm_analyzer = LLMAnalyzer(config=config, history_store=history_store)
            except Exception:
                self.llm_analyzer = None

    def classify_suite(self, suite: TestSuiteResult) -> ClassificationResult:
        out = ClassificationResult(
            build_job=suite.job_name,
            build_number=suite.build_number,
            build_info={"job": suite.job_name, "number": suite.build_number, "version": getattr(suite.build_info,"version",""), "url": getattr(suite.build_info,"build_url","")},
            generated_at=datetime.now(timezone.utc).isoformat(),
        )
        failures = suite.failures if suite.results else []
        for tr in failures:
            c = self._classify_one(tr)
            out.classifications.append(c)
        return out

    def _classify_one(self, tr: TestResult) -> Classification:
        # Priority: Environment (deterministic high conf) > LLM (ambiguous) > Script heuristic > Product default
        # 1. Env — deterministic, no LLM needed
        c = self.env_analyzer.analyze(tr)
        if c and c.confidence >= 0.75:
            c = self.script_analyzer.enrich_new_flag(c, tr)
            return c
        # keep env at low conf for LLM to potentially override if needed, but usually we trust env
        if c:
            # stash low-conf env, but still try LLM for second opinion if enabled
            if not self.use_llm or not self.llm_analyzer:
                c = self.script_analyzer.enrich_new_flag(c, tr)
                return c
            # else fall through to LLM

        # 2. LLM hybrid for ambiguous (product vs script)
        if self.use_llm and self.llm_analyzer:
            llm_c = self.llm_analyzer.analyze(tr, suspect_prs=self._get_suspect_for_llm(tr))
            if llm_c and llm_c.confidence >= 0.55:
                # LLM wins for ambiguous; enrich but don't override env high-conf
                return llm_c

        # 3. Script heuristic
        c2 = self.script_analyzer.analyze(tr)
        if c2:
            return c2

        # 4. If we had low-conf env pending, return it now
        if c:
            return c

        # 5. Product (default bucket)
        c3 = self.product_analyzer.analyze(tr)
        c3 = self.script_analyzer.enrich_new_flag(c3, tr)
        # LLM fallback: if product low confidence and LLM available, use it
        if self.use_llm and c3.confidence < 0.65 and self.llm_analyzer:
            llm_c = self.llm_analyzer.analyze(tr, suspect_prs=c3.suspect_prs)
            if llm_c:
                return llm_c
        return c3

    def _get_suspect_for_llm(self, tr: TestResult) -> list[dict]:
        if self.pr_collector and self.prs_cache:
            try:
                return self.pr_collector.correlate(tr.name, self.prs_cache, tr.log_excerpt or "")
            except Exception:
                return []
        return []

    def summarize(self, result: ClassificationResult) -> dict:
        s = result.summary()
        rerun_env = result.by_category(FailureCategory.ENVIRONMENT)
        rerun_script_flaky = [c for c in result.by_category(FailureCategory.SCRIPT) if c.subreason and c.subreason.value in ("flaky","harness_bug")]
        return {
            **s,
            "rerun_candidates": [c.test_name for c in rerun_env + rerun_script_flaky],
            "new_tests": [c.test_name for c in result.classifications if c.is_new_test],
            "product_suspects": sum(len(c.suspect_prs) for c in result.classifications),
            "llm_used": self.use_llm and self.llm_analyzer is not None,
        }

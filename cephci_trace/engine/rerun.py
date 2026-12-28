"""Rerun orchestrator — triggers Jenkins rerun for env/flaky failures."""
from __future__ import annotations
from ..models.classification import ClassificationResult, FailureCategory
from ..utils.jenkins_api import trigger_jenkins_build

class RerunManager:
    def __init__(self, config: dict, jenkins_collector=None):
        self.config=config
        self.jenkins=jenkins_collector
        self.jenkins_url = config.get("jenkins",{}).get("url","")
        self.jenkins_user = config.get("jenkins",{}).get("user","")
        self.jenkins_token = config.get("jenkins",{}).get("token","")
        self.rerun_param = config.get("rerun",{}).get("jenkins_rerun_param","RERUN_TESTS")
        self.enabled = config.get("rerun",{}).get("enabled", True)
        self.mode = config.get("rerun",{}).get("mode","selective")

    def candidates(self, result: ClassificationResult) -> list:
        cands=[]
        for c in result.classifications:
            if c.category == FailureCategory.ENVIRONMENT:
                cands.append(c)
            elif c.category == FailureCategory.SCRIPT and c.subreason and c.subreason.value in ("flaky","harness_bug"):
                cands.append(c)
        return cands

    def trigger(self, job: str, build: int|str, result: ClassificationResult) -> dict:
        if not self.enabled:
            return {"triggered": False, "reason": "rerun disabled in config"}
        cands = self.candidates(result)
        if not cands:
            return {"triggered": False, "reason": "no rerun candidates"}

        test_list = ",".join(c.test_name for c in cands)
        params = {self.rerun_param: test_list, "TRACE_RERUN_OF": str(build), "TRACE_REASON": "auto-rerun env/flaky"}

        # try via collector
        queue_url=""
        try:
            if self.jenkins and hasattr(self.jenkins, "trigger_rerun"):
                queue_url = self.jenkins.trigger_rerun(job, params=params)
            else:
                resp = trigger_jenkins_build(self.jenkins_url, job, params, self.jenkins_user, self.jenkins_token)
                queue_url = resp.get("location","")
        except Exception as e:
            return {"triggered": False, "error": str(e), "tests": test_list}

        # mark classifications
        for c in cands:
            c.rerun_triggered=True
            c.rerun_build=queue_url

        result.reruns.append({"job": job, "build": build, "queue_url": queue_url, "tests": test_list, "count": len(cands), "mode": self.mode})
        return {"triggered": True, "queue_url": queue_url, "tests": test_list, "count": len(cands)}

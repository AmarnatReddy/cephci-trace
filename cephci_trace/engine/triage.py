"""High-level triage pipeline — now with log-server + LLM hybrid."""
from __future__ import annotations
import pathlib
from ..collectors.jenkins import JenkinsCollector
from ..collectors.manifest import ManifestCollector
from ..collectors.ceph_prs import CephPRCollector
from ..collectors.log_server import LogServerCollector
from ..storage.history_store import HistoryStore
from ..engine.classifier import TraceEngine
from ..engine.rerun import RerunManager

def run_triage(
    job: str,
    build: int|str,
    manifest_url: str,
    channel: str="nightly",
    prev_build: str|None=None,
    config: dict|None=None,
    jenkins_url: str|None=None,
    jenkins_user: str|None=None,
    jenkins_token: str|None=None,
    github_token: str|None=None,
    local_junit: str|None=None,
    trace_json: str|None=None,
    log_base: str|None=None,
    do_rerun: bool=False,
) -> dict:
    cfg=config or {}
    jenkins=None
    suite=None

    # 1) Prefer explicit local files (offline)
    if trace_json and pathlib.Path(trace_json).exists():
        jc=JenkinsCollector("http://dummy")
        suite=jc.load_trace_json(trace_json)
    elif local_junit and pathlib.Path(local_junit).exists():
        jc=JenkinsCollector("http://dummy")
        results=jc.parse_local_junit(local_junit)
        from ..models.test_result import TestSuiteResult, BuildInfo
        suite=TestSuiteResult(job_name=job, build_number=build, build_info=BuildInfo(job_name=job, build_number=build), results=results)
    # 2) Log server (http://9.11.121.102/logs/<job>/<build>/)
    elif log_base:
        lsc=LogServerCollector(base_url=log_base)
        suite=lsc.fetch_suite(job, build)
        # also attach jenkins collector for rerun (needs jenkins_url)
        if jenkins_url:
            jenkins=JenkinsCollector(jenkins_url, jenkins_user or "", jenkins_token or "")
    # 3) Jenkins API
    elif jenkins_url:
        jenkins=JenkinsCollector(jenkins_url, jenkins_user or "", jenkins_token or "")
        try:
            suite=jenkins.fetch_suite(job, build)
        except Exception as e:
            from ..models.test_result import TestSuiteResult
            suite=TestSuiteResult(job_name=job, build_number=build)
            suite.results=[]
    else:
        from ..models.test_result import TestSuiteResult, BuildInfo
        suite=TestSuiteResult(job_name=job, build_number=build, build_info=BuildInfo(job_name=job, build_number=build), results=[])

    # manifest
    manifest_data=None
    curr_build=None
    prev_build_data=None
    if manifest_url:
        try:
            mc=ManifestCollector(manifest_url, channel=channel)
            manifest_data=mc.fetch()
            curr_build=mc.resolve_build(prev_build or channel)
            prev_build_data=mc.prev_build(curr_build.get("version","") if isinstance(curr_build, dict) else "")
        except Exception as e:
            manifest_data={"error": str(e)}

    # ceph PRs
    prs=[]
    pr_col=None
    if github_token or cfg.get("github",{}).get("token"):
        tok=github_token or cfg.get("github",{}).get("token","")
        pr_col=CephPRCollector(github_token=tok, ceph_repo=cfg.get("github",{}).get("ceph_repo","ceph/ceph"))
        if curr_build and prev_build_data:
            from_tag = f"v{prev_build_data.get('version','')}" if prev_build_data else None
            to_tag   = f"v{curr_build.get('version','')}" if curr_build else None
            if from_tag and to_tag:
                try:
                    prs=pr_col.prs_between_tags(from_tag, to_tag)
                except Exception:
                    prs=[]
        # explicit override via config: ceph_pr.from_tag/to_tag
        if not prs and cfg.get("ceph_pr",{}).get("from_tag"):
            try:
                prs=pr_col.prs_between_tags(cfg["ceph_pr"]["from_tag"], cfg["ceph_pr"]["to_tag"])
            except Exception:
                pass

    # history
    hist_cfg=cfg.get("history",{})
    history=HistoryStore(backend=hist_cfg.get("backend","sqlite"), sqlite_path=hist_cfg.get("sqlite_path",".trace/history.db"), json_path=hist_cfg.get("json_path",".trace/history.json"))

    # engine — now with LLM hybrid if enabled
    llm_cfg = cfg.get("llm", {})
    use_llm = llm_cfg.get("enabled", False)
    engine=TraceEngine(config=cfg, pr_collector=pr_col, prs_cache=prs, history_store=history, use_llm=use_llm)

    classification=engine.classify_suite(suite)

    # rerun (via Jenkins API — needs jenkins collector)
    rerun_info=None
    if do_rerun and jenkins:
        rm=RerunManager(cfg, jenkins_collector=jenkins)
        rerun_info=rm.trigger(job, build, classification)
    elif do_rerun and not jenkins and jenkins_url:
        # fallback: try direct API without suite fetch
        try:
            jenkins=JenkinsCollector(jenkins_url, jenkins_user or "", jenkins_token or "")
            rm=RerunManager(cfg, jenkins_collector=jenkins)
            rerun_info=rm.trigger(job, build, classification)
        except Exception as e:
            rerun_info={"triggered": False, "error": str(e)}

    return {
        "suite": suite,
        "classification": classification,
        "manifest": manifest_data,
        "curr_build": curr_build,
        "prev_build": prev_build_data,
        "prs": prs,
        "rerun": rerun_info,
        "summary": engine.summarize(classification),
    }

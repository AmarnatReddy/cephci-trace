"""FastAPI webhook for Jenkins post stage — runs TRC on 10.64.66.91 with model."""
from __future__ import annotations
import pathlib
from fastapi import FastAPI, BackgroundTasks
from pydantic import BaseModel
from .config import load_config
from .engine.triage import run_triage
from .reporters.json_report import JSONReporter
from .reporters.html import HTMLReporter

app = FastAPI(title="cephci-trace", version="0.1.0")
cfg = load_config()

class AnalyzeReq(BaseModel):
    job: str
    build: str|int
    channel: str = "nightly"
    prev_build: str|None = None
    log_base: str|None = None  # http://9.11.121.102/logs

@app.get("/health")
def health():
    return {"status": "ok", "model": cfg.get("llm",{}).get("model","heuristic-only")}

@app.post("/analyze")
def analyze(req: AnalyzeReq, bg: BackgroundTasks):
    # run_triage now supports log_server fallback
    # we dispatch in background and return immediate
    result = run_triage(
        job=req.job, build=req.build,
        manifest_url=cfg.get("manifest",{}).get("url"),
        channel=req.channel, prev_build=req.prev_build,
        config=cfg,
        jenkins_url=cfg.get("jenkins",{}).get("url"),
        jenkins_user=cfg.get("jenkins",{}).get("user"),
        jenkins_token=cfg.get("jenkins",{}).get("token"),
        github_token=cfg.get("github",{}).get("token"),
        do_rerun=True,
    )
    # write reports to /var/www/trace
    out = pathlib.Path(cfg.get("report",{}).get("output_dir","/var/www/trace")) / f"trace-{req.build}"
    out.mkdir(parents=True, exist_ok=True)
    jr, hr = JSONReporter(), HTMLReporter()
    extra = {"version": "0.1.0", "manifest_channel": req.channel}
    jr.write(result["classification"], out/"trace.json", extra=extra)
    hr.render(result["classification"], extra=extra, output_dir=out)
    return {"status": "done", "report": f"/trace/trace-{req.build}/index.html", "summary": result["summary"], "rerun": result["rerun"]}

@app.get("/reports/{job}/{build}")
def get_report(job: str, build: str):
    p = pathlib.Path(cfg.get("report",{}).get("output_dir","/var/www/trace")) / f"trace-{build}" / "trace.json"
    if p.exists():
        import json
        return json.loads(p.read_text())
    return {"error": "not found"}

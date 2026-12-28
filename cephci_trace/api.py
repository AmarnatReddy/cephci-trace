"""FastAPI + web UI for generating TRC reports on the analysis host."""
from __future__ import annotations

import json
import os
import pathlib
import threading
import traceback
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import BackgroundTasks, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import load_config
from .engine.triage import run_triage
from .reporters.html import HTMLReporter
from .reporters.json_report import JSONReporter
from .utils.log_paths import infer_job_kind, normalize_log_url, parse_ibm_logs_url


def _load_trace_env() -> None:
    """Load config/trace.env into process env (API keys for LLM)."""
    for cand in (
        pathlib.Path("config/trace.env"),
        pathlib.Path("/opt/cephci-trace/config/trace.env"),
        pathlib.Path(__file__).resolve().parent.parent / "config" / "trace.env",
    ):
        if not cand.is_file():
            continue
        for line in cand.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip("'").strip('"')
            if k and k not in os.environ:
                os.environ[k] = v
        break


_load_trace_env()

app = FastAPI(title="cephci-trace", version="0.2.0")
cfg = load_config()

REPORT_ROOT = pathlib.Path(cfg.get("report", {}).get("output_dir", "/var/www/trace"))
REPORT_ROOT.mkdir(parents=True, exist_ok=True)

# in-memory job tracker (single-host UI)
_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()


class AnalyzeReq(BaseModel):
    job: str
    build: str | int
    channel: str = "nightly"
    prev_build: str | None = None
    log_base: str | None = None
    job_kind: str | None = None
    with_llm: bool = False
    do_rerun: bool = False
    output_name: str | None = None


def _slug(job: str, build: str | int, job_kind: str) -> str:
    j = "".join(c if c.isalnum() or c in "-_." else "-" for c in str(job))
    b = str(build).replace("/", "-")
    return f"trace-{job_kind}-{j}-{b}"


def _list_reports(limit: int = 40) -> list[dict]:
    rows = []
    if not REPORT_ROOT.is_dir():
        return rows
    for p in sorted(REPORT_ROOT.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not p.is_dir() or not (p / "index.html").exists():
            continue
        summary = {}
        tj = p / "trace.json"
        if tj.exists():
            try:
                data = json.loads(tj.read_text())
                summary = data.get("summary") or {}
                build = data.get("build") or {}
            except Exception:
                build = {}
        else:
            build = {}
        rows.append(
            {
                "name": p.name,
                "url": f"/reports/{p.name}/index.html",
                "mtime": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(),
                "job": build.get("job", ""),
                "build": build.get("number", ""),
                "failures": summary.get("total_failures"),
                "by_category": summary.get("by_category") or {},
            }
        )
        if len(rows) >= limit:
            break
    return rows


# Ordered pipeline steps shown in the UI (id → label)
_PROGRESS_STEPS = [
    ("prepare", "Prepare job"),
    ("fetch_suite", "Fetch test results"),
    ("manifest", "Fetch manifest"),
    ("prs", "Collect Ceph PRs"),
    ("timeline_index", "Scan xunit history"),
    ("classify", "Classify failures"),
    ("enrich_timeline", "Enrich timelines"),
    ("write_report", "Write HTML report"),
]
_STEP_INDEX = {sid: i for i, (sid, _) in enumerate(_PROGRESS_STEPS)}


def _set_progress(
    job_id: str,
    step: str,
    detail: str | None = None,
    done: int | None = None,
    total: int | None = None,
) -> None:
    idx = _STEP_INDEX.get(step, 0)
    n = len(_PROGRESS_STEPS)
    # Base percent from completed prior steps; refine with done/total inside step
    base = int(100 * idx / n)
    span = int(100 / n)
    if done is not None and total and total > 0:
        pct = min(99, base + int(span * done / total))
    else:
        pct = min(99, base + max(1, span // 4))
    label = dict(_PROGRESS_STEPS).get(step, step)
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return
        started = job.get("started_at")
        elapsed = 0
        if started:
            try:
                t0 = datetime.fromisoformat(started)
                elapsed = int((datetime.now(timezone.utc) - t0).total_seconds())
            except Exception:
                elapsed = 0
        job.update(
            {
                "step": step,
                "step_label": label,
                "step_index": idx + 1,
                "step_total": n,
                "detail": detail or "",
                "percent": pct,
                "elapsed_s": elapsed,
                "steps": [
                    {
                        "id": sid,
                        "label": lab,
                        "state": (
                            "done"
                            if i < idx
                            else ("active" if i == idx else "pending")
                        ),
                    }
                    for i, (sid, lab) in enumerate(_PROGRESS_STEPS)
                ],
            }
        )


def _run_analyze(job_id: str, req: AnalyzeReq) -> None:
    with _JOBS_LOCK:
        _JOBS[job_id]["status"] = "running"
        _JOBS[job_id]["started_at"] = datetime.now(timezone.utc).isoformat()
    _set_progress(job_id, "prepare", "Resolving job kind and config…")

    try:
        local_cfg = dict(cfg)
        local_cfg.setdefault("history", {})
        log_base = normalize_log_url(
            req.log_base or local_cfg.get("log_server", {}).get("base_url") or ""
        ) or None
        ibm = parse_ibm_logs_url(log_base or "")
        kind = (
            req.job_kind
            or (ibm or {}).get("job_kind")
            or infer_job_kind(job_name=req.job, path=log_base or "")
        )
        local_cfg["history"]["job_kind"] = kind
        # Checkbox must force on/off (yaml may have enabled:true by default)
        local_cfg.setdefault("llm", {})
        local_cfg["llm"]["enabled"] = bool(req.with_llm)
        # Prefer env key if yaml expansion left it empty
        if not local_cfg["llm"].get("api_key"):
            local_cfg["llm"]["api_key"] = (
                os.environ.get("LLM_API_KEY")
                or os.environ.get("ANTHROPIC_API_KEY")
                or ""
            )

        job_name = req.job
        build_id = str(req.build)
        if ibm:
            build_id = ibm["build_id"]
            if (not job_name) or (job_name.startswith("sanity-") and kind == "regression"):
                job_name = ibm.get("component") or ibm.get("job_kind") or job_name
            log_base = ibm.get("http_logs") or log_base

        eta_hint = (
            "LLM on — often 5–20+ min"
            if req.with_llm
            else "usually 1–4 min (history scan is the slow step)"
        )
        if req.with_llm and not local_cfg["llm"].get("api_key"):
            _set_progress(
                job_id,
                "prepare",
                "WARNING: LLM enabled but no API key in env — will fall back to heuristics",
            )
        llm_model = local_cfg.get("llm", {}).get("model", "") if req.with_llm else ""
        llm_base = local_cfg.get("llm", {}).get("api_base", "") if req.with_llm else ""
        _set_progress(job_id, "prepare", f"kind={kind}; build={build_id}; {eta_hint}")
        with _JOBS_LOCK:
            _JOBS[job_id]["job"] = job_name
            _JOBS[job_id]["build"] = build_id
            _JOBS[job_id]["llm_enabled"] = bool(req.with_llm)
            _JOBS[job_id]["llm_model"] = llm_model
            _JOBS[job_id]["llm_api_base"] = llm_base
            _JOBS[job_id]["llm_key_present"] = bool(local_cfg.get("llm", {}).get("api_key")) if req.with_llm else False

        def on_progress(step: str, detail: str | None = None, done: int | None = None, total: int | None = None) -> None:
            if step == "classify" and req.with_llm and llm_model:
                detail = f"{detail or ''} · model={llm_model}".strip(" ·")
            _set_progress(job_id, step, detail, done, total)

        result = run_triage(
            job=job_name,
            build=build_id,
            manifest_url=local_cfg.get("manifest", {}).get("url"),
            channel=req.channel,
            prev_build=req.prev_build,
            config=local_cfg,
            jenkins_url=local_cfg.get("jenkins", {}).get("url"),
            jenkins_user=local_cfg.get("jenkins", {}).get("user"),
            jenkins_token=local_cfg.get("jenkins", {}).get("token"),
            github_token=local_cfg.get("github", {}).get("token"),
            log_base=log_base,
            do_rerun=req.do_rerun,
            progress_cb=on_progress,
        )

        out_name = req.output_name or _slug(job_name, build_id.replace("/", "-"), kind)
        if req.with_llm and not out_name.endswith("-llm"):
            out_name = f"{out_name}-llm"
        out = REPORT_ROOT / out_name
        out.mkdir(parents=True, exist_ok=True)

        classification = result["classification"]
        # Enrich timelines from xunit if engine didn't (offline / missing mount)
        _set_progress(job_id, "enrich_timeline", "Refreshing last-N run timelines…")
        try:
            from .collectors.run_timeline import RunTimelineIndex

            timeline_log_base = log_base or "http://9.11.121.102/logs"
            if "/IBM/" in timeline_log_base:
                timeline_log_base = normalize_log_url(timeline_log_base.split("/IBM/")[0])
            idx = RunTimelineIndex(
                mount_root=local_cfg.get("history", {}).get("mount_root")
                or local_cfg.get("log_server", {}).get("mount_root")
                or "/mnt/cephci",
                job_kind=kind,
                job_kinds=(kind,),
                log_base=timeline_log_base or "http://9.11.121.102/logs",
                max_runs_scan=int(local_cfg.get("history", {}).get("timeline_scan_runs", 80)),
            )
            n = int(local_cfg.get("history", {}).get("timeline_runs", 6))
            current = build_id
            items = classification.classifications
            for i, c in enumerate(items, 1):
                tl = idx.timeline_for(c.test_name, n=n, include_current_build=current, current_status="FAIL")
                if tl:
                    c.history_timeline = tl
                    rate, total = idx.pass_rate(tl)
                    c.history_pass_rate = rate
                    c.history_total_runs = total
                if i == 1 or i == len(items) or i % 5 == 0:
                    _set_progress(
                        job_id,
                        "enrich_timeline",
                        f"{i}/{len(items)} timelines",
                        i,
                        max(len(items), 1),
                    )
        except Exception:
            pass

        _set_progress(job_id, "write_report", "Writing JSON + HTML…")
        extra = {
            "version": "0.2.0-ui",
            "manifest_channel": req.channel,
            "job_kind": kind,
            "log_base": log_base,
            "build_id": build_id,
            "component": (ibm or {}).get("component") or "",
            "llm_enabled": bool(req.with_llm),
            "llm_model": local_cfg.get("llm", {}).get("model", ""),
            "llm_key_present": bool(local_cfg.get("llm", {}).get("api_key")),
        }
        JSONReporter().write(classification, out / "trace.json", extra=extra)
        HTMLReporter().render(classification, extra=extra, output_dir=out)

        summary = result.get("summary") or classification.summary()
        with _JOBS_LOCK:
            started = _JOBS[job_id].get("started_at")
            elapsed = 0
            if started:
                try:
                    elapsed = int(
                        (datetime.now(timezone.utc) - datetime.fromisoformat(started)).total_seconds()
                    )
                except Exception:
                    elapsed = 0
            _JOBS[job_id].update(
                {
                    "status": "done",
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "report_url": f"/reports/{out_name}/index.html",
                    "report_dir": out_name,
                    "summary": summary,
                    "kind": kind,
                    "percent": 100,
                    "elapsed_s": elapsed,
                    "step": "write_report",
                    "step_label": "Write HTML report",
                    "step_index": len(_PROGRESS_STEPS),
                    "step_total": len(_PROGRESS_STEPS),
                    "detail": "Complete",
                    "steps": [
                        {"id": sid, "label": lab, "state": "done"}
                        for sid, lab in _PROGRESS_STEPS
                    ],
                }
            )
    except Exception as e:
        with _JOBS_LOCK:
            _JOBS[job_id].update(
                {
                    "status": "error",
                    "finished_at": datetime.now(timezone.utc).isoformat(),
                    "error": str(e),
                    "traceback": traceback.format_exc()[-2000:],
                }
            )


UI_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>cephci-trace — Generate Report</title>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root {
  --blue:#0f62fe; --blue-h:#0353e9; --bg:#e8e8e8; --card:#fff; --border:#e0e0e0;
  --text:#161616; --muted:#525252; --ok:#24a148; --err:#da1e28;
}
*{box-sizing:border-box}
body{margin:0;font-family:'IBM Plex Sans',system-ui,sans-serif;background:var(--bg);color:var(--text);line-height:1.5}
.header{background:#161616;color:#fff;padding:22px 32px;border-bottom:4px solid var(--blue)}
.header h1{margin:0;font-size:22px;font-weight:600}
.header p{margin:6px 0 0;color:#c6c6c6;font-size:14px}
.wrap{max-width:1100px;margin:0 auto;padding:28px 24px 48px}
.grid{display:grid;grid-template-columns:1.1fr 0.9fr;gap:20px}
@media (max-width:900px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--border);padding:22px 24px}
.card h2{margin:0 0 6px;font-size:17px}
.card .sub{color:var(--muted);font-size:13px;margin-bottom:18px}
label{display:block;font-size:12px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);margin:14px 0 6px}
input,select{width:100%;padding:10px 12px;border:1px solid #c6c6c6;font:inherit;font-size:14px;background:#fff}
input:focus,select:focus{outline:2px solid var(--blue);outline-offset:-1px;border-color:var(--blue)}
.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.check{display:flex;align-items:center;gap:8px;margin-top:14px;font-size:14px;text-transform:none;letter-spacing:0;font-weight:400;color:var(--text)}
.check input{width:auto}
.btn{appearance:none;background:var(--blue);color:#fff;border:none;padding:12px 18px;font:inherit;font-weight:600;font-size:14px;cursor:pointer;margin-top:18px}
.btn:hover{background:var(--blue-h)}
.btn:disabled{opacity:.55;cursor:not-allowed}
.btn-sec{background:#fff;color:var(--blue);border:1px solid var(--blue);margin-left:8px}
.hint{font-size:12px;color:var(--muted);margin-top:4px;font-family:'IBM Plex Mono',monospace}
.status{margin-top:16px;padding:12px 14px;background:#f4f4f4;border-left:3px solid #8d8d8d;font-size:14px;display:none}
.status.show{display:block}
.status.running{border-left-color:var(--blue);background:#edf5ff}
.status.done{border-left-color:var(--ok);background:#defbe6}
.status.error{border-left-color:var(--err);background:#ffd7d9}
.prog-meta{display:flex;justify-content:space-between;gap:12px;font-size:12px;color:var(--muted);margin:8px 0 6px}
.prog-bar{height:8px;background:#c6c6c6;overflow:hidden}
.prog-bar > span{display:block;height:100%;background:var(--blue);width:0%;transition:width .35s ease}
.steps{list-style:none;margin:10px 0 0;padding:0;font-size:12px}
.steps li{display:flex;align-items:center;gap:8px;padding:3px 0;color:#8d8d8d}
.steps li.done{color:var(--ok)}
.steps li.active{color:var(--blue);font-weight:600}
.steps .dot{width:8px;height:8px;border-radius:50%;background:#c6c6c6;flex:0 0 auto}
.steps li.done .dot{background:var(--ok)}
.steps li.active .dot{background:var(--blue);box-shadow:0 0 0 3px rgba(15,98,254,.2)}
.detail{margin-top:6px;font-family:'IBM Plex Mono',monospace;font-size:12px;color:var(--muted);word-break:break-word}
.reports table{width:100%;border-collapse:collapse;font-size:13px}
.reports th{text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);padding:8px 6px;border-bottom:1px solid var(--border)}
.reports td{padding:10px 6px;border-bottom:1px solid var(--border);vertical-align:top}
.reports a{color:var(--blue);text-decoration:none;font-weight:600}
.reports a:hover{text-decoration:underline}
.pill{display:inline-block;padding:2px 8px;background:#f4f4f4;font-size:11px;margin-right:4px}
.pill.product{background:#ffd7d9;color:#751316}
.pill.script{background:#d0e2ff;color:#002d9c}
.pill.env{background:#fff8e1;color:#8e6a00}
</style>
</head>
<body>
<div class="header">
  <h1>IBM Storage Ceph — TRC Report Generator</h1>
  <p>Generate Product / Environment / Script failure analysis from sanity, BVT, or regression logs</p>
</div>
<div class="wrap">
  <div class="grid">
    <div class="card">
      <h2>Generate analysis</h2>
      <div class="sub">Uses Jenkins/test results + log server xunit history. Report lands under /reports/.</div>
      <form id="genForm" onsubmit="return submitAnalyze(event)">
        <label>Job name</label>
        <input name="job" id="job" required placeholder="sanity-10.0 or tentacle-bvt-ci" value="sanity-10.0"/>
        <div class="row">
          <div>
            <label>Build</label>
            <input name="build" id="build" required placeholder="21.1.1-28/22 or 1372" value=""/>
          </div>
          <div>
            <label>Job kind</label>
            <select name="job_kind" id="job_kind">
              <option value="">Auto from job name</option>
              <option value="sanity">sanity</option>
              <option value="bvt">bvt</option>
              <option value="regression">regression</option>
              <option value="extended_regression">extended_regression</option>
            </select>
          </div>
        </div>
        <label>Log base URL</label>
        <input name="log_base" id="log_base" placeholder="Paste full run logs URL or http://9.11.121.102/logs" value="http://9.11.121.102/logs" onchange="parseLogUrl()" onblur="parseLogUrl()"/>
        <div class="hint">Paste full IBM run URL (e.g. …/regression/20.2.2-392/nfs-ganesha/167/logs/) — auto-fills kind/build</div>
        <div class="row">
          <div>
            <label>Channel</label>
            <input name="channel" id="channel" value="nightly"/>
          </div>
          <div>
            <label>Prev build (optional)</label>
            <input name="prev_build" id="prev_build" placeholder="previous version"/>
          </div>
        </div>
        <label class="check"><input type="checkbox" name="with_llm" id="with_llm"/> Enable LLM hybrid classification</label>
        <label class="check"><input type="checkbox" name="do_rerun" id="do_rerun"/> Auto-trigger Jenkins rerun for env/flaky</label>
        <div>
          <button class="btn" id="submitBtn" type="submit">Generate report</button>
          <button class="btn btn-sec" type="button" onclick="refreshReports()">Refresh list</button>
        </div>
      </form>
      <div id="status" class="status"></div>
    </div>
    <div class="card reports">
      <h2>Existing reports</h2>
      <div class="sub">Click to open the HTML report in this browser.</div>
      <div id="reportList">Loading…</div>
    </div>
  </div>
</div>
<script>
function parseLogUrl(){
  const raw = (document.getElementById('log_base').value || '').trim();
  if (!raw || raw.indexOf('/IBM/') < 0) return;
  const cleaned = raw.replace(/([^:]\\/)\\/+/g, '$1');
  const m = cleaned.match(/\\/IBM\\/([^/]+)\\/(rhel-\\d+)\\/([^/]+)\\/([^/]+)\\/(.+?)\\/?$/i);
  if (!m) return;
  const kind = m[3].toLowerCase();
  let rest = m[5].replace(/\\/+$/,'').replace(/(?:^|\\/)logs(?:\\/.*)?$/,'');
  const parts = rest.split('/').filter(Boolean);
  let build = '';
  let job = '';
  if ((kind === 'regression' || kind === 'extended_regression') && parts.length >= 2) {
    job = parts[0];
    build = m[4] + '/' + parts[0] + '/' + parts[1];
  } else if (parts.length >= 1) {
    build = m[4] + '/' + parts[0];
  } else {
    build = m[4];
  }
  if (kind) document.getElementById('job_kind').value = kind;
  if (build) document.getElementById('build').value = build;
  if (job && (!document.getElementById('job').value || document.getElementById('job').value.startsWith('sanity-'))) {
    document.getElementById('job').value = job;
  }
  // normalize URL to …/logs (drop suite subdir if pasted)
  const logsIdx = cleaned.toLowerCase().lastIndexOf('/logs');
  if (logsIdx > 0) {
    document.getElementById('log_base').value = cleaned.slice(0, logsIdx + 5) + (cleaned.endsWith('/') ? '' : '');
    const base = cleaned.slice(0, logsIdx + 5);
    document.getElementById('log_base').value = base.endsWith('/') ? base : base + '/';
  }
}

async function refreshReports(){
  const el = document.getElementById('reportList');
  el.textContent = 'Loading…';
  try {
    const r = await fetch('/api/reports');
    const data = await r.json();
    if (!data.reports || !data.reports.length) { el.textContent = 'No reports yet.'; return; }
    let html = '<table><thead><tr><th>Report</th><th>Failures</th><th>Updated</th></tr></thead><tbody>';
    for (const row of data.reports) {
      const cats = row.by_category || {};
      const pills = Object.entries(cats).map(([k,v]) => `<span class="pill ${k}">${k} ${v}</span>`).join('');
      html += `<tr>
        <td><a href="${row.url}" target="_blank">${row.name}</a><div style="color:#525252;font-size:12px;margin-top:2px">${row.job || ''} ${row.build || ''}<br>${pills}</div></td>
        <td>${row.failures ?? '—'}</td>
        <td style="white-space:nowrap;font-size:12px;color:#525252">${(row.mtime||'').replace('T',' ').slice(0,19)}</td>
      </tr>`;
    }
    html += '</tbody></table>';
    el.innerHTML = html;
  } catch (e) {
    el.textContent = 'Failed to load reports: ' + e;
  }
}

function setStatus(cls, html){
  const s = document.getElementById('status');
  s.className = 'status show ' + cls;
  s.innerHTML = html;
}

function fmtElapsed(s){
  s = Math.max(0, Number(s)||0);
  if (s < 60) return s + 's';
  return Math.floor(s/60) + 'm ' + (s%60) + 's';
}

function renderProgress(j){
  const pct = Math.min(100, Number(j.percent)||0);
  const steps = j.steps || [];
  const stepsHtml = steps.length
    ? '<ul class="steps">' + steps.map(st =>
        `<li class="${st.state||''}"><span class="dot"></span>${st.label}</li>`
      ).join('') + '</ul>'
    : '';
  const detail = j.detail ? `<div class="detail">${j.detail}</div>` : '';
  const stepLine = j.step_label
    ? `Step ${j.step_index||'?'} / ${j.step_total||'?'} — <b>${j.step_label}</b>`
    : `<b>${j.status}</b> — analyzing ${j.job} #${j.build}…`;
  let modelLine = '';
  if (j.llm_enabled) {
    const m = j.llm_model || '(model unset)';
    const key = j.llm_key_present === false ? ' · <span style="color:#da1e28">no API key</span>' : '';
    const base = j.llm_api_base ? `<div class="detail">endpoint: ${j.llm_api_base}</div>` : '';
    modelLine = `<div class="detail" style="margin-top:8px;color:#0f62fe"><b>LLM:</b> ${m}${key}</div>${base}`;
  } else {
    modelLine = `<div class="detail" style="margin-top:8px">LLM: off (heuristics only)</div>`;
  }
  const tip = j.llm_enabled
    ? 'LLM on — Muse/Enmaas can take ~10–30s per failure; Ollama fallback if gateway fails.'
    : 'Typical: 1–4 min without LLM; history scan is usually the slowest step.';
  return `${stepLine}
    <div class="prog-meta"><span>${fmtElapsed(j.elapsed_s)} elapsed</span><span>${pct}%</span></div>
    <div class="prog-bar"><span style="width:${pct}%"></span></div>
    ${detail}${modelLine}${stepsHtml}
    <div class="detail" style="margin-top:8px">${tip}</div>`;
}

async function pollJob(id){
  const r = await fetch('/api/jobs/' + id);
  const j = await r.json();
  if (j.status === 'queued' || j.status === 'running') {
    setStatus('running', renderProgress(j));
    setTimeout(() => pollJob(id), 1000);
    return;
  }
  document.getElementById('submitBtn').disabled = false;
  if (j.status === 'done') {
    const s = j.summary || {};
    const llm = s.llm_used
      ? ` · LLM classified ${s.llm_classified ?? s.llm_hits ?? 0}/${s.total_failures ?? '?'}`
      : ' · heuristics only';
    const model = j.llm_model ? `<div class="detail">model: ${j.llm_model}</div>` : '';
    setStatus('done', `<b>Done</b> in ${fmtElapsed(j.elapsed_s)} — ${s.total_failures ?? '?'} failures${llm}.
      ${model}
      <div style="margin-top:8px"><a href="${j.report_url}" target="_blank">Open report →</a></div>`);
    refreshReports();
  } else {
    setStatus('error', `<b>Error</b> — ${(j.error||'unknown')}<pre style="white-space:pre-wrap;font-size:11px;margin:8px 0 0">${j.traceback||''}</pre>`);
  }
}

async function submitAnalyze(ev){
  ev.preventDefault();
  const btn = document.getElementById('submitBtn');
  btn.disabled = true;
  const body = {
    job: document.getElementById('job').value.trim(),
    build: document.getElementById('build').value.trim(),
    job_kind: document.getElementById('job_kind').value || null,
    log_base: document.getElementById('log_base').value.trim() || null,
    channel: document.getElementById('channel').value.trim() || 'nightly',
    prev_build: document.getElementById('prev_build').value.trim() || null,
    with_llm: document.getElementById('with_llm').checked,
    do_rerun: document.getElementById('do_rerun').checked,
  };
  setStatus('running', '<b>queued</b> — submitting…');
  try {
    const r = await fetch('/api/analyze', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || data.error || r.statusText);
    pollJob(data.job_id);
  } catch (e) {
    btn.disabled = false;
    setStatus('error', '<b>Error</b> — ' + e);
  }
  return false;
}

refreshReports();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def ui_home():
    return UI_PAGE


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model": cfg.get("llm", {}).get("model", "heuristic-only"),
        "report_root": str(REPORT_ROOT),
    }


@app.get("/api/reports")
def api_reports():
    return {"reports": _list_reports()}


@app.get("/api/jobs/{job_id}")
def api_job(job_id: str):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if not job:
        return JSONResponse({"error": "not found"}, status_code=404)
    return job


@app.post("/api/analyze")
def api_analyze(req: AnalyzeReq, bg: BackgroundTasks):
    if not req.job or not str(req.build).strip():
        return JSONResponse({"error": "job and build are required"}, status_code=400)
    job_id = uuid.uuid4().hex[:12]
    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "id": job_id,
            "status": "queued",
            "job": req.job,
            "build": str(req.build),
            "queued_at": datetime.now(timezone.utc).isoformat(),
        }
    bg.add_task(_run_analyze, job_id, req)
    return {"status": "queued", "job_id": job_id}


@app.post("/analyze")
def analyze_sync(req: AnalyzeReq):
    """Legacy sync endpoint (Jenkins webhook). Prefer /api/analyze for UI."""
    job_id = uuid.uuid4().hex[:12]
    with _JOBS_LOCK:
        _JOBS[job_id] = {
            "id": job_id,
            "status": "queued",
            "job": req.job,
            "build": str(req.build),
            "queued_at": datetime.now(timezone.utc).isoformat(),
        }
    _run_analyze(job_id, req)
    with _JOBS_LOCK:
        return _JOBS[job_id]


@app.get("/api/report/{job}/{build}")
def get_report_json(job: str, build: str):
    # legacy JSON lookup (must NOT live under /reports — that path serves HTML)
    for cand in (
        REPORT_ROOT / f"trace-{build}" / "trace.json",
        REPORT_ROOT / f"trace-sanity-{job}-{build}".replace("/", "-") / "trace.json",
        REPORT_ROOT / f"trace-regression-{job}-{build}".replace("/", "-") / "trace.json",
    ):
        if cand.exists():
            return json.loads(cand.read_text())
    return JSONResponse({"error": "not found"}, status_code=404)


# Serve generated HTML reports from the same origin as the UI
if REPORT_ROOT.is_dir():
    app.mount("/reports", StaticFiles(directory=str(REPORT_ROOT), html=True), name="reports")

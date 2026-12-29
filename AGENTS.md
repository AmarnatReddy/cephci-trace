# AGENTS.md — Guide for AI agents working on cephci-trace

This file is the **primary onboarding doc** for any AI coding agent (Cursor, Claude, Codex, etc.) continuing development on this repository. Read it before changing code.

## What this project is

**cephci-trace** (TRC) is an automated **Test Failure Analysis** engine for IBM Storage Ceph QE (`cephci`).

Given a CI run (sanity / BVT / regression), it:

1. Loads failures from Jenkins, local JUnit, or **IBM log-server /mnt/cephci** layouts
2. Classifies each failure as **product**, **environment**, or **script**
3. Attaches evidence: log snippets / full `.err`, cephci traceback files, recent test-file PRs, Ceph product PRs
4. Builds a **cross-version last-N PASS/FAIL timeline** (not only same-build history)
5. Optionally uses **EnMaaS / Muse Spark** (OpenAI-compatible) or local Ollama for ambiguous cases
6. Writes HTML + JSON reports; exposes a small FastAPI **Generate Report** UI

It is **not** a replacement for the fleet CI dashboard (`ceph-qe-dashboard`). That dashboard answers “what’s red on version X?”. This tool answers “**why** did this test fail, what changed, and when did it last pass across versions?”.

## Repo map (edit these first)

| Path | Role |
|------|------|
| `cephci_trace/api.py` | FastAPI UI + `/api/analyze` job runner + progress + static `/reports` |
| `cephci_trace/cli.py` | CLI `cephci-trace analyze` |
| `cephci_trace/engine/triage.py` | End-to-end pipeline orchestration + progress callbacks |
| `cephci_trace/engine/classifier.py` | Decision order: clear env → clear harness → LLM → heuristics |
| `cephci_trace/analyzers/{environment,script,product,llm,log_parser}.py` | Classification specialists |
| `cephci_trace/collectors/log_server.py` | IBM `…/logs/<Suite>/xunit.xml` ingest (regression components) |
| `cephci_trace/collectors/run_timeline.py` | Cross-run xunit timeline index under `/mnt/cephci` |
| `cephci_trace/collectors/cephci_git.py` | cephci test-file git / PR evidence |
| `cephci_trace/collectors/ceph_prs.py` | ceph/ceph PR correlation |
| `cephci_trace/utils/log_paths.py` | IBM URL↔mount parsing (`parse_ibm_logs_url`, streams, kinds) |
| `cephci_trace/reporters/html.py` | HTML report (cards, timeline, stacktrace modal) |
| `config/trace.example.yaml` | Config template (copy → `config/trace.yaml`) |
| `scripts/start_ui.sh` | Host UI launcher (sources `config/trace.env`) |
| `docs/` | Architecture, classification rules, runbook, API |

**Never commit** `config/trace.env` or real API tokens. Use env vars / secrets.

## IBM log layouts (critical)

Log root (HTTP): `http://9.11.121.102/logs`  
Mount on analysis host: `/mnt/cephci` (mirrors `/logs/IBM/...`)

**Sanity / BVT**

```text
/IBM/<stream>/<rhel>/<sanity|bvt>/<version>/<run>/logs/<Suite>/xunit.xml
```

Example stream mapping: `21.x` → `10.0`, `20.2.2` → `9.2`.

**Regression** (component lane)

```text
/IBM/<stream>/<rhel>/regression/<version>/<component>/<run>/logs/<Suite>/xunit.xml
```

Example:

```text
…/regression/20.2.2-392/nfs-ganesha/167/logs/NFS_v4_ACL_Tests/xunit.xml
```

When the UI **Log base URL** is a full run logs URL, `parse_ibm_logs_url()` extracts `job_kind`, `component`, and `build_id` (`20.2.2-392/nfs-ganesha/167`). Do **not** append `job/build` again onto that path.

## Classification contract

Categories (`FailureCategory`): `product` | `environment` | `script` | `unknown`

Typical signals:

- **environment** — repo 404, ImagePullBackOff, SSH/DNS, cephadm bootstrap/setup
- **script** — Traceback in cephci harness / test module; recent change to that test file; new/unstable test
- **product** — Ceph daemon/IO/assert/health failures; suspect `ceph/ceph` PRs between builds

Decision order (see `engine/classifier.py`):

1. High-confidence environment → return
2. Very high-confidence harness_bug script → return
3. If LLM enabled → call LLM; accept if confidence ≥ 0.55; tag evidence `classifier: llm (<model>)`
4. Else script ≥ 0.75 / env / product heuristics; tag `classifier: script|environment|product`

Evidence lines are user-visible; keep them short and factual.

## Timeline behavior (product differentiator)

`RunTimelineIndex` scans recent dirs under `/mnt/cephci/IBM/...` and, per test (`Suite/Test name`), returns last N real **PASS/FAIL** executions, preferring same job kind (sanity vs regression). For regression, build id includes component: `version/component/run`.

Goal: show **last known PASS across versions/lanes** when the test executed elsewhere—not only repeats of the current build.

## LLM / EnMaaS

Config (`llm` in yaml):

- Prefer `provider: openai`
- `api_base: https://api.enmaas.devshift.net/v1`  ← must include `/v1`
- `model: rits/meta-models/Muse-Spark-Open-816B-A42B-NVFP4`
- Key via `ANTHROPIC_API_KEY` / `LLM_API_KEY` in `config/trace.env` (host only)

Implementation notes (`analyzers/llm.py`):

- Call `…/v1/chat/completions` (not bare `/chat/completions` → 503)
- Muse Spark is a reasoning model: use **max_tokens ≥ 1200** or `content` may be null
- On HTTP failure only, fall back to local Ollama (`qwen2.5:7b` if present)
- UI checkbox forces `llm.enabled` true/false (overrides yaml)
- LLM runs write a separate report dir suffix `-llm`

## Report UI (analysis host)

Typical host: `10.64.66.91`

```bash
cd /opt/cephci-trace
# config/trace.yaml + config/trace.env present
./scripts/start_ui.sh   # or: uvicorn cephci_trace.api:app --host 0.0.0.0 --port 8080
```

- UI: `http://<host>:8080/`
- Reports: `http://<host>:8080/reports/<name>/index.html`
- Do **not** register FastAPI routes under `/reports/{…}` that shadow `StaticFiles` (caused false `{"error":"not found"}`)

Progress API fields: `step`, `percent`, `detail`, `llm_enabled`, `llm_model`, `llm_api_base`.

## How to run locally (dev)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,server]"
cp config/trace.example.yaml config/trace.yaml
# optional: export GITHUB_TOKEN, ANTHROPIC_API_KEY

cephci-trace analyze --job sanity-10.0 --build 21.1.1-28/22 \
  --job-kind sanity --log-base http://9.11.121.102/logs

# UI
uvicorn cephci_trace.api:app --host 127.0.0.1 --port 8080
```

Offline: `--local-junit` / `--trace-json`.

## Conventions for agents

1. **Prefer mounting `/mnt/cephci`** for xunit/timeline when on the analysis host; HTTP listing is fallback only.
2. Test names in classifications should be `SuiteDir/Test leaf` so timelines resolve.
3. Keep changes scoped; match existing IBM Carbon-ish HTML / Plex fonts in reporters and UI.
4. Do not expand LLM help into unrelated attack tooling; this is an internal QE triage product.
5. After UI/API changes on the host, restart uvicorn **with** `source config/trace.env`.
6. Firewall: host may need `firewall-cmd --add-port=8080/tcp` for external browser access.
7. Update this `AGENTS.md` when you change classification order, log layouts, or LLM endpoints.

## Related systems

| System | Relationship |
|--------|----------------|
| [cephci](https://github.com/red-hat-storage/cephci) | Test harness / suite code |
| ceph-qe-jenkins | Produces runs; optional post-stage hook |
| qe-ceph-manifest | Build/channel metadata |
| ceph-qe-dashboard (`:5030`) | Fleet pass/fail + **manual** triage notes |
| EnMaaS | Hosted Muse Spark for hybrid classification |

## Quick “is it working?” checklist

- [ ] `GET /health` → 200, shows configured model name
- [ ] Paste full IBM regression logs URL → finds suite `xunit.xml` failures (not 0)
- [ ] Report opens under `/reports/.../index.html` (not JSON not-found)
- [ ] With LLM on → evidence contains `classifier: llm (…)` or documented fallback; report name ends with `-llm`
- [ ] Timeline shows real PASS/FAIL, not walls of `NOT_FOUND`

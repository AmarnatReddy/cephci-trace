# cephci-trace

**Automated Test Failure Analysis (TFA)** for IBM Storage Ceph QE (`cephci`).

Classifies CI failures as **Product / Environment / Script**, correlates cephci test-file and Ceph product PRs, builds **cross-version PASS/FAIL timelines**, optionally uses **EnMaaS (Muse Spark)** for ambiguous cases, and publishes HTML/JSON reports (plus a generate-report UI).

> **AI agents:** start with [`AGENTS.md`](./AGENTS.md) — architecture, log layouts, LLM pitfalls, and edit map.

## Why this exists (vs QE dashboard)

| | **ceph-qe-dashboard** | **cephci-trace (this repo)** |
|---|---|---|
| Question | What’s red on version X? | Why did *this* test fail? |
| Triage | Mostly human notes | Automatic + confidence + evidence |
| History | Same build stream | Cross-version last known PASS when the test ran elsewhere |
| Code change signal | Limited | PRs touching the failing test module |
| LLM | No | EnMaaS / Muse Spark (+ Ollama fallback) |

## Features

- Collect from Jenkins, local JUnit, or IBM log paths (`/mnt/cephci` ↔ `http://…/logs/IBM/…`)
- Sanity / BVT / **regression component** layouts (`…/regression/<ver>/<component>/<run>/logs`)
- Heuristic + optional LLM hybrid classification
- Full `.err` traces in report, stacktrace modal, last-N timeline
- FastAPI UI with step progress and model status
- Optional Jenkins selective rerun for env/flaky

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,server]"
cp config/trace.example.yaml config/trace.yaml
# set tokens via env or a local config/trace.env (never commit secrets)

cephci-trace analyze \
  --job sanity-10.0 \
  --build 21.1.1-28/22 \
  --job-kind sanity \
  --log-base http://9.11.121.102/logs

# Report UI (analysis host)
./scripts/start_ui.sh
# → http://127.0.0.1:8080/
```

Paste a full IBM run logs URL in the UI (e.g. `…/regression/20.2.2-392/nfs-ganesha/167/logs/`) — kind/build/component are inferred.

## Config

See `config/trace.example.yaml`. Secrets:

```bash
# config/trace.env  (gitignored)
GITHUB_TOKEN=…
ANTHROPIC_API_KEY=…   # EnMaaS bearer token
LLM_API_KEY=…         # optional alias
```

EnMaaS base must be `https://api.enmaas.devshift.net/v1` (include `/v1`).

## Docs

| Doc | Contents |
|-----|----------|
| [`AGENTS.md`](./AGENTS.md) | Agent onboarding (start here for AI-assisted work) |
| [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) | Module map |
| [`docs/CLASSIFICATION_RULES.md`](./docs/CLASSIFICATION_RULES.md) | Product / env / script rules |
| [`docs/RUNBOOK.md`](./docs/RUNBOOK.md) | Ops runbook |
| [`docs/API.md`](./docs/API.md) | HTTP API notes |
| [`docs/HANDOVER.md`](./docs/HANDOVER.md) | TFA checklist / credentials |

## Layout

```text
cephci_trace/
  api.py              # FastAPI generate UI
  cli.py
  analyzers/          # environment, script, product, llm, log_parser
  collectors/         # jenkins, log_server, run_timeline, cephci_git, ceph_prs, manifest
  engine/             # triage, classifier, rerun
  reporters/          # html, json
  utils/log_paths.py  # IBM URL ↔ mount helpers
scripts/start_ui.sh
config/trace.example.yaml
```

## License

Apache-2.0

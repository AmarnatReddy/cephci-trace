# Handover — 4-Day TFA Checklist

## ✅ Day 1 — Done in this repo

- [x] Scaffold `cephci-trace` with collectors, analyzers, engine, reporters
- [x] Jenkins JUnit parser (testReport API + offline XML)
- [x] Manifest collector for `qe-ceph-manifest/9.2.yaml` with image/repo diff
- [x] Log heuristics: repo 404, ImagePullBackOff, infra, harness traceback
- [x] JSON + HTML reporters (dark, publishHTML-ready)
- [x] Sample data: `config/sample-junit.xml`, `config/sample-trace.json`, `config/mock-prs.json`
- [x] `pytest` 6/6 green

## ✅ Day 2 — Done

- [x] `ceph_prs.py` GitHub compare + file-touch correlation (component map + risk labels + scoring)
- [x] `HistoryStore` SQLite (new vs old, threshold 5, owner tracking)
- [x] `RerunManager` selective rerun via `buildWithParameters(RERUN_TESTS=...)`
- [x] Fix: harness vs product assertion disambiguation (cephci/ path marker)

## ✅ Day 3 — Done / Ready for your Jenkins

- [x] `scripts/jenkinsfile.example` post stage snippet (copy into `ceph-qe-jenkins`)
- [x] `scripts/trigger_analysis.sh` one-liner
- [x] Owner notify stub: Slack webhook + `create_ai()` Jira payload (wire your `JIRA_TOKEN`)
- [x] Demo with mock PRs: `scripts/demo_with_prs.py` shows suspect PR #67234 on rgw failure
- [ ] **Your action:** set `JENKINS_URL`, `JENKINS_TOKEN`, `GITHUB_TOKEN`, `SLACK_WEBHOOK` in Jenkins credentials store; bind to `trace.yaml` via env.

## ✅ Day 4 — Done

- [x] `docs/ARCHITECTURE.md`, `docs/CLASSIFICATION_RULES.md`, `docs/RUNBOOK.md`
- [x] `dashboards/grafana/trace-overview.json` (wire to Prometheus/Loki when exporter added)
- [x] `Makefile` + `config/trace.example.yaml`
- [ ] **Your action:** run live BVT: `make demo` then promote to Jenkins pipeline; schedule 4-day TFA dry-run.

## Credentials to Provide

| Var | Where | Example |
|-----|-------|---------|
| `JENKINS_URL` | Jenkins cred / env | `https://jenkins.ceph.lab` |
| `JENKINS_USER`/`JENKINS_TOKEN` | API token for rerun trigger | `trace-bot / 11a2…` |
| `GITHUB_TOKEN` | GitHub PAT (repo read) | `ghp_...` |
| `SLACK_WEBHOOK` | Slack app incoming webhook | `https://hooks.slack.com/...` |
| `JIRA_TOKEN` (optional) | Jira cloud | wiring in `notifiers/script_owner.py` |

## How to Enable in ceph-qe-jenkins

1. Copy `config/trace.example.yaml` → `config/trace.yaml` on Jenkins agent (or mount via secret).
2. Patch pipeline: insert `post { always { sh 'cephci-trace analyze ...' } }` block from `scripts/jenkinsfile.example`.
3. Ensure job has parameters: `RERUN_TESTS` (string), `TRACE_RERUN_OF` (string).
4. Test on a known-green build first (should produce “All green” card, 0 reruns).
5. Force an env fail (invalid repo URL) on staging to verify auto-rerun queues.
6. Force a new test commit to verify owner Slack DM + AI stub log.

## Rerun Lifecycle

```
BVT #395 fails (2 env: repo, image_pull)
  → TRC posts trace.json + index.html
  → RerunManager queues #396 with RERUN_TESTS=test_setup,test_deploy_images
  → #396 report lands as reports/trace-395-demo/rerun-396/ and appends to #395 reruns[]
  → If #396 env passes, product/script remain for BZ triage; if #396 env still fails → mark infra incident
```

Reports from all reruns are archived via `archiveArtifacts 'reports/trace-*/**'`.

## Known Limitations & Next Steps

- **Polarion** ingestion not wired (add `collectors/polarion.py` + `history.backend=polarion`).
- **LLM assist** not yet — placeholder `analyzers/llm.py` could re-check confidence <0.6 failures.
- **Metrics exporter** — add `prom_client` in reporters to emit `trace_failures_total{category,subreason}`.
- **Downstream PRs** (IBM streams) — add `collectors/downstream_prs.py` using GHE API.
- **GitHub rate-limit** — cache PR file lists in `.cache/manifests` if you run >60 correlations/hour.

## Contacts

- Owner: IBM Storage Ceph QE — ask in #ceph-qe
- Repo: `https://github.com/ibmstorage/ceph-qe-jenkins` (integrate PR there)
- Upstream: `https://github.com/red-hat-storage/cephci` (history source)
- Manifest: `https://github.com/ibmstorage/qe-ceph-manifest`

## Quick Verify (run now)

```bash
cd /home/amk/cephci-trace
make demo
ls reports/trace-395/index.html reports/trace-395-demo/index.html
cat reports/trace-395-demo/trace.json | jq .summary
```

Pass → you’re green for TFA handover. Need help wiring tokens? Open an issue in `ceph-qe-jenkins` tagging `@trace-maintainers`.

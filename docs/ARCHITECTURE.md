# cephci-trace Architecture

## System Context

```
                  ┌─────────────────────┐
                  │  ceph-qe-jenkins   │
                  │  (BVT / Sanity)    │──┐
                  └─────────────────────┘  │
                                           ▼
 ┌──────────────┐              ┌─────────────────────────┐      ┌──────────────┐
 │ qe-ceph-     │─────────────▶│      cephci-trace       │─────▶│  Jenkins     │
 │ manifest     │  build meta  │  (this repo)            │      │  HTML+JSON   │
 │ 9.2.yaml     │              │  • collectors           │      │  publisher   │
 └──────────────┘              │  • analyzers            │      └──────────────┘
 ┌──────────────┐              │  • engine               │             │
 │ ceph/ceph    │── PR delta ─▶│  • rerun                │             ▼
 │ PRs          │              │  • reporters            │      ┌──────────────┐
 └──────────────┘              └─────────────────────────┘      │ Slack /    │
 ┌──────────────┐                       │                     │ Jira /     │
 │ cephci       │── history ────────────┘                     │ Email      │
 │ history      │                                              └──────────────┘
 └──────────────┘
```

## Module Map

| Module | File | Responsibility |
|--------|------|---------------|
| `collectors/jenkins.py` | Jenkins REST → `TestSuiteResult` | JUnit `testReport/api/json` + fallback JUnit XML + console |
| `collectors/manifest.py` | `qe-ceph-manifest/9.2.yaml` → build dict + diff | Caches, resolves channel, diffs images/repos |
| `collectors/ceph_prs.py` | GitHub API compare + PR fetch + file list | Correlate tests→PRs via component map + risk labels + scoring |
| `storage/history_store.py` | SQLite + JSON | `test_name → {first_seen, runs, pass_rate, owner}`; determines `new_test` |
| `analyzers/log_parser.py` | Regex heuristics | Env signals (repo 404, ImagePullBackOff, infra), harness tracebacks |
| `analyzers/environment.py` | Setup-stage failures | 0.85 conf if setup+pattern; triggers rerun |
| `analyzers/script.py` | New vs flaky | Checks history; `new_test` if `<5` runs or missing; notifies owner/AI |
| `analyzers/product.py` | Default bucket | Scores suspect PRs by component match + labels; health/pg stuck bumps confidence |
| `engine/classifier.py` | `TraceEngine` | Priority: env → script → product; enriches with PRs + history |
| `engine/rerun.py` | `RerunManager` | `buildWithParameters(RERUN_TESTS=...)` |
| `engine/triage.py` | `run_triage()` | End-to-end pipeline: collect → PRs → history → classify → rerun |
| `reporters/json_report.py` | `trace.json` | Jenkins artifact, consumed by rerun comparator |
| `reporters/html.py` | Jinja2 `index.html` | `publishHTML` friendly, dark theme, suspect PR links |
| `notifiers/script_owner.py` | Slack / Jira stub | Notify GitHub author; payload for Jira AI |

## Classification Decision Tree

```
failures = suite.failures
for tr in failures:
  if stage in {setup,deploy,bootstrap} and log matches ENV_PATTERNS:
      → ENVIRONMENT (repo / image_pull / infra / setup)
      → rerun_triggered = true
  elif log has Traceback + cephci/ path and history.test is NEW:
      → SCRIPT new_test
      → notify owner + create AI
  elif log has Traceback + cephci/ path and history.test is OLD:
      → SCRIPT harness_bug / flaky
      → rerun; if rerun fails → keep as script
  else:
      → PRODUCT regression
      → suspect_prs = correlate(tr.name, prs_between_builds, log)
      → confidence = base 0.55 + component_match 0.4 + labels 0.2 + health_signal 0.15
```

## Data Contracts

### Input — Jenkins `testReport/api/json`
Handled directly; fallback is local JUnit XML or `trace.json` (see `config/sample-*`).

### Output — `trace.json`
```json
{
  "build": {"job":"cephci-bvt","number":"395","version":"20.2.2-395"},
  "summary": {"total_failures":4,"by_category":{"environment":2,"product":1,"script":1}},
  "reruns": [{"queue_url":"...","tests":"test_setup,test_deploy_images","count":2}],
  "failures": [{
    "test":"test_rgw_buckets","category":"product","subreason":"regression",
    "confidence":0.85,"evidence":["PR correlation: 2 suspect"],"suspect_prs":[{"number":12345,"url":"..."}],
    "suggested_action":"Check suspect PRs; file BZ if confirmed"
  }]
}
```

### History Store Schema (SQLite)
```sql
CREATE TABLE test_history (
  test_name TEXT PRIMARY KEY,
  first_seen TEXT, last_seen TEXT,
  total_runs INTEGER, passes INTEGER, fails INTEGER,
  owner TEXT
);
```

## Jenkins Integration

Two paths:

1. **CLI in post stage** (recommended):
   ```groovy
   sh 'cephci-trace analyze --job $JOB_NAME --build $BUILD_NUMBER --manifest $MANIFEST --rerun'
   publishHTML([... reportDir: "reports/trace-${BUILD_NUMBER}" ...])
   archiveArtifacts 'reports/trace-*/trace.json'
   ```

2. **Shared library** (future): `vars/cephciTrace.groovy` wrapping `trigger_analysis.sh`.

Rerun uses `buildWithParameters` with `RERUN_TESTS` param — ensure `ceph-qe-jenkins` job accepts it (or rerun defaults to full).

## Extensibility

- **Polarion**: `collectors/polarion.py` (add lookup by test id) + `history.backend=polarion`
- **LLM assist**: optional `analyzers/llm.py` to re-classify low-confidence (`<0.6`) via local model
- **Downstream PRs**: `collectors/downstream_prs.py` tracking internal IBM streams

## Performance & Reliability

- All collectors have timeouts + fallback to cached manifest.
- GitHub API rate-limit: token required for >60 req/h; graceful degrade to empty PR list.
- Jenkins crumb handling to support CSRF-enabled instances.
- History SQLite WAL-friendly; concurrent writes from parallel BVT/sanity safe via retry.

## 4-Day Plan Mapping

| Day | Deliverable |
|-----|-------------|
| 1 | Collectors + log heuristics + JSON/HTML + sample data passing tests |
| 2 | PR correlation + history store + rerun manager |
| 3 | Jenkins post integration + notifiers + live BVT drill |
| 4 | Grafana stub + docs + handover |


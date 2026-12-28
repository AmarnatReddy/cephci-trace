# API — Python usage

## Triage pipeline

```python
from cephci_trace.engine.triage import run_triage

result = run_triage(
  job="cephci-bvt", build=395,
  manifest_url="https://raw.githubusercontent.com/ibmstorage/qe-ceph-manifest/main/ibm/9.2.yaml",
  channel="nightly",
  jenkins_url="https://jenkins.ceph.lab",
  github_token="ghp_...",
  local_junit="config/sample-junit.xml",   # offline
  do_rerun=True,
)

suite = result["suite"]                 # TestSuiteResult
classification = result["classification"] # ClassificationResult
print(classification.summary())
print(result["summary"]["rerun_candidates"])
```

## Custom analyzer

```python
from cephci_trace.engine.classifier import TraceEngine
from cephci_trace.collectors.ceph_prs import CephPRCollector
from cephci_trace.storage.history_store import HistoryStore

pr_col = CephPRCollector(github_token="...")
prs = pr_col.prs_between_tags("v20.2.2-394", "v20.2.2-395")

hs = HistoryStore(backend="sqlite", sqlite_path=".trace/history.db")
engine = TraceEngine(pr_collector=pr_col, prs_cache=prs, history_store=hs)

cr = engine.classify_suite(suite)
for c in cr.classifications:
    print(c.test_name, c.category, c.suspect_prs)
```

## History store

```python
from cephci_trace.storage.history_store import HistoryStore
hs = HistoryStore(backend="sqlite")
hs.seed_example()
hs.lookup("test_rgw_buckets")
hs.record_run(suite.results)
hs.all()
```

## Reporters

```python
from cephci_trace.reporters.json_report import JSONReporter
from cephci_trace.reporters.html import HTMLReporter

JSONReporter().write(cr, "reports/trace-395/trace.json", extra={...})
HTMLReporter().render(cr, output_dir="reports/trace-395")
```

## Jenkins collector (offline)

```python
from cephci_trace.collectors.jenkins import JenkinsCollector
jc = JenkinsCollector("https://jenkins.ceph.lab", user="trace-bot", token="xxx")
suite = jc.fetch_suite("cephci-bvt", 395)
# offline
suite2 = jc.parse_local_junit("config/sample-junit.xml")
```

## CLI

```bash
cephci-trace analyze --job cephci-bvt --build 395 --local-junit config/sample-junit.xml
cephci-trace prs --from-tag v20.2.2-394 --to-tag v20.2.2-395 --github-token $GITHUB_TOKEN
cephci-trace history --seed --all
cephci-trace rerun --job cephci-bvt --build 395 --tests test_setup,test_deploy_images
cephci-trace report --input reports/trace-395/trace.json --output-dir reports/manual
```

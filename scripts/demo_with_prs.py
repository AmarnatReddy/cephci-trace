#!/usr/bin/env python3
"""Demo: inject mock PRs to show product correlation without GitHub token."""
import json, pathlib
from cephci_trace.models.test_result import TestResult, TestSuiteResult, BuildInfo
from cephci_trace.engine.classifier import TraceEngine
from cephci_trace.collectors.ceph_prs import CephPRCollector
from cephci_trace.storage.history_store import HistoryStore
from cephci_trace.reporters.json_report import JSONReporter
from cephci_trace.reporters.html import HTMLReporter
from cephci_trace.models.pr import CephPR

# load mock PRs
mock_path = pathlib.Path("config/mock-prs.json")
mock_prs_data = json.loads(mock_path.read_text())
prs = [
    CephPR(
        number=p["number"], title=p["title"], url=p["url"], state=p["state"], merged_at=None,
        author=p["author"], labels=p["labels"], files_changed=p["files_changed"], component=p["component"]
    ) for p in mock_prs_data
]

# Create a collector stub that returns these scored
class StubCollector:
    def correlate(self, test_name, prs_cache, log_excerpt=""):
        # reuse real logic but with injected prs
        real = CephPRCollector(github_token="")
        return real.correlate(test_name, prs_cache, log_excerpt)

stub = StubCollector()

# Build suite from sample-junit + additional product failure
from cephci_trace.collectors.jenkins import JenkinsCollector
jc = JenkinsCollector("http://dummy")
results = jc.parse_local_junit("config/sample-junit.xml")
suite = TestSuiteResult(job_name="cephci-bvt", build_number=395, build_info=BuildInfo(job_name="cephci-bvt", build_number=395, version="20.2.2-395", channel="nightly", build_url="https://jenkins.ceph.lab/job/cephci-bvt/395/"), results=results)

# history
hs = HistoryStore(backend="sqlite", sqlite_path=".trace/history.db", json_path=".trace/history.json")

# engine with mock PRs
engine = TraceEngine(config={"history": {"new_threshold_runs": 5}}, pr_collector=stub, prs_cache=prs, history_store=hs)
cr = engine.classify_suite(suite)
print("Classified:", len(cr.classifications))
for c in cr.classifications:
    print(f" - {c.test_name}: {c.category.value}/{c.subreason.value if c.subreason else ''} conf={c.confidence} prs={c.suspect_prs}")

# simulate rerun: mark env as rerun triggered with mock rerun link
for c in cr.classifications:
    if c.category.value == "environment":
        c.rerun_triggered = True
        c.rerun_build = "https://jenkins.ceph.lab/job/cephci-bvt/396/"
cr.reruns.append({"job": "cephci-bvt", "build": 395, "queue_url": "https://jenkins.ceph.lab/job/cephci-bvt/396/", "tests": "test_setup,test_deploy_images", "count": 2, "mode": "selective", "status": "QUEUED"})

# reports
jr = JSONReporter(); hr = HTMLReporter()
out = pathlib.Path("reports/trace-395-demo")
out.mkdir(parents=True, exist_ok=True)
jr.write(cr, out/"trace.json", extra={"manifest": {"nightly": {"version": "20.2.2-395"}}, "manifest_channel": "nightly", "manifest_version": "20.2.2-395", "prev_version": "20.2.2-394", "image_diff": {"ceph-base": {"from": "v394", "to": "v395"}}, "version": "0.1.0"})
hr.render(cr, extra={"manifest": {"nightly": {"version": "20.2.2-395"}}, "manifest_channel": "nightly", "manifest_version": "20.2.2-395", "prev_version": "20.2.2-394", "image_diff": {"ceph-base": {"from": "v394", "to": "v395"}}, "version": "0.1.0"}, output_dir=out)
print(f"Demo reports in {out}/index.html and {out}/trace.json")

# also create a second report simulating rerun resolution
# rerun passed for env, product remains
rerun_suite = TestSuiteResult(job_name="cephci-bvt", build_number=396, build_info=BuildInfo(job_name="cephci-bvt", build_number=396, version="20.2.2-395"), results=[
    TestResult(name="test_rgw_buckets", suite="sanity", status="FAILED", stage="test", log_excerpt="AssertionError: expected 200 got 500 OSD_DOWN"),
    TestResult(name="test_cephfs_mount", suite="sanity", status="FAILED", stage="test", log_excerpt="Traceback cephci/utils/ceph.py AttributeError"),
])
cr2 = engine.classify_suite(rerun_suite)
jr.write(cr2, out/"trace-rerun-396.json", extra={"version":"0.1.0"})
hr.render(cr2, extra={"version":"0.1.0"}, output_dir=out/"rerun-396")
print("Rerun report also in reports/trace-395-demo/rerun-396/")

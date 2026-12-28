import pathlib, json
from cephci_trace.models.test_result import TestResult, TestSuiteResult, BuildInfo
from cephci_trace.engine.classifier import TraceEngine
from cephci_trace.storage.history_store import HistoryStore

def make_suite(results):
    return TestSuiteResult(job_name="cephci-bvt", build_number=395, build_info=BuildInfo(job_name="cephci-bvt", build_number=395, version="20.2.2-395"), results=results)

def test_env_repo():
    tr=TestResult(name="test_setup", suite="bvt", status="FAILED", stage="setup", log_excerpt="Failed to download https://repo.example.com/IBM-CEPH-9.9.2.repo 404 Not Found", error_message="repo fetch failed")
    eng=TraceEngine()
    c=eng._classify_one(tr)
    assert c.category.value=="environment" and c.subreason.value=="repo"

def test_env_image():
    tr=TestResult(name="test_deploy", status="FAILED", stage="setup", log_excerpt="Failed to pull image preprod.icr.io/cp/ibm-ceph/ceph-9-rhel10:v9.9.2-32435 ImagePullBackOff", error_message="ErrImagePull")
    eng=TraceEngine()
    c=eng._classify_one(tr)
    assert c.category.value=="environment" and c.subreason.value=="image_pull"

def test_script_new():
    hs=HistoryStore(backend="memory")
    hs.seed_example()
    tr=TestResult(name="test_cephfs_mount", suite="sanity", status="FAILED", stage="test", log_excerpt="Traceback (most recent call last): File \"cephci/utils/ceph.py\" AttributeError: 'Foo' object has no attribute 'bar'", owner="carol@ibm.com")
    eng=TraceEngine(history_store=hs)
    c=eng._classify_one(tr)
    assert c.category.value=="script" and c.subreason.value=="new_test"

def test_product_default():
    tr=TestResult(name="test_rgw_buckets", suite="sanity", status="FAILED", stage="test", log_excerpt="AssertionError: expected 200 got 500 ceph health WARN pg stuck", error_message="bucket create failed")
    eng=TraceEngine()
    c=eng._classify_one(tr)
    assert c.category.value=="product"

def test_full_suite():
    results=[
        TestResult(name="test_setup_repo", status="FAILED", stage="setup", log_excerpt="404 Not Found repo"),
        TestResult(name="test_rgw_buckets", status="FAILED", stage="test", log_excerpt="AssertionError expected 200"),
        TestResult(name="test_rbd_clone", status="PASSED", stage="test", log_excerpt=""),
    ]
    suite=make_suite(results)
    eng=TraceEngine()
    cr=eng.classify_suite(suite)
    assert len(cr.classifications)==2
    cats={c.category.value for c in cr.classifications}
    assert "environment" in cats and "product" in cats

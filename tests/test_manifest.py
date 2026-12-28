from cephci_trace.collectors.manifest import ManifestCollector

def test_manifest_fetch_local(tmp_path):
    yaml_text="""
nightly:
  version: 20.2.2-395
  images: {ceph-base: v395}
stable:
  version: 20.2.2-394
  images: {ceph-base: v394}
"""
    p=tmp_path/"9.2.yaml"; p.write_text(yaml_text)
    mc=ManifestCollector(str(p), channel="nightly")
    data=mc.fetch()
    assert "nightly" in data
    cur=mc.resolve_build("nightly")
    assert cur["version"]=="20.2.2-395"
    prev=mc.prev_build("20.2.2-395")
    assert prev["version"]=="20.2.2-394"
    diff=mc.diff_images(cur, prev)
    assert "ceph-base" in diff

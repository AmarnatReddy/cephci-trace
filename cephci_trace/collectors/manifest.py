"""Manifest collector — resolves build versions & images from qe-ceph-manifest."""
from __future__ import annotations
import pathlib, requests, yaml, re, os
from typing import Optional

class ManifestCollector:
    def __init__(self, manifest_url: str, channel: str="nightly", cache_dir: str=".cache/manifests"):
        self.manifest_url = manifest_url
        self.channel = channel
        self.cache_dir = pathlib.Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def fetch(self) -> dict:
        """Fetch manifest YAML (supports http(s) or local path)."""
        if self.manifest_url.startswith("http"):
            # try cache by etag? simple fetch
            r = requests.get(self.manifest_url, timeout=30, verify=False)
            r.raise_for_status()
            data = yaml.safe_load(r.text)
            # cache
            try:
                (self.cache_dir / "9.2.yaml").write_text(r.text)
            except Exception:
                pass
            return data
        else:
            p = pathlib.Path(self.manifest_url)
            return yaml.safe_load(p.read_text())

    def resolve_build(self, version_or_channel: str|None=None) -> dict:
        """Return build dict for channel/version."""
        manifest = self.fetch()
        ch = version_or_channel or self.channel
        # manifest structure: {nightly: {version, repositories, images}, stable: {...}, rc: {...}}
        # or flat with version keys
        if ch in manifest:
            return manifest[ch]
        # try version lookup
        for k,v in manifest.items():
            if isinstance(v, dict) and v.get("version") == ch:
                return v
        # fallback: return nightly
        return manifest.get("nightly", manifest)

    def prev_build(self, current_version: str) -> Optional[dict]:
        """Find previous build: compare versions numerically or pick stable."""
        manifest = self.fetch()
        # Strategy: if channel has stable, use stable as prev for nightly
        # Else find version number -1
        try:
            current_num = int(current_version.split("-")[-1])
        except Exception:
            current_num = None

        # Prefer stable vs nightly diff if exists
        if self.channel == "nightly" and "stable" in manifest:
            return manifest["stable"]
        if current_num is not None:
            # search manifest for version with - (current_num-1)
            for k,v in manifest.items():
                if isinstance(v, dict):
                    ver = v.get("version","")
                    try:
                        n = int(ver.split("-")[-1])
                        if n == current_num - 1:
                            return v
                    except Exception:
                        continue
        return None

    def diff_images(self, curr: dict, prev: dict) -> dict:
        ci, pi = curr.get("images",{}), prev.get("images",{})
        diff={}
        for k,v in ci.items():
            if pi.get(k) != v:
                diff[k] = {"from": pi.get(k), "to": v}
        return diff

    def diff_repos(self, curr: dict, prev: dict) -> dict:
        cr, pr = curr.get("repositories",{}), prev.get("repositories",{})
        return {"curr": cr, "prev": pr, "changed": cr != pr}

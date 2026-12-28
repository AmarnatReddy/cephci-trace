"""Ceph PR correlation — GitHub API + git log based."""
from __future__ import annotations
import re, requests, subprocess, pathlib, os
from datetime import datetime, timezone
from typing import Optional
from ..models.pr import CephPR

COMPONENT_MAP = {
    "rgw": ["src/rgw", "src/cls/rgw", "rgw", "src/common/rgw"],
    "rbd": ["src/librbd", "src/cls/rbd", "rbd", "src/librbd"],
    "cephfs": ["src/mds", "src/cephfs", "cephfs", "src/client"],
    "nfs": ["src/nfs", "src/pybind/mgr/nfs", "nfs-ganesha", "ganesha", "nfs"],
    "mgr": ["src/mgr", "src/pybind/mgr", "mgr/dashboard"],
    "mon": ["src/mon"],
    "osd": ["src/osd"],
    "crimson": ["src/crimson", "crimson"],
    "common": ["src/common", "src/msg", "src/auth"],
    "ssl": ["src/rgw/ssl", "ssl", "tls"],
}

def _guess_component(files: list[str]) -> str:
    scores={}
    for comp, prefixes in COMPONENT_MAP.items():
        s = sum(1 for f in files for pre in prefixes if f.startswith(pre) or pre in f.lower())
        if s: scores[comp]=s
    return max(scores, key=scores.get) if scores else "common"

class CephPRCollector:
    def __init__(self, github_token: str="", ceph_repo: str="ceph/ceph", api_base: str="https://api.github.com"):
        self.token = github_token or os.environ.get("GITHUB_TOKEN","")
        self.repo = ceph_repo
        self.api_base = api_base.rstrip("/")
        self.session = requests.Session()
        if self.token:
            self.session.headers.update({"Authorization": f"token {self.token}"})
        self.session.headers.update({"Accept": "application/vnd.github.v3+json"})

    def _get(self, path: str, params=None):
        r = self.session.get(f"{self.api_base}/{path}", params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def prs_between_tags(self, from_tag: str, to_tag: str, max_prs: int=100) -> list[CephPR]:
        """Via GitHub compare API: get commits between tags, then resolve to PRs."""
        # 1) compare
        try:
            cmp = self._get(f"repos/{self.repo}/compare/{from_tag}...{to_tag}")
        except Exception as e:
            # fallback to git log parsing
            return self.prs_between_via_git(from_tag, to_tag)

        prs: dict[int, CephPR] = {}
        commits = cmp.get("commits", [])
        for c in commits[:200]:
            msg = c.get("commit",{}).get("message","")
            # conventional PR merge commits contain (#12345)
            m = re.search(r"\(#(\d+)\)", msg)
            if m:
                num = int(m.group(1))
                if num not in prs:
                    try:
                        pr = self.fetch_pr(num)
                        prs[num]=pr
                    except Exception:
                        prs[num]=CephPR(number=num, title=msg.split("\n")[0][:120], url=f"https://github.com/{self.repo}/pull/{num}", state="merged", merged_at=None, author=c.get("author",{}).get("login","") if isinstance(c.get("author"),dict) else "")
                    if len(prs) >= max_prs:
                        break
        return list(prs.values())

    def fetch_pr(self, number: int) -> CephPR:
        d = self._get(f"repos/{self.repo}/pulls/{number}")
        files = []
        try:
            fdata = self._get(f"repos/{self.repo}/pulls/{number}/files", params={"per_page": 100})
            files = [f["filename"] for f in fdata]
        except Exception:
            pass
        merged_at=None
        if d.get("merged_at"):
            try:
                merged_at = datetime.fromisoformat(d["merged_at"].replace("Z","+00:00"))
            except Exception:
                pass
        return CephPR(
            number=number, title=d.get("title",""), url=d.get("html_url",""),
            state=d.get("state",""), merged_at=merged_at,
            author=(d.get("user") or {}).get("login",""),
            labels=[l["name"] for l in d.get("labels",[])],
            files_changed=files,
            body=d.get("body","")[:2000],
            component=_guess_component(files),
        )

    def prs_between_via_git(self, from_ref: str, to_ref: str, repo_path: str|None=None) -> list[CephPR]:
        """Fallback: use local git log to extract PR numbers between refs."""
        # expects a local clone of ceph/ceph if provided
        cwd = repo_path or "."
        try:
            out = subprocess.check_output(["git","log", f"{from_ref}..{to_ref}", "--oneline","--grep=#"], cwd=cwd, text=True, timeout=30)
        except Exception:
            return []
        nums=set()
        for line in out.splitlines():
            m=re.search(r"#(\d+)", line)
            if m: nums.add(int(m.group(1)))
        prs=[]
        for n in sorted(nums)[:100]:
            try:
                prs.append(self.fetch_pr(n))
            except Exception:
                prs.append(CephPR(number=n, title=line[:120], url=f"https://github.com/{self.repo}/pull/{n}", state="merged", merged_at=None, author=""))
        return prs

    def correlate(self, test_name: str, prs: list[CephPR], log_excerpt: str="") -> list[dict]:
        """Score PRs relevance to a test failure."""
        tn = test_name.lower()
        # map test prefix to component
        comp_hint=""
        for comp, prefixes in COMPONENT_MAP.items():
            if comp in tn:
                comp_hint=comp
                break
        # also infer from log / test name
        blob = f"{tn} {log_excerpt}".lower()
        if "rgw" in blob: comp_hint = comp_hint or "rgw"
        if "rbd" in blob: comp_hint = comp_hint or "rbd"
        if "nfs" in blob or "ganesha" in blob or "byok" in blob: comp_hint = comp_hint or "nfs"
        if "cephfs" in blob or "mds" in blob: comp_hint = comp_hint or "cephfs"
        if "tls" in blob or "ssl" in blob: comp_hint = comp_hint or "ssl"

        scored=[]
        for pr in prs:
            score=0.15  # base — require a real signal to surface
            # component match
            if pr.component and comp_hint and pr.component == comp_hint:
                score += 0.45
            # file path overlap with component hint
            if comp_hint:
                for f in pr.files_changed or []:
                    fl = f.lower()
                    if comp_hint in fl or any(p in fl for p in COMPONENT_MAP.get(comp_hint, [])):
                        score += 0.25
                        break
            # risk labels
            if any(l in pr.labels for l in ["needs-qa","urgent","blocker","regression"]):
                score += 0.15
            if len(pr.files_changed) > 10:
                score += 0.05
            if re.search(r"fix|bug|regression|crash", pr.title, re.I):
                score += 0.1
            # title/body keyword overlap with test tokens
            tokens = [t for t in re.split(r"[^a-z0-9]+", tn) if len(t) > 3 and t not in ("tier","test","with","from")]
            title_l = (pr.title or "").lower()
            if any(t in title_l for t in tokens[:6]):
                score += 0.15
            if score >= 0.45:  # stricter — avoid random PRs
                scored.append({
                    "number": pr.number, "title": pr.title, "url": pr.url,
                    "component": pr.component, "confidence": round(min(score,1.0),2),
                    "labels": pr.labels, "author": pr.author, "source": "ceph",
                })

        scored.sort(key=lambda x: x["confidence"], reverse=True)
        return scored[:5]

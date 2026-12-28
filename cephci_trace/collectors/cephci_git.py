"""cephci repo evidence — traceback file extraction + GitHub history/PRs.

Wrong evidence previously blamed the most-recently-touched harness file
(e.g. ceph/ceph.py) instead of the test files that raised the exception.
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests

# Paths under the cephci checkout that are harness/lib — secondary to tests/
HARNESS_PREFIXES = (
    "ceph/",
    "cli/",
    "utility/",
    "utilities/",
    "misc/",
    "init/",
    "run.py",
)
SKIP_PREFIXES = (
    "usr/lib",
    "lib64/",
    "lib/",
    "venv/",
    ".venv/",
    "site-packages/",
    "concurrent/futures",
)
FILE_RE = re.compile(r'File "([^"]+\.py)"')


def extract_cephci_paths(log: str) -> list[str]:
    """Extract unique cephci-relative .py paths from a traceback, call order preserved."""
    if not log:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in FILE_RE.findall(log):
        rel = _to_cephci_rel(raw)
        if not rel or rel in seen:
            continue
        low = rel.replace("\\", "/").lower()
        if any(s in low for s in SKIP_PREFIXES):
            continue
        seen.add(rel)
        out.append(rel.replace("\\", "/"))
    return out


def _to_cephci_rel(path: str) -> str | None:
    p = path.replace("\\", "/")
    if "/cephci/" in p:
        return p.split("/cephci/", 1)[1]
    if p.startswith("cephci/"):
        return p[len("cephci/") :]
    # already relative cephci-style
    if p.startswith(("tests/", "ceph/", "cli/", "utility/", "utilities/")):
        return p
    return None


def rank_cephci_paths(paths: list[str]) -> list[str]:
    """Prefer test modules (esp. later raise frames), then harness libs."""
    if not paths:
        return []
    tests = [p for p in paths if p.startswith("tests/")]
    harness = [p for p in paths if not p.startswith("tests/") and any(p.startswith(h) for h in HARNESS_PREFIXES)]
    other = [p for p in paths if p not in tests and p not in harness]
    # Within tests, reverse so the raising frame (usually last) ranks first
    tests_ranked = list(reversed(tests))
    return tests_ranked + other + harness


class CephciGitCollector:
    """Resolve last commits / merged PRs for cephci files via local git or GitHub API."""

    def __init__(
        self,
        repo: str = "red-hat-storage/cephci",
        repo_path: str | None = None,
        github_token: str = "",
        api_base: str = "https://api.github.com",
        recent_days: int = 45,
    ):
        self.repo = repo
        self.repo_path = Path(repo_path) if repo_path else None
        self.token = github_token or os.environ.get("GITHUB_TOKEN", "")
        self.api_base = api_base.rstrip("/")
        self.recent_days = recent_days
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/vnd.github+json", "User-Agent": "cephci-trace"})
        if self.token:
            self.session.headers["Authorization"] = f"token {self.token}"
        self._commit_cache: dict[str, dict | None] = {}
        self._pr_cache: dict[str, list[dict]] = {}

    def _get(self, path: str, params=None):
        r = self.session.get(f"{self.api_base}/{path}", params=params, timeout=25)
        r.raise_for_status()
        return r.json()

    def last_commit(self, rel_path: str) -> dict | None:
        """Return {path, sha, author, email, date, age_days, subject, url}."""
        if rel_path in self._commit_cache:
            return self._commit_cache[rel_path]
        local = self._last_commit_local(rel_path)
        info = local or self._last_commit_github(rel_path)
        self._commit_cache[rel_path] = info
        return info

    def _last_commit_local(self, rel_path: str) -> dict | None:
        if not self.repo_path or not (self.repo_path / ".git").exists():
            return None
        try:
            fmt = "%H%x09%an%x09%ae%x09%aI%x09%s"
            out = subprocess.check_output(
                ["git", "log", "-1", f"--format={fmt}", "--", rel_path],
                cwd=self.repo_path,
                text=True,
                timeout=20,
            ).strip()
            if not out:
                return None
            sha, author, email, date, subject = out.split("\t", 4)
            dt = datetime.fromisoformat(date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - dt).days
            return {
                "path": rel_path,
                "sha": sha[:10],
                "author": author,
                "email": email,
                "date": date,
                "age_days": age,
                "subject": subject[:100],
                "url": f"https://github.com/{self.repo}/commit/{sha}",
                "is_test": rel_path.startswith("tests/"),
            }
        except Exception:
            return None

    def _last_commit_github(self, rel_path: str) -> dict | None:
        try:
            data = self._get(f"repos/{self.repo}/commits", params={"path": rel_path, "per_page": 1})
            if not data:
                return None
            c0 = data[0]
            commit = c0.get("commit", {})
            author = (commit.get("author") or {})
            date = author.get("date") or ""
            dt = datetime.fromisoformat(date.replace("Z", "+00:00")) if date else datetime.now(timezone.utc)
            age = (datetime.now(timezone.utc) - dt).days
            sha = c0.get("sha", "")
            return {
                "path": rel_path,
                "sha": sha[:10],
                "author": author.get("name") or "",
                "email": author.get("email") or "",
                "date": date,
                "age_days": age,
                "subject": (commit.get("message") or "").split("\n")[0][:100],
                "url": c0.get("html_url") or f"https://github.com/{self.repo}/commit/{sha}",
                "is_test": rel_path.startswith("tests/"),
            }
        except Exception:
            return None

    def merged_prs_for_path(self, rel_path: str, max_prs: int = 3) -> list[dict]:
        """Find recently merged PRs that likely touched this path."""
        if rel_path in self._pr_cache:
            return self._pr_cache[rel_path][:max_prs]
        prs: list[dict] = []
        # Prefer commit messages on the path (1 API call) — avoid per-PR fetches when rate-limited
        try:
            commits = self._get(f"repos/{self.repo}/commits", params={"path": rel_path, "per_page": 10})
        except Exception:
            commits = []
        nums: list[int] = []
        titles: dict[int, str] = {}
        for c in commits:
            msg = (c.get("commit") or {}).get("message", "")
            subject = msg.split("\n")[0][:100]
            for m in re.finditer(r"\(#(\d+)\)", msg):
                n = int(m.group(1))
                if n not in nums:
                    nums.append(n)
                    titles[n] = subject
        for n in nums[:max_prs]:
            prs.append(
                {
                    "number": n,
                    "title": titles.get(n, f"cephci#{n}"),
                    "url": f"https://github.com/{self.repo}/pull/{n}",
                    "component": "cephci",
                    "confidence": 0.7,
                    "labels": [],
                    "author": "",
                    "source": "cephci",
                    "files_hint": rel_path,
                }
            )
        self._pr_cache[rel_path] = prs
        return prs[:max_prs]

    def analyze_log(self, log: str, test_name: str = "") -> dict:
        """Main entry: paths + commits + owner + suspect cephci PRs + evidence lines."""
        paths = rank_cephci_paths(extract_cephci_paths(log))
        # If traceback empty, derive a best-effort test path from test name
        if not paths and test_name and "/" in test_name:
            suite, leaf = test_name.split("/", 1)
            # cannot map display name → file reliably; leave empty
            pass

        commits: list[dict] = []
        # Cap API usage: primary test frames first (max 3 paths)
        for p in paths[:3]:
            info = self.last_commit(p)
            if info:
                commits.append(info)

        primary = next((c for c in commits if c.get("is_test")), None) or (commits[0] if commits else None)
        owner = ""
        if primary:
            owner = primary.get("email") or primary.get("author") or ""

        recent_tests = [c for c in commits if c.get("is_test") and c.get("age_days", 999) <= self.recent_days]
        recent_any = [c for c in commits if c.get("age_days", 999) <= self.recent_days]

        suspect_prs: list[dict] = []
        for c in (recent_tests or commits)[:3]:
            for pr in self.merged_prs_for_path(c["path"], max_prs=2):
                if not any(x["number"] == pr["number"] for x in suspect_prs):
                    suspect_prs.append(pr)

        evidence: list[str] = []
        if paths:
            evidence.append("cephci traceback files: " + ", ".join(paths[:4]))
        for c in commits[:4]:
            tag = "test" if c.get("is_test") else "harness"
            evidence.append(
                f"cephci[{tag}] {c['path']} — {c['age_days']}d ago {c['author']} — {c['subject']}"
            )
        if recent_tests:
            evidence.append(
                f"Recent cephci TEST change ≤{self.recent_days}d → lean script "
                f"({', '.join(c['path'] for c in recent_tests[:2])})"
            )
        elif recent_any and not recent_tests:
            evidence.append(
                f"Only harness lib changed recently ({recent_any[0]['path']}); "
                f"test modules stale → do not blame script from harness alone"
            )
        elif commits and not recent_any:
            evidence.append("No recent cephci changes on traceback files → product more likely")

        return {
            "paths": paths,
            "commits": commits,
            "primary": primary,
            "owner": owner,
            "suspect_prs": suspect_prs[:5],
            "evidence": evidence,
            "recent_test_change": bool(recent_tests),
            "recent_harness_only": bool(recent_any) and not bool(recent_tests),
            "lean_script": bool(recent_tests),
            "lean_product": (not recent_tests) and bool(commits),
        }

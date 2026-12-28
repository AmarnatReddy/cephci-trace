"""Build per-test timelines from recent cephci run directories (xunit-backed).

Shows the last N *actual* PASS/FAIL executions of a test across builds.
Runs where the test is absent are skipped (no NOT_FOUND placeholders).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..utils.log_paths import (
    candidate_err_names,
    http_url_for_path,
    sanitize_test_filename,
    split_test_name,
)

REAL_STATUSES = {"PASS", "FAIL"}


@dataclass
class RunRef:
    stream: str
    version: str
    run_id: str
    path: Path
    mtime: float
    component: str = ""  # regression lane: rados/nfs-ganesha/…

    @property
    def build(self) -> str:
        if self.component:
            return f"{self.version}/{self.component}/{self.run_id}"
        return f"{self.version}/{self.run_id}"


@dataclass
class RunTimelineIndex:
    """Cached suite xunit results for recent runs."""

    mount_root: Path
    job_kind: str = "sanity"
    job_kinds: tuple[str, ...] | list[str] | None = None  # if set, scan these kinds
    log_base: str = "http://9.11.121.102/logs"
    rhel: str = "rhel-10"
    max_runs_scan: int = 80
    # run_path -> suite -> {testcase_name_lower: status}
    _suite_cache: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    _runs: list[RunRef] = field(default_factory=list)

    def __post_init__(self):
        self.mount_root = Path(self.mount_root)
        if self.job_kinds is None:
            # Primary kind first; also allow same-stream siblings only when explicitly multi
            self.job_kinds = (self.job_kind,)
        if not self._runs:
            self._runs = self._discover_runs()

    def _discover_runs(self) -> list[RunRef]:
        ibm = self.mount_root / "IBM"
        if not ibm.is_dir():
            return []
        kinds = tuple(self.job_kinds or (self.job_kind,))
        runs: list[RunRef] = []
        for stream_dir in sorted(ibm.iterdir()):
            if not stream_dir.is_dir():
                continue
            rhel_dirs = []
            primary = stream_dir / self.rhel
            if primary.is_dir():
                rhel_dirs.append(primary)
            for rh in stream_dir.iterdir():
                if rh.is_dir() and rh.name.startswith("rhel-") and rh not in rhel_dirs:
                    rhel_dirs.append(rh)
            for rhel_dir in rhel_dirs:
                for kind in kinds:
                    base = rhel_dir / kind
                    if not base.is_dir():
                        continue
                    for ver_dir in base.iterdir():
                        if not ver_dir.is_dir():
                            continue
                        # Layout A (sanity/bvt): <ver>/<run>/logs
                        # Layout B (regression): <ver>/<component>/<run>/logs
                        for run_dir, component in self._iter_run_dirs(ver_dir):
                            try:
                                mtime = run_dir.stat().st_mtime
                            except OSError:
                                continue
                            runs.append(
                                RunRef(
                                    stream=stream_dir.name,
                                    version=ver_dir.name,
                                    run_id=run_dir.name,
                                    path=run_dir,
                                    mtime=mtime,
                                    component=component,
                                )
                            )
        # Prefer runs matching primary job_kind when timestamps tie by sorting kind weight via path
        primary = self.job_kind

        def sort_key(r: RunRef):
            kind_boost = 0 if f"/{primary}/" in str(r.path).replace("\\", "/") else 1
            return (kind_boost, -r.mtime)

        runs.sort(key=sort_key)
        return runs[: self.max_runs_scan]

    @staticmethod
    def _iter_run_dirs(ver_dir: Path):
        """Yield (run_dir, component) for dirs that contain a logs/ folder."""
        for child in ver_dir.iterdir():
            if not child.is_dir():
                continue
            # <ver>/<run>/logs
            if (child / "logs").is_dir():
                yield child, ""
                continue
            # <ver>/<component>/<run>/logs
            for run_dir in child.iterdir():
                if run_dir.is_dir() and (run_dir / "logs").is_dir():
                    yield run_dir, child.name

    def _parse_suite_xunit(self, run: RunRef, suite: str) -> dict[str, str]:
        key = str(run.path)
        if key not in self._suite_cache:
            self._suite_cache[key] = {}
        if suite in self._suite_cache[key]:
            return self._suite_cache[key][suite]

        xunit = run.path / "logs" / suite / "xunit.xml"
        mapping: dict[str, str] = {}
        if xunit.is_file():
            try:
                root = ET.parse(xunit).getroot()
                for tc in root.iter("testcase"):
                    name = (tc.attrib.get("name") or "").strip()
                    if not name:
                        continue
                    if tc.find("failure") is not None or tc.find("error") is not None:
                        status = "FAIL"
                    elif tc.find("skipped") is not None:
                        status = "SKIP"
                    else:
                        status = "PASS"
                    mapping[name.lower()] = status
            except Exception:
                mapping = {}
        self._suite_cache[key][suite] = mapping
        return mapping

    def _match_status(self, mapping: dict[str, str], leaf: str) -> str | None:
        if not mapping:
            return None
        leaf_l = leaf.lower().strip()
        if leaf_l in mapping:
            return mapping[leaf_l]
        # fuzzy: containment either way
        for name, st in mapping.items():
            if leaf_l in name or name in leaf_l:
                return st
        return None

    def _log_url(self, run: RunRef, suite: str, leaf: str, status: str) -> str:
        suite_dir = run.path / "logs" / suite
        # prefer .err on FAIL, .log otherwise
        names = candidate_err_names(leaf)
        if status == "PASS":
            names = [n.replace(".err", ".log") for n in names] + names
        for name in names:
            p = suite_dir / name
            if p.is_file():
                url = http_url_for_path(p, mount_root=self.mount_root, log_base=self.log_base)
                if url:
                    return url
        # suite dir fallback
        if suite_dir.is_dir():
            url = http_url_for_path(suite_dir, mount_root=self.mount_root, log_base=self.log_base)
            if url:
                return url.rstrip("/") + "/"
        url = http_url_for_path(run.path, mount_root=self.mount_root, log_base=self.log_base)
        return (url.rstrip("/") + "/") if url else ""

    def _entry_for(self, run: RunRef, suite: str, leaf: str, status: str) -> dict:
        from datetime import datetime, timezone

        date = datetime.fromtimestamp(run.mtime, tz=timezone.utc).strftime("%Y-%m-%d")
        return {
            "build": run.build,
            "version": run.build,
            "status": status,
            "date": date,
            "log_url": self._log_url(run, suite, leaf, status),
            "stream": run.stream,
            "last_pass": False,
        }

    def timeline_for(
        self,
        test_name: str,
        n: int = 6,
        *,
        include_current_build: str | None = None,
        current_status: str | None = None,
        include_last_pass: bool = True,
    ) -> list[dict]:
        """Return up to n real PASS/FAIL runs, oldest → newest.

        Skips runs where the testcase is not present in xunit.
        Always tries to include the most recent PASS (last known good) even if
        it falls outside the last-n window — useful as a log starting point.
        """
        suite, leaf = split_test_name(test_name)
        if not suite or not leaf:
            return []

        hits: list[dict] = []
        last_pass: dict | None = None
        seen_builds: set[str] = set()

        for run in self._runs:
            build = run.build
            if build in seen_builds:
                continue
            mapping = self._parse_suite_xunit(run, suite)
            status = self._match_status(mapping, leaf)
            if status not in REAL_STATUSES:
                continue
            seen_builds.add(build)
            entry = self._entry_for(run, suite, leaf, status)
            # first PASS we see while scanning newest→oldest is the last known good
            if status == "PASS" and last_pass is None:
                last_pass = dict(entry)
                last_pass["last_pass"] = True
            if len(hits) < n:
                hits.append(entry)

        # hits are newest-first; reverse for display oldest→newest
        hits.reverse()

        # Ensure current failing build is represented if known and missing
        if include_current_build and current_status in REAL_STATUSES:
            if not any(h["build"] == include_current_build for h in hits):
                hits.append(
                    {
                        "build": include_current_build,
                        "version": include_current_build,
                        "status": current_status,
                        "date": "",
                        "log_url": self._log_url_for_build_string(
                            include_current_build, suite, leaf, current_status
                        ),
                        "stream": "",
                        "last_pass": False,
                    }
                )
                if len(hits) > n:
                    hits = hits[-n:]

        if include_last_pass and last_pass:
            # Mark last PASS inside the window, or prepend if outside it
            in_window = False
            for h in hits:
                if h["build"] == last_pass["build"] and h["status"] == "PASS":
                    h["last_pass"] = True
                    in_window = True
                    break
            if not in_window:
                hits = [last_pass] + hits
                # keep window readable: last_pass + last n runs
                if len(hits) > n + 1:
                    # keep pinned last_pass + newest n
                    hits = [hits[0]] + hits[-(n):]

        return hits

    def _log_url_for_build_string(self, build: str, suite: str, leaf: str, status: str) -> str:
        ver, run = (build.split("/", 1) + [""])[:2] if "/" in build else (build, "")
        for r in self._runs:
            if r.version == ver and (not run or r.run_id == run):
                return self._log_url(r, suite, leaf, status)
        return ""

    def pass_rate(self, timeline: list[dict]) -> tuple[float | None, int]:
        real = [h for h in timeline if (h.get("status") or "").upper() in REAL_STATUSES]
        if not real:
            return None, 0
        passes = sum(1 for h in real if h["status"] == "PASS")
        return passes / len(real), len(real)


def sanitize_timeline(timeline: list[dict], n: int = 6) -> list[dict]:
    """Drop NOT_FOUND/SKIP/empty and keep last n real PASS/FAIL (oldest→newest)."""
    real = []
    for h in timeline or []:
        st = (h.get("status") or "").upper()
        if st not in REAL_STATUSES:
            continue
        item = dict(h)
        item["status"] = st
        item["version"] = item.get("version") or item.get("build") or ""
        item["build"] = item.get("build") or item["version"]
        real.append(item)
    if len(real) > n:
        real = real[-n:]
    return real

#!/usr/bin/env python3
"""Re-classify an existing hosted report using cephci traceback/git evidence."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/opt/cephci-trace")

from cephci_trace.collectors.cephci_git import CephciGitCollector  # noqa: E402
from cephci_trace.engine.classifier import TraceEngine  # noqa: E402
from cephci_trace.models.test_result import BuildInfo, TestResult, TestSuiteResult  # noqa: E402
from cephci_trace.reporters.html import HTMLReporter  # noqa: E402
from cephci_trace.reporters.json_report import JSONReporter  # noqa: E402
from cephci_trace.utils.log_paths import (  # noqa: E402
    find_test_log,
    http_url_for_build,
    http_url_for_path,
    read_full_log,
)

MOUNT = Path("/mnt/cephci")
CACHE = Path("/opt/cephci-trace/logs_cache")
LOG_BASE = "http://9.11.121.102/logs"
JOB_KIND = "sanity"


def _load_log(test_name: str, build: str) -> tuple[str, str]:
    p = find_test_log(test_name, build, mount_root=MOUNT, cache_roots=[CACHE], job_kind=JOB_KIND)
    text = read_full_log(p, max_chars=200_000)
    url = http_url_for_path(p, mount_root=MOUNT, log_base=LOG_BASE) if p else ""
    if not url:
        url = http_url_for_build(build, test_name, mount_root=MOUNT, log_base=LOG_BASE, job_kind=JOB_KIND)
    return text, url


def _enrich_timeline(test_name: str, timeline: list[dict]) -> list[dict]:
    out = []
    for h in timeline or []:
        build = h.get("version") or h.get("build") or ""
        item = dict(h)
        item["version"] = build
        item["build"] = build
        if not item.get("log_url") and build:
            p = find_test_log(test_name, build, mount_root=MOUNT, cache_roots=[CACHE], job_kind=JOB_KIND)
            item["log_url"] = (
                http_url_for_path(p, mount_root=MOUNT, log_base=LOG_BASE)
                if p
                else http_url_for_build(build, test_name, mount_root=MOUNT, log_base=LOG_BASE, job_kind=JOB_KIND)
            )
        out.append(item)
    return out


def main() -> int:
    report_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "/var/www/trace/trace-sanity-10.0-21.1.1-28-22")
    trace_path = report_dir / "trace.json"
    if not trace_path.exists():
        print(f"missing {trace_path}", file=sys.stderr)
        return 1

    trace = json.loads(trace_path.read_text())
    build = trace.get("build") or {}
    build_id = str(build.get("number") or "")
    job = build.get("job") or "sanity-10.0"

    # Preserve prior timeline if present
    old_by_test = {f["test"]: f for f in trace.get("failures", [])}

    results: list[TestResult] = []
    for f in trace.get("failures", []):
        name = f["test"]
        log, log_url = _load_log(name, build_id)
        # keep a short error_message for analyzers that look at it
        err = ""
        for line in (log or "").splitlines():
            if "Error" in line or "FAILED" in line or "Permission denied" in line:
                err = line[:500]
                break
        results.append(
            TestResult(
                name=name,
                suite=name.split("/", 1)[0] if "/" in name else "",
                status="FAILED",
                stage="test",
                log_excerpt=log,
                error_message=err,
                log_url=log_url,
                owner=f.get("owner") or "",
            )
        )

    suite = TestSuiteResult(
        job_name=job,
        build_number=build_id,
        build_info=BuildInfo(
            job_name=job,
            build_number=build_id,
            version=str(build.get("version") or ""),
            build_url=str(build.get("url") or ""),
        ),
        results=results,
    )

    cephci = CephciGitCollector(repo="red-hat-storage/cephci", recent_days=45)
    engine = TraceEngine(
        config={
            "history": {"new_threshold_runs": 5},
            "github": {"cephci_repo": "red-hat-storage/cephci", "token": ""},
            "classification": {"cephci_recent_days": 45},
        },
        history_store=None,
        use_llm=False,
        cephci_git=cephci,
    )
    cr = engine.classify_suite(suite)

    # restore timelines + ensure log urls/snippets
    for c in cr.classifications:
        prev = old_by_test.get(c.test_name, {})
        tl = prev.get("history_timeline") or c.history_timeline or []
        c.history_timeline = _enrich_timeline(c.test_name, tl)
        if prev.get("history_pass_rate") is not None and c.history_pass_rate is None:
            c.history_pass_rate = prev.get("history_pass_rate")
        if prev.get("history_total_runs") and not c.history_total_runs:
            c.history_total_runs = prev.get("history_total_runs") or len(c.history_timeline)
        if not c.log_url:
            c.log_url = prev.get("log_url") or ""
        # full log already in log_snippet from classifier/extract; prefer full .err
        if results:
            match = next((r for r in results if r.name == c.test_name), None)
            if match and match.log_excerpt:
                c.log_snippet = match.log_excerpt
                c.log_url = c.log_url or match.log_url

    extra = trace.get("extra") or {"version": "0.1.3-cephci-evidence"}
    JSONReporter().write(cr, report_dir / "trace.json", extra=extra)
    HTMLReporter().render(cr, extra=extra, output_dir=str(report_dir))

    # summary
    from collections import Counter
    cats = Counter(c.category.value for c in cr.classifications)
    print(f"OK reclassified {report_dir}")
    print(f"categories={dict(cats)}")
    for c in cr.classifications[:3]:
        print("---")
        print(c.test_name[:70], "=>", c.category.value, c.subreason.value if c.subreason else "", f"conf={c.confidence}")
        print("owner", c.owner)
        for e in c.evidence[:5]:
            print(" ", e)
        for pr in c.suspect_prs[:3]:
            print("  PR", pr.get("source"), pr.get("number"), pr.get("title", "")[:60])
    print(f"url=http://10.64.66.91:8000/{report_dir.name}/index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

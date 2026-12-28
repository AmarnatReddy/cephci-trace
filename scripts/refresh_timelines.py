#!/usr/bin/env python3
"""Rebuild failure timelines from xunit (last N real PASS/FAIL) and refresh HTML."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/opt/cephci-trace")

from cephci_trace.collectors.run_timeline import RunTimelineIndex, sanitize_timeline  # noqa: E402
from cephci_trace.models.classification import (  # noqa: E402
    Classification,
    ClassificationResult,
    FailureCategory,
    SubReason,
)
from cephci_trace.reporters.html import HTMLReporter  # noqa: E402
from cephci_trace.reporters.json_report import JSONReporter  # noqa: E402


def main() -> int:
    report_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "/var/www/trace/trace-sanity-10.0-21.1.1-28-22")
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    trace_path = report_dir / "trace.json"
    trace = json.loads(trace_path.read_text())
    build = trace.get("build") or {}
    current = str(build.get("number") or "")

    idx = RunTimelineIndex(
        mount_root="/mnt/cephci",
        job_kind="sanity",
        log_base="http://9.11.121.102/logs",
        max_runs_scan=80,
    )

    classifications = []
    for i, f in enumerate(trace.get("failures", [])):
        name = f["test"]
        tl = idx.timeline_for(name, n=n, include_current_build=current, current_status="FAIL")
        if not tl:
            tl = sanitize_timeline(f.get("history_timeline") or [], n=n)
        rate, total = idx.pass_rate(tl)
        snippet = ""
        tfile = report_dir / f"traces/{i:03d}.txt"
        if tfile.exists():
            snippet = tfile.read_text(errors="replace")
        classifications.append(
            Classification(
                test_name=name,
                category=FailureCategory(f.get("category") or "unknown"),
                subreason=SubReason(f["subreason"]) if f.get("subreason") else None,
                confidence=float(f.get("confidence") or 0),
                evidence=f.get("evidence") or [],
                suspect_prs=f.get("suspect_prs") or [],
                rerun_triggered=bool(f.get("rerun_triggered")),
                rerun_build=f.get("rerun_build") or "",
                is_new_test=bool(f.get("is_new_test")),
                owner=f.get("owner") or "",
                history_pass_rate=rate if rate is not None else f.get("history_pass_rate"),
                history_timeline=tl,
                history_total_runs=total or len(tl),
                log_snippet=snippet,
                log_url=f.get("log_url") or "",
                suggested_action=f.get("suggested_action") or "",
            )
        )

    cr = ClassificationResult(
        build_job=build.get("job", ""),
        build_number=build.get("number", ""),
        classifications=classifications,
        build_info=build,
        generated_at=trace.get("generated_at", ""),
        reruns=trace.get("reruns") or [],
    )
    extra = trace.get("extra") or {"version": "0.1.5-timeline"}
    JSONReporter().write(cr, report_dir / "trace.json", extra=extra)
    HTMLReporter().render(cr, extra=extra, output_dir=str(report_dir))

    # sanity stats
    nf = sum(
        1
        for c in classifications
        for h in c.history_timeline
        if (h.get("status") or "").upper() not in ("PASS", "FAIL")
    )
    lens = [len(c.history_timeline) for c in classifications]
    print(f"OK timelines refreshed n<={n}")
    print(f"failures={len(classifications)} non_passfail_entries={nf}")
    print(f"timeline_lens min={min(lens) if lens else 0} max={max(lens) if lens else 0} avg={sum(lens)/max(len(lens),1):.1f}")
    # show NFS delegation sample
    for c in classifications:
        if "delegation" in c.test_name.lower():
            print("sample", c.test_name[:50], [(h["build"], h["status"]) for h in c.history_timeline])
            break
    print(f"url=http://10.64.66.91:8000/{report_dir.name}/index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

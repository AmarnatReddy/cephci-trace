#!/usr/bin/env python3
"""Re-render index.html from existing trace.json + traces/*.txt (no reclassify)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/opt/cephci-trace")

from cephci_trace.models.classification import (  # noqa: E402
    Classification,
    ClassificationResult,
    FailureCategory,
    SubReason,
)
from cephci_trace.reporters.html import HTMLReporter  # noqa: E402


def main() -> int:
    report_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "/var/www/trace/trace-sanity-10.0-21.1.1-28-22")
    trace = json.loads((report_dir / "trace.json").read_text())
    build = trace.get("build") or {}
    classifications = []
    for i, f in enumerate(trace.get("failures", [])):
        snippet = ""
        tfile = report_dir / f"traces/{i:03d}.txt"
        if tfile.exists():
            snippet = tfile.read_text(errors="replace")
        classifications.append(
            Classification(
                test_name=f["test"],
                category=FailureCategory(f.get("category") or "unknown"),
                subreason=SubReason(f["subreason"]) if f.get("subreason") else None,
                confidence=float(f.get("confidence") or 0),
                evidence=f.get("evidence") or [],
                suspect_prs=f.get("suspect_prs") or [],
                rerun_triggered=bool(f.get("rerun_triggered")),
                rerun_build=f.get("rerun_build") or "",
                is_new_test=bool(f.get("is_new_test")),
                owner=f.get("owner") or "",
                history_pass_rate=f.get("history_pass_rate"),
                history_timeline=f.get("history_timeline") or [],
                history_total_runs=int(f.get("history_total_runs") or len(f.get("history_timeline") or [])),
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
    extra = trace.get("extra") or {"version": "0.1.4-readable"}
    HTMLReporter().render(cr, extra=extra, output_dir=str(report_dir))
    print(f"OK refreshed {report_dir}/index.html ({len(classifications)} failures)")
    print(f"url=http://10.64.66.91:8000/{report_dir.name}/index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

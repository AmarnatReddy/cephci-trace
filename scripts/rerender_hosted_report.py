#!/usr/bin/env python3
"""Re-render an existing hosted TRC report with full .err traces + timeline log links."""
from __future__ import annotations

import html as htmlmod
import json
import re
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


def _parse_snippets(old_html: str) -> dict[str, str]:
    out: dict[str, str] = {}
    patterns = [
        r'class="snippet"[^>]*data-full="([^"]*)"[^>]*data-title="([^"]*)"',
        r'class="snippet"[^>]*data-title="([^"]*)"[^>]*data-full="([^"]*)"',
    ]
    for i, pat in enumerate(patterns):
        for m in re.finditer(pat, old_html):
            if i == 0:
                snippet, title = m.group(1), m.group(2)
            else:
                title, snippet = m.group(1), m.group(2)
            out[htmlmod.unescape(title)] = htmlmod.unescape(snippet)
    return out


def _timeline_for(old_html: str, test_name: str) -> list[dict]:
    idx = old_html.find(test_name)
    if idx < 0:
        return []
    t0 = old_html.find('class="timeline"', idx)
    if t0 < 0 or t0 - idx > 20000:
        # also accept already-rendered tl-item blocks
        t0 = old_html.find('class="timeline-stack"', idx)
        if t0 < 0 or t0 - idx > 20000:
            return []
        t1 = old_html.find("</div>", t0)
        block = old_html[t0 : t1 + 6]
        items = []
        for dm in re.finditer(
            r'class="tl-item[^"]*"[^>]*title="([^"]*)"[^>]*>([^<]+)',
            block,
        ):
            title = htmlmod.unescape(dm.group(1))
            label = htmlmod.unescape(dm.group(2)).replace(" ↗", "").strip()
            parts = [p.strip() for p in title.split("•")]
            build = parts[0] if parts else label.split("•")[0].strip()
            status = parts[1] if len(parts) > 1 else ""
            if "•" in label:
                lp = [p.strip() for p in label.split("•")]
                build = lp[0] or build
                status = lp[1] if len(lp) > 1 else status
            date = parts[2].strip().split()[0] if len(parts) > 2 else ""
            items.append(
                {
                    "build": build,
                    "version": build,
                    "status": status.upper(),
                    "date": date,
                    "log_url": "",
                }
            )
        return items

    t1 = old_html.find("</div>", t0)
    block = old_html[t0 : t1 + 6]
    items = []
    for dm in re.finditer(r'class="dot (dot-\w+)[^"]*"[^>]*title="([^"]*)"', block):
        kind, title = dm.group(1), htmlmod.unescape(dm.group(2))
        parts = [p.strip() for p in title.split("•")]
        build = parts[0] if parts else ""
        status = parts[1] if len(parts) > 1 else ("PASS" if "pass" in kind else "FAIL")
        date = ""
        if len(parts) > 2:
            rest = parts[2].strip().split()
            date = rest[0] if rest else ""
        items.append(
            {
                "build": build,
                "version": build,
                "status": status.upper(),
                "date": date,
                "log_url": "",
            }
        )
    return items


def _enrich_timeline(test_name: str, timeline: list[dict]) -> list[dict]:
    out = []
    for h in timeline:
        build = h.get("version") or h.get("build") or ""
        url = ""
        # prefer concrete .err/.log when present
        p = find_test_log(
            test_name,
            build,
            mount_root=MOUNT,
            cache_roots=[CACHE],
            job_kind=JOB_KIND,
        )
        if p:
            url = http_url_for_path(p, mount_root=MOUNT, log_base=LOG_BASE)
        if not url:
            url = http_url_for_build(
                build,
                test_name,
                mount_root=MOUNT,
                log_base=LOG_BASE,
                job_kind=JOB_KIND,
            )
        item = dict(h)
        item["version"] = build
        item["build"] = build
        item["log_url"] = url
        out.append(item)
    return out


def _load_full_log(test_name: str, current_build: str, fallback: str = "") -> tuple[str, str]:
    """Return (full_text, log_url) for the current failure."""
    p = find_test_log(
        test_name,
        current_build,
        mount_root=MOUNT,
        cache_roots=[CACHE],
        job_kind=JOB_KIND,
    )
    # also try cache keyed only by run id
    if not p:
        ver, run = (current_build.split("/", 1) + [""])[:2] if "/" in current_build else (current_build, current_build)
        p = find_test_log(
            test_name,
            f"{ver}/{run}" if ver and run else current_build,
            mount_root=MOUNT,
            cache_roots=[CACHE, CACHE / (run or "22")],
            job_kind=JOB_KIND,
        )
    text = read_full_log(p, max_chars=200_000)
    url = http_url_for_path(p, mount_root=MOUNT, log_base=LOG_BASE) if p else ""
    if not url:
        url = http_url_for_build(
            current_build,
            test_name,
            mount_root=MOUNT,
            log_base=LOG_BASE,
            job_kind=JOB_KIND,
        )
    if not text:
        text = fallback or ""
    return text, url


def main() -> int:
    report_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "/var/www/trace/trace-sanity-10.0-21.1.1-28-22")
    index_path = report_dir / "index.html"
    trace_path = report_dir / "trace.json"
    if not index_path.exists() or not trace_path.exists():
        print(f"missing index.html or trace.json under {report_dir}", file=sys.stderr)
        return 1

    # Prefer pre-ui-fix backup for timeline/snippet parsing if present
    bak = report_dir / "index.html.pre-ui-fix"
    source_html = bak.read_text() if bak.exists() else index_path.read_text()
    if not bak.exists():
        bak.write_text(index_path.read_text())

    trace = json.loads(trace_path.read_text())
    snippets = _parse_snippets(source_html)
    build_info = trace.get("build") or {}
    current_build = str(build_info.get("number") or "")
    # normalize 21.1.1-28/22 style
    if current_build and "/" not in current_build and build_info.get("version"):
        # e.g. number might already be full; else compose from version + last path segment
        current_build = str(build_info.get("number"))

    classifications: list[Classification] = []
    for f in trace.get("failures", []):
        name = f["test"]
        cat = FailureCategory(f.get("category") or "unknown")
        sub = SubReason(f["subreason"]) if f.get("subreason") else None
        fallback = snippets.get(name, "")
        full, log_url = _load_full_log(name, current_build, fallback=fallback)
        tl = _enrich_timeline(name, _timeline_for(source_html, name))
        pr = f.get("history_pass_rate")
        if pr is None and tl:
            pr = sum(1 for h in tl if h["status"] == "PASS") / len(tl)
        classifications.append(
            Classification(
                test_name=name,
                category=cat,
                subreason=sub,
                confidence=float(f.get("confidence") or 0),
                evidence=f.get("evidence") or [],
                suspect_prs=f.get("suspect_prs") or [],
                rerun_triggered=bool(f.get("rerun_triggered")),
                rerun_build=f.get("rerun_build") or "",
                is_new_test=bool(f.get("is_new_test")),
                owner=f.get("owner") or "",
                history_pass_rate=pr,
                history_timeline=tl,
                history_total_runs=len(tl) if tl else 0,
                log_snippet=full,
                log_url=log_url or f.get("log_url") or "",
                suggested_action=f.get("suggested_action") or "",
            )
        )

    cr = ClassificationResult(
        build_job=build_info.get("job", "sanity-10.0"),
        build_number=build_info.get("number", ""),
        classifications=classifications,
        build_info=build_info,
        generated_at=trace.get("generated_at", ""),
        reruns=trace.get("reruns") or [],
    )
    extra = trace.get("extra") or {"version": "0.1.2-ui"}
    HTMLReporter().render(cr, extra=extra, output_dir=str(report_dir))

    # persist richer trace.json for next time
    richer = dict(trace)
    richer["failures"] = [
        {
            **{k: f.get(k) for k in f},
            "log_url": c.log_url,
            "log_chars": len(c.log_snippet or ""),
            "history_timeline": c.history_timeline,
            "trace_src": c.trace_src,
        }
        for f, c in zip(trace.get("failures", []), classifications)
    ]
    (report_dir / "trace.json").write_text(json.dumps(richer, indent=2))

    new_html = index_path.read_text()
    assert "View stacktrace" in new_html
    assert "data-trace-src=" in new_html
    assert "tl-pass" in new_html
    n_linked = new_html.count(" ↗</a>")
    traces = list((report_dir / "traces").glob("*.txt"))
    sizes = sorted((p.stat().st_size for p in traces), reverse=True)

    print(f"OK re-rendered {report_dir}")
    print(f"failures={len(classifications)}")
    print(f"trace_files={len(traces)} largest={sizes[0] if sizes else 0} smallest={sizes[-1] if sizes else 0}")
    print(f"timeline_links={n_linked}")
    print(f"with_log_url={sum(1 for c in classifications if c.log_url)}")
    print(f"avg_log_chars={sum(len(c.log_snippet) for c in classifications)//max(len(classifications),1)}")
    if classifications:
        print(f"sample_tl={classifications[0].history_timeline[:2]}")
    print(f"url=http://10.64.66.91:8000/{report_dir.name}/index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

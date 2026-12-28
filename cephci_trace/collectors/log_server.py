"""Log Server collector — http://9.11.121.102/logs/… (Jenkins layout + IBM cephci)."""
from __future__ import annotations

import pathlib
import re
import xml.etree.ElementTree as ET

import requests

from ..models.test_result import BuildInfo, TestResult, TestSuiteResult
from ..utils.log_paths import (
    candidate_err_names,
    http_url_for_path,
    normalize_log_url,
    parse_ibm_logs_url,
    read_full_log,
)


class LogServerCollector:
    """Fetch logs from browsable HTTP dir or local /mnt/cephci mirror.

    Layouts:
      Classic:  /logs/<job>/<build>/junit.xml
      IBM:      /logs/IBM/<stream>/<rhel>/<kind>/<ver>/[component/]<run>/logs/<Suite>/xunit.xml
    """

    def __init__(
        self,
        base_url: str = "http://9.11.121.102/logs",
        timeout: int = 30,
        mount_root: str = "/mnt/cephci",
    ):
        self.base = normalize_log_url(base_url) or "http://9.11.121.102/logs"
        self.timeout = timeout
        self.mount_root = pathlib.Path(mount_root)
        self.session = requests.Session()

    def _get(self, url: str) -> requests.Response:
        r = self.session.get(url, timeout=self.timeout)
        r.raise_for_status()
        return r

    def list_files(self, job: str, build: int | str) -> list[str]:
        url = f"{self.base}/{job}/{build}/"
        try:
            html = self._get(url).text
            hrefs = re.findall(r'href="([^"]+)"', html, re.I)
            return [
                h.strip("/")
                for h in hrefs
                if h not in ("../", "/", "./", "") and not h.startswith("?") and not h.startswith("/")
            ]
        except Exception:
            return []

    def fetch_text(self, job: str, build: int | str, filename: str) -> str:
        url = f"{self.base}/{job}/{build}/{filename.lstrip('/')}"
        try:
            return self._get(url).text
        except Exception:
            return ""

    def fetch_suite(self, job: str, build: int | str) -> TestSuiteResult:
        """Load test results: prefer IBM run logs (xunit per suite), else classic junit."""
        # 1) Full IBM URL pasted as log_base (…/IBM/…/logs or run dir)
        ibm = parse_ibm_logs_url(self.base)
        if ibm:
            suite = self._fetch_ibm_run(
                ibm,
                job_name=job or ibm.get("component") or ibm["job_kind"],
                build_number=ibm["build_id"],
            )
            if suite.results:
                return suite

        # 2) base is log root + job/build resolve into IBM path via mount heuristics
        resolved = self._resolve_ibm_from_job_build(job, build)
        if resolved:
            suite = self._fetch_ibm_run(resolved, job_name=job, build_number=resolved["build_id"])
            if suite.results:
                return suite

        # 3) Classic /logs/<job>/<build>/
        return self._fetch_classic(job, build)

    def _resolve_ibm_from_job_build(self, job: str, build: int | str) -> dict | None:
        """When base is http://…/logs, try to locate the run under /mnt/cephci."""
        b = str(build or "").strip().strip("/")
        if not b:
            return None
        # Already a full IBM URL in base? handled above.
        if "/IBM/" in self.base:
            # base may be truncated stream root — try joining build segments
            cand = normalize_log_url(f"{self.base}/{b}/logs")
            return parse_ibm_logs_url(cand)

        # Prefer explicit component/run in build field
        for suffix in (f"{b}/logs", b):
            # search mount for matching version/run
            pass

        from ..utils.log_paths import find_run_root, infer_job_kind, parse_build_id

        kind = infer_job_kind(job_name=job, path=self.base, default="sanity")
        ver, rest = parse_build_id(b)
        # regression: rest = component/run
        if "/" in rest:
            component, run = rest.split("/", 1)
            run = run.split("/", 1)[0]
            ibm_guess = (
                f"{self.base}/IBM/9.2/rhel-10/regression/{ver}/{component}/{run}/logs"
                if ver.startswith("20.")
                else f"{self.base}/IBM/10.0/rhel-10/regression/{ver}/{component}/{run}/logs"
            )
            parsed = parse_ibm_logs_url(ibm_guess)
            if parsed and parsed["mount_logs"].is_dir():
                return parsed

        root = find_run_root(b if "/" in b else f"{ver}/{rest}" if rest else ver, job_kind=kind, mount_root=self.mount_root)
        if root and (root / "logs").is_dir():
            return parse_ibm_logs_url(str(root / "logs"))
        return None

    def _fetch_ibm_run(self, ibm: dict, job_name: str, build_number: str) -> TestSuiteResult:
        logs_dir: pathlib.Path = ibm["mount_logs"]
        results: list[TestResult] = []
        suites_seen: list[str] = []

        if logs_dir.is_dir():
            for suite_dir in sorted(p for p in logs_dir.iterdir() if p.is_dir()):
                xunit = suite_dir / "xunit.xml"
                if not xunit.is_file():
                    continue
                suites_seen.append(suite_dir.name)
                results.extend(self._parse_suite_xunit(suite_dir, xunit, ibm))
        else:
            # HTTP fallback: list suite dirs under http_logs
            http_logs = ibm.get("http_logs") or ""
            if http_logs:
                results = self._fetch_ibm_via_http(http_logs, ibm)

        bi = BuildInfo(
            job_name=job_name,
            build_number=build_number,
            build_url=(ibm.get("http_logs") or "") + "/",
            version=ibm.get("version") or "",
        )
        return TestSuiteResult(
            job_name=job_name,
            build_number=build_number,
            build_info=bi,
            results=results,
            raw_jenkins_data={
                "log_server": True,
                "ibm": True,
                "component": ibm.get("component") or "",
                "suites": suites_seen,
                "mount_logs": str(logs_dir),
            },
        )

    def _parse_suite_xunit(
        self, suite_dir: pathlib.Path, xunit: pathlib.Path, ibm: dict
    ) -> list[TestResult]:
        out: list[TestResult] = []
        try:
            root = ET.parse(xunit).getroot()
        except Exception:
            return out
        suite_name = suite_dir.name
        # Prefer direct children of each testsuite to avoid double-counting nested suites
        testsuites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
        if not testsuites:
            testsuites = list(root.iter("testsuite"))

        seen: set[str] = set()
        for ts in testsuites:
            for tc in ts.findall("testcase"):
                leaf = (tc.get("name") or "").strip()
                if not leaf:
                    continue
                key = f"{suite_name}/{leaf}"
                if key in seen:
                    continue
                seen.add(key)
                failures = list(tc.findall("failure")) + list(tc.findall("error"))
                skipped = list(tc.findall("skipped"))
                if failures:
                    status = "FAILED"
                elif skipped:
                    status = "SKIPPED"
                else:
                    status = "PASSED"
                msg = failures[0].get("message", "") if failures else ""
                txt = (failures[0].text or "") if failures else ""

                log_path = self._find_suite_log(suite_dir, leaf, prefer_err=bool(failures))
                log_excerpt = read_full_log(log_path, max_chars=50_000) if log_path else (txt or msg)[:4000]
                log_url = ""
                if log_path:
                    log_url = http_url_for_path(
                        log_path, mount_root=self.mount_root, log_base="http://9.11.121.102/logs"
                    )
                if not log_url:
                    log_url = f"{ibm.get('http_logs', '').rstrip('/')}/{suite_name}/"

                out.append(
                    TestResult(
                        name=key,
                        suite=suite_name,
                        classname=tc.get("classname") or suite_name,
                        status=status,
                        duration=float(tc.get("time") or 0),
                        error_message=msg,
                        log_excerpt=log_excerpt[:50_000] if log_excerpt else "",
                        log_url=log_url,
                        stage="test",
                    )
                )
        return out

    def _find_suite_log(
        self, suite_dir: pathlib.Path, leaf: str, prefer_err: bool = True
    ) -> pathlib.Path | None:
        names = candidate_err_names(leaf)
        if not prefer_err:
            names = [n.replace(".err", ".log") for n in names] + names
        for name in names:
            p = suite_dir / name
            if p.is_file():
                return p
        needle = re.sub(r"\s+", "_", leaf.strip())[:50].lower()
        if needle:
            pool = sorted(suite_dir.glob("*.err")) + sorted(suite_dir.glob("*.log"))
            for p in pool:
                if needle in p.name.lower():
                    return p
        return None

    def _fetch_ibm_via_http(self, http_logs: str, ibm: dict) -> list[TestResult]:
        results: list[TestResult] = []
        try:
            html = self._get(http_logs.rstrip("/") + "/").text
        except Exception:
            return results
        hrefs = re.findall(r'href="([^"]+)"', html, re.I)
        suite_names = [
            h.strip("/")
            for h in hrefs
            if h.endswith("/") and h not in ("../", "/", "./") and not h.startswith("?")
        ]
        for suite in suite_names:
            url = f"{http_logs.rstrip('/')}/{suite}/xunit.xml"
            try:
                txt = self._get(url).text
            except Exception:
                continue
            tmp = pathlib.Path(f"/tmp/trc-{suite}-xunit.xml")
            tmp.write_text(txt)
            # Parse via temporary suite dir illusion: write beside fake mount if possible
            # Use in-memory path under /tmp/<suite>/
            sdir = pathlib.Path(f"/tmp/trc-ibm/{suite}")
            sdir.mkdir(parents=True, exist_ok=True)
            xunit = sdir / "xunit.xml"
            xunit.write_text(txt)
            results.extend(self._parse_suite_xunit(sdir, xunit, ibm))
        return results

    def _fetch_classic(self, job: str, build: int | str) -> TestSuiteResult:
        from .jenkins import JenkinsCollector

        jc = JenkinsCollector("http://dummy")
        files = self.list_files(job, build)
        junit_candidates = [
            "junit.xml",
            "results/junit.xml",
            "test-results.xml",
            "results/test-results.xml",
            "junit/results.xml",
            "tier0.xml",
            "sanity.xml",
            "xunit.xml",
        ] + [f for f in files if f.endswith(".xml") and ("junit" in f.lower() or "xunit" in f.lower())]

        for cand in junit_candidates:
            if cand in files or "/" in cand:
                txt = self.fetch_text(job, build, cand)
                if txt and "<testsuite" in txt:
                    tmp = pathlib.Path(f"/tmp/{job}-{build}-{cand.replace('/', '_')}")
                    tmp.parent.mkdir(parents=True, exist_ok=True)
                    tmp.write_text(txt)
                    results = jc.parse_local_junit(tmp)
                    if results:
                        bi = BuildInfo(
                            job_name=job,
                            build_number=build,
                            build_url=f"{self.base}/{job}/{build}/",
                        )
                        return TestSuiteResult(
                            job_name=job,
                            build_number=build,
                            build_info=bi,
                            results=results,
                            raw_jenkins_data={"log_server": True, "files": files},
                        )

        console = (
            self.fetch_text(job, build, "consoleText")
            or self.fetch_text(job, build, "console.log")
            or self.fetch_text(job, build, "run.log")
        )
        if console:
            results = self._parse_console(console)
            bi = BuildInfo(job_name=job, build_number=build, build_url=f"{self.base}/{job}/{build}/")
            return TestSuiteResult(
                job_name=job,
                build_number=build,
                build_info=bi,
                results=results,
                raw_jenkins_data={"log_server": True, "console_fallback": True},
            )

        bi = BuildInfo(job_name=job, build_number=build, build_url=f"{self.base}/{job}/{build}/")
        return TestSuiteResult(
            job_name=job,
            build_number=build,
            build_info=bi,
            results=[],
            raw_jenkins_data={"files": files},
        )

    def _parse_console(self, text: str) -> list[TestResult]:
        out: list[TestResult] = []
        patterns = [
            re.compile(r"(test_\w+).*?\bFAILED\b", re.I),
            re.compile(r"\[FAIL\].*(test_\w+)", re.I),
            re.compile(r"ERROR\s+.*?(test_\w+)", re.I),
            re.compile(r"test session.*?(test_\w+)\s+FAILED", re.I),
        ]
        for line in text.splitlines():
            for pat in patterns:
                m = pat.search(line)
                if m:
                    name = m.group(1)
                    stage = "setup" if "setup" in line.lower() else "test"
                    out.append(
                        TestResult(
                            name=name,
                            suite="",
                            status="FAILED",
                            stage=stage,
                            log_excerpt=line[:2000],
                            error_message=line[:500],
                        )
                    )
                    break
        seen: dict[str, TestResult] = {}
        for r in out:
            seen[r.name] = r
        return list(seen.values())

    def fetch_console(self, job: str, build: int | str) -> str:
        return (
            self.fetch_text(job, build, "consoleText")
            or self.fetch_text(job, build, "console.log")
            or self.fetch_text(job, build, "run.log")
        )

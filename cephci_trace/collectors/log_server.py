"""Log Server collector — http://9.11.121.102/logs/<job>/<build>/"""
from __future__ import annotations
import re, pathlib, requests
from bs4 import BeautifulSoup  # optional, fallback to regex
from ..models.test_result import TestResult, TestSuiteResult, BuildInfo
from typing import Optional

class LogServerCollector:
    """Fetch logs from browsable HTTP dir: http://9.11.121.102/logs/<job>/<build>/
    Expected layout (examples):
      /logs/cephci-bvt/395/
        consoleText / console.log
        junit.xml / results/junit.xml / test-results.xml
        cephci.log / run.log
        manifest.yaml
        *.log per suite
    Directory listing is parsed via <a href> links.
    """
    def __init__(self, base_url: str = "http://9.11.121.102/logs", timeout: int = 30):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    def _get(self, url: str) -> requests.Response:
        r = self.session.get(url, timeout=self.timeout)
        r.raise_for_status()
        return r

    def list_files(self, job: str, build: int|str) -> list[str]:
        url = f"{self.base}/{job}/{build}/"
        try:
            r = self._get(url)
            html = r.text
            # parse hrefs
            hrefs = re.findall(r'href="([^"]+)"', html, re.I)
            # filter out parent dir, absolute, query
            files = [h.strip("/") for h in hrefs if h not in ("../", "/", "./", "") and not h.startswith("?") and not h.startswith("/")]
            # also strip subdirs: keep direct files, we'll recurse if needed
            return files
        except Exception as e:
            return []

    def fetch_text(self, job: str, build: int|str, filename: str) -> str:
        url = f"{self.base}/{job}/{build}/{filename.lstrip('/')}"
        try:
            return self._get(url).text
        except Exception as e:
            return ""

    def fetch_suite(self, job: str, build: int|str) -> TestSuiteResult:
        """Try junit.xml first, fallback to console parsing."""
        from .jenkins import JenkinsCollector
        jc = JenkinsCollector("http://dummy")

        files = self.list_files(job, build)
        # candidates for junit
        junit_candidates = [
            "junit.xml", "results/junit.xml", "test-results.xml",
            "results/test-results.xml", "junit/results.xml",
            "tier0.xml", "sanity.xml"
        ] + [f for f in files if f.endswith(".xml") and "junit" in f.lower()]

        for cand in junit_candidates:
            # try direct + listed
            if cand in files or "/" in cand:
                txt = self.fetch_text(job, build, cand)
                if txt and "<testsuite" in txt:
                    # write temp and parse
                    tmp = pathlib.Path(f"/tmp/{job}-{build}-{cand.replace('/','_')}")
                    tmp.parent.mkdir(parents=True, exist_ok=True)
                    tmp.write_text(txt)
                    results = jc.parse_local_junit(tmp)
                    if results:
                        bi = BuildInfo(job_name=job, build_number=build, build_url=f"{self.base}/{job}/{build}/")
                        # try to extract version from manifest if present
                        if "manifest.yaml" in files or "9.2.yaml" in files:
                            mtxt = self.fetch_text(job, build, "manifest.yaml") or self.fetch_text(job, build, "9.2.yaml")
                            m = re.search(r"(\d+\.\d+\.\d+-\d+)", mtxt)
                            if m:
                                bi.version = m.group(1)
                        return TestSuiteResult(job_name=job, build_number=build, build_info=bi, results=results, raw_jenkins_data={"log_server": True, "files": files})

        # fallback: parse consoleText for failures (regex)
        console = self.fetch_text(job, build, "consoleText") or self.fetch_text(job, build, "console.log") or self.fetch_text(job, build, "run.log")
        if console:
            results = self._parse_console(console)
            bi = BuildInfo(job_name=job, build_number=build, build_url=f"{self.base}/{job}/{build}/")
            return TestSuiteResult(job_name=job, build_number=build, build_info=bi, results=results, raw_jenkins_data={"log_server": True, "console_fallback": True})

        # empty
        bi = BuildInfo(job_name=job, build_number=build, build_url=f"{self.base}/{job}/{build}/")
        return TestSuiteResult(job_name=job, build_number=build, build_info=bi, results=[], raw_jenkins_data={"files": files})

    def _parse_console(self, text: str) -> list[TestResult]:
        """Heuristic: extract FAILED/ERROR lines with test name."""
        out: list[TestResult] = []
        # pattern: test_xxx ... FAILED, or [FAIL] test_xxx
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
                    # try to get stage from surrounding context
                    stage = "setup" if "setup" in line.lower() else "test"
                    out.append(TestResult(name=name, suite="", status="FAILED", stage=stage, log_excerpt=line[:2000], error_message=line[:500]))
                    break
        # dedup by name
        seen = {}
        for r in out:
            seen[r.name] = r
        return list(seen.values())

    def fetch_console(self, job: str, build: int|str) -> str:
        return self.fetch_text(job, build, "consoleText") or self.fetch_text(job, build, "console.log") or self.fetch_text(job, build, "run.log")

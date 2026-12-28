"""Collect BVT/Sanity results from Jenkins."""
from __future__ import annotations
import re, json, pathlib, requests
from typing import Optional
from ..models.test_result import TestResult, TestSuiteResult, BuildInfo

# Jenkins API helpers — works with python-jenkins or raw REST for flexibility
class JenkinsCollector:
    def __init__(self, url: str, user: str="", token: str="", timeout: int=30):
        self.url = url.rstrip("/")
        self.auth = (user, token) if user and token else None
        self.timeout = timeout
        self.session = requests.Session()
        if self.auth:
            self.session.auth = self.auth

    def _get(self, path: str, params=None):
        u = f"{self.url}/{path.lstrip('/')}"
        r = self.session.get(u, params=params, timeout=self.timeout, verify=False)
        r.raise_for_status()
        return r

    def fetch_suite(self, job: str, build: int|str, suite_filter: str|None=None) -> TestSuiteResult:
        """Fetch test results for a build via Jenkins testReport API (JUnit) + console."""
        # Try Jenkins testReport API
        paths = [
            f"job/{job}/{build}/testReport/api/json",
            f"job/{job}/{build}/testReport/api/json?depth=1",
        ]
        data = None
        for p in paths:
            try:
                data = self._get(p).json()
                break
            except Exception:
                continue

        results: list[TestResult] = []
        if data:
            results = self._parse_junit_report(data, suite_filter)

        # fallback: try to parse console / artifacts if no testReport
        if not results:
            # try artifacts list for polarion/xml
            try:
                info = self._get(f"job/{job}/{build}/api/json").json()
                # look for artifacts with junit xml
                arts = info.get("artifacts", [])
                # could fetch and parse later
            except Exception:
                pass

        build_info = BuildInfo(job_name=job, build_number=build, build_url=f"{self.url}/job/{job}/{build}/")
        # try to extract version from build displayName or params
        try:
            info = self._get(f"job/{job}/{build}/api/json").json()
            display = info.get("displayName","")
            m = re.search(r"(\d+\.\d+\.\d+-\d+)", display)
            if m:
                build_info.version = m.group(1)
            # parameters
            for act in info.get("actions",[]):
                if "parameters" in act:
                    for p in act["parameters"]:
                        if p.get("name") in ("CEPH_VERSION","BUILD_VERSION","VERSION") and p.get("value"):
                            build_info.version = p["value"]
        except Exception:
            pass

        return TestSuiteResult(job_name=job, build_number=build, build_info=build_info, results=results, raw_jenkins_data=data or {})

    def _parse_junit_report(self, data: dict, suite_filter: str|None) -> list[TestResult]:
        """Parse Jenkins testReport JSON (nested suites -> cases)."""
        out: list[TestResult] = []
        suites = data.get("suites") or data.get("childReports") or []
        # Jenkins aggregates under suites[].cases
        if "suites" in data:
            suites = data["suites"]
        elif "childReports" in data:
            # flatten
            suites = []
            for cr in data["childReports"]:
                suites.extend(cr.get("result",{}).get("suites",[]))

        for suite in suites:
            sname = suite.get("name","")
            if suite_filter and suite_filter.lower() not in sname.lower():
                continue
            for case in suite.get("cases",[]):
                status = case.get("status","UNKNOWN")
                # jenkins marks FAILED/REGRESSION/PASSED/SKIPPED
                name = case.get("name") or case.get("className","") + "." + case.get("name","")
                out.append(TestResult(
                    name=case.get("name",""),
                    suite=sname,
                    classname=case.get("className",""),
                    status=status,
                    duration=float(case.get("duration") or 0),
                    error_type=(case.get("errorDetails") or "")[:200],
                    error_message=case.get("errorStackTrace") or case.get("skippedMessage") or "",
                    log_excerpt=(case.get("errorStackTrace") or "")[:4000],
                ))
        return out

    def fetch_console(self, job: str, build: int|str) -> str:
        try:
            return self._get(f"job/{job}/{build}/consoleText").text
        except Exception as e:
            return f"console fetch failed: {e}"

    def trigger_rerun(self, job: str, params: dict|None=None, token: str|None=None) -> str:
        """Trigger a (selective) rerun. Returns queue URL or build URL."""
        url = f"job/{job}/build"
        if params:
            url = f"job/{job}/buildWithParameters"
            r = self.session.post(f"{self.url}/{url}", data=params, timeout=self.timeout, verify=False)
        else:
            q = {"token": token} if token else None
            r = self.session.post(f"{self.url}/{url}", params=q, timeout=self.timeout, verify=False)
        r.raise_for_status()
        # Jenkins returns Location header with queue item
        queue_url = r.headers.get("Location","")
        return queue_url or f"{self.url}/job/{job}/"

    def parse_local_junit(self, xml_path: str|pathlib.Path) -> list[TestResult]:
        """Parse local JUnit XML (useful for offline dev/test)."""
        import xml.etree.ElementTree as ET
        p = pathlib.Path(xml_path)
        if not p.exists():
            return []
        tree = ET.parse(p)
        root = tree.getroot()
        out=[]
        for ts in root.iter("testsuite"):
            sname = ts.get("name","")
            for tc in ts.iter("testcase"):
                failures = list(tc.iter("failure")) + list(tc.iter("error"))
                status = "FAILED" if failures else "PASSED"
                if list(tc.iter("skipped")):
                    status = "SKIPPED"
                msg = failures[0].get("message","") if failures else ""
                txt = failures[0].text or "" if failures else ""
                out.append(TestResult(
                    name=tc.get("name",""),
                    suite=sname,
                    classname=tc.get("classname",""),
                    status=status,
                    duration=float(tc.get("time") or 0),
                    error_message=msg,
                    log_excerpt=txt[:4000],
                ))
        return out

    def load_trace_json(self, path: str|pathlib.Path) -> TestSuiteResult:
        """Load a synthetic trace.json (offline)."""
        p = pathlib.Path(path)
        data = json.loads(p.read_text())
        results=[]
        for r in data.get("results", data.get("failures", [])):
            results.append(TestResult(
                name=r.get("name"), suite=r.get("suite",""), classname=r.get("classname",""),
                status=r.get("status","FAILED"), stage=r.get("stage","test"),
                log_excerpt=r.get("log","")[:4000], error_message=r.get("error",""),
                log_url=r.get("log_url","")
            ))
        bi = data.get("build",{})
        binfo = BuildInfo(job_name=bi.get("job",""), build_number=bi.get("number",""), version=bi.get("version",""))
        return TestSuiteResult(job_name=bi.get("job",""), build_number=bi.get("number",""), build_info=binfo, results=results)

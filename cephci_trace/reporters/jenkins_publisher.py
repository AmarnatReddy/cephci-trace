"""Publish trace report back to Jenkins as artifact / description."""
import requests, pathlib

class JenkinsPublisher:
    def __init__(self, url: str, user: str, token: str):
        self.url=url.rstrip("/"); self.user=user; self.token=token
        self.s=requests.Session()
        if user and token: self.s.auth=(user, token)

    def set_description(self, job: str, build: int|str, html_url: str, summary: dict):
        desc = f"TRC: {summary.get('by_category',{})} | <a href='{html_url}'>Analysis</a>"
        try:
            self.s.post(f"{self.url}/job/{job}/{build}/submitDescription", data={"description": desc}, timeout=20, verify=False)
        except Exception:
            pass

    def upload_artifact(self, job: str, build: int|str, file_path: str):
        # Jenkins artifact upload is via job's workspace; fallback is to log URL
        # we document publishHTML approach instead
        return False

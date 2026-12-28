"""Notify script owner for new test failures."""
from __future__ import annotations
import requests

class ScriptOwnerNotifier:
    def __init__(self, config: dict):
        self.slack = config.get("notify",{}).get("slack_webhook","")
        self.email_enabled = config.get("notify",{}).get("email_enabled", False)
        self.owner_map = config.get("notify",{}).get("owner_map",{})

    def notify_new_test(self, classification, build_info: dict):
        msg = f"🆕 *New test failed*: `{classification.test_name}` — owner `{classification.owner or 'unknown'}`\\nBuild {build_info.get('job')} #{build_info.get('number')} — classify as *script:new_test* — please validate."

        # Slack
        if self.slack:
            try:
                requests.post(self.slack, json={"text": msg}, timeout=10)
            except Exception:
                pass

        # Email stub (extend with SMTP)
        if self.email_enabled:
            pass

        # GitHub issue stub for AI
        return {"notified": bool(self.slack or self.email_enabled), "owner": classification.owner, "test": classification.test_name}

    def create_ai(self, classification, build_info: dict) -> dict:
        """Create Action Item (Jira/Polarion stub)."""
        # In real deploy, call Jira API to create issue assigned to owner
        payload={
            "project": "CEPHQE",
            "summary": f"Validate new test {classification.test_name}",
            "description": f"TRC flagged new test failure at build {build_info}\\nEvidence: {classification.evidence}\\nLog: {classification.log_snippet[:500]}",
            "assignee": classification.owner,
            "labels": ["cephci-trace","new-test"],
        }
        # dry-run log; integrate jiratools later
        return {"ai_payload": payload, "dry_run": True}

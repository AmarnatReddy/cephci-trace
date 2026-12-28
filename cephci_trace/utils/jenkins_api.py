"""Jenkins API thin wrapper."""
import requests

def trigger_jenkins_build(url: str, job: str, params: dict, user: str, token: str) -> dict:
    sess=requests.Session()
    if user and token:
        sess.auth=(user, token)
    endpoint=f"{url.rstrip('/')}/job/{job}/buildWithParameters"
    r=sess.post(endpoint, data=params, timeout=30, verify=False)
    return {"status_code": r.status_code, "headers": dict(r.headers), "location": r.headers.get("Location",""), "text": r.text[:500]}

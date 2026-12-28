import subprocess, pathlib

def git_log_between(repo_path: str, from_ref: str, to_ref: str) -> str:
    try:
        return subprocess.check_output(["git","log","--oneline",f"{from_ref}..{to_ref}"], cwd=repo_path, text=True, timeout=30)
    except Exception as e:
        return f"git failed: {e}"

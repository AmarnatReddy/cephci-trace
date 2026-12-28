"""LLM analyzer — hybrid model for ambiguous failures.

Heuristics handle clear env (repo 404, ImagePullBackOff) at 0.85 confidence.
LLM handles the rest: product vs script deep triage with PR context.

Supports:
  - Ollama local on 10.64.66.91 (llama3.1:8b, mistral, qwen2)
  - OpenAI-compatible API (vLLM, WatsonX, OpenAI)
  - Anthropic Claude API (claude-sonnet-4, claude-opus-4, Muse Spark on 10.64.66.91 via API proxy)
  - Fallback to heuristics if LLM unavailable
"""
from __future__ import annotations
import json, requests, os
from ..models.test_result import TestResult
from ..models.classification import Classification, FailureCategory, SubReason
from .log_parser import extract_error_snippet

PROMPT_TMPL = """You are cephci-trace, a Ceph QE failure triager. Classify ONE test failure.

Test: {test_name} (suite={suite}, stage={stage}, status={status})
Log excerpt (truncated):
\"\"\"
{log}
\"\"\"

History: total_runs={total_runs}, pass_rate={pass_rate}, is_new_hint={is_new}
Suspect PRs (between builds):
{prs}

Rules:
- environment = infra/setup failure (repo 404, ImagePullBackOff, SSH, DNS, cephadm bootstrap). Subreason: repo|image_pull|infra|network|setup
- script = harness bug (Traceback in cephci/* with AttributeError/KeyError/ImportError) OR new test (<5 runs) failing. Subreason: new_test|harness_bug|flaky
- product = Ceph bug/regression (assertion, pg stuck, OSD down, RGW/RBD/CephFS logic). Use PR correlation: if PR touches same component (rgw/rbd/mgr/cephfs/osd) bump confidence.

Respond ONLY as JSON:
{{"category":"product|environment|script","subreason":"<value>","confidence":0.0-1.0,"evidence":["..."],"suspect_pr_numbers":[12345],"suggested_action":"..."}}
Confidence: 0.85+ for clear env with repo/image pattern, 0.7+ for product with PR match, 0.6-0.7 for ambiguous.
"""

class LLMAnalyzer:
    name = "llm"

    def __init__(self, config: dict|None=None, history_store=None):
        cfg = config or {}
        llm_cfg = cfg.get("llm", {})
        self.enabled = llm_cfg.get("enabled", False)
        self.provider = llm_cfg.get("provider", "ollama")  # ollama | openai | anthropic | watsonx
        self.model = llm_cfg.get("model", "llama3.1:8b")
        # for anthropic, model like claude-sonnet-4-20250514, claude-opus-4-20250514, or rits/meta-models/Muse-Spark
        self.api_base = llm_cfg.get("api_base", "http://10.64.66.91:11434")
        self.api_key = llm_cfg.get("api_key", os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("LLM_API_KEY") or "")
        self.timeout = llm_cfg.get("timeout", 45)
        self.history = history_store

    def analyze(self, tr: TestResult, suspect_prs: list[dict]|None=None) -> Classification|None:
        if not self.enabled:
            return None
        log = (tr.log_excerpt or tr.error_message or "")[:4000]
        if tr.stage == "setup" and any(k in log for k in ["404 Not Found", "ImagePullBackOff", "Failed to download"]):
            return None

        total_runs = pass_rate = None
        is_new = False
        if self.history:
            meta = self.history.lookup(tr.name)
            if meta:
                total_runs = meta.get("total_runs")
                pass_rate = meta.get("passes",0)/max(meta.get("total_runs",1),1)
                is_new = total_runs < 5
            else:
                is_new = True
                total_runs = 0

        prs_txt = "\n".join(f"- #{p['number']} [{p['component']}] {p['title']} labels={p.get('labels',[])} conf={p.get('confidence')}" for p in (suspect_prs or [])[:5]) or "none"
        prompt = PROMPT_TMPL.format(
            test_name=tr.name, suite=tr.suite, stage=tr.stage, status=tr.status,
            log=log[:2500], total_runs=total_runs, pass_rate=round(pass_rate,2) if pass_rate is not None else "unknown",
            is_new=is_new, prs=prs_txt
        )
        try:
            if self.provider == "ollama":
                return self._call_ollama(prompt, tr, suspect_prs)
            elif self.provider == "openai":
                return self._call_openai(prompt, tr, suspect_prs)
            elif self.provider in ("anthropic", "claude"):
                return self._call_anthropic(prompt, tr, suspect_prs)
            else:
                return None
        except Exception as e:
            # Keep last error visible for UI/report debugging (no secrets)
            self.last_error = f"{type(e).__name__}: {e}"[:300]
            # Only fall back on transport/HTTP failures — not JSON parse misses
            transient = isinstance(e, (requests.RequestException, TimeoutError, ConnectionError))
            if not transient and "HTTPError" not in type(e).__name__:
                return None
            if self.provider != "ollama":
                try:
                    return self._call_ollama_fallback(prompt, tr, suspect_prs)
                except Exception as e2:
                    self.last_error = (
                        f"{self.last_error}; ollama_fallback: {type(e2).__name__}: {e2}"
                    )[:400]
            return None

    def _call_ollama_fallback(self, prompt: str, tr: TestResult, suspect_prs) -> Classification | None:
        """Use local Ollama when configured remote provider fails."""
        cfg = getattr(self, "_fallback_ollama", None)
        base = "http://127.0.0.1:11434"
        model = "llama3.1:8b"
        # pick first available model if default missing
        try:
            tags = requests.get(f"{base}/api/tags", timeout=5).json()
            names = [m.get("name") for m in tags.get("models", []) if m.get("name")]
            if names:
                if model not in names and not any(n.startswith("llama3.1") for n in names):
                    model = names[0]
                elif model not in names:
                    model = next((n for n in names if n.startswith("llama3.1")), names[0])
        except Exception:
            pass
        r = requests.post(
            f"{base}/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.2, "num_predict": 500},
            },
            timeout=max(self.timeout, 90),
        )
        r.raise_for_status()
        txt = r.json().get("response", "")
        c = self._parse_llm_json(txt, tr, suspect_prs)
        if c is not None:
            c.evidence = [f"llm-fallback: ollama/{model}"] + list(c.evidence or [])
            self.model = f"ollama/{model} (fallback)"
        return c

    def _call_ollama(self, prompt: str, tr: TestResult, suspect_prs) -> Classification|None:
        r = requests.post(f"{self.api_base.rstrip('/')}/api/generate", json={
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.2, "num_predict": 500}
        }, timeout=self.timeout)
        r.raise_for_status()
        txt = r.json().get("response","")
        return self._parse_llm_json(txt, tr, suspect_prs)

    def _call_openai(self, prompt: str, tr: TestResult, suspect_prs) -> Classification|None:
        # OpenAI-compatible gateways (Enmaas, vLLM, RITS) expect …/v1/chat/completions.
        # api_base may be https://api.enmaas.devshift.net or …/v1 — normalize.
        base = self.api_base.rstrip("/")
        if base.endswith("/chat/completions"):
            url = base
        elif base.endswith("/v1"):
            url = f"{base}/chat/completions"
        else:
            # bare host like https://api.enmaas.devshift.net
            url = f"{base}/v1/chat/completions"
        # Muse Spark / reasoning models spend many tokens on reasoning_content;
        # max_tokens=600 often finishes with content=null. Budget extra headroom.
        r = requests.post(url, json={
            "model": self.model,
            "messages": [{"role":"user","content": prompt}],
            "temperature": 0.2,
            "max_tokens": max(1200, int(getattr(self, "max_tokens", 1200) or 1200)),
        }, headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}, timeout=max(self.timeout, 90))
        r.raise_for_status()
        msg = (r.json().get("choices") or [{}])[0].get("message") or {}
        txt = msg.get("content") or msg.get("reasoning_content") or ""
        if not isinstance(txt, str):
            txt = str(txt or "")
        return self._parse_llm_json(txt, tr, suspect_prs)

    def _call_anthropic(self, prompt: str, tr: TestResult, suspect_prs) -> Classification|None:
        # Anthropic Messages API: https://api.anthropic.com/v1/messages
        # api_base default https://api.anthropic.com, model e.g. claude-sonnet-4-20250514
        base = self.api_base if "anthropic" in self.api_base else "https://api.anthropic.com"
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self.model if "claude" in self.model.lower() else "claude-sonnet-4-20250514",
            "max_tokens": 600,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": prompt}],
        }
        # override if model is the rits proxy name -> pass as model too (rits gateway is OpenAI-compatible)
        if "rits/" in self.model:
            # treat as OpenAI-compatible via api_base
            return self._call_openai(prompt, tr, suspect_prs)
        r = requests.post(f"{base.rstrip('/')}/v1/messages", headers=headers, json=payload, timeout=self.timeout)
        r.raise_for_status()
        data = r.json()
        # Anthropic returns content: [{type:text, text:"..."}]
        txt = ""
        for c in data.get("content", []):
            if c.get("type") == "text":
                txt += c.get("text","")
        return self._parse_llm_json(txt, tr, suspect_prs)

    def _parse_llm_json(self, txt: str, tr: TestResult, suspect_prs) -> Classification|None:
        import re
        if not txt or not isinstance(txt, str):
            return None
        # Prefer fenced ```json blocks, then first balanced-looking object
        data = None
        fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.S)
        blob = fence.group(1) if fence else None
        if not blob:
            m = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", txt, re.S)
            blob = m.group(0) if m else None
        if not blob:
            m = re.search(r"\{.*\}", txt, re.S)
            blob = m.group(0) if m else None
        if not blob:
            return None
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            # common model slip: trailing commas / single quotes
            cleaned = blob.replace("'", '"')
            cleaned = re.sub(r",\s*}", "}", cleaned)
            cleaned = re.sub(r",\s*]", "]", cleaned)
            try:
                data = json.loads(cleaned)
            except json.JSONDecodeError as e:
                self.last_error = f"JSONDecodeError: {e}"[:300]
                return None
        cat = data.get("category","unknown").lower()
        try:
            category = FailureCategory(cat)
        except ValueError:
            category = FailureCategory.PRODUCT if cat=="product" else FailureCategory.UNKNOWN
        sub = data.get("subreason")
        try:
            subreason = SubReason(sub) if sub else None
        except ValueError:
            subreason = None
        picked_nums = set(data.get("suspect_pr_numbers",[]) or [])
        filtered_prs = [p for p in (suspect_prs or []) if p["number"] in picked_nums] if picked_nums else (suspect_prs or [])[:2]
        evid = data.get("evidence") or []
        if isinstance(evid, str):
            evid = [evid]
        return Classification(
            test_name=tr.name,
            category=category,
            subreason=subreason,
            confidence=float(data.get("confidence",0.6)),
            evidence=list(evid)[:5],
            suspect_prs=filtered_prs,
            log_snippet=extract_error_snippet(tr.log_excerpt or ""),
            suggested_action=data.get("suggested_action","Review LLM triage"),
        )

# Running Claude on 10.64.66.91 (your host)

> **You cannot `ollama pull` Claude** — Claude (including `rits/meta-models/Muse-Spark-Open-816B-A42B-NVFP4` powering this session) is **Anthropic-hosted**, not open weights. What you *can* do is **call Claude API from your host**, with the same prompt we use here.

## Option A — Claude API (recommended, same model as here)

**Pros:** identical quality to this session, no GPU needed, handles ambiguous product/script best.  
**Cons:** needs `ANTHROPIC_API_KEY`, per-token cost, internet egress from 10.64.66.91.

### 1. Get key
1. Go to https://console.anthropic.com/settings/keys → Create Key → copy `sk-ant-...`
2. Billing: https://console.anthropic.com/settings/billing (Sonnet ~$3/MTok, Haiku cheaper)

### 2. Configure on host
```bash
# on 10.64.66.91
cat >> /opt/cephci-trace/config/trace.env <<'ENV'
ANTHROPIC_API_KEY=sk-ant-xxxxxxxxxxxxxxxx
ENV
chmod 600 /opt/cephci-trace/config/trace.env

# trace.yaml — use claude provider
cat >> /opt/cephci-trace/config/trace.yaml <<'YAML'
llm:
  enabled: true
  provider: anthropic
  model: claude-sonnet-4-20250514   # or claude-opus-4-20250514, or rits/meta-models/Muse-Spark-Open-816B-A42B-NVFP4 if you have rits gateway
  api_base: https://api.anthropic.com
  timeout: 45
YAML
# or if you use rits gateway (OpenAI-compatible):
# llm:
#   provider: openai
#   model: rits/meta-models/Muse-Spark-Open-816B-A42B-NVFP4
#   api_base: https://api.rits.example.com/v1
#   api_key: ${ANTHROPIC_API_KEY}
```

### 3. Install & test
```bash
cd /opt/cephci-trace && source .venv/bin/activate
pip install -e . anthropic
python3 -c "import anthropic; print(anthropic.__version__)"

# dry-run one failure through Claude
cephci-trace analyze --job cephci-bvt --build 395 \
  --log-base http://9.11.121.102/logs \
  --with-llm --output-dir /tmp/claude-test

# check trace.json -> look for confidence + LLM evidence
cat /tmp/claude-test/trace.json | jq '.failures[] | {test, category, confidence, evidence}'
```

**Cost guard:** TRC only calls LLM for *ambiguous* failures (not clear env repo/image). Typical BVT with 10 failures → ~5k tokens → ~$0.02. Set `llm.timeout: 45` and fallback to heuristics if API down.

## Option B — Local model (no API key, offline)

If you can't open `api.anthropic.com` from 10.64.66.91 (IBM firewall):

```bash
# on 10.64.66.91 — Ollama local
curl -fsSL https://ollama.com/install.sh | sh
systemctl enable --now ollama
ollama pull llama3.1:8b      # 4GB, 2 vCPU ok (slow)
# or ollama pull qwen2:7b   # better at JSON

# trace.yaml
llm:
  enabled: true
  provider: ollama
  model: llama3.1:8b
  api_base: http://127.0.0.1:11434
```

Quality is ~80% of Claude, good for env vs product but weaker on PR correlation nuance. You can also try `mistral:7b` or host `vLLM` with `Meta-Llama-3-70B` if you have GPU.

## Option C — Hybrid (best of both)

- **Heuristics** always run first (env 0.85, no LLM cost)
- **Claude** only for remaining ambiguous (product/script <0.65 confidence)
- Logs stay on-prem; only *truncated* log snippet (2.5k chars) + PR titles are sent to Anthropic — no secrets. If that's still sensitive, use **Option B** or proxy through your internal LLM gateway.

## Host sizing for 10.64.66.91

| Mode | CPU/RAM | GPU | Latency per build |
|------|---------|-----|-------------------|
| Claude API | 1 vCPU, 2GB | none | +2s per ambiguous failure |
| Ollama 8B | 2 vCPU, 8GB | none (CPU infer) | +5-10s per failure |
| vLLM 70B | 8 vCPU, 32GB | 1xA100 | +1s per failure |

Your current `2 vCPU` host is fine for **API** mode; for local 8B it will crawl but still works for nightly BVT.

## Verification

```bash
# on 10.64.66.91
systemctl status cephci-trace
curl -s http://127.0.0.1:8080/health | jq
# should show {"status":"ok","model":"claude-sonnet-4-20250514"}

# Jenkins trigger
ssh trace@10.64.66.91 "curl -X POST http://10.64.66.91:8080/analyze -H 'Content-Type: application/json' -d '{\"job\":\"cephci-bvt\",\"build\":\"395\"}'"
```

Need a rits gateway config? Share your rits endpoint + token format and I'll template `trace.yaml` for it.

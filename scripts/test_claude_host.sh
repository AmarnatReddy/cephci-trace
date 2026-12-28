#!/usr/bin/env bash
# test_claude_host.sh — run on 10.64.66.91 to verify Claude wiring
set -euo pipefail
TRACE_DIR=/opt/cephci-trace
ANTH_KEY=${ANTHROPIC_API_KEY:-${LLM_API_KEY:-}}
if [ -z "$ANTH_KEY" ]; then
  echo "Set ANTHROPIC_API_KEY env first: export ANTHROPIC_API_KEY=sk-ant-..."
  exit 1
fi
echo "[1] Testing Anthropic API directly..."
curl -s https://api.anthropic.com/v1/messages \
  -H "x-api-key: $ANTH_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "content-type: application/json" \
  -d '{"model":"claude-sonnet-4-20250514","max_tokens":100,"messages":[{"role":"user","content":"Say ok"}]}' | head -c 500
echo; echo

echo "[2] Testing TRC with Claude via log-server..."
cd $TRACE_DIR && source .venv/bin/activate
cephci-trace analyze --job cephci-bvt --build 395 \
  --log-base http://9.11.121.102/logs \
  --with-llm --output-dir /tmp/claude-host-test-395 2>&1 | tail -20

echo "[3] Result:"
cat /tmp/claude-host-test-395/trace.json | python3 -c "
import json, pathlib
d=json.load(open('/tmp/claude-host-test-395/trace.json'))
print('summary', d['summary'])
for f in d['failures']:
    prov='LLM' if f.get('confidence',0)>0.6 and 'LLM' in str(f.get('evidence')) else 'heuristic'
    print(f\"{f['test']}: {f['category']} {f['confidence']} via {prov}\")
"
echo "HTML: /tmp/claude-host-test-395/index.html"

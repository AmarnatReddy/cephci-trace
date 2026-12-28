#!/usr/bin/env bash
# host_setup_10.64.66.91.sh — run as root@10.64.66.91
set -euo pipefail

# === 1. Base ===
dnf install -y git python3.11 python3.11-pip nginx podman 2>/dev/null || apt-get update && apt-get install -y git python3-pip nginx podman
useradd -m trace 2>/dev/null || true
mkdir -p /opt/cephci-trace /var/www/trace /var/log/cephci-trace
chown trace:trace /opt/cephci-trace /var/www/trace /var/log/cephci-trace

# === 2. cephci-trace ===
sudo -u trace bash <<'AS_TRACE'
cd /opt/cephci-trace
if [ ! -d .git ]; then
  git clone https://github.com/ibmstorage/ceph-qe-jenkins /tmp/qe-jenkins 2>/dev/null || true
  # copy current codebase — scp from your workstation: scp -r /home/amk/cephci-trace root@10.64.66.91:/opt/cephci-trace
  echo "Place cephci-trace code in /opt/cephci-trace (scp -r)"
fi
python3 -m venv .venv
source .venv/bin/activate
pip install -q -e .
cp config/trace.example.yaml config/trace.yaml
echo "Edit /opt/cephci-trace/config/trace.yaml with JENKINS_URL=https://149.81.216.83/, GITHUB_TOKEN, LLM config"
AS_TRACE

# === 3. Ollama (local LLM) — optional but recommended for real results ===
# 2 vCPU is tight; use 8b quantized or remote WatsonX. Skip if you have WatsonX key.
if ! command -v ollama &>/dev/null; then
  curl -fsSL https://ollama.com/install.sh | sh
  systemctl enable --now ollama
  sudo -u trace ollama pull llama3.1:8b || ollama pull qwen2:7b
  # verify
  curl -s http://localhost:11434/api/tags | head -c 200
fi

# === 4. Systemd service (webhook) ===
cat >/etc/systemd/system/cephci-trace.service <<'UNIT'
[Unit]
Description=cephci-trace API (FastAPI)
After=network.target ollama.service
[Service]
User=trace
WorkingDirectory=/opt/cephci-trace
EnvironmentFile=/opt/cephci-trace/config/trace.env
ExecStart=/opt/cephci-trace/.venv/bin/uvicorn cephci_trace.api:app --host 0.0.0.0 --port 8080
Restart=always
[Install]
WantedBy=multi-user.target
UNIT

# === 5. Nginx for reports (http://10.64.66.91/trace/<job>/<build>/) ===
cat >/etc/nginx/conf.d/trace.conf <<'NGINX'
server {
  listen 80;
  server_name 10.64.66.91;
  location /trace/ { alias /var/www/trace/; autoindex on; }
  location /api/ { proxy_pass http://127.0.0.1:8080/; }
  location /logs/ { proxy_pass http://9.11.121.102/logs/; }  # optional reverse proxy for CORS
}
NGINX
nginx -t && systemctl enable --now nginx

# === 6. Credentials ===
cat >/opt/cephci-trace/config/trace.env <<'ENV'
JENKINS_URL=https://149.81.216.83/
JENKINS_USER=trace-bot
JENKINS_TOKEN=__FILL__
GITHUB_TOKEN=__FILL__
LLM_ENABLED=true
LLM_PROVIDER=ollama
LLM_MODEL=llama3.1:8b
LLM_API_BASE=http://127.0.0.1:11434
ENV
chmod 600 /opt/cephci-trace/config/trace.env
chown trace:trace /opt/cephci-trace/config/trace.env

echo "=== Done ==="
echo "Next: scp -r /home/amk/cephci-trace root@10.64.66.91:/opt/cephci-trace"
echo "      ssh root@10.64.66.91 'edit /opt/cephci-trace/config/trace.yaml + trace.env and systemctl enable --now cephci-trace'"
echo "      Test: curl http://10.64.66.91/trace/cephci-bvt/395/index.html"

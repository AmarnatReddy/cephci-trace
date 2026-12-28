#!/usr/bin/env bash
# trigger_analysis.sh — one-liner to run TRC from any Jenkins agent or locally
set -euo pipefail

JOB="${1:-cephci-bvt}"
BUILD="${2:-395}"
MANIFEST="${3:-https://raw.githubusercontent.com/ibmstorage/qe-ceph-manifest/main/ibm/9.2.yaml}"
CHANNEL="${4:-nightly}"

if ! command -v cephci-trace &>/dev/null; then
  echo "[cephci-trace] installing..."
  pip install -q -e "$(dirname "$0")/.."
fi

cephci-trace analyze \
  --job "$JOB" --build "$BUILD" \
  --manifest "$MANIFEST" --channel "$CHANNEL" \
  --jenkins-url "${JENKINS_URL:-}" \
  --rerun --notify-owner

echo "[cephci-trace] report: reports/trace-${BUILD}/index.html"

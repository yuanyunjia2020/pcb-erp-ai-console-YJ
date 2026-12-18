#!/usr/bin/env bash
# 一键复现：单测 → 副本对账 → 起服务 → HTTP 端到端验收
set -euo pipefail
PY="${PY:-C:/Users/Windows/.workbuddy/binaries/python/envs/default/Scripts/python.exe}"
cd "$(dirname "$0")/.."

echo "[1/4] 全套单测"
"$PY" -m unittest discover -s tests -q

echo "[2/4] 副本逐表对账（--check）"
"$PY" scripts/sync_replica.py --check

echo "[3/4] 启动中台服务（临时）"
"$PY" -m uvicorn application.main:app --host 127.0.0.1 --port 8787 --log-level error &
SRV=$!
trap 'kill "$SRV" 2>/dev/null || true' EXIT
for i in $(seq 1 40); do
  if curl -sf http://127.0.0.1:8787/api/health >/dev/null 2>&1; then break; fi
  sleep 0.3
done

echo "[4/4] HTTP 端到端验收"
"$PY" scripts/verify_api.py
echo "[OK] 一键复现完成"

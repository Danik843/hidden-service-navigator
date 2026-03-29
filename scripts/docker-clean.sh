#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

docker compose --profile demo down --remove-orphans --rmi local || true
docker compose --profile internal-lite down --remove-orphans --rmi local || true
docker compose --profile deploy down --remove-orphans --rmi local || true

rm -rf .runtime

echo "Docker runtime for Hidden Service Miner cleaned."

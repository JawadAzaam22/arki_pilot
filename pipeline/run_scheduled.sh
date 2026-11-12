#!/usr/bin/env bash
#   0 3 * * *  cd /app && bash pipeline/run_scheduled.sh weather   >> /var/log/agripilot.log 2>&1
#   0 4 * * 1  cd /app && bash pipeline/run_scheduled.sh sentinel  >> /var/log/agripilot.log 2>&1
set -euo pipefail
python -m pipeline.run "${1:-all}"
echo "✅ pipeline $1 done: $(date)"

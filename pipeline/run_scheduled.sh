#!/usr/bin/env bash
set -euo pipefail
python -m pipeline.run "${1:-all}"
echo "✅ pipeline $1 done: $(date)"

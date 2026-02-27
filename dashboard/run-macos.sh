#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
echo "Starting ArbPulse at http://localhost:5173"
python3 -m http.server 5173

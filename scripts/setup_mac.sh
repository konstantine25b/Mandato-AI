#!/usr/bin/env bash
# Run on your Mac:  bash scripts/setup_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PY=$(command -v python3.12 || command -v python3.11 || command -v python3 || true)
if [ -z "$PY" ]; then echo "Install Python 3.11+ first (brew install python@3.12)"; exit 1; fi
echo "Using $($PY --version) at $PY"

$PY -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
[ -f .env ] || cp .env.example .env

if ! [ -f apps/web/package.json ]; then
  echo "No web app yet: skipping npm"
elif command -v npm >/dev/null; then
  echo "Node: $(node --version)"
  (cd apps/web && npm install --no-fund --no-audit && npm run build)
else
  echo "Node not found: brew install node (needed for the web screens), then run this again"
fi

echo
echo "Done. Next:"
echo "  source .venv/bin/activate"
echo "  python scripts/run_all.py"
echo "Optional: put a model API key in .env (see README section 11)."

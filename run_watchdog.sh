#!/bin/bash
set -euo pipefail

# Garante que estamos na pasta do script
cd "$(dirname "$0")"

# Ativa ambiente virtual se existir
if [ -f ".venv/bin/activate" ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
elif [ -f "venv/bin/activate" ]; then
  # shellcheck disable=SC1091
  source venv/bin/activate
fi

# Executa watchdog
python3 watchdog/watchdog.py


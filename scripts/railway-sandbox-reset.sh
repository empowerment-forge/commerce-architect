#!/usr/bin/env bash
set -euo pipefail
script_dir=${BASH_SOURCE[0]%/*}
source "$script_dir/railway-prerequisites.sh"
railway_require_tools
exec python3 "$script_dir/railway-sandbox-reset.py" "$@"

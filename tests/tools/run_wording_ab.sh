#!/usr/bin/env bash
# Kept because earlier result documents name it. The run no longer moves any
# files aside; settings now come from the config instead of environment variables.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
exec python3 "$REPO/tests/tools/ede_eval.py" run "$REPO/tests/configs/wording-ab.json" "$@"

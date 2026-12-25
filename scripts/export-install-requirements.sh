#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file install/requirements.txt >/dev/null
echo "wrote install/requirements.txt from uv.lock"

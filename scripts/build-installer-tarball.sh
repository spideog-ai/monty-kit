#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out="${1:-$root/dist}"

cd "$root"
mkdir -p "$out"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

uv build --wheel --out-dir "$work"
uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file "$work/requirements.txt" >/dev/null
mkdir "$work/systemd"
cp install/systemd/*.service "$work/systemd/"

version="$(basename "$work"/*.whl | cut -d- -f2)"
tarball="$out/monty-kit-$version.tar.gz"
tar -C "$work" -czf "$tarball" "$(basename "$work"/*.whl)" requirements.txt systemd
cp "$work"/*.whl install/install.sh install/uninstall.sh "$out/"
(cd "$out" && sha256sum "$(basename "$tarball")" "$(basename "$work"/*.whl)" install.sh uninstall.sh >SHA256SUMS)
echo "wrote $tarball and $out/SHA256SUMS"

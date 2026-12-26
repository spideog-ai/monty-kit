#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

tag="${1:-}"
pyproject="${2:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/pyproject.toml}"

die() {
  printf 'check-release-tag.sh: %s\n' "$*" >&2
  exit 1
}

[[ $tag =~ ^v([0-9]+\.[0-9]+\.[0-9]+)(-rc([0-9]+))?$ ]] || die "tag must look like v1.2.3 or v1.2.3-rc1, got '$tag'"
expected="${BASH_REMATCH[1]}${BASH_REMATCH[3]:+rc${BASH_REMATCH[3]}}"
actual="$(python3 -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["project"]["version"])' "$pyproject")"
[[ $actual == "$expected" ]] || die "tag $tag needs version $expected in pyproject.toml, found $actual"
echo "tag $tag matches version $actual"

#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

PREFIX=/opt/monty
CONFIG_DIR=/etc/monty
STATE_DIR=/var/lib/monty
UNIT_DIR=/etc/systemd/system
BIN_LINK=/usr/local/bin/monty
SERVICE_USER=monty
dry_run=0
purge=0
root=""

usage() {
  cat <<USAGE
Usage: uninstall.sh [--purge] [--dry-run] [--root DIR]

  default   removes the units, $PREFIX and $BIN_LINK, and keeps $CONFIG_DIR, $STATE_DIR and the $SERVICE_USER user
  --purge   also removes $CONFIG_DIR (config, certificate, tokens, credentials), $STATE_DIR and the $SERVICE_USER user
  --dry-run list what would be removed and change nothing
  --root    stage under DIR and skip systemctl and userdel (for tests)
USAGE
}

die() {
  printf 'uninstall.sh: %s\n' "$*" >&2
  exit 1
}

act() {
  if [[ $dry_run -eq 1 ]]; then
    printf 'DRY-RUN would run: %s\n' "$*"
  else
    "$@"
  fi
}

system_act() {
  if [[ -n $root ]]; then
    printf 'skipped (--root): %s\n' "$*"
  else
    act "$@"
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      dry_run=1
      shift
      ;;
    --purge)
      purge=1
      shift
      ;;
    --root)
      [[ $# -ge 2 ]] || die "--root needs a value"
      root="${2%/}"
      shift 2
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *) die "unknown argument: $1" ;;
  esac
done

if [[ $dry_run -eq 0 && -z $root && $EUID -ne 0 ]]; then
  die "run as root, or use --dry-run"
fi

for service in monty-fleet monty-hw; do
  if [[ $dry_run -eq 1 ]] || { [[ -z $root ]] && systemctl cat "$service.service" >/dev/null 2>&1; }; then
    system_act systemctl disable --now "$service.service"
  fi
  act rm -f "$root$UNIT_DIR/$service.service"
done
system_act systemctl daemon-reload

act rm -f "$root$BIN_LINK"
act rm -rf "$root$PREFIX"

if [[ $purge -eq 1 ]]; then
  act rm -rf "$root$CONFIG_DIR" "$root$STATE_DIR"
  if [[ $dry_run -eq 1 ]] || { [[ -z $root ]] && getent passwd "$SERVICE_USER" >/dev/null 2>&1; }; then
    system_act userdel "$SERVICE_USER"
  fi
  echo "done: monty files, units, config, state, credentials and the $SERVICE_USER user are removed"
else
  echo "done: monty units, $PREFIX and $BIN_LINK are removed"
  echo "kept: $CONFIG_DIR, $STATE_DIR and the $SERVICE_USER user; run with --purge to remove them"
fi
echo "left in place: apt packages (python3-venv, curl, ca-certificates, and on workers python3-picamera2 and python3-lgpio)"

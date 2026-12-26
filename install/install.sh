#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

PREFIX=/opt/monty
CONFIG_DIR=/etc/monty
CREDS_DIR=/etc/monty/creds
TLS_DIR=/etc/monty/tls
STATE_DIR=/var/lib/monty
UNIT_DIR=/etc/systemd/system
BIN_LINK=/usr/local/bin/monty
SERVICE_USER=monty
PACKAGE=monty-kit
UV_VERSION=0.11.32
export UV_NO_CACHE=1
UV_SHA256_AARCH64=4d4fa08d95b06642e5800df6a22bd71455f23f988269e18da2847971d8c0bf31
UV_SHA256_X86_64=aab924fd522efd06f1c5f3b93a243864fc453132c94b2dc49f1371b528a4b967
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

role=""
dry_run=0
tarball=""
sums=""
cert_host=""
root=""

usage() {
  cat <<USAGE
Usage: install.sh --role hub|worker [--dry-run] [--tarball FILE] [--sums FILE] [--hostname NAME] [--root DIR]

  --role       hub installs monty-fleet, worker installs monty-hw
  --dry-run    print every action and change nothing
  --tarball    release tarball holding the monty wheel, requirements.txt and systemd/
  --sums       SHA256SUMS file for the tarball (default: SHA256SUMS beside it)
  --hostname   name for the self-signed certificate (default: this host's .local name)
  --root       stage the files under DIR and skip apt, users, ownership and systemctl (for tests)

Rerunning the script updates an existing install and keeps its config, certificate and tokens.
USAGE
}

die() {
  printf 'install.sh: %s\n' "$*" >&2
  exit 1
}

note() {
  printf '%s\n' "$*"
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
    note "skipped (--root): $*"
  else
    act "$@"
  fi
}

make_dir() {
  local mode="$1" owner="$2" group="$3"
  shift 3
  if [[ -n $root ]]; then
    act install -d -m "$mode" "$@"
  else
    act install -d -m "$mode" -o "$owner" -g "$group" "$@"
  fi
}

give_to_service() {
  system_act chown "$SERVICE_USER:$SERVICE_USER" "$@"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --role)
      [[ $# -ge 2 ]] || die "--role needs a value"
      role="$2"
      shift 2
      ;;
    --dry-run)
      dry_run=1
      shift
      ;;
    --tarball)
      [[ $# -ge 2 ]] || die "--tarball needs a value"
      tarball="$2"
      shift 2
      ;;
    --sums)
      [[ $# -ge 2 ]] || die "--sums needs a value"
      sums="$2"
      shift 2
      ;;
    --hostname)
      [[ $# -ge 2 ]] || die "--hostname needs a value"
      cert_host="$2"
      shift 2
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
    *)
      usage >&2
      die "unknown argument: $1"
      ;;
  esac
done

case "$role" in
  hub)
    service=monty-fleet
    credential=monty-fleet-token
    token_rel="$STATE_DIR/fleet/mcp-token"
    state_subdirs=(fleet pairing)
    ;;
  worker)
    service=monty-hw
    credential=""
    token_rel="$STATE_DIR/hw/token"
    state_subdirs=(hw)
    ;;
  *)
    usage >&2
    die "--role must be hub or worker"
    ;;
esac

if [[ -z $cert_host ]]; then
  cert_host="$(hostname -s 2>/dev/null || echo localhost).local"
fi

if [[ $dry_run -eq 0 && -z $root && $EUID -ne 0 ]]; then
  die "run as root, or use --dry-run"
fi

r_prefix="$root$PREFIX"
r_config_dir="$root$CONFIG_DIR"
r_creds_dir="$root$CREDS_DIR"
r_tls_dir="$root$TLS_DIR"
r_state_dir="$root$STATE_DIR"
r_unit_dir="$root$UNIT_DIR"
r_bin_link="$root$BIN_LINK"
r_token="$root$token_rel"
venv_python="$r_prefix/venv/bin/python"

verify_tarball() {
  [[ -f $tarball ]] || die "tarball not found: $tarball"
  local sums_file="${sums:-$(dirname "$tarball")/SHA256SUMS}"
  [[ -f $sums_file ]] || die "checksum file not found: $sums_file"
  local name expected actual
  name="$(basename "$tarball")"
  expected="$(awk -v n="$name" '{f=$2; sub(/^\*/, "", f)} f == n {print $1; exit}' "$sums_file")"
  [[ -n $expected ]] || die "$name is not listed in $sums_file"
  actual="$(sha256sum "$tarball" | awk '{print $1}')"
  [[ $expected == "$actual" ]] || die "checksum mismatch for $name"
  note "checksum OK: $name"
}

note "monty installer: role=$role dry_run=$dry_run"

if [[ -n $tarball ]]; then
  verify_tarball
else
  note "no --tarball given: using the wheel, requirements and units found beside this script"
fi

if [[ $role == worker ]]; then
  packages=(python3-picamera2 python3-lgpio python3-venv curl ca-certificates)
else
  packages=(python3-venv curl ca-certificates)
fi
system_act apt-get install -y --no-install-recommends "${packages[@]}"

fetch_uv() (
  case "$(uname -m)" in
    aarch64) digest=$UV_SHA256_AARCH64 ;;
    x86_64) digest=$UV_SHA256_X86_64 ;;
    *) die "no pinned uv for $(uname -m): install uv $UV_VERSION and run this again" ;;
  esac
  name="uv-$(uname -m)-unknown-linux-gnu"
  download="$(mktemp -d)"
  trap 'rm -rf "$download"' EXIT
  curl -fsSL --retry 10 --retry-all-errors -o "$download/$name.tar.gz" "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$name.tar.gz"
  echo "$digest  $download/$name.tar.gz" | sha256sum -c - >/dev/null || die "checksum mismatch for $name.tar.gz"
  tar -xzf "$download/$name.tar.gz" -C "$download"
  install -d -m 0755 "$r_prefix/bin"
  install -m 0755 "$download/$name/uv" "$r_prefix/bin/uv"
)

if command -v uv >/dev/null 2>&1; then
  uv_bin=uv
else
  uv_bin="$r_prefix/bin/uv"
  if [[ -x $uv_bin ]]; then
    note "keeping existing $PREFIX/bin/uv"
  elif [[ $dry_run -eq 1 ]]; then
    note "DRY-RUN would download uv $UV_VERSION, check its SHA256 and install it as $PREFIX/bin/uv"
  else
    fetch_uv
  fi
fi

if ! getent passwd "$SERVICE_USER" >/dev/null 2>&1; then
  system_act useradd --system --home-dir "$STATE_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
fi
if [[ $role == worker ]]; then
  for group in gpio i2c video; do
    if getent group "$group" >/dev/null 2>&1; then
      system_act usermod -aG "$group" "$SERVICE_USER"
    fi
  done
fi

make_dir 0755 root root "$r_prefix" "$r_config_dir"
make_dir 0700 root root "$r_creds_dir"
make_dir 0750 root "$SERVICE_USER" "$r_tls_dir"
make_dir 0750 "$SERVICE_USER" "$SERVICE_USER" "$r_state_dir"
for subdir in "${state_subdirs[@]}"; do
  make_dir 0700 "$SERVICE_USER" "$SERVICE_USER" "$r_state_dir/$subdir"
done

stage=""
if [[ -n $tarball ]]; then
  if [[ $dry_run -eq 1 ]]; then
    note "DRY-RUN would extract $tarball to a temporary directory"
    stage="DRY-RUN-STAGE"
  else
    stage="$(mktemp -d)"
    trap 'rm -rf "$stage"' EXIT
    tar -xzf "$tarball" -C "$stage"
  fi
  wheel_glob="$stage/*.whl"
  requirements="$stage/requirements.txt"
  unit_source="$stage/systemd"
else
  wheel_glob="$SCRIPT_DIR/../dist/*.whl"
  requirements="$SCRIPT_DIR/requirements.txt"
  unit_source="$SCRIPT_DIR/systemd"
fi

if [[ $role == worker ]]; then
  act "$uv_bin" venv --allow-existing --system-site-packages "$r_prefix/venv"
else
  act "$uv_bin" venv --allow-existing "$r_prefix/venv"
fi
if [[ $dry_run -eq 1 ]]; then
  act "$uv_bin" pip install --python "$venv_python" --require-hashes --no-deps -r "$requirements"
  act "$uv_bin" pip install --python "$venv_python" --no-deps --reinstall-package "$PACKAGE" "$wheel_glob"
else
  [[ -f $requirements ]] || die "requirements file not found: $requirements"
  [[ -f $unit_source/$service.service ]] || die "unit file not found: $unit_source/$service.service"
  mapfile -t wheels < <(compgen -G "$wheel_glob" || true)
  [[ ${#wheels[@]} -eq 1 && -f ${wheels[0]} ]] || die "expected exactly one wheel at $wheel_glob"
  "$uv_bin" pip install --python "$venv_python" --require-hashes --no-deps -r "$requirements"
  "$uv_bin" pip install --python "$venv_python" --no-deps --reinstall-package "$PACKAGE" "${wheels[0]}"
fi

# shellcheck disable=SC2016
wrapper_text='#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
real=/opt/monty/venv/bin/monty
if [ "$(id -u)" -ne 0 ]; then
  exec "$real" "$@"
fi
command=""
skip=0
for argument in "$@"; do
  if [ "$skip" -eq 1 ]; then
    skip=0
    continue
  fi
  case "$argument" in
    --co | --con | --conf | --confi | --config) skip=1 ;;
    -*) ;;
    *)
      command=$argument
      break
      ;;
  esac
done
case "$command" in
  "" | doctor | eval)
    if [ -n "${SUDO_USER:-}" ]; then
      home=$(getent passwd "$SUDO_USER" | cut -d: -f6)
      if [ -n "$home" ]; then
        HOME=$home
        export HOME
      fi
    fi
    exec "$real" "$@"
    ;;
esac
HOME=/var/lib/monty
MONTY_WRAPPER_RESTARTS=1
export HOME MONTY_WRAPPER_RESTARTS
setpriv --reuid=monty --regid=monty --init-groups "$real" "$@"
status=$?
if [ "$status" -eq 0 ] && [ "$command" = join ]; then
  systemctl restart monty-hw.service || echo "restart monty-hw.service yourself to load the new token" >&2
fi
exit "$status"
'
if [[ $dry_run -eq 1 ]]; then
  note "DRY-RUN would write $BIN_LINK, a wrapper that runs the monty command as $SERVICE_USER when started by root"
else
  rm -f "$r_bin_link"
  mkdir -p "$(dirname "$r_bin_link")"
  printf '%s' "$wrapper_text" >"$r_bin_link"
  chmod 0755 "$r_bin_link"
fi

if [[ -f $r_config_dir/monty.toml ]]; then
  note "keeping existing $CONFIG_DIR/monty.toml"
else
  if [[ $role == worker ]]; then
    config_text="[hw.server]
host = \"0.0.0.0\"
port = 8765
cert_file = \"$TLS_DIR/cert.pem\"
key_file = \"$TLS_DIR/key.pem\"
token_file = \"$token_rel\"
"
  else
    config_text="[fleet]
host = \"0.0.0.0\"
port = 8767
mcp_host = \"127.0.0.1\"
mcp_port = 8766
cert_file = \"$TLS_DIR/cert.pem\"
key_file = \"$TLS_DIR/key.pem\"
mcp_token_file = \"$token_rel\"
"
  fi
  if [[ $dry_run -eq 1 ]]; then
    note "DRY-RUN would write $CONFIG_DIR/monty.toml:"
    printf '%s\n' "$config_text" | sed 's/^/    /'
  else
    printf '%s\n' "$config_text" >"$r_config_dir/monty.toml"
    chmod 0644 "$r_config_dir/monty.toml"
  fi
fi

if [[ -f $r_tls_dir/cert.pem && -f $r_tls_dir/key.pem ]]; then
  note "keeping existing certificate in $TLS_DIR"
elif [[ $dry_run -eq 1 ]]; then
  note "DRY-RUN would generate a self-signed certificate for $cert_host in $TLS_DIR"
else
  "$venv_python" -c '
import sys
from pathlib import Path
from monty.core.certs import generate_self_signed
generate_self_signed(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
' "$r_tls_dir/cert.pem" "$r_tls_dir/key.pem" "$cert_host"
  give_to_service "$r_tls_dir/key.pem" "$r_tls_dir/cert.pem"
  chmod 0600 "$r_tls_dir/key.pem"
  chmod 0644 "$r_tls_dir/cert.pem"
fi

token_created=0
if [[ -f $r_token ]]; then
  note "keeping existing token file $token_rel"
elif [[ $dry_run -eq 1 ]]; then
  note "DRY-RUN would create the token file $token_rel (mode 0600, owned by $SERVICE_USER)"
  token_created=1
else
  (
    umask 077
    "$venv_python" -c 'from monty.core.tokens import generate_token; print(generate_token())' >"$r_token"
  )
  give_to_service "$r_token"
  chmod 0600 "$r_token"
  token_created=1
fi

if [[ -n $credential ]]; then
  cred_file="$r_creds_dir/$credential.cred"
  if [[ -f $cred_file && $token_created -eq 0 ]]; then
    note "keeping existing credential $CREDS_DIR/$credential.cred"
  elif [[ $dry_run -eq 1 ]]; then
    note "DRY-RUN would create the encrypted credential $CREDS_DIR/$credential.cred with systemd-creds from $token_rel"
  else
    rm -f "$cred_file"
    (
      umask 077
      systemd-creds encrypt --name="$credential" "$r_token" "$cred_file"
    )
    chmod 0600 "$cred_file"
  fi
else
  note "the worker reads $token_rel directly, and monty join replaces it"
fi

act install -d -m 0755 "$r_unit_dir"
act install -m 0644 "$unit_source/$service.service" "$r_unit_dir/$service.service"
system_act systemctl daemon-reload
system_act systemctl enable "$service.service"
system_act systemctl restart "$service.service"

note "done: $service is installed"
if [[ $role == hub ]]; then
  note "next: run 'monty pair' on this hub, then 'monty join hub.local <code> --name worker-1' on each worker"
fi

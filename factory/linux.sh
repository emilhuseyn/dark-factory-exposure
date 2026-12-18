#!/usr/bin/env bash
# Run one command inside the WSL2 Linux environment that holds Python 3.12, Docker and the
# event harness venv. Windows-style path arguments (C:\x, C:/x, /c/x) are rewritten to /mnt/c/x.
# The command runs in the Linux view of the current directory.
# Usage: tools/linux.sh <command> [args...]
set -euo pipefail
DISTRO="${DF_WSL_DISTRO:-Ubuntu-24.04}"
VENV="${DF_WSL_VENV:-/root/df/.venv}"

to_linux() {
  local a="$1"
  case "$a" in
    [A-Za-z]:[\\/]*) local d r; d="$(printf '%s' "${a:0:1}" | tr 'A-Z' 'a-z')"; r="${a:2}"; r="${r//\\//}"; printf '/mnt/%s%s' "$d" "$r" ;;
    /[a-zA-Z]/*) local d; d="$(printf '%s' "${a:1:1}" | tr 'A-Z' 'a-z')"; printf '/mnt/%s%s' "$d" "${a:2}" ;;
    *) printf '%s' "$a" ;;
  esac
}

here="$(pwd -W 2>/dev/null || pwd)"
cwd="$(to_linux "$here")"
cmd=""
for a in "$@"; do cmd+=" $(printf '%q' "$(to_linux "$a")")"; done
exec wsl.exe -d "$DISTRO" -u root -- bash -lc "cd $(printf '%q' "$cwd") && . $VENV/bin/activate && ${DF_LOCK:+flock /tmp/df-harness.lock }$cmd"

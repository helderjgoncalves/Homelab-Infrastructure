#!/bin/sh
# Run the updater. The stacks directory is the parent of this file.
# Cron, NAS local time:
# 0 9 * * *  update.sh
# 0 12 * * 0 update.sh --digest
cd "$(dirname "$0")" || exit 1
here=$(pwd)
self="$here/$(basename "$0")"
stacks=$(CDPATH='' cd -- "$here/.." && pwd) || exit 1

docker_bin=${DOCKER:-}
if [ -z "$docker_bin" ]; then
  for candidate in /usr/local/bin/docker /usr/bin/docker; do
    if [ -x "$candidate" ]; then
      docker_bin=$candidate
      break
    fi
  done
fi
if [ -z "$docker_bin" ]; then
  echo "docker not found" >&2
  exit 1
fi

# Plex is a NAS package that the updater installs. Its version is read here and handed to Python. Not running: empty, and it is skipped.
plex_version=$(curl -fsS -m 5 http://127.0.0.1:32400/identity 2>/dev/null | sed -n 's/.*MediaContainer.*version="\([^"]*\)".*/\1/p')
export PLEX_VERSION="$plex_version"
# QTS is the NAS firmware. Its build, model, and the Live Update feed QTS itself
# reads are handed to Python. Off a QNAP these are empty and QTS is skipped.
getcfg_bin=getcfg
[ -x /sbin/getcfg ] && getcfg_bin=/sbin/getcfg
qts() { "$getcfg_bin" System "$1" 2>/dev/null; }
QTS_VERSION=$(qts Version)
QTS_NUMBER=$(qts Number)
QTS_BUILD=$(qts "Build Number")
QTS_MODEL=$(qts Model)
QTS_FEED=$(qts "QTS Live Update XML")
export QTS_VERSION QTS_NUMBER QTS_BUILD QTS_MODEL QTS_FEED
# Tailscale is a NAS package that the updater installs. Not installed: both empty, and it is skipped.
TAILSCALE_VERSION=$("$getcfg_bin" Tailscale Version -f /etc/config/qpkg.conf 2>/dev/null)
TAILSCALE_ENABLED=$("$getcfg_bin" Tailscale Enable -u -f /etc/config/qpkg.conf 2>/dev/null)
export TAILSCALE_VERSION TAILSCALE_ENABLED
# Sunday mail and the seven-day retry use the NAS clock, not the container clock.
UPDATE_WDAY=$(date +%u)
UPDATE_TODAY=$(date +%F)
export UPDATE_WDAY UPDATE_TODAY

# Cron on this NAS runs as admin. Keep the files the job writes with the
# owner of this script, who can read .env.
if [ "$(id -u)" -eq 0 ]; then
  run_uid=$(stat -c %u "$self") || exit 1
  run_gid=$(stat -c %g "$self") || exit 1
else
  run_uid=$(id -u)
  run_gid=$(id -g)
fi

# Cron appends to state/cron.log as root. Keep it short, and owned like the rest of state/.
# Rewrite in place: the cron shell holds the file open for append.
log_file="$here/state/cron.log"
if [ "$(id -u)" -eq 0 ] && [ -f "$log_file" ]; then
  if [ "$(wc -c < "$log_file")" -gt 2097152 ]; then
    tail -n 5000 "$log_file" > "$log_file.tmp" && cat "$log_file.tmp" > "$log_file"
    rm -f "$log_file.tmp"
  fi
  chown "$run_uid:$run_gid" "$log_file" 2>/dev/null
fi

# Uptime Kuma push monitor. Sent from here, not from Python: Kuma listens on the
# NAS loopback, and a run that never starts must not count as a good one.
# Exit 0 means the run finished and any mail went out.
heartbeat() {
  code=$1
  shift
  for arg in "$@"; do
    case $arg in --dry-run | --check | -h | --help) return 0 ;; esac
  done
  token=$(sed -n 's/^KUMA_PUSH_TOKEN=//p' "$here/.env" 2>/dev/null | head -n 1 | tr -d "\"' \r")
  [ -n "$token" ] || return 0
  if [ "$code" -eq 0 ]; then
    query="status=up&msg=OK"
  else
    query="status=down&msg=update.sh%20exited%20$code"
  fi
  curl -fsS -m 10 -o /dev/null "http://127.0.0.1:3001/api/push/$token?$query" ||
    echo "heartbeat to Uptime Kuma failed" >&2
}

if [ "$(id -u)" -ne 0 ] && command -v python3 >/dev/null 2>&1; then
  python3 -m updater "$@"
else
  "$docker_bin" run --rm \
    --user "$run_uid:$run_gid" \
    --group-add 0 \
    -e PLEX_VERSION \
    -e QTS_VERSION \
    -e QTS_NUMBER \
    -e QTS_BUILD \
    -e QTS_MODEL \
    -e QTS_FEED \
    -e TAILSCALE_VERSION \
    -e TAILSCALE_ENABLED \
    -e UPDATE_WDAY \
    -e UPDATE_TODAY \
    -v /var/run/docker.sock:/var/run/docker.sock \
    -v "$stacks:$stacks" \
    -w "$here" \
    python:3.14-alpine \
    python -m updater "$@"
fi
code=$?
heartbeat "$code" "$@"
exit "$code"

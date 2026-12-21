#!/bin/sh
# -----------------------------------------------------------------------------
# Starts, stops and reports on the media-automation stack for Home Assistant.
# The rules for when the stack runs live in Home Assistant
# (binary_sensor.media_stack_needed); this script only does what it is told.
#
#   start   start the containers, then, in the background, sync the Plex
#           Watchlist and search for everything missing in Radarr and Sonarr,
#           and for missing subtitles in Bazarr
#   stop    stop the containers
#   status  print "downloading" or "idle"
#
# Home Assistant calls it over SSH with a key whose authorized_keys line forces
# this script, so the command arrives in SSH_ORIGINAL_COMMAND. By hand:
#   sh media-automation/scripts/power.sh status
# Log: media-automation/state/power.log
# -----------------------------------------------------------------------------

D=/usr/local/bin/docker
STACK=$(cd "$(dirname "$0")/.." && pwd)
LOG=$STACK/state/power.log
CONTAINERS="qbittorrent prowlarr radarr sonarr seerr maintainerr bazarr"

log() {
  mkdir -p "$STACK/state"
  echo "$(date '+%F %T') $*" >> "$LOG"
}

running() {
  [ "$("$D" inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]
}

api_key() {
  sed -n 's:.*<ApiKey>\(.*\)</ApiKey>.*:\1:p' "$STACK/appdata/$1/config.xml"
}

# api <app> <port> <path> [json body to POST]
api() {
  if [ -n "${4:-}" ]; then
    curl -fsS -m 10 -H "X-Api-Key: $(api_key "$1")" -H 'Content-Type: application/json' \
      -d "$4" "http://127.0.0.1:$2$3"
  else
    curl -fsS -m 10 -H "X-Api-Key: $(api_key "$1")" "http://127.0.0.1:$2$3"
  fi
}

# Moving items only: Radarr and Sonarr mark a stalled torrent (no seeds) as a
# warning, so a dead download never keeps the stack on.
# The NAS has no jq; the app's own container has it.
downloading() {
  api "$1" "$2" "/api/v3/queue?pageSize=200" 2>/dev/null | "$D" exec -i "$1" jq -e '
    any(.records[]; .trackedDownloadStatus == "ok"
      and (.status == "downloading"
        or .trackedDownloadState == "importPending"
        or .trackedDownloadState == "importing"))' > /dev/null 2>&1
}

# YAML may quote the key, so the quotes are dropped.
bazarr_key() {
  sed -n "/^auth:/,/^[a-z]/s/^  apikey: *[\"']\{0,1\}\([^\"']*\).*/\1/p" \
    "$STACK/appdata/bazarr/config/config.yaml"
}

# wait_for <port> <path>: up to 5 minutes for the app to answer.
wait_for() {
  i=0
  until curl -fsS -m 5 "http://127.0.0.1:$1$2" > /dev/null 2>&1; do
    i=$((i + 1))
    if [ "$i" -ge 60 ]; then
      log "search: port $1 did not answer within 5 minutes, gave up"
      return 1
    fi
    sleep 5
  done
}

search() {
  for port in 9696 7878 8989; do
    wait_for "$port" /ping || return 1
  done
  for command in ImportListSync MissingMoviesSearch CutoffUnmetMoviesSearch; do
    api radarr 7878 /api/v3/command "{\"name\":\"$command\"}" > /dev/null || log "search: radarr $command failed"
  done
  for command in ImportListSync MissingEpisodeSearch CutoffUnmetEpisodeSearch; do
    api sonarr 8989 /api/v3/command "{\"name\":\"$command\"}" > /dev/null || log "search: sonarr $command failed"
  done
  log "search: watchlist sync, missing and cutoff unmet search queued"
  subtitle_search
}

# Bazarr's own missing-subtitle search runs at most every 6 hours, counted
# from its start, so it never fires inside a wake window. Kept after the
# Radarr/Sonarr search so a broken Bazarr cannot hold that up.
subtitle_search() {
  wait_for 6767 / || return 1
  for task in wanted_search_missing_subtitles_movies wanted_search_missing_subtitles_series; do
    curl -fsS -m 10 -X POST -H "X-API-KEY: $(bazarr_key)" \
      "http://127.0.0.1:6767/api/system/tasks?taskid=$task" > /dev/null || log "search: bazarr $task failed"
  done
  log "search: missing subtitles search queued"
}

# An argument wins over SSH_ORIGINAL_COMMAND: start runs "search" in the
# background, and that child still has the SSH session's environment.
# The NAS has no nohup; setsid detaches the search from the SSH session.
case "${1:-${SSH_ORIGINAL_COMMAND:-}}" in
  start)
    # shellcheck disable=SC2086
    "$D" start $CONTAINERS > /dev/null 2>&1 || log "start: docker start failed"
    log "start"
    setsid sh "$0" search < /dev/null >> "$LOG" 2>&1 &
    ;;
  stop)
    # shellcheck disable=SC2086
    "$D" stop -t 30 $CONTAINERS > /dev/null 2>&1 || log "stop: docker stop failed"
    log "stop"
    ;;
  status)
    if running radarr && downloading radarr 7878; then
      echo downloading
    elif running sonarr && downloading sonarr 8989; then
      echo downloading
    else
      echo idle
    fi
    ;;
  search)
    search
    ;;
  *)
    echo "usage: power.sh start|stop|status" >&2
    exit 2
    ;;
esac

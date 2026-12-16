#!/usr/bin/env bash
#
# deploy.sh — Local deploy for Hub I3
#
# Runs the update steps on the server itself, as the webapp user:
#   1. migrate confirmation (skipped with --yes / ASSUME_YES=1)
#   2. git pull
#   3. uv sync --group prod --locked
#   4. migrate, compilemessages and collectstatic (from src/)
#   5. service restart (systemd or supervisor, detected automatically)
#
# Can be run manually (ssh + sudo -iu webapp) or from the site page
# "System update", which calls it with ASSUME_YES=1.
# Aborts on the first error and propagates the exit code.
#
# Environment variables (with defaults):
#   PROJECT_DIR         repository root              (default: script directory)
#   SYSTEMD_SERVICE     systemd unit name             (default: hub_i3)
#   SUPERVISOR_SERVICE  supervisor program name       (default: hub-i3)
#   ASSUME_YES          if "1", skips the migrate confirmation (also: --yes)
#   SKIP_RESTART        if "1", does not restart the service
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PROJECT_DIR="${PROJECT_DIR:-$SCRIPT_DIR}"
SYSTEMD_SERVICE="${SYSTEMD_SERVICE:-hub_i3}"
SUPERVISOR_SERVICE="${SUPERVISOR_SERVICE:-hub-i3}"
ASSUME_YES="${ASSUME_YES:-0}"
SKIP_RESTART="${SKIP_RESTART:-0}"

for arg in "$@"; do
    case "$arg" in
        --yes|-y) ASSUME_YES=1 ;;
        *) echo "Unknown argument: $arg (use --yes)" >&2; exit 2 ;;
    esac
done

# Under systemd/gunicorn the PATH is minimal; uv usually lives in ~/.local/bin.
export PATH="$HOME/.local/bin:$PATH"

# Succeed if the service exists in systemd (even if stopped).
has_systemd_service() {
    command -v systemctl >/dev/null 2>&1 && systemctl cat "$SYSTEMD_SERVICE.service" >/dev/null 2>&1
}

# Succeed if the program exists in supervisor (even if stopped).
has_supervisor_service() {
    command -v supervisorctl >/dev/null 2>&1 \
        && supervisorctl status 2>/dev/null | grep -Eq "^${SUPERVISOR_SERVICE}([[:space:]]|:)"
}

# Restart the service through the detected manager. Without a TTY (triggered by
# the site) the restart is detached, so the request response is not cut off.
restart_service() {
    local cmd
    if has_systemd_service; then
        echo "Manager detected: systemd ($SYSTEMD_SERVICE)"
        cmd="sudo -n systemctl restart '$SYSTEMD_SERVICE'"
    elif has_supervisor_service; then
        echo "Manager detected: supervisor ($SUPERVISOR_SERVICE)"
        cmd="supervisorctl restart '$SUPERVISOR_SERVICE'"
    else
        echo "ERROR: service not found in systemd ($SYSTEMD_SERVICE) or supervisor ($SUPERVISOR_SERVICE)." >&2
        echo "Adjust SYSTEMD_SERVICE/SUPERVISOR_SERVICE or use SKIP_RESTART=1." >&2
        exit 1
    fi

    if [ -t 0 ]; then
        bash -c "$cmd"
        echo "restart done"
    else
        setsid bash -c "sleep 2 && $cmd" >/dev/null 2>&1 < /dev/null &
        echo "restart scheduled"
    fi
}

echo "== Deploy started at $(date '+%Y-%m-%d %H:%M:%S') =="
echo "PROJECT_DIR=$PROJECT_DIR"

cd "$PROJECT_DIR"

echo "== [1/5] migrate confirmation =="
if [ "$ASSUME_YES" != "1" ]; then
    if [ ! -t 0 ]; then
        echo "ERROR: no terminal to confirm the migrate; use --yes or ASSUME_YES=1." >&2
        exit 1
    fi
    read -r -p "Apply migrate to this server's database? [y/N] " answer
    case "$answer" in
        y|Y|yes|YES|s|S|sim|SIM) ;;
        *) echo "Deploy cancelled."; exit 1 ;;
    esac
fi

echo "== [2/5] git pull =="
git pull

echo "== [3/5] uv sync =="
uv sync --group prod --locked

echo "== [4/5] migrate, compilemessages e collectstatic =="
cd "$PROJECT_DIR/src"
uv run --no-sync python manage.py migrate --noinput
uv run --no-sync python manage.py compilemessages
uv run --no-sync python manage.py collectstatic --noinput

if [ "$SKIP_RESTART" = "1" ]; then
    echo "== [5/5] restart skipped (SKIP_RESTART=1) =="
else
    echo "== [5/5] service restart =="
    restart_service
fi

echo "== Deploy finished successfully =="

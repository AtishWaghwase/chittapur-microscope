#!/bin/bash
# Kiosk launcher: starts player.py and restarts it if it crashes.
# Called at boot via ~/.config/autostart/chittapur-microscope.desktop,
# and runnable manually from a terminal.
#
# Stop:  ./stop.sh   (from SSH or a local terminal)
#        Ctrl+Q      (on a keyboard plugged into the Pi)

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
LOGFILE="/tmp/chittapur-microscope.log"
STOPFILE="/tmp/chittapur-microscope.stop"
PIDFILE="/tmp/chittapur-microscope.pid"

rm -f "$STOPFILE"
echo $$ > "$PIDFILE"

_child=""
_stop() {
    touch "$STOPFILE"
    [ -n "$_child" ] && kill "$_child" 2>/dev/null || true
    rm -f "$PIDFILE"
    exit 0
}
trap _stop INT TERM

{
  echo "==== $(date) starting kiosk ===="
} >> "$LOGFILE" 2>&1

while [ ! -f "$STOPFILE" ]; do
    python3 -u "$SCRIPT_DIR/player.py" >> "$LOGFILE" 2>&1 &
    _child=$!
    wait "$_child" || true
    exit_code=$?
    _child=""
    [ -f "$STOPFILE" ] && break
    echo "player.py exited (code $exit_code) — restarting in 2s" >> "$LOGFILE"
    sleep 2
done

rm -f "$PIDFILE" "$STOPFILE"

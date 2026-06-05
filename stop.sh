#!/bin/bash
# Stop the kiosk from anywhere (SSH, local terminal, etc.)

STOPFILE="/tmp/chittapur-microscope.stop"

# Drop the stop file first so play.sh's restart loop won't relaunch.
touch "$STOPFILE"

# Kill the wrapper and the Python player.
pkill -f "chittapur-microscope/play.sh"   2>/dev/null && echo "Stopped play.sh."   || true
pkill -f "chittapur-microscope/player.py" 2>/dev/null && echo "Stopped player.py." || true

# python-vlc spawns vlc internally; clean up any stragglers.
pkill vlc 2>/dev/null && echo "Stopped vlc." || true

echo "Done. Run ./play.sh (or reboot) to start again."

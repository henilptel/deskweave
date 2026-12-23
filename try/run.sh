#!/bin/sh
# A desktop of its own, without a screen: own home, own runtime folder, own session bus.
set -eu
rm -rf /tmp/try/* 2>/dev/null || true
mkdir -p /tmp/try/home /tmp/try/out /tmp/try/from/folder
mkdir -p -m 700 /tmp/try/run
echo one > /tmp/try/from/drag-me.txt
export HOME=/tmp/try/home XDG_RUNTIME_DIR=/tmp/try/run XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=GNOME
unset DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS XAUTHORITY || true
exec timeout "${LIMIT:-1500}" dbus-run-session -- /usr/bin/python3 -u "$(dirname "$0")/own.py"

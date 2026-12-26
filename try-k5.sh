# in a container of ubuntu:24.04: a KDE 5.27 without a screen. k5.sh <repository> <what>...
cd "$1" || exit 1; shift
export DEBIAN_FRONTEND=noninteractive
(apt-get update -q || (sleep 20; apt-get update -q)) > /dev/null 2>&1
P="dbus procps python3 xdg-desktop-portal xdg-desktop-portal-kde kwin-wayland qtwayland5 pipewire wireplumber libgl1-mesa-dri fonts-dejavu-core xkb-data xvfb libx11-6 libxtst6 wev x11-utils libkf5screen-bin qml-module-qtquick-controls2 qml-module-org-kde-kirigami2"
apt-get install -yq --no-install-recommends $P > /tmp/apt.log 2>&1 || { tail -5 /tmp/apt.log; exit 1; }
dpkg -l | grep -E "^ii +(kwin-wayland|xdg-desktop-portal|xdg-desktop-portal-kde|libkscreenlocker5) " | awk '{print "ZZ", $2, $3}'
mkdir -p /run/dbus; dbus-daemon --system --fork
export HOME=/tmp/home XDG_RUNTIME_DIR=/tmp/run TRY_DIR=/tmp/try XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=KDE KWIN_COMPOSE=${COMPOSE:-Q}
mkdir -m 700 $HOME $XDG_RUNTIME_DIR $TRY_DIR; mkdir -p -m 1777 /tmp/.X11-unix
G=$(find /usr/lib* -name kscreenlocker_greet); echo "ZZ greeter $G"
for g in $G; do printf '#!/bin/sh\nwhile [ ! -e /tmp/unlock ]; do sleep 0.1; done\n' > $g; done
s=0; timeout -k 10 1500 dbus-run-session -- python3 -Bu try-k5.py "$PWD/target/interop" "$@" || s=$?
if [ $s != 0 ] || [ -n "$SHOW" ]; then grep -aE "kvm|panick|capture" $TRY_DIR/A.log | tail -${SHOW:-60}; tail -15 $TRY_DIR/kwin.log; tail -5 $TRY_DIR/wev.log; fi
exit $s

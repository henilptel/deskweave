#!/bin/sh
# Installs GNOME Shell, here or in a container, and runs the try as an ordinary user.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
if [ -n "${IMAGE:-}" ] && [ -z "${INSIDE:-}" ]; then
  mkdir -p /tmp/try
  exec docker run --rm --privileged --shm-size=1g -e INSIDE=1 -e OLD -e PARTS -e VERSIONS -e ROUNDS -e SWITCH -e MORE -e SIZE -e SIZE2 -e SCALE -e FEATURES -e NO_STRIP -v "$here:$here" -v /tmp/try:/tmp/try "$IMAGE" sh "$here/job.sh"
fi
SUDO=sudo; [ "$(id -u)" = 0 ] && SUDO=
export DEBIAN_FRONTEND=noninteractive
[ -z "${OLD:-}" ] || sed -i 's,http://[a-z.]*ubuntu.com,http://old-releases.ubuntu.com,' /etc/apt/sources.list.d/ubuntu.sources
$SUDO apt-get update -qq
$SUDO apt-get install -y -qq --no-install-recommends gnome-shell xwayland xvfb dbus dbus-bin procps python3-dbusmock \
  python3-gi gir1.2-gtk-4.0 python3-xlib libei1 dconf-gsettings-backend pipewire wireplumber \
  xdg-desktop-portal xdg-desktop-portal-gnome xdg-desktop-portal-gtk libgl1-mesa-dri adwaita-icon-theme fonts-dejavu-core > /tmp/apt.log 2>&1 || { tail -30 /tmp/apt.log; exit 1; }
case "${MORE:-}" in *dock*) $SUDO apt-get install -y -qq --no-install-recommends gnome-shell-extension-ubuntu-dock > /tmp/apt.log 2>&1 ;; esac
case "${PARTS:-}" in *managers*) $SUDO apt-get install -y -qq --no-install-recommends nautilus thunar gir1.2-gdkpixbuf-2.0 gnome-shell-extension-desktop-icons-ng > /tmp/apt.log 2>&1 || tail -20 /tmp/apt.log; dpkg-query -W nautilus thunar gnome-shell-extension-desktop-icons-ng ;; esac
dpkg-query -W gnome-shell xwayland xdg-desktop-portal xdg-desktop-portal-gnome libei1 'libmutter-1*' libgtk-4-1
if [ -z "$SUDO" ]; then
  # GNOME Shell 51 does not start without a system bus.
  mkdir -p /run/dbus; dbus-daemon --system --fork
  python3 -m dbusmock --system --template logind > /tmp/logind.log 2>&1 &
  sleep 2; cat /tmp/logind.log
  mkdir -p -m 1777 /tmp/.X11-unix; chmod 1777 /tmp/.X11-unix
  useradd -m tester; chown -R tester /tmp/try
  status=0; su tester -c "PARTS='$PARTS' VERSIONS='${VERSIONS:-before own}' ROUNDS='${ROUNDS:-20}' SWITCH='${SWITCH:-123}' MORE='${MORE:-}' SIZE='${SIZE:-}' SIZE2='${SIZE2:-}' SCALE='${SCALE:-}' FEATURES=\"${FEATURES:-}\" ${NO_STRIP:+NO_STRIP=1} sh $here/run.sh" || status=$?
  chmod -R a+rX /tmp/try; exit $status
fi
exec sh "$here/run.sh"

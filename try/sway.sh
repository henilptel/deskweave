#!/bin/sh
# sway without a screen, and a window that the pointer is over.
set -eu
sudo apt-get update -qq
sudo apt-get install -y -qq --no-install-recommends sway foot wtype libgl1-mesa-dri fonts-dejavu-core dbus > apt.log 2>&1 || { tail apt.log; exit 1; }
sway --version
export XDG_RUNTIME_DIR=/tmp/sway-run WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman
mkdir -p -m 700 $XDG_RUNTIME_DIR
printf 'output HEADLESS-1 resolution 1280x720\nseat * hide_cursor 0\nexec foot sleep 1000\n' > sway.conf
sway -c sway.conf > sway.log 2>&1 &
sleep 4
export WAYLAND_DISPLAY=$(ls $XDG_RUNTIME_DIR | grep -m1 'wayland-[0-9]*$')
# A keyboard: without one nothing can have the focus.
wtype -s 110000 a &
sleep 1
timeout 120 ./try/bins/layer || { tail -30 sway.log; exit 1; }
tail -5 sway.log; grep -i error sway.log | head

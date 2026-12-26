#!/bin/bash
# speed-mouse.sh <daemon> <cli>: 20 000 movements of the mouse between two daemons of our own; prints time and processor time.
D=$1 C=$2 T=$(mktemp -d /dev/shm/dwspeed.XXXX); pids=""
trap 'kill $pids 2>/dev/null; wait 2>/dev/null; rm -rf "$T"' EXIT
e(){ local d=$T/$1; echo DESKWEAVE_RUNTIME_DIR=$d/run DESKWEAVE_CONFIG_DIR=$d/config DESKWEAVE_DATA_DIR=$d/data HOME=$d XDG_CONFIG_HOME=$d/xc; }
s(){ mkdir -p $T/$1/config $T/$1/Downloads; echo '{"mdns":false,"icon":false}' > $T/$1/config/config.json
  env -u WAYLAND_DISPLAY -u XDG_SESSION_TYPE DISPLAY=$(cat $T/$1.x) DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent DESKWEAVE_TCP_PORT=0 DESKWEAVE_UDP_PORT=0 DESKWEAVE_MDNS_PORT=0 DESKWEAVE_DISCOVERY_TARGETS="" $(e $1) $D 2> $T/$1/log & echo $! > $T/$1/pid; pids="$pids $!"; }
c(){ local n=$1; shift; env -u DISPLAY -u WAYLAND_DISPLAY $(e $n) $C "$@"; }
its(){ sed -n "s/.*ready .* $2=\([^ ]*\).*/\1/p" $T/$1/log; }
u(){ for _ in $(seq 100); do "$@" >/dev/null 2>&1 && return; sleep .1; done; echo "never: $*"; "$@"; exit 1; }
cpu(){ awk '{print ($14+$15)*10}' /proc/$(cat $T/$1/pid)/stat; }
x(){ Xvfb -displayfd 3 -screen 0 1000x700x24 -nolisten tcp 3> $T/$1.n >/dev/null 2>&1 & pids="$pids $!"; for _ in $(seq 50); do [ -s $T/$1.n ] && break; sleep .1; done; echo ":$(cat $T/$1.n)" > $T/$1.x; }
for _ in $(seq 60); do echo "mousemove_relative 15 0"; echo "sleep 0.03"; done > $T/moves; echo "sleep 1" >> $T/moves
for _ in $(seq 10000); do echo "mousemove_relative 3 2"; echo "mousemove_relative -- -3 -2"; echo "sleep 0.0005"; done >> $T/moves
x a; x b; cat $T/a.x $T/b.x; s a; s b; u grep -q "ready socket" $T/a/log; u grep -q "ready socket" $T/b/log
A=$(its a device) B=$(its b device) P=127.0.0.1:$(its b tcp)
c a connect $P >/dev/null; u c a pair $B; u c b accept $A; u c a allow $B control; u c b allow $A be-controlled; sleep 1; c a connect $P >/dev/null
c a kvm place $B right >/dev/null; h(){ c a kvm | grep -q "capture x11, home"; }; u h
DX=$(cat $T/a.x); p=$(DISPLAY=$(cat $T/b.x) xdotool getmouselocation)
x=$(cpu a) y=$(cpu b); (echo "mousemove 990 300"; cat $T/moves) > $T/all; DISPLAY=$DX xdotool $T/all & sleep 2.5; x=$(cpu a) y=$(cpu b); wait $! ; sleep .5
grep "kvm: " $T/a/log | tail -2; echo "mouse: sender $(( $(cpu a)-x )) ms, receiver $(( $(cpu b)-y )) ms of processor time for 20000 movements | there $p -> $(DISPLAY=$(cat $T/b.x) xdotool getmouselocation)"

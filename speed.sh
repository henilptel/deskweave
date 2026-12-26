#!/bin/bash
# speed.sh <daemon> <cli>: one large and 300 small files between two daemons of our own; prints time and processor time.
D=$1 C=$2 T=$(mktemp -d /dev/shm/dwspeed.XXXX); pids=""
trap 'kill $pids 2>/dev/null; wait 2>/dev/null; rm -rf "$T"' EXIT
e(){ local d=$T/$1; echo DESKWEAVE_RUNTIME_DIR=$d/run DESKWEAVE_CONFIG_DIR=$d/config DESKWEAVE_DATA_DIR=$d/data HOME=$d XDG_CONFIG_HOME=$d/xc; }
s(){ mkdir -p $T/$1/config $T/$1/Downloads; echo '{"mdns":false,"icon":false}' > $T/$1/config/config.json
  env -u WAYLAND_DISPLAY -u DISPLAY DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent DESKWEAVE_TCP_PORT=0 DESKWEAVE_UDP_PORT=0 DESKWEAVE_MDNS_PORT=0 DESKWEAVE_DISCOVERY_TARGETS="" $(e $1) $D 2> $T/$1/log & echo $! > $T/$1/pid; pids="$pids $!"; }
c(){ local n=$1; shift; env -u DISPLAY -u WAYLAND_DISPLAY $(e $n) $C "$@"; }
its(){ sed -n "s/.*ready .* $2=\([^ ]*\).*/\1/p" $T/$1/log; }
u(){ for _ in $(seq 100); do "$@" >/dev/null 2>&1 && return; sleep .1; done; echo "never: $*"; "$@"; exit 1; }
cpu(){ awk '{print ($14+$15)*10}' /proc/$(cat $T/$1/pid)/stat; }
s a; s b; u grep -q "ready socket" $T/a/log; u grep -q "ready socket" $T/b/log
A=$(its a device) B=$(its b device) P=127.0.0.1:$(its b tcp)
c a connect $P >/dev/null; u c a pair $B; u c b accept $A; u c a allow $B files-send; u c b allow $A files-receive; sleep 1; c a connect $P >/dev/null
head -c 2000000000 /dev/zero > $T/big; mkdir $T/m; for i in $(seq 300); do echo $i > $T/m/f$i; done
run(){ local n=$1; shift; local w=$(date +%s%N) x=$(cpu a) y=$(cpu b); u c a send $B "$@"
  echo "$n: $(( ($(date +%s%N)-w)/1000000 )) ms, sender $(( $(cpu a)-x )) ms, receiver $(( $(cpu b)-y )) ms of processor time"; }
run "2 GB   " $T/big; rm -f $T/b/Downloads/big; run "300 small" $T/m/*

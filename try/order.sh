#!/usr/bin/env bash
# order.sh <variants, with a space between> <rounds>
cd "$(dirname "$0")/.."
sys=$(mktemp -d)
dbus-daemon --session --fork --address="unix:path=$sys/bus" --print-pid > "$sys/pid"
export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$sys/bus"
/usr/bin/python3 -m dbusmock --system --template logind > "$sys/logind.log" 2>&1 &
gdm=org.gnome.DisplayManager
/usr/bin/python3 -m dbusmock --system "$gdm" /org/gnome/DisplayManager/Manager "$gdm.Manager" > "$sys/gdm.log" 2>&1 &
gdbus wait --system --timeout 20 org.freedesktop.login1; gdbus wait --system --timeout 20 "$gdm"
gdbus call --system --dest "$gdm" --object-path /org/gnome/DisplayManager/Manager --method org.freedesktop.DBus.Mock.AddProperty "$gdm.Manager" Version "<'46.0'>"
for r in $(seq "$2"); do
  for v in $1; do
    for strict in "" 165; do
      if [[ -n $strict ]]; then export MALLOC_PERTURB_=$strict; else unset MALLOC_PERTURB_; fi
      SCRIPT=$([[ $v == weave* ]] && echo crash || echo order) VARIANT=$v LIMIT=900 try/gnome.sh bin 1 > out.txt 2>&1
      if ! grep '^RES [A-Zw].*|\|^RES SECOND\|^RES WHAT\|^RES CONTROL\|^RES ENDINGS\|^RES RELOCK' out.txt; then echo "RES NOTHING $v"; grep -v 'keysym\|Warning:' out.txt | tail -25 | sed 's/^/RES   /'; fi
    done
  done
done
kill %1 %2 "$(cat "$sys/pid")"

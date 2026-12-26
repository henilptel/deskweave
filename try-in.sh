#!/bin/sh
# in.sh <dir with the repo and bin/>: the sway tests on the sway and the labwc of this distribution
if command -v apt-get > /dev/null; then apt-get update -qq; DEBIAN_FRONTEND=noninteractive apt-get install -yqq --no-install-recommends dbus-daemon sway labwc xkb-data libgl1-mesa-dri procps > /tmp/a.log 2>&1 || tail -5 /tmp/a.log
else dnf -qy install --setopt=install_weak_deps=False dbus-daemon sway labwc util-linux shadow-utils xkeyboard-config mesa-dri-drivers procps-ng > /tmp/a.log 2>&1 || tail -5 /tmp/a.log; fi
useradd -m t; mkdir -p /tmp/s /tmp/l; cp "$(command -v sway)" /tmp/s/sway; chmod 755 /tmp/s/sway # without file capabilities
cat > /tmp/l/sway <<'X'
#!/bin/sh
# labwc in the place of sway, for the tests that need no swaymsg
mkdir -p "$HOME/lab"; [ "$1" = --version ] && exec labwc --version
exec labwc -C "$HOME/lab"
X
chmod 755 /tmp/l/sway
cat > /tmp/one.sh <<X
export PATH=/tmp/\$1:\$PATH HOME=/home/t DESKWEAVE_TEST_KVM=wayland WLR_RENDERER=pixman $ENVS
echo "######## \$1 \$(sway --version)"
cd $1/crates/deskweave
timeout -k 5 900 $1/target/debug/kvm_bin $FILTER --nocapture --test-threads=1 > /home/t/log 2>&1; echo "exit \$?"
grep -E "^ZZ|panicked|test result|FAILED|left:|right:|^test " -A3 /home/t/log | grep -vE '^\[|^--' | cut -c1-500 | tail -${LINES_:-60}
X
chmod 755 /tmp/one.sh
for d in ${WMS:-s l}; do su t -c "sh /tmp/one.sh $d"; done
[ -z "$SHOW" ] || { grep -E "$SHOW" /home/t/log | cut -c1-200 | tail -120 | sed 's/^/ZZ /'; }
[ -z "$SHOWALL" ] || { sed "s/^/ZA /" /home/t/log | cut -c1-190; }

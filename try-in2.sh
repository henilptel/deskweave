#!/bin/sh
# in2.sh <dir with the repo and bin/>: the sway tests on niri, Hyprland and COSMIC, each as a window of a headless sway
pacman -Syu --noconfirm --needed dbus sway niri hyprland cosmic-comp mesa procps-ng xkeyboard-config ttf-dejavu > /tmp/a.log 2>&1 || tail -8 /tmp/a.log
ls -la /dev/dri; useradd -m t; chmod 666 /dev/dri/* 2>/dev/null; mkdir -p /tmp/outer /tmp/s; chown t /tmp/outer; chmod 700 /tmp/outer
cp "$(command -v sway)" /tmp/s/sway; chmod 755 /tmp/s/sway
printf 'xwayland disable\noutput * resolution 1280x720\ndefault_border none\n' > /tmp/outer.conf
su t -c 'XDG_RUNTIME_DIR=/tmp/outer WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 LIBGL_ALWAYS_SOFTWARE=1 /tmp/s/sway --unsupported-gpu -c /tmp/outer.conf > /tmp/outer/log 2>&1 &'
sleep 3; ls /tmp/outer; tail -4 /tmp/outer/log
for d in niri hypr cosmic; do mkdir -p /tmp/$d; done
cat > /tmp/niri.kdl <<'X'
input { keyboard { xkb { layout "us"; } } }
layout { gaps 0; focus-ring { off; }; border { off; }; }
prefer-no-csd
hotkey-overlay { skip-at-startup; }
window-rule { open-fullscreen true; }
binds { }
X
cat > /tmp/hypr.conf <<'X'
monitor=,1280x720,0x0,1
general { 
 gaps_in=0
 gaps_out=0
 border_size=0
}
decoration { 
 rounding=0
}
animations { 
 enabled=false
}
misc { 
 disable_hyprland_logo=true
 disable_splash_rendering=true
}
xwayland { 
 enabled=false
}
X
W='export WAYLAND_DISPLAY=/tmp/outer/wayland-1 LIBGL_ALWAYS_SOFTWARE=1; unset WLR_BACKENDS'
printf '#!/bin/sh\n[ "$1" = --version ] && exec niri --version\n%s\nexec niri -c /tmp/niri.kdl > $HOME/desk.log 2>&1\n' "$W" > /tmp/niri/sway
printf '#!/bin/sh\n[ "$1" = --version ] && { echo Hyprland $(pacman -Q hyprland); exit; }\n%s\nexec Hyprland -c /tmp/hypr.conf > $HOME/desk.log 2>&1\n' "$W" > /tmp/hypr/sway
printf '#!/bin/sh\n[ "$1" = --version ] && { echo $(pacman -Q cosmic-comp); exit; }\n%s\nexport COSMIC_BACKEND=winit\nexec cosmic-comp > $HOME/desk.log 2>&1\n' "$W" > /tmp/cosmic/sway
chmod 755 /tmp/*/sway
for d in ${WMS:-niri}; do
echo "######## $d $(/tmp/$d/sway --version)"
su t -c "mkdir -p /tmp/try-$d; chmod 700 /tmp/try-$d; HOME=/tmp/try-$d XDG_RUNTIME_DIR=/tmp/try-$d timeout 8 /tmp/$d/sway; ls /tmp/try-$d | head; tail -6 /tmp/try-$d/desk.log | cut -c1-300"
su t -c "cd $1/crates/deskweave; PATH=/tmp/$d:\$PATH HOME=/home/t DESKWEAVE_TEST_KVM=wayland $ENVS timeout -k 5 600 $1/target/debug/kvm_bin $FILTER --nocapture --test-threads=1 > /home/t/log 2>&1; echo exit \$?"
grep -E "panicked|test result|FAILED|left:|right:|timed out|^no |^wayland" -A2 /home/t/log | cut -c1-330 | head -60
[ -z "$SHOWALL" ] || { sed "s/^/ZA /" /home/t/log | cut -c1-190; }
done

sudo apt-get update -qq
sudo apt-get install -y -qq --no-install-recommends gnome-shell xwayland xvfb dbus procps python3-gi gir1.2-gtk-4.0 xdg-desktop-portal-gnome \
  xdg-desktop-portal-gtk pipewire wireplumber dconf-gsettings-backend libgl1-mesa-dri adwaita-icon-theme fonts-dejavu-core > /tmp/apt.log 2>&1
time bash scripts/gnome-desktop-test.sh try/bins/own 8

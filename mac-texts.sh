#!/bin/bash
# Only on a Mac of GitHub: what does macOS say about the downloaded image?
mkdir -p shots; swiftc -O see.swift -o see
shot() { screencapture -x "shots/$1.png"; }
sw_vers
xattr -w com.apple.quarantine "0083;$(printf %x "$(date +%s)");Safari;" image/deskweave-mac-universal.dmg
cp image/deskweave-mac-universal.dmg ~/Downloads/
open ~/Downloads/deskweave-mac-universal.dmg; sleep 8; shot 1-image
ditto /Volumes/Weave/Weave.app /Applications/Weave.app; hdiutil detach /Volumes/Weave
until_there() { for _ in $(seq 25); do ./see > now.txt; grep -q "$1" now.txt && return; sleep 4; done; echo "NOT THERE: $1"; }
( open /Applications/Weave.app & ); until_there "Not Opened"; shot 2-stopped; ./see Done | tail -1; sleep 5
open "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Security"; until_there "Anyway"; sleep 3; shot 3-settings
./see "Open Anyway"; until_there "Open .Weave"; shot 4-again; ./see "Open Anyway"; sleep 12; shot 5-password; ./see
sips -Z 1400 shots/*.png > /dev/null
exit 0

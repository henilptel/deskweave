#!/bin/bash
# Only on a Mac of GitHub: what does macOS say about the downloaded image?
mkdir -p shots; swiftc -O see.swift -o see
shot() { screencapture -x "shots/$1.png"; }
sw_vers
xattr -w com.apple.quarantine "0083;$(printf %x "$(date +%s)");Safari;" image/deskweave-mac-universal.dmg
cp image/deskweave-mac-universal.dmg ~/Downloads/
open ~/Downloads/deskweave-mac-universal.dmg; sleep 8; shot 1-image
ditto /Volumes/Weave/Weave.app /Applications/Weave.app; hdiutil detach /Volumes/Weave
( open /Applications/Weave.app & ); sleep 12; shot 2-stopped; ./see Done; sleep 3
open "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Security"; sleep 15; shot 3-settings
./see "Open Anyway"; sleep 6; shot 4-again; ./see "Open Anyway"; sleep 6; shot 5-password; ./see
sips -Z 1400 shots/*.png > /dev/null
exit 0

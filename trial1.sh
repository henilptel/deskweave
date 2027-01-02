sw_vers -productVersion; uname -m; ls "/System/Library/CoreServices/Menu Extras/User.menu/Contents/Resources/" 2>&1 | grep -i cgsession; find /System/Library/CoreServices -name 'CGSession' 2>/dev/null | head -3; echo "CGSession searched"
swiftc -O times.swift -o times 2>&1 | grep -E "error" ; ls -l times
./times switch 2>&1 | grep -v "^$" | head -200
echo "--- after"; ./times none 2>&1 & P=$!
sleep 4; kill $P; exit 0

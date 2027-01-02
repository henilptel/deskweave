V=$1; sw_vers -productVersion; uname -m; bad=0
xcrun dyld_info -exports /System/Library/PrivateFrameworks/login.framework/Versions/Current/login 2>/dev/null | grep -iE "switch|resume|suspend" | awk '{print "EXPORT",$NF}' | head -30
F=crates/deskweave-media/src/capture/macos.rs
case $V in *before*) sed -i '' 's/ || !has_console() {/ || (!has_console() \&\& false) {/' $F; git diff --stat -- $F | tail -1;; esac
export CARGO_PROFILE_TEST_DEBUG=0
cargo test -p deskweave-media --locked --no-run 2>&1 | grep -E "^(error|warning)|Finished" -A6
if [ "$V" = now ] && [ "$(uname -m)" = x86_64 ]; then
  cargo clippy -p deskweave-media --all-targets --locked -- -D warnings 2>&1 | grep -E "^error|Finished" -A6
  cargo clippy -p deskweave --all-targets --locked -- -D warnings 2>&1 | grep -E "^error|Finished" -A6
  cargo test -p deskweave --lib --locked screen::lock 2>&1 | grep -E "^error|^test |result" -A3 | head -12
fi
case $V in locked*)
  DESKWEAVE_TEST_SCREEN=macos cargo test -p deskweave-media --locked --test session > out.txt 2>&1; echo "SESSION ends $?"; grep -aE "^test |panicked" out.txt | cut -c1-120 | head -40
  DESKWEAVE_TEST_SCREEN=macos cargo test -p deskweave-media --lib --locked what_the_look -- --nocapture 2>&1 | grep -a "a look takes"
  DESKWEAVE_TEST_LOCK=macos cargo test -p deskweave-media --test session --locked when_macos_locks -- --nocapture > out.txt 2>&1; echo "LOCK ends $?"; grep -a "panicked" -A3 out.txt | head;;
esac
DESKWEAVE_TEST_SWITCH=macos cargo test -p deskweave-media --lib --locked at_the_login_window -- --nocapture > out.txt 2>&1; e=$?
echo "SWITCH $V ends $e"; grep -aE "after|later|panicked|assert|left|right|^test " -A1 out.txt | cut -c1-200 | head -20
case $V in *before*) [ $e != 0 ];; *) [ $e = 0 ];; esac

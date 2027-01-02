T=$PWD; pip install -q pillow 2>&1 | tail -1
k() { taskkill //F //IM deskweaved.exe > /dev/null 2>&1; taskkill //F //IM window.exe > /dev/null 2>&1; }
cargo clippy -p deskweave-ui --all-targets --profile drawn --locked -- -D warnings 2>&1 | grep -E "^error|Finished" -A9 | head -30
R=crates/deskweave-ui/src
for w in before after; do
  mkdir -p pics/$w; cp grab.py pics/$w/; export TRY=$(cygpath -w $T/pics/$w)
  python pics.py win; [ $w = before ] && cp bar-before.rs $R/windows_bar.rs; touch $R/main.rs
  timeout 1500 cargo test -p deskweave-ui --profile drawn --locked --bin deskweave-ui a_window_on_windows -- --nocapture --test-threads=1 > out.txt 2>&1; echo "=== $w ends $?"; k
  grep -aE "^error|panicked|never seen|assertion" -A4 out.txt | head -20; grep -aE "^(Light|Dark) " out.txt; rm pics/$w/grab.py
  git checkout -q -- $R; done
touch $R/main.rs; bad=0
for i in 1 2 3; do timeout 900 cargo test -p deskweave-ui --profile drawn --locked > out.txt 2>&1; e=$?; echo "ALL $i ends $e"; [ $e = 0 ] || bad=1; grep -aE "^error|FAILED|never seen|assertion" out.txt | head; k; done
cargo build -p deskweave-ui --bins --profile window --locked 2>&1 | tail -1; ls -l target/window/*.exe; exit $bad

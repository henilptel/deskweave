R=crates/deskweave-ui/src; T=$PWD; bad=0; sw_vers -productVersion; uname -m
cargo clippy -p deskweave-ui --all-targets --locked -- -D warnings > clippy.txt 2>&1; e=$?; echo "CLIPPY ends $e"; [ $e = 0 ] || { bad=1; grep -E "^(error|warning)" -A9 clippy.txt | head -40; exit 1; }
t() { cargo test -p deskweave-ui --profile drawn --locked --bin deskweave-ui an_app_on_a_mac -- --nocapture > out.txt 2>&1; e=$?; pkill -x deskweaved; grep -aE "^error|never seen|assertion|PICTURES DONE|test result: F" -A6 out.txt | head -24; }
for w in before after; do
  export TRY=$T/pics/$w; mkdir -p $TRY; [ $w = before ] && cp before-bar.rs $R/mac_bar.rs && cp before-main.rs $R/main.rs
  python3 picsmac.py $w; t; echo "=== pictures $w ends $e"; grep -qa "PICTURES DONE" out.txt || bad=1; git checkout -q -- $R
done
for i in 1 2 3; do t; echo "TEST $i ends $e"; [ $e = 0 ] || bad=1; done
cp before-bar.rs $R/mac_bar.rs; cp before-main.rs $R/main.rs; t; echo "WITHOUT THE REPAIR ends $e (has to be red)"; grep -qa "the ground of" out.txt || bad=1; git checkout -q -- $R
perl -0pi -e 's/mac_bar::look\(&app\);\n    \}\n    \/\/ Whoever/}\n    \/\/ Whoever/' $R/main.rs; git diff --stat -- $R | tail -1; t; echo "WITHOUT HEARING THE WIDTH ends $e (has to be red)"; grep -qa "the ground of" out.txt || bad=1; git checkout -q -- $R
if [ "$1" = sizes ]; then
  s() { cargo build -p deskweave-ui --bins --profile window --locked --target $1 2>&1 | grep -E "^error|Finished"; echo "SIZE $2 $1 $(stat -f %z target/$1/window/deskweave-ui)"; }
  rustup target add x86_64-apple-darwin; for a in aarch64-apple-darwin x86_64-apple-darwin; do s $a now; done
  cp before-bar.rs $R/mac_bar.rs; cp before-main.rs $R/main.rs; for a in aarch64-apple-darwin x86_64-apple-darwin; do s $a before; done; git checkout -q -- $R
fi
exit $bad

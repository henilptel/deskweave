T=$PWD; pip install -q pillow 2>&1 | tail -1; python -c "import PIL;print('pillow',PIL.__version__)"; powershell -c "[Environment]::OSVersion.Version.ToString()"
R=crates/deskweave-ui/src; cp bar-before.rs $R/windows_bar.rs; cp $R/windows_bar.rs old.rs; bad=0
for w in as-it-is turned; do
  mkdir -p pics/$w; cp grab.py pics/$w/; export TRY=$(cygpath -w $T/pics/$w)
  git checkout -q -- $R/windows_real.rs; cp old.rs $R/windows_bar.rs; python pics2.py $w; touch $R/main.rs
  timeout 1200 cargo test -p deskweave-ui --profile drawn --locked --bin deskweave-ui a_window_on_windows -- --nocapture --test-threads=1 > out.txt 2>&1
  echo "=== $w"; grep -aE "^error|panicked|never seen|assertion|PICTURES DONE|Compiling deskweave-ui" -A4 out.txt | head -20; grep -a "FLAG" out.txt | sort | uniq -c | head -60
  grep -qa "PICTURES DONE" out.txt || bad=1
  taskkill //F //IM deskweaved.exe > /dev/null 2>&1; taskkill //F //IM window.exe > /dev/null 2>&1; rm pics/$w/grab.py
done; exit $bad

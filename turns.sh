R=crates/deskweave-ui/src; T=$PWD; sw_vers -productVersion
b() { touch $R/main.rs; cargo test -p deskweave-ui --profile drawn --locked --bin deskweave-ui --no-run --message-format json 2>/dev/null | python3 -c "
import sys,json
for l in sys.stdin:
    try: m=json.loads(l)
    except ValueError: continue
    if m.get('executable') and m['target']['name']=='deskweave-ui' and m['profile']['test']: e=m['executable']
print(e)"; }
cp "$(b)" $T/test-now; cp before-bar.rs $R/mac_bar.rs; cp before-main.rs $R/main.rs; cp before-real.rs $R/mac_bar_real.rs; cp "$(b)" $T/test-main; git checkout -q -- $R; ls -l test-now test-main; cmp -s test-now test-main && exit 1
cd crates/deskweave-ui; bad=0
for i in 1 2 3 4 5 6 7 8; do for w in main now; do
  s=$(date +%s); $T/test-$w an_app_on_a_mac --nocapture > $T/out.txt 2>&1; e=$?; pkill -x deskweaved
  echo "TURN $i $w ends $e after $(( $(date +%s) - s )) s"
  if [ $e != 0 ]; then bad=1; echo "--- last steps"; grep -av "^note\|^$" $T/out.txt | grep -a -B6 -A4 -m1 "panicked" | cut -c1-300; screencapture -x $T/pics/$i-$w.png; fi
done; done; exit $bad

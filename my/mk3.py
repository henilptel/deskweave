import sys, runpy
sys.argv = ["mk", sys.argv[1]]
runpy.run_path("my/mk.py", run_name="__main__")
p = sys.argv[1]; s = open(p).read()
i = s.index("def lay(*places):"); j = s.index('    wait("screens"', i)
quick = s[i:j].replace("def lay(", "def lay_only(")
a = "    mine(far)\n"; assert s.count(a) == 1
s = s.replace(a, "    moment()\n")
a = "def mine(far):\n"; assert s.count(a) == 1
s = s.replace(a, quick + '''

def moment():
    """Goes over at one height, then the screens change: away, at home, or at home and moved."""
    start_with, place, y, gap = os.environ["START_"], os.environ["PLACE_"], int(os.environ["Y_"]), float(os.environ["GAP_"])
    before, after = {
        "one": (None, [(0, 0, 0, True), (1, 1280, 0, False)]),
        "two": ([(1, 0, 0, False), (0, 1280, 0, True)], [(0, 0, 0, True)]),
        "old": ([(0, 0, 0, True), (1, 1280, 100, False)], [(0, 0, 100, True), (1, 1280, 0, False)]),
        "goes": ([(0, 0, 0, True), (1, 1280, 0, False)], [(0, 0, 0, True)]),
    }[start_with]
    if before:
        change(lambda: lay(*before))
    end = 2560 if start_with in ("two", "goes") else 1280
    go_home()
    mouse.to(end - 60, y)
    time.sleep(0.7)
    mouse.push()
    over = comes(driving, 1.5)
    if place != "a" or not over:
        go_home()
    mouse.rest()
    if place == "c":
        mouse.to(end - 200, y + 100)
    time.sleep(gap)
    known = {w[0] for w in windows()}
    at, away, stage, new, begin = mouse.where(), driving(), 0, "none", time.monotonic()
    since = lambda: f"{time.monotonic() - begin:.1f}"
    said = lines("A", "kvm")
    try:
        lay_only(*after)
        stage = 1
        while time.monotonic() < begin + 4:
            more = [w[0] for w in windows() if w[0] not in known]
            if more and new == "none":
                new = since()
            time.sleep(0.05)
        stage = 2
        start("late", [sys.executable, __file__, "window", "late"], WAYLAND_DISPLAY="wayland-try", GDK_BACKEND="wayland")
        late = time.monotonic() + 4
        while time.monotonic() < late:
            js("1")
            time.sleep(0.1)
        stage = 3
    except (GLib.Error, RuntimeError) as e:
        log("R why", since(), str(e)[:120])
    log(f"R over={int(bool(over))} away={int(away)} stage={stage} at={at[0]:.0f},{at[1]:.0f} until={since()} window={new} said={lines('A', 'kvm') - said}")


def mine(far):
''')
open(p, "w").write(s)

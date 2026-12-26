import subprocess,sys
s=open(sys.argv[1]).read()
def put(a,b):
    global s
    assert s.count(a)==1,(s.count(a),a); s=s.replace(a,b)
put('*["--virtual-monitor", f"{WIDTH}x{HEIGHT}"] * 2,','*["--virtual-monitor", f"{WIDTH}x{HEIGHT}"] * 2, "--virtual-monitor", "1600x800",')
put('''    far = FarMouse(":77")
''','''    far = FarMouse(":77")
    mine(far)
    return
''')
put('''def main():
''','''def lay(*places):
    """places: (index of the monitor by connector, x, y, primary)"""
    to = "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig"
    serial, monitors, *_ = call(*to, "GetCurrentState")
    monitors.sort()
    used = [(x, y, 1.0, 0, first, [(monitors[i][0][0], monitors[i][1][0][0], {})]) for i, x, y, first in places]
    call(*to, "ApplyMonitorsConfig", "(uua(iiduba(ssa{sv}))a{sv})", serial, 1, used, {})
    wait("screens", lambda: js("global.display.get_n_monitors()") == len(places))
    time.sleep(0.5)


def change(act):
    if VERSION >= 51:
        act()
        time.sleep(2)
        return
    try:
        say_yes(act, LINKED)
        time.sleep(1)
    except RuntimeError as e:
        log("no question:", e)


def clicks_at(places):
    """How many of the presses right after the edge was touched reach the shell, which holds a transparent button there."""
    js("""(function(){ let St = imports.gi.St; global.revn = 0; let w = new St.Widget({reactive: true, x: 1240, y: 690, width: 40, height: 60});
        w.connect('button-press-event', () => { global.revn++; return true; }); Main.layoutManager.addTopChrome(w); global.revw = w; return 1; })()""")
    got = {}
    for y in places:
        n = 0
        for _ in range(4):
            go_home()
            mouse.to(980, y)
            time.sleep(0.7)
            before = js("global.revn")
            for _ in range(34):
                mouse.by(10, 0)
                time.sleep(0.004)
            time.sleep(0.1)
            mouse.click()
            time.sleep(0.5)
            n += js("global.revn") == before + 1
        got[y] = f"{n}/4"
    return got


def mine(far):
    import random
    random.seed(7)
    S = {0: (1280, 720), 1: (1280, 720), 2: (1600, 800)}
    LAYOUTS = {
        "single": [(0, 0, 0, True)],
        "right, shifted down": [(0, 0, 0, True), (1, 1280, 100, False)],
        "right, shifted up": [(0, 0, 100, True), (1, 1280, 0, False)],
        "left": [(1, 0, 0, False), (0, 1280, 0, True)],
        "below": [(0, 0, 0, True), (1, 0, 720, False)],
        "above": [(1, 0, 0, False), (0, 0, 720, True)],
        "wider one below": [(0, 0, 0, True), (2, 0, 720, False)],
        "three": [(1, 0, 0, False), (0, 1280, 0, True), (2, 0, 720, False)],
    }
    straight = mouse.to

    def around(x, y):
        """First to the left, then up or down, so that it does not go over on its way."""
        at = mouse.where()
        if "three" in MORE and at[1] > 720 >= y:
            straight(640, at[1])
            straight(640, y)
        elif "three" in MORE and at[1] < 720 <= y:
            straight(640, at[1])
            straight(640, y)
        straight(x, y)
    mouse.to = around

    def home_ok():
        try:
            go_home()
            return True
        except RuntimeError:
            return False

    def out(x, y):
        try:
            mouse.to(x - 60, y)
        except RuntimeError as e:
            log("lost", e, mouse.where())
            return None
        time.sleep(0.6)
        mouse.push()
        crossed = comes(driving, 1.5)
        return crossed and home_ok() if crossed else (mouse.rest(), False)[1]

    def comes_in(rects, height):
        """At a height of its own; is the pointer at the outer edge there?"""
        far.push(20, lambda: not driving("B")) if driving("B") else None
        mouse.to(rects[0][0] + 640, rects[0][1] + 360)
        time.sleep(1.1)
        for _ in range(12):
            far.by(20, 0)
        y = random.uniform(0.02, 0.98)
        far.by(0, round((y - far.where()) * 599))
        want = far.where() * (height - 1)
        entered = lines("A", "kvm: entered route")
        try:
            far.push(-20, lambda: driving("B"))
        except RuntimeError:
            return "no way in"
        if not comes(lambda: lines("A", "kvm: entered route") > entered, 3):
            return "not let in"
        ends = [x + w for x, y0, w, h in rects if y0 <= want < y0 + h]
        there = lambda: (lambda at: at[0] >= max(ends) - 14 and abs(at[1] - want) < 12)(mouse.where())
        good = comes(there, 1.5)
        at = mouse.where()
        for _ in range(15):
            far.by(-20, 0)
        time.sleep(0.2)
        after = mouse.where()
        went = after[0] < at[0] - 100
        try:
            far.push(20, lambda: not driving("B"))
        except RuntimeError:
            return "does not get out"
        return "" if good and went else f"want {max(ends)},{want:.0f} at {at} then {after}"

    if "dead" in MORE:
        dead, below, n = 0, 0, 8
        for i in range(n):
            change(lambda: a_cli("pause", "off")) if a_cli("pause", "on") or True else None
            wait("link", LINKED)
            time.sleep(0.5)
            got = [out(1280, y) for y in (5, 20)]
            dead += got.count(False)
            log('RESULT', i, got)
            below += bool(out(1280, 300))
        log("RESULT dead place:", dead, "of", 2 * n, "dead beside the bar; at 300 px over", below, "of", n)
    if "seam" in MORE:
        change(lambda: lay((0, 0, 0, True), (1, 0, 720, False)))
        got = {y: [out(1280, y) for _ in range(6)] for y in (718, 719, 720, 721, 722)}
        log("RESULT seam", got)
        log("RESULT clicks", clicks_at((715, 719, 720, 724)))
    if "lay" in MORE:
        for name, places in list(LAYOUTS.items())[-1 if "three" in MORE else 0:2 if "quick" in MORE else 99]:
            change(lambda: lay(*places))
            rects = [(x, y, *S[i]) for i, x, y, _ in sorted(places, key=lambda p: not p[3])]
            height = max(y + h for _, y, _, h in rects)
            def safe():
                try:
                    return comes_in(rects, height)
                except RuntimeError as e:
                    return str(e)
            bad = [r for r in (safe() for _ in range(1 if "quick" in MORE else 10)) if r]
            over, tried = 0, []
            for k in range(1 if "quick" in MORE else 10):
                y = round((k + 0.7) * height / 10.5) + 2
                ends = [x + w for x, y0, w, h in rects if y0 <= y < y0 + h]
                good = bool(ends) and out(max(ends), y)
                over += bool(good)
                good or tried.append(y)
            first = rects[0]
            bar = [out(first[0] + first[2], first[1] + y) for y in ((300, 400) if "low" in MORE else (5, 20))] if not any(
                x >= first[0] + first[2] and y0 <= first[1] + 20 < y0 + h for x, y0, w, h in rects) else "no edge there"
            if "later" in MORE:
                time.sleep(20)
            log("RESULT", name, "| in", 10 - len(bad), "of 10", bad[:3], "| out", over, "of 10", tried, "| beside the bar", bar)


def main():
''')
put('''    far = FarMouse(":77")
    mine(far)
''','''    far = FarMouse(":77")
    global a_cli, LINKED
    a_cli, LINKED = a.cli, linked
    mine(far)
''')
s=s.replace("WIDTH, HEIGHT = 1280, 720\n","WIDTH, HEIGHT = 1280, 720\nMORE = os.environ.get('MORE', 'dead lay')\n",1)
open(sys.argv[1],"w").write(s)

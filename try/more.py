# SPDX-License-Identifier: GPL-3.0-only
"""The strip in unusual places: scaled screens, two unequal ones, top bar, dock, full screen, a program that stands still."""
MORE = os.environ.get("MORE", "").split()
WAYS = {"right": (4, 0), "left": (-4, 0), "top": (0, -4), "bottom": (0, 4)}


def at(way):
    """The other computer goes to another edge. GNOME asks again for that."""
    known = [w[:2] for w in windows()]
    a.cli("kvm", "place", idb, way)
    log("asked again:", answer_portal("place-" + way, known))
    pump(1)


def pushing(way):
    dx, dy = WAYS[way]

    def work():
        due = time.monotonic()
        while mouse.pushing:
            mouse.by(dx, dy)
            due = max(due + 0.002, time.monotonic() - 0.002)
            time.sleep(max(0, due - time.monotonic()))
    mouse.pushing = True
    mouse.thread = threading.Thread(target=work, daemon=True)
    mouse.thread.start()


def push_bare(what, way, start, times=5):
    ms = []
    for _ in range(times):
        mouse.to(*start)
        pump(0.6)
        n, t = a.count("kvm: driving"), time.monotonic()
        pushing(way)
        if wait("driving", lambda: a.count("kvm: driving") > n, 3, must=False):
            ms.append((time.monotonic() - t) * 1000)
        mouse.stop()
        go_home(a)
    answer("m1", what + ": the bare pointer crosses", "%d of %d, median %.0f ms, max %.0f" % (
        len(ms), times, statistics.median(ms or [0]), max(ms or [0])))


def push_held(what, way, hold, over, times=5):
    """`hold` takes something; `over` moves along the edge before the push."""
    crossed = hung = broken = 0
    for _ in range(times):
        try:
            hold()
            if over:
                mouse.to(*over)
            n = a.count("kvm: driving")
            pushing(way)
            pump(0.9)
            crossed += a.count("kvm: driving") > n
            mouse.stop()
            mouse.button(False)
            pump(0.5)
            go_home(a)
            pump(0.2)
            hung += hangs("window" if hold is drag_window else "marking")
        except Exception as e:
            broken += 1
            log("BROKEN", what, e)
            mouse.stop()
            mouse.button(False)
            go_home(a)
        clean()
        arrange()
    answer("m2", what + ": held", "crossed %d of %d, hangs %d, broken %d" % (crossed, times, hung, broken))


def win(title, code):
    js("(() => { const w = global.get_window_actors().map(a => a.meta_window).find(w => w.title === '%s'); %s; return 1; })()" % (title, code))
    pump(0.6)


def both(what, way="right", start=(1200, 650), over=None, times=5):
    push_bare(what, way, start, times)
    push_held(what + ", window", way, drag_window, over, times)
    push_held(what + ", marking", way, lambda: fresh(marks), over, times)


def mark_at_edge():
    """The window is at the edge. The click first: a press on marked text would drag it."""
    place("marks", 920, 330)
    x, y, _w, _h = frame("marks")
    mouse.to(x + 200, y + 200)
    mouse.button(True)
    mouse.button(False)
    pump(0.6)
    mouse.to(x + 60, y + 80)
    mouse.do("NotifyPointerButton", "(ib)", (LEFT, True))
    for _i in range(6):
        mouse.by(10, 5)
        pump(0.02)


def click_after(what, way, delays=(0, 5, 20, 100)):
    """Marked text is held at the edge and let go, and then the same place is clicked."""
    got = []
    for ms in delays:
        for _ in range(3):
            mark_at_edge()
            pushing(way)
            pump(0.4)
            mouse.stop()
            mouse.do("NotifyPointerButton", "(ib)", (LEFT, False))
            n = marks.count("raw-press")
            time.sleep(ms / 1000)
            mouse.do("NotifyPointerButton", "(ib)", (LEFT, True))
            mouse.do("NotifyPointerButton", "(ib)", (LEFT, False))
            pump(0.3)
            got.append((ms, marks.count("raw-press") - n))
            clean()
            arrange()
            pump(1.2)
    answer("m3", what + ": a click at the edge so many ms after letting go: presses that the program got",
           " ".join("%d:%d" % g for g in got))


def frozen():
    mark_at_edge()
    log("before the push:", strips_there())
    pushing("right")
    for _i in range(8):
        pump(0.05)
        log("pushing:", strips_there())
    mouse.stop()
    a.p.send_signal(19)
    log("frozen, strips:", strips_there())
    was = mouse.where()
    mouse.do("NotifyPointerButton", "(ib)", (LEFT, False))
    pump(0.1)

    def clicks(where):
        mouse.to(*where)
        n = marks.count("raw-press")
        for _ in range(3):
            mouse.button(True)
            mouse.button(False)
        pump(0.2)
        return marks.count("raw-press") - n
    log("let go, strips:", strips_there())
    edge_, near, far = clicks((1278, 500)), clicks((1272, 500)), clicks((1100, 500))
    a.p.send_signal(18)
    pump(0.5)
    answer("m4", "frozen while the strip is there: of 3 clicks at the last pixel, 8 px inside, far",
           "%s %s %s; after it goes on: %s; it was at %s" % (edge_, near, far, clicks((1278, 500)), was))
    clean()
    arrange()


def panel(way):
    at(way)
    ok = 0
    for _ in range(5):
        mouse.to(640, 300)
        pump(0.6)
        n = a.count("kvm: driving")
        pushing("top")
        wait("driving", lambda: a.count("kvm: driving") > n, 1, must=False)
        mouse.stop()
        go_home(a)
        mouse.to(640, 2)
        mouse.button(True)
        mouse.button(False)
        pump(0.4)
        ok += bool(js("Main.panel.statusArea.dateMenu.menu.isOpen"))
        js("Main.panel.statusArea.dateMenu.menu.close(); 1")
        pump(0.4)
    answer("m5", "edge %s: the clock in the top bar opens by a click at its upper pixels" % way, "%d of 5" % ok)


def strips_there():
    """The windows on the X server now that GNOME does not manage."""
    found = []
    for w in lister.d.screen().root.query_tree().children:
        try:
            g, t = w.get_geometry(), w.get_attributes()
            if t.map_state:
                found.append([g.x, g.y, g.width, g.height, t.override_redirect])
        except Exception as e:
            found.append(repr(e)[:60])
    return found


def hurry(times=10):
    """The hand stops pushing and lets go at once, and then moves away: speeding up as a hand does, or with a jump."""
    def away(delay, jump):
        time.sleep(delay / 1000)
        if jump:
            return mouse.to(700, 500)
        speed = 0.0
        while mouse.where()[0] > 700:
            speed = min(speed + 0.25, 12)  # 2 ms each: 6 px a ms after 0.1 s
            mouse.by(-round(speed), 0)
            time.sleep(0.002)
    for name, hold in ("window", drag_window), ("marking", lambda: fresh(marks)):
        for what, delay, jump in (("speeding up at once", 0, False), ("after 20 ms", 20, False), ("a jump at once", 0, True),
                                  ("a jump after 20 ms", 20, True), ("a jump after 100 ms", 100, True)):
            hung = crossed = repairs = lost = 0
            for _ in range(times):
                hold()
                n, r, g = (a.count(t) for t in ("kvm: driving", "home still holds", "did not take the input again"))
                pushing("right")
                pump(0.7)
                mouse.stop()
                mouse.button(False)
                away(delay, jump)
                pump(0.5)
                crossed += a.count("kvm: driving") > n
                repairs += a.count("home still holds") > r
                lost += a.count("did not take the input again") > g
                go_home(a)
                pump(0.2)
                hung += hangs(name)
                clean()
                arrange()
            answer("m10", "%s, %s" % (name, what), "HANGS %d of %d, crossed %d, repaired %d, repair gave up %d" % (
                hung, times, crossed, repairs, lost))


def behind():
    """A program under XWayland fills the screen behind a window that does not use it."""
    fill = ("(() => { const w = global.get_window_actors().map(a => a.meta_window).find(w => w.title === '%s');"
            " w.move_resize_frame(true, 0, 32, 1280, 688); w.raise(); w.focus(0); return 1; })()")
    for name in ("x11marks", "marks"):
        js(fill % name)
        pump(0.5)
    log("frames", frame("x11marks"), frame("marks"))
    shot("behind")
    bare_ones = crossed = goes_on = 0
    for _ in range(12):
        go_home(a)
        mouse.to(1200, 400)
        pump(0.7)
        n = a.count("kvm: driving")
        pushing("right")
        pump(0.8)
        mouse.stop()
        bare_ones += a.count("kvm: driving") > n
        go_home(a)
        pump(0.2)
        mouse.to(300, 400)
        mouse.button(True)
        mouse.button(False)
        pump(0.5)
        mouse.to(60, 112)
        mouse.button(True)
        for _i in range(6):
            mouse.by(10, 5)
            pump(0.02)
        pump(1.8)
        n, k = a.count("kvm: driving"), marks.count("marked")
        pushing("right")
        pump(0.8)
        mouse.stop()
        crossed += a.count("kvm: driving") > n
        goes_on += marks.count("marked") > k
        mouse.button(False)
        pump(0.6)
        go_home(a)
    answer("m15", "an X11 program behind the window", "the bare pointer crosses %d of 12; marked text after that crosses %d of 12 (marking went on %d)" % (
        bare_ones, crossed, goes_on))


def hidden(kind):
    """An X11 program over the whole screen, with its cursor hidden."""
    env = dict(os.environ, DISPLAY=x11_name)
    app = App("hidden", ["/usr/bin/python3", "-u", HERE + "/hidden.py", kind], env)
    wait("its window", lambda: frame("hidden") == [0, 0, 1280, 720], 10)
    js("(() => { const w = global.get_window_actors().map(a => a.meta_window).find(w => w.title === 'hidden');"
       " w.raise(); w.focus(0); return 1; })()")
    crossed, jumps, after = 0, [], []
    for _ in range(10):
        go_home(a)
        mouse.to(1200, 400)
        pump(0.7)
        n, seen = a.count("kvm: driving"), []
        pushing("right")
        end = time.monotonic() + 0.8
        while time.monotonic() < end:
            seen.append(round(mouse.where()[0]))
            pump(0.004)
        mouse.stop()
        crossed += a.count("kvm: driving") > n
        jumps.append(min(seen[seen.index(max(seen)):]))
        go_home(a)
        pump(0.2)
        was = mouse.where()[0]
        for _i in range(20):
            mouse.by(-10, 0)
            pump(0.01)
        after.append(round(mouse.where()[0] - was))
    answer("m12", kind + ": the bare pointer", "crosses %d of 10; the least x once it was at the edge %s; after coming home "
           "200 to the left moved it by %s" % (crossed, jumps, after))
    crossed, told, after = 0, [], []
    for _ in range(10):
        go_home(a)
        mouse.to(1279, 400)
        pump(2.6)
        n, k = a.count("kvm: driving"), len(app.lines)
        pushing("right")
        pump(0.8)
        mouse.stop()
        crossed += a.count("kvm: driving") > n
        go_home(a)
        told.append(min([1279] + [int(l.split()[1]) for l in app.lines[k:] if l.startswith("motion")]))
        was = mouse.where()[0]
        for _i in range(20):
            mouse.by(-10, 0)
            pump(0.01)
        after.append(round(mouse.where()[0] - was))
    answer("m14", kind + ": the bare pointer after 2.6 s at the edge", "crosses %d of 10; the program was told x %s; after coming home "
           "200 to the left moved it by %s" % (crossed, told, after))
    crossed, moved, gone = 0, [], []
    for _ in range(10):
        go_home(a)
        mouse.to(1100, 400)
        mouse.button(True)
        for _i in range(18):
            mouse.by(10, 0)
            pump(0.01)
        pump(2.6)
        n, k = a.count("kvm: driving"), len(app.lines)
        pushing("right")
        pump(0.8)
        mouse.stop()
        crossed += a.count("kvm: driving") > n
        moved.append(min([1279] + [int(l.split()[1]) for l in app.lines[k:] if l.startswith("motion")]))
        gone.append(round(mouse.where()[0]))
        mouse.button(False)
        pump(0.5)
    answer("m13", kind + ": a button that rested at the edge for 2.6 s", "crossed %d of 10; the program was told x %s; the pointer is at %s" % (
        crossed, moved, gone))
    go_home(a)
    app.p.terminate()
    apps.remove(app)
    wait("its end", lambda: frame("hidden") is None, 10)


def corner(way):
    subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "enable-hot-corners", "true"], check=True)
    if way:
        at(way)
    for what, start, step, steps in (("a flick", (300, 300), (-12, -12), 60), ("a slow push", (60, 60), (-3, -3), 120),
                                     ("along the top", (300, 2), (-12, 0), 40), ("along the left", (2, 300), (0, -12), 40)):
        seen = []
        for _ in range(3):
            overview(False)
            mouse.to(*start)
            pump(0.7)
            n, t0, line = a.count("kvm: driving"), time.monotonic(), []
            for i in range(steps):
                mouse.by(*step)
                time.sleep(0.004)
            for _i in range(60):
                state = (bool(js("Main.overview.visible")), a.count("kvm: driving") - n, len(strips_there()), mouse.where()[:2])
                if not line or line[-1][1:] != state:
                    line.append((round((time.monotonic() - t0) * 1000),) + state)
                pump(0.02)
            log(what, way, line)
            seen.append("%s%s" % ("open" if line[-1][1] else "no", " crossed" if line[-1][2] else ""))
            go_home(a)
        answer("m6", "edge %s, %s: the hot corner opens the overview" % (way, what), ", ".join(seen))
    overview(False)
    subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "enable-hot-corners", "false"], check=True)


a, b = pair(VERSION, True)
idb = a.device("device_id") or a.device("id")
try:
    arrange()
    log("screens:", js("Main.layoutManager.monitors.map(m => [m.x, m.y, m.width, m.height, m.geometry_scale])"))
    x = lister.d.screen()
    log("X screen:", x.width_in_pixels, x.height_in_pixels)
    if "scale" in MORE:
        both("scale %s" % os.environ.get("SCALE"))
        place("x11", 1000, 440)
        push_bare("scale %s, over an X11 window" % os.environ.get("SCALE"), "right", (1200, 550))
        at("bottom")
        both("scale %s, bottom" % os.environ.get("SCALE"), "bottom", (1200, 600))
    if "two" in MORE:
        for what, start in (("upper part of the left screen", (1200, 50)), ("lower part of the left screen", (1200, 650)),
                            ("right screen", (2200, 300))):
            place("x11", 1000, 440)
            both(what, "right", start, (start[0] - 100, start[1]))
            place("x11", 1000, 440)
            push_bare(what + ", over an X11 window", "right", start)
        mouse.to(1200, 300)
        n = a.count("kvm: driving")
        pushing("right")
        pump(0.15)
        mouse.stop()
        answer("m7", "between the screens nothing crosses", "%s, at %s" % (a.count("kvm: driving") == n, mouse.where()[:2]))
        go_home(a)
    if "places" in MORE:
        both("plain")
        click_after("right", "right")
        frozen()
        win("marks", "w.make_fullscreen()")
        push_bare("full screen", "right", (1200, 650))
        win("marks", "w.make_fullscreen()")
        push_held("full screen, marking", "right", lambda: (win("marks", "w.make_fullscreen(); w.raise()"), mark_text(marks)), None)
        win("marks", "w.unmake_fullscreen()")
        arrange()
        at("top")
        push_bare("top", "top", (640, 300))
        push_held("top, marking", "top", lambda: fresh(marks), (500, 100))
        push_held("top, window", "top", drag_window, (800, 100))
        for way in ("top", "right"):
            panel(way)
        for way in ("right", "top", "left"):
            corner(way)
    if "corner" in MORE:
        for way in (None, "left", "top"):
            corner(way)
        both("top")  if False else None
    if "xmarks" in MORE:
        for when in ("early", "late"):
            seen = [one(a, "marking in an X11 program", when) for _ in range(30)]
            answer("m11", "marking in an X11 program, " + when, ", ".join("%s %d" % (k, sum(bool(r[k]) for r in seen)) for k in seen[0]))
    if "behind" in MORE:
        behind()
        arrange()
    if "hidden" in MORE:
        for kind in ("blank", "xfixes"):
            hidden(kind)
    if "hurry" in MORE:
        both("plain", times=1)
        hurry()
    if "frozen" in MORE:
        import faulthandler
        faulthandler.dump_traceback_later(300, exit=True)
        both("plain", times=2)
        frozen()
        click_after("right", "right")
    if "dock" in MORE:
        log("dock:", js("Object.keys(Main.extensionManager._extensions).join()"), js("JSON.stringify(Main.layoutManager.primaryMonitor.width)"))
        shot("dock")
        at("left")
        both("left, with a dock", "left", (300, 400), (200, 400))
        ok = 0
        for _ in range(5):
            n = a.count("kvm: driving")
            mouse.to(300, 690)
            pushing("left")
            wait("driving", lambda: a.count("kvm: driving") > n, 1, must=False)
            mouse.stop()
            go_home(a)
            mouse.to(1, 690)
            mouse.button(True)
            mouse.button(False)
            pump(0.8)
            ok += bool(js("Main.overview.visible"))
            overview(False)
        answer("m8", "a click on the dock at its outer pixels right after coming home", "%d of 5" % ok)
    answer("m9", "the strip was given up; no answer in time", "%d; %d" % (
        a.count("does not say whether a window"), a.count("no answer in time")))
finally:
    for d in (a, b):
        d.p.terminate()
        d.p.wait(10)

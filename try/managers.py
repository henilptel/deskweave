# SPDX-License-Identifier: GPL-3.0-only
"""Files are dragged out of real file managers. Runs inside own.py, after real.py and drags.py."""
import hashlib
import urllib.parse

NAMES = {"a.txt": 10, "big one.bin": 3 << 20, "c%20.dat": 200000, "d \u00fcber #1.txt": 5000, "e.txt": 0}
TIMES = 10


def fill(folder):
    os.makedirs(folder, exist_ok=True)
    for name, size in NAMES.items():
        open(folder + "/" + name, "wb").write(os.urandom(size))


def look(folder, times=True):
    found = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        path = folder + "/" + name
        data = open(path, "rb").read() if os.path.isfile(path) else b"folder"
        found[name] = (len(data), hashlib.sha256(data).hexdigest()) + ((os.stat(path).st_mtime_ns,) if times else ())
    return found


def dragged(folder):
    data = lister.ask(quiet=True)
    if not isinstance(data, bytes):
        return None
    paths = [urllib.parse.unquote(line[7:]) for line in data.decode().splitlines() if line.startswith("file://")]
    return sorted(os.path.basename(p) for p in paths if os.path.dirname(p) == folder)


def press_and_move(spot):
    mouse.to(*spot)
    mouse.button(True)
    for _ in range(6):
        mouse.by(8, 0)
        pump(0.02)


def drop_nothing():
    if lister.ask(quiet=True) is not None:
        hand.escape()
        pump(0.1)
    mouse.button(False)
    pump(0.45)  # no double click


def icons(folder, area, back, step=(50, 40)):
    """Where each file is: what is dragged from there?"""
    x, y, w, h = area
    hits = {}
    for py in range(y, y + h, step[1]):
        for px in range(x, x + w, step[0]):
            press_and_move((px, py))
            pump(0.08)
            names = dragged(folder)
            drop_nothing()
            back()
            if names and len(names) == 1:
                hits.setdefault(names[0], []).append((px, py))
    log("icons", hits)
    return {name: spots[len(spots) // 2] for name, spots in hits.items()}


def picture(name):
    path = "%s/%s.png" % (OUT, name)
    mouse.to(1200, 650)
    pump(0.6)
    call("org.gnome.Shell.Screenshot", "/org/gnome/Shell/Screenshot", "org.gnome.Shell.Screenshot", "Screenshot", "(bbs)", (False, False, path))
    from gi.repository import GdkPixbuf
    return GdkPixbuf.Pixbuf.new_from_file(path)


def differs(a, b, area):
    x, y, w, h = area
    p, q, n, r = a.get_pixels(), b.get_pixels(), a.get_n_channels(), a.get_rowstride()
    return sum(p[i:i + 3] != q[i:i + 3] for row in range(y, min(y + h, 720)) for i in range(row * r + x * n, row * r + min(x + w, 1280) * n, n))


def rounds(a, b, who, folder, spot, names, area, select=None):
    want = sorted(names)
    before, first = look(folder), None
    total, took, odd = {}, [], []
    known = sorted(w[:2] for w in windows())
    if select:
        select()
    clean_picture = picture("%s-%d-before" % (who, len(names)))
    for i in range(TIMES):
        shutil.rmtree(b.dir + "/Downloads", ignore_errors=True)
        has = lambda what: sum(what in line for line in a.lines())
        n, failed = a.count("kvm: driving"), has("given up after")
        press_and_move(spot)
        ready = wait("its list", lambda: dragged(folder) is not None, 1.5, must=False)
        names_now = dragged(folder)
        start = time.monotonic()
        push(*HAND)
        out = wait("driving", lambda: a.count("kvm: driving") > n, 3, must=False)
        took += [(time.monotonic() - start) * 1000] if out else []
        pump(0.15)
        mouse.stop()
        if not out:  # else the icons move
            log("NOT CROSSED", i, lister.ask(quiet=True))
            hand.escape()
            pump(0.1)
        mouse.button(False)
        there = b.dir + "/Downloads"
        whole = {k: v[:2] for k, v in before.items() if k in want}
        came = wait("the files", lambda: look(there, False) == whole, 8, must=False)
        pump(0.2)
        go_home(a)
        pump(0.4)
        seen = {"dragged what was meant": names_now == want, "crossed": out, "at the first attempt": out and has("given up after") == failed,
                "arrived whole": bool(came), "ORIGINALS CHANGED": look(folder) != before,
                "OTHER WINDOWS": sorted(w[:2] for w in windows()) != known, "A LIST IS LEFT": lister.ask("TARGETS", quiet=True) is not None}
        if names_now != want or not came:
            odd.append((i, names_now, sorted(look(there, False))))
        for k, v in seen.items():
            total[k] = total.get(k, 0) + bool(v)
    after = picture("%s-%d-after" % (who, len(names)))
    answer("n1", "%s, %d dragged" % (who, len(names)), "of %d: %s; crossed after median %.0f ms; pixels of the window that differ %d; odd %s" % (
        TIMES, ", ".join("%s %d" % (k, v) for k, v in total.items() if v), statistics.median(took or [0]), differs(clean_picture, after, area), odd[:3]))
    log("windows", windows())


def manager(a, b, who, argv, folder, area=None):
    try:
        fill(folder)
        back = lambda: None
        if argv:
            known = [w[:2] for w in windows()]
            App(who, argv, env)
            new = lambda: [w for w in windows() if w[:2] not in known and w[4] > 200]
            wait("its window", new, 40)
            pump(2)
            # An empty place of a window may move it: it is put back after each look. Its title may change.
            find = ("global.get_window_actors().map(a => a.meta_window)"
                    ".find(w => (w.get_wm_class() || '').toLowerCase().includes(%s))" % json.dumps(who))
            back = lambda: js("(() => { const w = " + find + "; const r = w.get_frame_rect(); if (r.x === 40 && r.y === 100) return 0;"
                              "w.move_resize_frame(true, 40, 100, 660, 460); w.raise(); w.activate(global.get_current_time()); return 1; })()")
            back()
            pump(1.5)
            x, y, w, h = js("(() => { const r = " + find + ".get_frame_rect(); return [r.x, r.y, r.width, r.height]; })()")
            log("window", who, x, y, w, h)
            area = (x + 20, y + 65, w - 40, h - 190)
        picture(who + "-start")
        spots = icons(folder, area, back)
        answer("n0", who + ", icons found", "%s; windows %s" % (sorted(spots), [w[:2] for w in windows()]))
        picture(who + "-probed")
        one, three = ["big one.bin"], ["a.txt", "big one.bin", "d \u00fcber #1.txt"]

        def click(name, ctrl=False):
            mouse.to(*spots[name])
            if ctrl:
                mouse.key("ctrl", 29, True)
            mouse.button(True)
            mouse.button(False)
            if ctrl:
                mouse.key("ctrl", 29, False)
            pump(0.5)

        rounds(a, b, who, folder, spots[one[0]], one, area, lambda: click(one[0]))
        rounds(a, b, who, folder, spots[three[1]], three, area, lambda: (click(three[0]), click(three[1], True), click(three[2], True)))
        # Is it still an ordinary program? The other icon alone, once more.
        rounds(a, b, who + ", another", folder, spots["a.txt"], ["a.txt"], area, lambda: click("a.txt"))
    except Exception as e:
        shot("broken-" + who)
        answer("n1", who, "BROKEN %s: %s" % (type(e).__name__, e))
        log(traceback.format_exc())
        mouse.stop()
        clean()


def managers():
    a, b = pair("own", True)
    ida, idb = b.device("device_id") or b.device("id"), a.device("device_id") or a.device("id")
    try:
        b.cli("allow", ida, "be-controlled", "files")
        linked(a, b)
        a.cli("allow", idb, "control", "drag")
        linked(a, b)
        for title in ("source", "text", "x11", "marks", "x11marks", "many"):
            js("(() => { const w = global.get_window_actors().map(a => a.meta_window).find(w => w.title === %s); if (w) w.minimize(); return 1; })()" % json.dumps(title))
        pump(0.5)
        if "ding" in MORE:
            place("target", 440, 440)
            manager(a, b, "desktop icons", None, os.environ["HOME"] + "/Desktop", (20, 45, 220, 640))
        else:
            place("target", 880, 440)
            for who, argv in (("nautilus", ["nautilus", "--new-window"]), ("thunar", ["thunar"])):
                folder = "/tmp/try/" + who
                fill(folder)
                manager(a, b, who, argv + [folder], folder)
                js("(() => { global.get_window_actors().map(a => a.meta_window).filter(w => w.get_wm_class() && w.get_wm_class().toLowerCase().includes(%s)).forEach(w => w.minimize()); return 1; })()" % json.dumps(who))
                pump(0.5)
    finally:
        names = [l for l in a.lines() + b.lines() if any(n in l for n in NAMES)]
        answer("n2", "lines of the logs with a name of a file", len(names))
        for d in (a, b):
            d.p.terminate()
            d.p.wait(10)


managers()

# SPDX-License-Identifier: GPL-3.0-only
"""What tells at the edge that a button is held, through the portal? And Release far inside."""
import os
exec(compile(open(os.path.dirname(os.path.abspath(__file__)) + "/base.py").read(), "base.py", "exec"), globals())
import shutil

ROUNDS = int(os.environ.get("ROUNDS", "20"))
PARTS = os.environ.get("PARTS", "held race ask").split()


def windows():
    return js("global.get_window_actors().map(a => { const w = a.meta_window, r = w.get_frame_rect();"
              " return [w.title, w.get_wm_class(), r.x, r.y, r.width, r.height]; })")


def answer_portal(name, known, share=True):
    """Waits for a new window and says yes. False: nothing was asked."""
    new = lambda: [w for w in windows() if w[:2] not in known and w[4] > 100]
    if not wait("a question of the portal", new, 8, must=False):
        log("no question:", name)
        return False
    pump(1)
    log("portal:", name, new())
    _t, _c, x, y, w, h = new()[-1]
    if share:
        for dy in ([157] if "Remote" in _t else SWITCH):
            mouse.to(x + w - 80, y + dy)
            shot("portal-" + name)
            mouse.button(True)
            mouse.button(False)
            pump(0.4)
        shot("portal-%s-on" % name)
    mouse.to(*((x + w - 40, y + 24) if share else (x + 40, y + 24)))
    mouse.button(True)
    mouse.button(False)
    pump(1)
    log("windows left:", len(new()))
    return True


class Cap(App):
    """The capture through the portal."""

    def __init__(self, name="cap", ask=True):
        known = [w[:2] for w in windows()]
        env = dict(os.environ, WAYLAND_DISPLAY="wayland-try", DISPLAY=x11_name or "", TOKEN=OUT + "/token")
        self.name, self.lines, self.rest, self.quiet = name, [], b"", ("ei motion",)
        self.p = subprocess.Popen([HERE + "/bins/cap"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=open("%s/%s.err" % (OUT, name), "w"), env=env)
        os.set_blocking(self.p.stdout.fileno(), False)
        apps.append(self)
        self.asked = answer_portal(name, known) if ask else None
        wait("the capture", lambda: self.has("ready"), 20)

    def read(self):
        data = self.p.stdout.read()
        if not data:
            return
        *lines, self.rest = (self.rest + data).split(b"\n")
        for line in lines:
            line = line.decode()
            self.lines.append(line)
            if not any(q in line for q in self.quiet):
                log("    cap: " + line)

    def has(self, text, since=0):
        return [l.split(" ", 1)[1] for l in self.lines[since:] if text in l]

    def tell(self, line):
        self.p.stdin.write((line + "\n").encode())
        self.p.stdin.flush()

    @property
    def active(self):
        for l in reversed(self.lines):
            if " activated " in l:
                return True
            if " released" in l or " deactivated " in l:
                return False
        return False

    def release(self, inside=1):
        n = len(self.lines)
        self.tell("release %s" % inside)
        wait("released", lambda: self.has("released", n), 3)

    def push(self, must=True, step=20, limit=100):
        n = len(self.lines)
        for _ in range(limit):
            mouse.by(step, 0)
            pump(0.008)
            if self.has("activated", n):
                return True
        if must:
            raise RuntimeError("no Activated at the edge")
        return False


def tidy():
    mouse.stop()
    edge.tell("mode none")
    edge.tell("auto off")
    edge.tell("unprobe")
    pump(0.03)
    if edge.active:
        edge.release(200)
    if mouse.where()[2] & 256:
        mouse.button(False)
    hand.escape()
    pump(0.12)


def drag_titlebar(title):
    x, y, w, _h = frame(title)
    mouse.to(x + w // 2 - 60, y + 16)
    before = frame(title)
    mouse.button(True)
    for _ in range(8):
        mouse.by(10, 5)
        pump(0.02)
    wait("the window to move", lambda: frame(title)[:2] != before[:2], 2)


def mark_text(name):
    name = getattr(name, "name", name)
    x, y, _w, _h = frame(name)
    mouse.to(x + 200, y + 200)
    mouse.button(True)
    mouse.button(False)
    pump(0.45)
    mouse.to(x + 60, y + 80)
    mouse.button(True)
    for _ in range(6):
        mouse.by(10, 5)
        pump(0.02)


def scroll_bar(name):
    name = getattr(name, "name", name)
    x, y, w, _h = frame(name)
    mouse.to(x + w - 7, y + 62)
    mouse.button(True)
    for _ in range(6):
        mouse.by(0, 5)
        pump(0.02)


def press_desktop():
    mouse.to(1200, 700)
    mouse.button(True)


def bare(y=650):
    return lambda: mouse.to(1200, y)


def menu():
    """The menu of a program is open, with no button held."""
    x, y, _w, _h = frame("marks")
    mouse.to(x + 200, y + 200)
    for down in (True, False):
        mouse.do("NotifyPointerButton", "(ib)", (0x111, down))
        pump(0.05)
    pump(0.4)
    shot("menu")


def overview(on):
    call("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Set", "(ssv)",
         ("org.gnome.Shell", "OverviewActive", GLib.Variant("b", on)))
    pump(0.6)


def shell_menu():
    js("Main.panel.statusArea.dateMenu.menu.open(); 1")
    pump(0.4)
    mouse.to(1200, 650)


NOT_HELD = {
    "nothing, over the desktop": bare(),
    "nothing, over a Wayland window": lambda: (place("target", 1000, 380), mouse.to(1200, 520)),
    "nothing, over an X11 window": lambda: (place("x11", 1000, 380), mouse.to(1200, 520)),
    "nothing, a menu of a Wayland program is open": menu,
    "nothing, the overview is open": lambda: (overview(True), mouse.to(1200, 650)),
    "nothing, a menu of GNOME is open": shell_menu,
}
HELD = {
    "window": lambda: drag_titlebar("target"),
    "text": lambda: start_drag(text, lambda r: r != "timeout"),
    "file": lambda: start_drag(source),
    "marking": lambda: mark_text("marks"),
    "scroll bar": lambda: scroll_bar("marks"),
    "X11: window": lambda: (up("x11marks"), drag_titlebar("x11marks")),
    "X11: file": lambda: start_drag(x11),
    "X11: marking": lambda: (up("x11marks"), mark_text("x11marks")),
}


def up(title):
    js("(() => { global.get_window_actors().map(a => a.meta_window).find(w => w.title === '%s').raise(); return 1; })()" % title)
    pump(0.1)


def arrange():
    js("(() => { const f = (t, x, y) => { const w = global.get_window_actors().map(a => a.meta_window)"
       ".find(w => w.title === t); if (!w) return; if (w.maximized_vertically || w.maximized_horizontally) { try {"
       " w.unmaximize(3); } catch (e) { w.unmaximize(); } } w.move_resize_frame(true, x, y, 360, 260); w.raise(); };"
       "f('source', 60, 60); f('x11marks', 60, 60); f('text', 440, 20); f('marks', 440, 330); f('x11', 60, 420);"
       "f('source', 60, 60); f('target', 820, 40); return 1; })()")
    pump(0.15)


def alive(kind):
    """The input was given back with the button held. Does it go on at home as if nothing had happened?"""
    if "window" in kind:
        name = "x11marks" if "X11" in kind else "target"
        at = frame(name)
        mouse.to(900, 400)
        pump(0.05)
        moved = frame(name)[:2] != at[:2]
        mouse.button(False)
        at = frame(name)
        mouse.to(700, 300)
        pump(0.05)
        return moved and frame(name)[:2] == at[:2]
    if "marking" in kind or "scroll" in kind:
        app = x11marks if "X11" in kind else marks
        n = app.count("marked" if "marking" in kind else "scrolled")
        x, y, w, _h = frame(app.name)
        mouse.to(x + 150, y + 180)
        mouse.to(x + 120, y + 120)
        pump(0.05)
        went = app.count("marked" if "marking" in kind else "scrolled") > n
        mouse.button(False)
        n = len(app.lines)
        mouse.to(x + 150, y + 180)
        return went and len(app.lines) == n
    n = target.count("DROP")
    mouse.to(*middle("target"))
    pump(0.05)
    mouse.button(False)
    return wait("drop", lambda: target.count("DROP") > n, 2, must=False)


def number(line, at):
    return float(line.split()[at])


def median(v):
    return "%.1f (max %.1f)" % (statistics.median(v), max(v)) if v else "-"


def held(kind, how, pushing, mode="ask probe"):
    """At the edge: what the libei events, today's question to XWayland and the probe say."""
    seen = dict.fromkeys(("reached", "ei: a button", "asked: held", "asked: no answer", "probe: entered while captured",
                          "probe: entered after Release", "probe: X says held", "goes on at home"), 0)
    ask_ms, in_ms, after_ms, extra = [], [], [], {}
    for _ in range(ROUNDS):
        arrange()
        try:
            how()
        except Exception as e:
            log("BROKEN start of", kind, e)
            shot("broken-start-" + kind.replace(" ", "-").replace(":", ""))
            tidy()
            continue
        edge.tell("mode " + mode)
        pump(0.02)
        n = len(edge.lines)
        if pushing:
            mouse.keep_pushing()
            ok = wait("activated", lambda: edge.has("activated", n), 3, must=False)
        else:
            ok = edge.push(must=False)
        if not ok:
            log("BROKEN not at the edge:", kind, mouse.where())
            shot("broken-edge-" + kind.replace(" ", "-").replace(":", ""))
            if "overview" in kind:
                overview(False)
            tidy()
            continue
        seen["reached"] += 1
        pump(0.12)
        first = edge.has("probe enter", n)
        seen["probe: X says held"] += bool(edge.has("probe held", n))
        moved = mouse.where()[0] < W - 3
        if moved:
            extra["THE POINTER MOVED"] = extra.get("THE POINTER MOVED", 0) + 1
        m = len(edge.lines)
        seen["ei: a button"] += bool(edge.has("ei button", n))
        for l in edge.has("ei ", n):
            if "motion" not in l:
                w = " ".join(l.split()[:3])
                extra[w] = extra.get(w, 0) + 1
        for l in edge.has("ask ", n):
            if "Ok" in l:
                seen["asked: held"] += "true" in l
                ask_ms.append(number(l, -1))
            else:
                seen["asked: no answer"] += 1
        if first:
            seen["probe: entered while captured"] += 1
            in_ms.append(number(first[0], 2))
        else:
            edge.release()
            t = time.monotonic() * 1000
            pump(0.12)
            later = edge.has("probe enter", m)
            if later:
                seen["probe: entered after Release"] += 1
                at = [float(l.split()[0]) for l in edge.lines[m:] if "probe enter" in l][0]
                rel = [float(l.split()[0]) for l in edge.lines[m:] if " released" in l][0]
                after_ms.append(at - rel)
        mouse.stop()
        edge.tell("mode none")
        edge.tell("unprobe")
        pump(0.05)
        if edge.active:
            edge.release()
            pump(0.02)
        if kind in HELD:
            ok = alive(kind)
            seen["goes on at home"] += ok
            if not ok:
                shot("not-alive-" + kind.replace(" ", "-").replace(":", ""))
        if "overview" in kind:
            overview(False)
        if "menu of GNOME" in kind:
            js("Main.panel.statusArea.dateMenu.menu.close(); 1")
        tidy()
    answer("H", kind + (", hand pushes on" if pushing else ", hand rests"),
           ", ".join("%s %d" % kv for kv in seen.items() if kv[1]) +
           " | ms: asked %s, probe captured %s, after Release %s | events %s" % (
               median(ask_ms), median(in_ms), median(after_ms), extra))


def race(inside, px, escape=True):
    ended, to_capture, crossed, let_go, reply, back, dropped = [], 0, 0, 0, [], 0, 0
    for _ in range(ROUNDS):
        arrange()
        try:
            start_drag(source)
        except Exception as e:
            log("BROKEN drag", e)
            tidy()
            continue
        n = len(edge.lines)
        cancels = source.count("drag-cancel")
        mouse.keep_pushing(px)
        if not wait("activated", lambda: edge.has("activated", n), 3, must=False):
            tidy()
            continue
        pump(0.1)
        m = len(edge.lines)
        edge.tell("release %s" % inside)
        wait("released", lambda: edge.has("released", m), 3)
        reply.append(number(edge.has("released", m)[0], -1))
        if escape:
            ms = escape_and_wait(0.3)
        else:
            pump(0.3)
            ms = None
        if ms is not None:
            ended.append(ms)
        to_capture += bool(edge.has("ei key 1 ", m))
        again = wait("activated again", lambda: edge.has("activated", m), 1, must=False)
        crossed += again
        if again:
            t = [float(l.split()[0]) for l in edge.lines[m:] if " activated" in l][0]
            r = [float(l.split()[0]) for l in edge.lines[m:] if " released" in l][0]
            back += t - r
        k = len(edge.lines)
        mouse.stop()
        d = target.count("DROP")
        mouse.button(False)
        let_go += wait("release", lambda: edge.has("ei button", k), 0.5, must=False)
        dropped += source.count("drag-cancel") == cancels
        tidy()
    total = len(reply)
    answer("R", "Release %s inside, %s px every 2 ms%s" % (inside, px, "" if escape else ", no Escape"),
           "of %d: drag ended %d (ms %s), Escape came to the capture %d, at the edge again %d (after %.1f ms), "
           "the release came %d, source not cancelled %d | Release took ms %s" % (
               total, len(ended), median(ended), to_capture, crossed, back / max(crossed, 1), let_go, dropped, median(reply)))


def still(app, what):
    """Does the program go on marking or scrolling with no button held?"""
    n = app.count(what)
    x, y, _w, _h = frame(app.name)
    for dx, dy in ((100, 90), (200, 200), (90, 120)):
        mouse.to(x + dx, y + dy)
    pump(0.1)
    return app.count(what) > n


def screens(two):
    """Turns the second screen on or off."""
    dc = ("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig")
    serial, monitors, _logical, _props = call(*dc, "GetCurrentState")
    logical = []
    for i, m in enumerate(monitors[:2 if two else 1]):
        mode = next(x[0] for x in m[1] if x[6].get("is-current") or x[6].get("is-preferred") or True)
        logical.append((i * W, 0, 1.0, 0, i == 0, [(m[0][0], mode, {})]))
    call(*dc, "ApplyMonitorsConfig", "(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, logical, {}))
    pump(1)


def works(what):
    """Does the edge take the input, with motion and buttons, and give it back?"""
    mouse.to(1000, 650)
    try:
        ok = edge.push(must=False, step=40)
        n = len(edge.lines)
        mouse.by(5, 0)
        mouse.button(True)
        mouse.button(False)
        pump(0.1)
        got = "motion %s, buttons %d" % (bool(edge.has("ei motion", n)), len(edge.has("ei button", n)))
        at = mouse.where()[:2]
        if edge.active:
            edge.release()
        pump(0.1)
        free = mouse.where()[:2]
        mouse.by(-300, 0)
        pump(0.1)
        answer("W", what, "taken %s, %s, at %s, given back %s" % (ok, got, at, mouse.where()[0] < free[0] - 200))
    except Exception as e:
        answer("W", what, "FAILED %s, cap ended: %s, %s" % (e, edge.p.poll(), edge.lines[-3:]))


def home_after(what, do):
    """While the input is captured, something dies. Does the pointer come home?"""
    mouse.to(1000, 650)
    if not edge.push(must=False, step=40):
        answer("W", what, "BROKEN not taken")
        return
    n = len(edge.lines)
    start = time.monotonic()
    do()
    home = None
    while time.monotonic() < start + 6:
        before = mouse.where()[0]
        mouse.by(-20, 0)
        pump(0.02)
        if mouse.where()[0] < before - 5:
            home = (time.monotonic() - start) * 1000
            break
    answer("W", what, "home after %s ms; told: %s; the program: %s" % (
        home and round(home), [l.split(" ", 1)[1][:70] for l in edge.lines[n:] if "ei motion" not in l][:6], edge.p.poll()))


def again(share=True):
    global edge
    if edge in apps:
        apps.remove(edge)
    if edge.p.poll() is None:
        edge.p.terminate()
        edge.p.wait(5)
    pump(0.5)
    edge = Cap("cap-again-%d" % len(answers))


def wrong():
    works("at the start, two screens")
    edge.tell("barriers")
    pump(0.5)
    works("the edges set again on the same session")
    n = len(edge.lines)
    edge.tell("reconnect")
    pump(0.5)
    works("  connected to the input again")
    n = len(edge.lines)
    screens(False)
    answer("W", "the second screen goes: told", [l.split(" ", 1)[1][:70] for l in edge.lines[n:]])
    works("  then, with nothing done")
    edge.tell("barriers")
    pump(0.5)
    works("  the edges set again on the same session")
    n = len(edge.lines)
    screens(True)
    answer("W", "the second screen comes: told", [l.split(" ", 1)[1][:70] for l in edge.lines[n:]])
    edge.tell("barriers")
    pump(0.5)
    works("  the edges set again on the same session")
    edge.tell("disable")
    pump(0.3)
    edge.tell("enable")
    pump(0.3)
    works("Disable and Enable")
    again()
    home_after("our program is killed while captured", lambda: edge.p.kill())
    again()
    home_after("our program stands still while captured", lambda: edge.p.send_signal(19))
    edge.p.send_signal(18)
    again()
    home_after("the portal is killed while captured", lambda: subprocess.run(["pkill", "-9", "-f", "libexec/xdg-desktop-portal$"]))
    subprocess.run(["pkill", "-9", "-f", "xdg-desktop-portal-gnome"])
    pump(1)
    again()
    home_after("the portal's GNOME part is killed while captured", lambda: subprocess.run(["pkill", "-9", "-f", "xdg-desktop-portal-gnome"]))
    again()
    log("shield:", js("String(!!Main.screenShield) + ' ' + Main.sessionMode.currentMode"))
    home_after("a screen goes while captured", lambda: screens(False))
    if False: home_after("the screen is locked while captured", lambda: js("Main.screenShield ? (Main.screenShield.lock(false), 1) : 0"))
    shot("locked")
    known = [w[:2] for w in windows()]


# --- go

SWITCH = [int(v) for v in os.environ.get("SWITCH", "123").split()]
try:
    wait("GNOME Shell", lambda: shell.poll() is not None or owned("org.gnome.Shell") and
         owned("org.gnome.Mutter.InputCapture") and owned("org.gnome.Mutter.RemoteDesktop"), 60)
    if shell.poll() is not None:
        raise RuntimeError("GNOME Shell ended: %s" % shell.returncode)
    pump(3)
    answer("V", "GNOME Shell", call("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Get",
                                   "(ss)", ("org.gnome.Shell", "ShellVersion"))[0])
    if int(answers[-1].split()[-1].split(".")[0]) >= 51 and os.environ.get("VERSIONS") not in ("before", "strip"):
        SWITCH = [152]  # "Remember this selection" stands above it
    for key in ("enable-hot-corners", "enable-animations"):
        subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", key, "false"], check=True)
    overview(False)
    if os.environ.get("SCALE") or "two" in os.environ.get("MORE", ""):
        dc = ("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig")
        serial, monitors, _l, props = call(*dc, "GetCurrentState")
        want = float(os.environ.get("SCALE") or 1)
        logical = []
        for i, m in enumerate(monitors):
            mode = m[1][0]
            scale = min(mode[5], key=lambda s: abs(s - want))
            log("monitor", m[0], mode[:4], "scales", mode[5], "->", scale)
            logical.append(((0, 1280)[i], (0, 100)[i], scale, 0, i == 0, [(m[0][0], mode[0], {})]))
        try:
            call(*dc, "ApplyMonitorsConfig", "(uua(iiduba(ssa{sv}))a{sv})", (serial, 1, logical, {}))
        except GLib.Error as e:
            answer("m0", "the screens", "NOT ACCEPTED %s" % e.message)
        pump(2)
    env = dict(os.environ, WAYLAND_DISPLAY="wayland-try", GDK_BACKEND="wayland", GSK_RENDERER="cairo")
    x11_name = js("imports.gi.GLib.getenv('DISPLAY')")
    os.environ["XAUTHORITY"] = js("imports.gi.GLib.getenv('XAUTHORITY')") or ""
    subprocess.run(["dbus-update-activation-environment", "WAYLAND_DISPLAY=wayland-try", "DISPLAY=" + x11_name,
                    "XAUTHORITY=" + os.environ["XAUTHORITY"], "XDG_CURRENT_DESKTOP=GNOME", "XDG_SESSION_TYPE=wayland"],
                   check=True)
    lister = List(x11_name)
    xenv = dict(env, GDK_BACKEND="x11", DISPLAY=x11_name, XAUTHORITY=os.environ["XAUTHORITY"])
    A = lambda name, e=env: App(name, ["/usr/bin/python3", HERE + "/app.py", name, FILE], e)
    source, target, text, x11, marks, x11marks = A("source"), A("target"), A("text"), A("x11", xenv), A("marks"), A("x11marks", xenv)
    wait("the windows", lambda: all(frame(app.name) for app in apps), 40)
    pump(1)
    mouse = Mouse()
    second = Mouse()
    hand = Ei(second.do("ConnectToEIS", "(a{sv})", ({},), fds=True), sender=True)
    eis.append(hand)
    wait("a keyboard to send Escape with", lambda: hand.keyboard and hand.pointer)
    arrange()
    if "more" in PARTS:
        NO_X, VERSION = False, os.environ.get("VERSIONS", "strip").split()[0]
        exec(compile(open(HERE + "/real.py").read(), "real.py", "exec"), globals())
        edge = type("NoEdge", (), {"active": False})()
        exec(compile(open(HERE + "/more.py").read(), "more.py", "exec"), globals())
        raise SystemExit
    if "asks" in PARTS:
        NO_X = False
        exec(compile(open(HERE + "/real.py").read(), "real.py", "exec"), globals())
        edge = type("NoEdge", (), {"active": False})()
        exec(compile(open(HERE + "/asks.py").read(), "asks.py", "exec"), globals())
        raise SystemExit
    if "real" in PARTS:
        NO_X = False
        exec(compile(open(HERE + "/real.py").read(), "real.py", "exec"), globals())
        edge = type("NoEdge", (), {"active": False})()
        for version in os.environ.get("VERSIONS", "before own").split():
            measure(version, True, ROUNDS)
        raise SystemExit
    edge = Cap()
    shot("start")
    if "held" in PARTS:
        for kind, how in list(NOT_HELD.items()) + list(HELD.items()):
            for pushing in (False, True):
                scene(kind + (", pushing" if pushing else ""))
                held(kind, how, pushing)
    if "race" in PARTS:
        for inside, px in ((1, 4), (50, 4), (200, 4), (200, 30)):
            scene("race %s %s" % (inside, px))
            race(inside, px)
        race(200, 4, False)
    if "wrong" in PARTS:
        wrong()
    if "ask" in PARTS:
        # Started again: is the question asked again?
        for i in range(3):
            edge.tell("quit")
            wait("the end", lambda: edge.p.poll() is not None, 5)
            apps.remove(edge)
            edge = Cap("cap%d" % (i + 2))
            answer("P", "started again, asked the user again", "%s; %s" % (edge.asked, edge.has("version") + edge.has("token") + edge.has("started")))
except SystemExit:
    pass
except Exception:
    traceback.print_exc()
    shot("broken")
    answers.append("BROKEN before the end")
finally:
    log("")
    print("\n".join(["", "SUMMARY"] + answers), flush=True)
    open(OUT + "/summary.txt", "w").write("\n".join(answers) + "\n")
    for app in apps:
        app.p.terminate()
    shell.terminate()
    try:
        shell.wait(10)
    except subprocess.TimeoutExpired:
        shell.kill()
    print("--- end of shell.log")
    print("".join(open(OUT + "/shell.log", errors="replace").readlines()[-25:]))
sys.exit(any(a.startswith("BROKEN") for a in answers))

# SPDX-License-Identifier: GPL-3.0-only
"""How often the desktop asks, and every way home. Runs inside own.py, after real.py, for each version."""
SEES = r"""
import sys
from Xlib import X, display
d = display.Display(); s = d.screen()
w = s.root.create_window(0, 0, s.width_in_pixels, s.height_in_pixels, 0, s.root_depth, X.InputOutput, X.CopyFromParent,
                         override_redirect=1, event_mask=X.ButtonPressMask | X.KeyPressMask | X.KeyReleaseMask)
w.map(); w.set_input_focus(X.RevertToParent, X.CurrentTime); d.flush()
while True:
    e = d.next_event()
    if e.type in (X.ButtonPress, X.KeyPress, X.KeyRelease):
        print({X.ButtonPress: "button", X.KeyPress: "key", X.KeyRelease: "keyup"}[e.type], e.detail, flush=True)
"""


def dialogs(a, do, limit=5, known=None):
    """Does it, and says yes as often as the desktop asks."""
    known, n = [w[:2] for w in windows()] if known is None else known, 0
    do()
    end = time.monotonic() + limit
    while time.monotonic() < end:
        new = [w for w in windows() if w[:2] not in known and w[4] > 100]
        if new:
            n += 1
            answer_portal("again-%d" % n, known)
            wait("the dialog to go", lambda: not [w for w in windows() if w[:2] not in known and w[4] > 100], 5, must=False)
            end = time.monotonic() + limit
        pump(0.1)
    return n


def state(a):
    text = " ".join(a.cli("kvm").split())
    return text[:230]


def crosses(a):
    try:
        return bare(a, 2).split(",")[0]
    except Exception as e:
        return "BROKEN %s" % e


def scene2(version, a, what, do):
    try:
        n = dialogs(a, do)
        answer("q1", "%s | %s" % (version, what), "asked %d times; then the bare pointer crosses %s" % (n, crosses(a)))
    except Exception as e:
        answer("q1", "%s | %s" % (version, what), "BROKEN %s" % e)
    log("   status:", state(a))


def allow(a, idb):
    p = subprocess.Popen([a.bin + "deskweave", "allow", idb, "control"], env=a.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p.wait(30)


def home_when(version, a, what, do, restart=None):
    """The other computer is driven. After how long is the pointer home?"""
    mouse.to(1200, 650)
    pump(0.6)
    n = a.count("kvm: driving")
    mouse.keep_pushing()
    ok = wait("driving", lambda: a.count("kvm: driving") > n, 3, must=False)
    mouse.stop()
    if not ok:
        return answer("q2", "%s | %s" % (version, what), "BROKEN it does not cross; %s" % state(a))
    pump(0.2)
    start, home = time.monotonic(), None
    asked, known = 0, [w[:2] for w in windows()]
    do()
    while time.monotonic() < start + 6:
        before = mouse.where()[0]
        mouse.by(-20, 0)
        pump(0.02)
        if mouse.where()[0] < before - 5:
            home = round((time.monotonic() - start) * 1000)
            break
    pump(1)
    told = a.count("kvm: driving") == a.count("the pointer is back")
    text = "home after %s ms; Weave knows it: %s" % (home, told)
    if restart:
        asked = dialogs(a, restart, known=known)
        text += "; started again: asked %d times" % asked
    answer("q2", "%s | %s" % (version, what), text + "; then crosses " + crosses(a))
    log("   status:", state(a))


def kill(what, signal="-9"):
    return lambda: subprocess.run(["pkill", signal, "-f", what])


def keys_home():
    for down in (True, False, True, False):
        mouse.do("NotifyKeyboardKeycode", "(ub)", (100, down))
        pump(0.03)


def inhibit(on):
    js("(() => { const c = global.backend.get_remote_access_controller(); c.%s_remote_access(); return 1; })()" % ("inhibit" if on else "uninhibit"))


def locked():
    global mouse
    inhibit(True)
    pump(1)
    inhibit(False)
    pump(0.5)
    mouse = Mouse()


def asks(version):
    a, b = pair(version, True)
    idb = a.device("device_id") or a.device("id")
    try:
        answer("q0", version + ": a bare push crosses", bare(a, 5))
        sees = App("sees", ["/usr/bin/python3", "-u", "-c", SEES], dict(os.environ, DISPLAY=":77"))
        pump(1)
        n = a.count("kvm: driving")
        mouse.to(1200, 650)
        pump(0.6)
        mouse.keep_pushing()
        wait("driving", lambda: a.count("kvm: driving") > n, 3)
        mouse.stop()
        pump(0.3)
        k = len(sees.lines)
        for what, sig, args in (("NotifyPointerAxisDiscrete", "(ui)", (0, 1)), ("NotifyPointerAxisDiscrete", "(ui)", (0, -1)),
                                ("NotifyPointerAxisDiscrete", "(ui)", (1, 1)), ("NotifyPointerAxis", "(ddu)", (0.0, 30.0, 0)),
                                ("NotifyPointerAxis", "(ddu)", (0.0, -30.0, 0)), ("NotifyPointerAxis", "(ddu)", (0.0, 0.0, 1))):
            try:
                mouse.do(what, sig, args)
            except Exception as e:
                log("no", what, e)
            pump(0.15)
            sees.lines.append("-")
        for code in (30, 42):
            for down in (True, False):
                mouse.do("NotifyKeyboardKeycode", "(ub)", (code, down))
                pump(0.05)
        mouse.button(True)
        mouse.button(False)
        pump(0.3)
        answer("q3", version + ": wheel down, up, right; pad down, up, stop; a, shift, click", " ".join(sees.lines[k:]))
        go_home(a)
        sees.p.terminate()
        apps.remove(sees)

        scene2(version, a, "the other computer goes to the left", lambda: a.cli("kvm", "place", idb, "left"))
        scene2(version, a, "and back to the right", lambda: a.cli("kvm", "place", idb, "right"))
        scene2(version, a, "the second screen goes", lambda: screens(False))
        scene2(version, a, "the second screen comes", lambda: screens(True))
        scene2(version, a, "nothing happens", lambda: None)
        home_when(version, a, "Ctrl twice", keys_home)
        home_when(version, a, "GNOME's part of the portal is killed", kill("xdg-desktop-portal-gnome"), lambda: allow(a, idb))
        scene2(version, a, "locked and unlocked", locked)
        scene2(version, a, "  allowed again", lambda: allow(a, idb))
        home_when(version, a, "locked", lambda: (inhibit(True), pump(0.3), inhibit(False), globals().update(mouse=Mouse())), lambda: allow(a, idb))
        mouse.to(1200, 650)
        rest(a, version, "at the end")
        home_when(version, a, "the portal stands still, then Ctrl twice", lambda: (kill("libexec/xdg-desktop-portal$", "-STOP")(), pump(0.1), keys_home()))
        kill("libexec/xdg-desktop-portal$", "-CONT")()
        scene2(version, a, "  allowed again", lambda: allow(a, idb))
        home_when(version, a, "the portal is killed", kill("libexec/xdg-desktop-portal$"), lambda: allow(a, idb))
        home_when(version, a, "a screen goes", lambda: screens(False), lambda: None)
        scene2(version, a, "the screen comes back", lambda: screens(True))
        home_when(version, a, "Weave is killed", lambda: a.p.kill())
    except Exception as e:
        traceback.print_exc()
        answers.append("BROKEN asks %s: %s" % (version, e))
        shot("broken-asks")
    finally:
        for line in [l for l in a.lines() if "kvm" in l and "the pointer is at" not in l][-150:]:
            log("  A:", line[:200])
        for d in (a, b):
            d.p.terminate()
            d.p.wait(10)
        pump(1)


MORE = os.environ.get("MORE", "").split()


def emergency():
    for code, down in ((125, True), (42, True), (1, True), (1, False), (42, False), (125, False)):
        mouse.do("NotifyKeyboardKeycode", "(ub)", (code, down))
        pump(0.03)


def comes_home(limit=5):
    """After how many ms the pointer is home. None: not in time."""
    start = time.monotonic()
    while time.monotonic() < start + limit:
        before = mouse.where()[0]
        mouse.by(-20, 0)
        pump(0.02)
        if mouse.where()[0] < before - 5:
            return round((time.monotonic() - start) * 1000)
    return None


def pushes(a, way, x, y):
    """Crosses at this edge, with the shortcut home, twice."""
    from_here, n = {"left": (-4, 0), "top": (0, -4)}[way], 0
    for _ in range(2):
        mouse.to(x, y)
        pump(0.6)
        k, end = a.count("kvm: driving"), time.monotonic() + 3
        while time.monotonic() < end and a.count("kvm: driving") == k:
            mouse.by(*from_here)
            pump(0.004)
        n += a.count("kvm: driving") > k
        go_home(a)
        pump(0.3)
    return "%d of 2, home again at %s" % (n, mouse.where()[:2])


def stuck(version):
    a, b = pair(version, True)
    idb = a.device("device_id") or a.device("id")
    try:
        answer("q6", version + ": a bare push crosses", bare(a, 3))
        home_when(version, a, "Super+Shift+Escape", emergency, lambda: None)
        home_when(version, a, "Super+Shift+Escape once more", emergency, lambda: None)
        for way, x, y in (("left", 100, 400), ("top", 640, 100)):
            n = dialogs(a, lambda: a.cli("kvm", "place", idb, way))
            answer("q6", "%s | the other computer is at the %s" % (version, way), "asked %d times; crosses %s" % (n, pushes(a, way, x, y)))
        n = dialogs(a, lambda: a.cli("kvm", "place", idb, "right"))
        answer("q6", "%s | and to the right" % version, "asked %d times; crosses %s" % (n, crosses(a)))
        for turn in range(5):
            last = "the part is killed" if turn == 4 else "Super+Shift+Escape"
            mouse.to(1200, 650)
            pump(0.6)
            n = a.count("kvm: driving")
            mouse.keep_pushing()
            ok = wait("driving", lambda: a.count("kvm: driving") > n, 3, must=False)
            mouse.stop()
            pump(0.2)
            kill("xdg-desktop-portal-gnome", "-STOP")()
            pump(0.1)
            keys_home()
            first = comes_home()
            shot("stuck-%d" % turn)
            log("   status:", state(a))
            log("   pop-ups:", js("Main.messageTray.getSources().flatMap(s => s.notifications.map(n => n.title + ' | ' + n.body))"))
            then = None
            if first is None:
                (kill("xdg-desktop-portal-gnome") if "killed" in last else emergency)()
                then = comes_home()
            answer("q6", "%s | GNOME's part stands still, then Ctrl twice (crossed: %s)" % (version, ok),
                   "home after %s ms; if not, %s: after %s ms" % (first, last, then))
            kill("xdg-desktop-portal-gnome")()
            pump(1)
            n = dialogs(a, lambda: allow(a, idb))
            answer("q6", "%s |   allowed again" % version, "asked %d times; crosses %s" % (n, crosses(a)))
    except Exception as e:
        traceback.print_exc()
        answers.append("BROKEN stuck %s: %s" % (version, e))
        shot("broken-stuck")
    finally:
        for line in [l for l in a.lines() if "kvm" in l][-60:]:
            log("  A:", line[:200])
        for d in (a, b):
            d.p.terminate()
            d.p.wait(10)
        pump(1)


watcher = subprocess.Popen("exec dbus-monitor --session \"interface='org.freedesktop.portal.InputCapture'\" "
                           "\"interface='org.freedesktop.portal.Session'\" \"interface='org.freedesktop.impl.portal.Session'\" "
                           "\"interface='org.freedesktop.portal.Request'\" > %s/bus.txt 2>&1" % OUT, shell=True)
try:
    for version in os.environ.get("VERSIONS", "strip own").split():
        if "only" not in MORE:
            asks(version)
        if "dead" in MORE:
            a, b = pair(version, True)
            idb = a.device("device_id") or a.device("id")
            for n in range(3):
                home_when(version, a, "the portal is killed, %d" % n, kill("libexec/xdg-desktop-portal$"), lambda: allow(a, idb))
            a.p.terminate(), b.p.terminate()
        if "stuck" in MORE:
            stuck(version)
finally:
    watcher.terminate()
    print("--- bus")
    print(open(OUT + "/bus.txt", errors="replace").read()[:120000])

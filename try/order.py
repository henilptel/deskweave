# SPDX-License-Identifier: GPL-3.0-only
"""Run by gnome-desktop-test.sh, which says what this is. With `window NAME` it is a window to drag and to mark text in,
and with `window NAME FILE...` one to drag these files out of."""
import json
import os
import subprocess
import sys
import threading
import time

import gi
from gi.repository import Gio, GLib

from desktop_test import (BIN, DIR, Daemon, FarMouse, check, comes, driving, far_screen, lines, log, pair, run, start,
                          takes_back, wait)

LEFT, RIGHT_ALT, KEY_A = 0x110, 100, 30
WIDTH, HEIGHT = 1280, 720
SHELL, REMOTE = "org.gnome.Shell", "org.gnome.Mutter.RemoteDesktop"


def window(name, *paths):
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gdk, GObject, Gtk
    loop = GLib.MainLoop()
    win = Gtk.Window(title=name, default_width=360, default_height=260)
    win.set_titlebar(Gtk.HeaderBar())
    text = Gtk.TextView()
    text.get_buffer().set_text("\n".join(f"line {i} of words" for i in range(200)))
    scrolled = Gtk.ScrolledWindow(child=text, overlay_scrolling=False)
    win.set_child(scrolled)
    say = lambda *what: print(*what, flush=True)
    if paths:
        files = Gdk.FileList.new_from_list([Gio.File.new_for_path(path) for path in paths])
        label = Gtk.Label(label="files")
        win.set_child(label)
        drag = Gtk.DragSource(actions=Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        drag.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(GObject.Value(Gdk.FileList, files)))
        drag.connect("drag-begin", lambda *_: say("begins"))
        drag.connect("drag-end", lambda _source, _drag, delete: say("has to delete them" if delete else "ends"))
        label.add_controller(drag)
    text.get_buffer().connect("mark-set", lambda _b, _at, mark: mark.get_name() == "insert" and say("marked"))
    text.get_buffer().connect("changed", lambda _: say("typed"))
    scrolled.get_vadjustment().connect("value-changed", lambda _: say("scrolled"))
    win.connect("close-request", lambda _: loop.quit())
    win.present()
    loop.run()


if sys.argv[1] == "window":
    window(*sys.argv[2:])
    sys.exit()

ROUNDS = int(sys.argv[2])
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def call(name, path, iface, method, sig=None, *args):
    value = GLib.Variant(sig, args) if sig else None
    return bus.call_sync(name, path, iface, method, value, None, 0, 10000, None).unpack()


def js(code):
    """Runs inside GNOME Shell, which was started with --unsafe-mode for that."""
    good, text = call(SHELL, "/org/gnome/Shell", SHELL, "Eval", "(s)", code)
    if not good:
        raise RuntimeError("Eval: " + text)
    return json.loads(text) if text else None


def windows():
    return js("global.get_window_actors().map(a => { const w = a.meta_window, r = w.get_frame_rect();"
              " return [w.title, r.x, r.y, r.width, r.height]; })")


def frame(title):
    return next((w[1:] for w in windows() if w[0] == title), None)


def place(title, x, y):
    js(f"(() => {{ const w = global.get_window_actors().map(a => a.meta_window).find(w => w.title === '{title}');"
       f" w.move_frame(true, {x}, {y}); w.raise(); w.focus(0); return 1; }})()")
    if not comes(lambda: frame(title) == [x, y, 360, 260], 5):
        raise RuntimeError(f"{title} is at {frame(title)}")


class Mouse:
    """The hand of the user."""

    def __init__(self):
        self.path = call(REMOTE, "/org/gnome/Mutter/RemoteDesktop", REMOTE, "CreateSession")[0]
        self.do("Start")
        self.pushing = None

    def do(self, method, sig=None, *args):
        call(REMOTE, self.path, REMOTE + ".Session", method, sig, *args)

    def by(self, dx, dy):
        self.do("NotifyPointerMotionRelative", "(dd)", dx, dy)

    def button(self, down):
        self.do("NotifyPointerButton", "(ib)", LEFT, down)

    def click(self):
        self.button(True)
        self.button(False)

    def where(self):
        return js("global.get_pointer()")[:2]

    def to(self, x, y):
        def there():
            at = self.where()
            dx, dy = x - at[0], y - at[1]
            if abs(dx) < 1 and abs(dy) < 1:
                return True
            self.by(max(-25, min(25, dx)), max(-25, min(25, dy)))
        wait(f"pointer at {x},{y}", there)

    def drag(self, dx, dy):
        """Presses, and moves a little."""
        self.button(True)
        for _ in range(6):
            self.by(dx, dy)
            time.sleep(0.02)

    def push(self):
        """To the right until `rest`, without a pause, as a hand does."""
        stop = threading.Event()

        def work():
            while not stop.wait(0.002):
                self.by(4, 0)
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.pushing = (stop, thread)

    def rest(self):
        if self.pushing:
            self.pushing[0].set()
            self.pushing[1].join()
            self.pushing = None


def allow(daemon, *args):
    env = {k: v for k, v in {**os.environ, **daemon.env}.items() if v is not None}
    say_yes(lambda: subprocess.Popen([BIN + "/deskweave", *args], stdout=subprocess.DEVNULL, env=env)).wait(30)


def say_yes(act):
    """Does what GNOME asks about."""
    known = {w[0] for w in windows()}
    done = act()
    asks = lambda: next((w for w in windows() if w[0] not in known and w[3] > 100), None)
    wait("question of GNOME", asks)
    time.sleep(1)  # it is drawn, and takes clicks
    title, x, y, w, _h = asks()
    # The switch "Allow", then the button "Share" at the top.
    for place in (x + w - 80, y + (157 if "Remote" in title else 123)), (x + w - 40, y + 24):
        mouse.to(*place)
        mouse.click()
        time.sleep(0.4)  # the switch moves, and the button is grey until then
    wait("end of the question", lambda: frame(title) is None)
    return done


def go_home():
    mouse.rest()
    if driving():
        for down in (True, False, True, False):
            mouse.do("NotifyKeyboardKeycode", "(ub)", RIGHT_ALT, down)
            time.sleep(0.03)
        wait("way back", lambda: not driving())


def bare():
    mouse.to(1200, 650)
    time.sleep(0.6)  # the time after which a new push begins
    since = time.monotonic()
    mouse.push()
    crossed = comes(driving, 3)
    took = time.monotonic() - since
    go_home()
    return crossed, took


def hold_window():
    place("window", 500, 300)
    mouse.to(620, 316)
    mouse.drag(10, 5)


def hold_text():
    place("window", 500, 300)
    mouse.to(700, 500)
    mouse.click()  # nothing is marked: a press on marked text would drag it
    time.sleep(0.5)  # no double click
    mouse.to(560, 380)
    mouse.drag(10, 5)


def hold_dragged_text():
    """GNOME itself says that this is held. The others are known from the strip."""
    hold_text()
    mouse.button(False)
    time.sleep(0.5)
    mouse.to(540, 405)
    mouse.drag(10, 5)


def hold_scroll_bar():
    place("window", 500, 300)
    mouse.to(853, 362)
    mouse.drag(0, 5)


def hold_files():
    place("files", 500, 300)
    mouse.to(680, 440)
    begins = lines("files", "begins")
    mouse.drag(8, 0)
    wait("drag", lambda: lines("files", "begins") > begins)


def files_cross(paths):
    there = [f"{DIR}/Downloads/{os.path.basename(path)}" for path in paths]
    ends = lines("files", "ends")
    hold_files()
    since = time.monotonic()
    mouse.push()
    crossed = comes(driving, 3)
    took = time.monotonic() - since
    mouse.rest()
    check("files cross", crossed and lines("files", "ends") > ends, f"after {took:.2f} s, and are not dragged here any more")
    check("nothing arrives before the button is let go", not any(map(os.path.exists, there)))
    mouse.button(False)
    check("they arrive", comes(lambda: all(map(os.path.exists, there)), 10))
    for path in filter(os.path.exists, there):
        os.remove(path)
    go_home()
    check("they are still here", all(map(os.path.exists, paths)) and not lines("files", "has to delete"))
    check("a file is let go", not still_held())


def still_held():
    """No button is held. Does something still follow the pointer?"""
    mouse.to(700, 500)
    before = frame("window"), lines("window", "marked"), lines("window", "scrolled")
    mouse.to(600, 420)
    time.sleep(0.1)
    after = frame("window"), lines("window", "marked"), lines("window", "scrolled")
    if before != after:
        log(before, after)
    return before != after


def both_mice(far):
    """The pointer of B is here, and stays while its mouse rests. Then the hand here pushes towards B."""
    def visit():
        mouse.to(700, 500)
        left = far.where() * HEIGHT
        # After a hand here ended it, it has to wait.
        far.push(-20, lambda: lines("A", "kvm: entered route") > entered)
        # It may have moved on along x.
        check("it comes in where it left", comes(lambda: abs(mouse.where()[1] - left) < 9, 2), mouse.where())
        at = mouse.where()
        far.by(-40, 0)
        wait("its motion here", lambda: mouse.where() != at)

    entered = lines("A", "kvm: entered route")
    backs, hands = lines("A", "went back through the edge"), lines("A", "pushed against the edge")
    visit()
    place("window", 500, 300)
    typed = lines("window", "typed")
    far.key(KEY_A)
    check("its keyboard types here", comes(lambda: lines("window", "typed") > typed, 3))
    far.push(20, lambda: not driving("B"))
    check("its own mouse leads it back", lines("A", "went back through the edge") > backs and not driving())
    check("and that is no push of a hand here", lines("A", "pushed against the edge") == hands)

    entered = lines("A", "kvm: entered route")
    visit()
    mouse.to(WIDTH - 200, 500)
    time.sleep(0.6)
    since = time.monotonic()
    mouse.push()
    crossed = comes(driving, 3)
    took = time.monotonic() - since
    check("a hand here leads the pointer away", crossed and comes(lambda: not driving("B"), 5), f"after {took:.2f} s")
    go_home()

    entered = lines("A", "kvm: entered route")
    visit()
    hold_window()
    mouse.push()
    wait("edge", lambda: mouse.where()[0] >= WIDTH - 3)
    crossed = comes(driving, 0.7)
    mouse.rest()
    mouse.button(False)
    time.sleep(0.3)
    check("a window stays here meanwhile", not crossed and driving("B"))
    check("and is let go", not still_held())
    far.push(20, lambda: not driving("B"))

    entered = lines("A", "kvm: entered route")
    visit()
    takes_back(far, mouse.by)


def height(far, y, down):
    """The pointer comes in at B where it left, goes on there, and comes home where it left B."""
    here = lambda: mouse.where()[1] / (HEIGHT - 1)
    mouse.to(1200, y)
    time.sleep(0.6)
    mouse.push()
    crossed = comes(driving, 3)
    mouse.rest()
    left = here()
    check("it comes in at B where it left", crossed and comes(lambda: abs(far.where() - left) < 0.01, 2), f"{left:.3f} {far.where():.3f}")
    time.sleep(0.6)  # the edge back is closed for a moment after the pointer came
    for _ in range(10):
        mouse.by(1, down / 10)
        time.sleep(0.01)
    wait("motion at B", lambda: abs(far.where() - left) > 0.1)
    time.sleep(0.1)
    end = time.monotonic() + 5
    while driving() and time.monotonic() < end:
        left = far.where()
        mouse.by(-4, 0)
        time.sleep(0.004)
    check("and comes home where it left B", not driving() and comes(lambda: abs(here() - left) < 0.01, 2), f"{left:.3f} {here():.3f}")


def screens(number):
    """With the second one a piece of the right edge of the first is left, above it."""
    to = "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig"
    serial, monitors, *_ = call(*to, "GetCurrentState")
    monitors.sort()
    used = [(WIDTH * i, 100 * i, 1.0, 0, i == 0, [(m[0][0], m[1][0][0], {})]) for i, m in enumerate(monitors[:number])]
    call(*to, "ApplyMonitorsConfig", "(uua(iiduba(ssa{sv}))a{sv})", serial, 1, used, {})
    wait(f"{number} screens", lambda: js("global.display.get_n_monitors()") == number)


def two_screens(far):
    """GNOME stops the pointer that comes in at that piece of edge, if it lies on its way."""
    say_yes(lambda: screens(2))  # GNOME 46 needs a new session for new edges
    for down in 0, -300:
        mouse.to(1200, 20)
        time.sleep(1.1)  # as in `visit`; GNOME has said by then that there are two screens
        far.by(0, down)
        want = far.where() * (HEIGHT + 100 - 1)
        entered = lines("A", "kvm: entered route")
        far.push(-20, lambda: driving("B"))
        wait("answer", lambda: lines("A", "kvm: entered route") > entered)
        there = lambda: mouse.where()[0] >= WIDTH and abs(mouse.where()[1] - want) < 9
        check("with two screens it comes in where it left", comes(there, 2), (mouse.where(), round(want)))
        far.push(20, lambda: not driving("B"))


def main():
    global mouse
    start("shell", ["gnome-shell", "--headless", "--wayland", "--unsafe-mode", *["--virtual-monitor", f"{WIDTH}x{HEIGHT}"] * 2,
                    "--wayland-display", "wayland-try"])
    owned = lambda name: call("org.freedesktop.DBus", "/", "org.freedesktop.DBus", "NameHasOwner", "(s)", name)[0]
    wait("GNOME Shell", lambda: owned(SHELL) and owned("org.gnome.Mutter.InputCapture") and owned(REMOTE), 60)

    def is_up():
        try:
            return js("!Main.layoutManager._startingUp")
        except (GLib.Error, RuntimeError):
            return False  # it has its name before it can answer
    wait("end of its start", is_up, 60)
    version = call(SHELL, "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Get", "(ss)", SHELL, "ShellVersion")
    log("GNOME Shell", version[0])
    for key in "enable-hot-corners", "enable-animations":
        subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", key, "false"], check=True)
    # A window that is let go at the edge would fill half of the screen.
    subprocess.run(["gsettings", "set", "org.gnome.mutter", "edge-tiling", "false"], check=True)
    screens(1)
    js("Main.overview.hide(); 1")
    wait("desktop", lambda: not js("Main.overview.visible"))
    env = {name: js(f"imports.gi.GLib.getenv('{name}')") or "" for name in ("DISPLAY", "XAUTHORITY")}
    env["WAYLAND_DISPLAY"] = "wayland-try"
    subprocess.run(["dbus-update-activation-environment", "XDG_CURRENT_DESKTOP=GNOME", "XDG_SESSION_TYPE=wayland",
                    *(f"{k}={v}" for k, v in env.items())], check=True)
    # XWayland runs only while a program uses it. The clipboard does that in a real session, and is off here.
    start("x11", [sys.executable, __file__, "window", "x11"], **env, GDK_BACKEND="x11")
    start("window", [sys.executable, __file__, "window", "window"], **env, GDK_BACKEND="wayland")
    files = [f"{DIR}/file {i}.txt" for i in range(100)]
    for path in files:
        with open(path, "w") as f:
            f.write(path)
    start("files", [sys.executable, __file__, "window", "files", *files], **env, GDK_BACKEND="wayland")
    wait("windows", lambda: frame("window") and frame("x11") and frame("files"), 40)
    mouse = Mouse()

    screen = far_screen()
    a = Daemon("A", 1826, **env)
    b = Daemon("B", 1827, **screen)
    id_a, id_b, linked = pair(a, b)
    b.cli("allow", id_a, "be-controlled")
    b.cli("allow", id_a, "files")
    a.cli("allow", id_b, "drag")
    b.cli("kvm", "place", id_a, "left")
    a.cli("kvm", "place", id_b, "right")
    allow(a, "allow", id_b, "be-controlled")
    allow(a, "allow", id_b, "control")
    wait("second link", linked)

    for _ in range(ROUNDS):
        crossed, took = bare()
        check("the bare pointer crosses", crossed, f"after {took:.2f} s")
    for _ in range(ROUNDS):
        files_cross(files)
    for name, hold in ("a window", hold_window), ("marked text", hold_text), ("a scroll bar", hold_scroll_bar), \
            ("dragged text", hold_dragged_text):
        for _ in range(ROUNDS):
            hold()
            mouse.push()
            wait("edge", lambda: mouse.where()[0] >= WIDTH - 3)
            crossed = comes(driving, 0.7)  # the bare pointer needs 0.2 s
            mouse.rest()
            mouse.button(False)
            time.sleep(0.3)  # a hand does not jump away in the same moment either
            check(f"{name} stays at home", not crossed)
            go_home()
            check(f"{name} is let go", not still_held())
    b.cli("allow", id_a, "control")
    wait("third link", linked)
    far = FarMouse(":77")
    for y, down in (90, 200), (650, -200):
        height(far, y, down)
    for _ in range(ROUNDS):
        both_mice(far)
    crossed, took = bare()
    check("the bare pointer still crosses", crossed, f"after {took:.2f} s")
    two_screens(far)
    a.process.terminate()
    a.process.wait(10)
    a.start()
    allowed = lambda: "backend libei" in a.cli("kvm")
    check("GNOME does not ask again who may control this computer", comes(allowed, 10))
    check("the strip was not given up", not lines("A", "does not say whether a window"))



from common import *
import ctypes, signal

VARIANT = os.environ["VARIANT"]
CAPTURE, PATH = "org.gnome.Mutter.InputCapture", "/org/gnome/Mutter/InputCapture"
SESSION = CAPTURE + ".Session"
POINTER, KEYBOARD, SCROLL, BUTTON = 1, 4, 16, 32


class Ei:
    """A program that captures, as Weave does, but nothing of Weave."""

    def __init__(self):
        self.ei = ctypes.CDLL("libei.so.1")
        self.kinds, self.story = {}, []
        for name in "ei_event_get_device", "ei_new_receiver", "ei_get_event", "ei_event_get_seat", "ei_seat_ref":
            getattr(self.ei, name).restype = ctypes.c_void_p
        self.p = ctypes.c_void_p
        self.over, self.seen, self.seat = False, [], None
        self.at = {}
        fds = self.open()
        self.ctx = self.p(self.ei.ei_new_receiver(None))
        self.ei.ei_configure_name(self.ctx, b"plain")
        assert self.ei.ei_setup_backend_fd(self.ctx, fds.get(0)) == 0
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()
        wait("devices", lambda: self.seen.count(5) >= 2, 5)
        self.first = list(self.seen)
        self.renew()

    def open(self):
        self.session = call(CAPTURE, PATH, CAPTURE, "CreateSession", "(u)", 3)[0]
        return bus.call_with_unix_fd_list_sync(CAPTURE, self.session, SESSION, "ConnectToEIS", None, None, 0, 10000, None, None)[1]

    def barriers(self):
        serial, zones = self.do("GetZones")
        w, h, x, y = max(zones, key=lambda z: z[2])
        self.do("AddBarrier", "(u(iiii))", serial, (x + w, y, x + w, y + h - 1))

    def renew(self):
        self.barriers()
        self.do("Enable")
        time.sleep(0.3)

    def captures(self):
        """Whether the edge takes the pointer; it is given back then."""
        global hand
        hand = globals().get("hand") or Mouse()
        before = self.seen.count(200)
        for _ in range(3):
            hand.by(-300, 0)
        time.sleep(0.2)
        hand.push()
        took = comes(lambda: self.seen.count(200) > before, 3)
        hand.rest()
        if took:
            time.sleep(0.2)
            try:
                self.do("Release", *([] if isinstance(self, ByPortal) else ["(a{sv})", {}]))
            except (GLib.Error, RuntimeError) as e:
                res("release", str(e)[:100])
            time.sleep(0.3)
        return took

    def do(self, method, *args):
        return call(CAPTURE, self.session, SESSION, method, *args)

    def work(self):
        while not self.over:
            self.ei.ei_dispatch(self.ctx)
            while event := self.ei.ei_get_event(self.ctx):
                kind = self.ei.ei_event_get_type(self.p(event))
                self.seen.append(kind)
                self.at[kind] = time.monotonic()
                if kind in (5, 6):
                    device = self.ei.ei_event_get_device(self.p(event))
                    if kind == 5:
                        can = [n for n, c in (("pointer", POINTER), ("keyboard", KEYBOARD)) if self.ei.ei_device_has_capability(self.p(device), c)]
                        self.kinds[device] = "+".join(can)
                    self.story.append((time.monotonic(), ("added " if kind == 5 else "removed ") + self.kinds.get(device, "?")))
                if kind in (2, 4, 7, 8):
                    self.story.append((time.monotonic(), {2: "goodbye of GNOME", 4: "seat removed", 7: "paused", 8: "resumed"}[kind]))
                if kind == 3:
                    self.seat = self.p(self.ei.ei_seat_ref(self.p(self.ei.ei_event_get_seat(self.p(event)))))
                    self.ei.ei_seat_bind_capabilities(self.seat, POINTER, KEYBOARD, SCROLL, BUTTON, None)
                self.ei.ei_event_unref(self.p(event))
            time.sleep(0.005)

    def leave(self):
        """Says goodbye, and waits until GNOME has seen it."""
        self.over = True
        self.thread.join()
        self.ei.ei_unref(self.ctx)
        time.sleep(1.5)

    def unbind(self):
        before = self.seen.count(6)
        self.ei.ei_seat_unbind_capabilities(self.seat, POINTER, KEYBOARD, SCROLL, BUTTON, None)
        wait("devices gone", lambda: self.seen.count(6) >= before + 2, 5)
        time.sleep(0.5)

    def end(self, order):
        for step in order.split("-"):
            if step in ("leave", "unbind"):
                getattr(self, step)()
            else:
                self.do({"close": "Close", "disable": "Disable", "clear": "ClearBarriers"}[step])
                time.sleep(1)


class ByPortal(Ei):
    """The same through the portal, as Weave has to go."""
    count = 0

    def portal(self, method, sign, *args, fds=False):
        body = GLib.Variant(sign, args)
        to = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.InputCapture"
        if fds:
            return self.bus.call_with_unix_fd_list_sync(*to, method, body, None, 0, 10000, None, None)[1]
        return self.bus.call_sync(*to, method, body, None, 0, 10000, None).unpack()

    def ask(self, method, sign, *args, answer=lambda: None):
        ByPortal.count += 1
        token = f"try{ByPortal.count}"
        args[-1]["handle_token"] = GLib.Variant("s", token)
        path = f"/org/freedesktop/portal/desktop/request/{self.bus.get_unique_name()[1:].replace('.', '_')}/{token}"
        got = []
        context = GLib.MainContext.default()
        sub = self.bus.signal_subscribe(None, "org.freedesktop.portal.Request", "Response", path, None, 0, lambda *a: got.append(a[5].unpack()))
        self.portal(method, sign, *args)
        answer()
        end = time.monotonic() + 15
        while not got and time.monotonic() < end:
            context.iteration(False)
            time.sleep(0.005)
        self.bus.signal_unsubscribe(sub)
        if not got or got[0][0]:
            raise RuntimeError(f"{method} said {got}")
        return got[0][1]

    def open(self):
        global hand
        v = GLib.Variant
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.bus = Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"], flags, None, None)
        self.bus.set_exit_on_close(False)
        self.told = []
        self.bus.signal_subscribe(None, "org.freedesktop.portal.InputCapture", None, None, None, 0, lambda *a: self.told.append((time.monotonic(), a[4])))
        hand = globals().get("hand") or Mouse()
        globals()["mouse"] = hand
        known = {w[0] for w in windows()}

        def yes():
            asks = lambda: next((w for w in windows() if w[0] not in known and w[3] > 100), None)
            wait("question", asks, 20)
            time.sleep(1)
            title, x, y, w, _h = asks()
            for place in (x + w - 80, y + 123), (x + w - 40, y + 24):
                hand.to(*place)
                hand.click()
                time.sleep(0.4)
        ByPortal.count += 1
        made = self.ask("CreateSession", "(sa{sv})", "", {"session_handle_token": v("s", f"s{ByPortal.count}"), "capabilities": v("u", 3)}, answer=yes)
        self.session = made["session_handle"]
        return self.portal("ConnectToEIS", "(oa{sv})", self.session, {}, fds=True)

    def barriers(self):
        got = self.ask("GetZones", "(oa{sv})", self.session, {})
        w, h, x, y = max(got["zones"], key=lambda z: z[2])
        line = {"barrier_id": GLib.Variant("u", 1), "position": GLib.Variant("(iiii)", (x + w, y, x + w, y + h - 1))}
        zones = got["zone_set"]
        ByPortal.count += 1
        token = f"try{ByPortal.count}"
        self.portal("SetPointerBarriers", "(oa{sv}aa{sv}u)", self.session, {"handle_token": GLib.Variant("s", token)}, [line], zones)
        time.sleep(0.5)

    def do(self, method, *args):
        if method == "Close":
            return self.bus.call_sync("org.freedesktop.portal.Desktop", self.session, "org.freedesktop.portal.Session", "Close", None, None, 0, 10000, None)
        if method == "ClearBarriers":
            return None
        return self.portal(method, "(oa{sv})", self.session, {})

class ShellHand(Mouse):
    """A hand that GNOME Shell moves itself: no session for remote control."""

    def __init__(self):
        js("global._hand = imports.gi.Clutter.get_default_backend().get_default_seat().create_virtual_device(imports.gi.Clutter.InputDeviceType.POINTER_DEVICE); 1")
        self.pushing = None

    def do(self, method, sig=None, *args):
        now = "imports.gi.GLib.get_monotonic_time()"
        if method == "NotifyPointerMotionRelative":
            js(f"global._hand.notify_relative_motion({now}, {args[0]}, {args[1]}); 1")
        elif method == "NotifyPointerButton":
            js(f"global._hand.notify_button({now}, 1, imports.gi.Clutter.ButtonState.{'PRESSED' if args[1] else 'RELEASED'}); 1")
        else:
            raise RuntimeError(method)


class Control(ByPortal):
    """Another program that may control, through the portal. No capture."""

    def portal(self, method, sign, *args, fds=False):
        body = GLib.Variant(sign, args)
        to = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", "org.freedesktop.portal.RemoteDesktop"
        if fds:
            return self.bus.call_with_unix_fd_list_sync(*to, method, body, None, 0, 10000, None, None)[1]
        return self.bus.call_sync(*to, method, body, None, 0, 10000, None).unpack()

    token = None

    def __init__(self):
        v = GLib.Variant
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        self.bus = Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"], flags, None, None)
        self.bus.set_exit_on_close(False)
        self.ended = []
        self.bus.signal_subscribe(None, "org.freedesktop.portal.Session", "Closed", None, None, 0, lambda *a: self.ended.append(1))
        ByPortal.count += 1
        self.session = self.ask("CreateSession", "(a{sv})", {"session_handle_token": v("s", f"s{ByPortal.count}")})["session_handle"]
        options = {"types": v("u", 3), "persist_mode": v("u", 2)}
        if Control.token:
            options["restore_token"] = v("s", Control.token)
        self.ask("SelectDevices", "(oa{sv})", self.session, options)
        known = {w[0] for w in windows()}

        def yes():
            asks = lambda: next((w for w in windows() if w[0] not in known and w[3] > 100), None)
            wait("question", asks, 20)
            time.sleep(1)
            title, x, y, w, _h = asks()
            log("question", asks())
            for place in (x + w - 80, y + 157), (x + w - 40, y + 24):
                hand.to(*place)
                hand.click()
                time.sleep(0.4)
        had = Control.token
        Control.token = self.ask("Start", "(osa{sv})", self.session, "", {}, answer=(lambda: None) if had else yes).get("restore_token")
        fds = self.portal("ConnectToEIS", "(oa{sv})", self.session, {}, fds=True)
        self.ei = ctypes.CDLL("libei.so.1")
        for name in "ei_event_get_device", "ei_new_sender", "ei_get_event", "ei_event_get_seat", "ei_seat_ref":
            getattr(self.ei, name).restype = ctypes.c_void_p
        self.p = ctypes.c_void_p
        self.over, self.seen, self.seat, self.at, self.kinds, self.story = False, [], None, {}, {}, []
        self.ctx = self.p(self.ei.ei_new_sender(None))
        self.ei.ei_configure_name(self.ctx, b"plain")
        assert self.ei.ei_setup_backend_fd(self.ctx, fds.get(0)) == 0
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()
        wait("devices", lambda: self.seen.count(5) >= 2, 5)


def orange():
    return js("[global._signs, Main.panel.statusArea.screenSharing.visible].join('/')")


def endings():
    """The same end again and again, without a new keyboard map."""
    global hand
    how = VARIANT.split(":")[1]
    shell = boot(["us"])
    hand = globals()["mouse"] = ShellHand()
    n, why, signs = 0, "", []
    look = lambda: js("(() => { const s = Main.panel.statusArea.screenSharing; return [global._signs, s.visible, s._handles ? [...s._handles].length : '-', s.mapped, s.opacity].join('/'); })()")
    try:
        for n in range(60):
            one = Control()
            if n == 0:
                signs.append(look())
            if how.startswith("eis"):
                one.over = True; one.thread.join(); one.ei.ei_unref(one.ctx)
            if how == "eis-wait-close":
                time.sleep(1)
            if how.endswith("quit"):
                one.bus.close_sync(None)
            elif how != "stays":
                one.do("Close")
            if n == 0:
                for _ in range(6):
                    time.sleep(1); signs.append(look())
            time.sleep(0.5)
            js("1")
            n += 1
    except (GLib.Error, RuntimeError) as e:
        why = str(e)[:90]
    time.sleep(1)
    code = shell.poll()
    res("ENDINGS", VARIANT, os.environ.get("MALLOC_PERTURB_") and "strict" or "plain", "ALIVE" if code is None else f"CRASHED {code}", "after", n, why, signs)


def fresh():
    """The first end in a new GNOME, with four layouts."""
    global hand
    how = VARIANT.split(":")[1]
    shell = boot(["us", "de", "fr", "pl"])
    hand = globals()["mouse"] = ShellHand()
    at = "start"
    try:
        one = Control(); at = "open"
        orange()
        if not how.startswith("quick"):
            time.sleep(1); js("1"); at = "open for 1 s"
        how = how.removeprefix("quick-")
        if how.startswith("eis"):
            one.over = True; one.thread.join(); one.ei.ei_unref(one.ctx)
        if how.endswith("close"):
            one.do("Close")
        if how == "quit":
            one.bus.close_sync(None)
        at = "ended"
        time.sleep(1); orange(); at = "1 s after the end"; time.sleep(2); js("1"); at = "3 s after the end"
        why = ""
    except (GLib.Error, RuntimeError) as e:
        why = str(e)[:90]
    time.sleep(1)
    code = shell.poll()
    res("ENDINGS", VARIANT, os.environ.get("MALLOC_PERTURB_") and "strict" or "plain", "ALIVE" if code is None else f"CRASHED {code}", "last alive:", at, why)


def control():
    """Only the session for being controlled; no capture has ever been open in this GNOME."""
    global hand
    how = VARIANT.split(":")[1]
    shell = boot(["us", "de", "fr", "pl"])
    note = []
    say = lambda *a: note.append(a)
    hand = globals()["mouse"] = ShellHand()
    try:
        say("sign before", orange())
        if how.startswith("weave"):
            env = {name: js(f"imports.gi.GLib.getenv('{name}')") or "" for name in ("DISPLAY", "XAUTHORITY")}
            env["WAYLAND_DISPLAY"] = "wayland-try"
            a, b = Daemon("A", 1826, **env), Daemon("B", 1827, **far_side())
            id_a, id_b, linked = pair(a, b)
            b.cli("allow", id_a, "control")
            allow(a, "allow", id_b, "be-controlled")
            time.sleep(1); wait("link", lambda: soft(linked), 30); time.sleep(1)
            say("sign", orange())
            if how == "weave-gone":
                b.process.terminate(); b.process.wait(10); time.sleep(10)
            if how == "weave-quit":
                a.process.terminate(); a.process.wait(10); time.sleep(2)
            if how == "weave-off":
                a.cli("pause", "on"); time.sleep(2)
        else:
            one = Control()
            say("sign", orange())
            if how == "close":
                one.do("Close"); time.sleep(1)
            if how == "quit":
                one.bus.close_sync(None); time.sleep(1)
            if how == "lock":
                lock(True); time.sleep(1); say("GNOME ended it", 2 in one.seen); lock(False); time.sleep(1)
        say("sign after", orange())
        say("changes", *changes(shell, 20))
    except (GLib.Error, RuntimeError) as e:
        say("STOPPED", str(e)[:120])
    code = shell.poll()
    res("CONTROL", VARIANT, os.environ.get("MALLOC_PERTURB_") and "strict" or "plain", "ALIVE" if code is None else f"CRASHED {code}", *note)


def relock():
    """As people live: a lock, then Weave captures again."""
    global hand
    shell = boot(["us", "de", "fr", "pl"])
    note = []
    say = lambda *a: note.append(a)
    hand = globals()["mouse"] = ShellHand()
    try:
        one = ByPortal(); say("captures", one.captures())
        lock(True); time.sleep(1); lock(False); time.sleep(1)
        two = ByPortal(); say("captures again", two.captures())
        for name in "first", "second", "3 to 20":
            say(name, *changes(shell, 1 if name != "3 to 20" else 18))
            if shell.poll() is not None:
                break
    except (GLib.Error, RuntimeError) as e:
        say("STOPPED", str(e)[:120])
    code = shell.poll()
    res("RELOCK", os.environ.get("MALLOC_PERTURB_") and "strict" or "plain", "ALIVE" if code is None else f"CRASHED {code}", *note)


def sign():
    return js("global._signs")


def keymaps():
    return js("global._keymaps")


def activate(i):
    js(f"Main.panel.statusArea.keyboard._inputSourceManager.inputSources[{i}].activate(true); 1")


def sources(*all_):
    subprocess.run(["gsettings", "set", "org.gnome.desktop.input-sources", "sources", str([s if isinstance(s, tuple) else ("xkb", s) for s in all_])], check=True)


def lock(is_on):
    js("global.backend.is_headless = () => false; 1")
    js("Main.screenShield.lock(false); 1" if is_on else "Main.screenShield.deactivate(false); 1")
    wait("lock" if is_on else "unlock", lambda: js("Main.screenShield.locked") == is_on)
    time.sleep(0.3)


def boot(layouts):
    sources(*layouts)
    for tool in ["gsettings", "set", "org.gnome.desktop.interface", "enable-animations", "false"],:
        subprocess.run(tool, check=True)
    shell = start("shell", ["gnome-shell", "--headless", "--wayland", "--unsafe-mode", "--virtual-monitor", f"{WIDTH}x{HEIGHT}", *(["--virtual-monitor", f"{WIDTH}x{HEIGHT}"] if ":" in VARIANT else []), "--wayland-display", "wayland-try"])
    owned = lambda name: call("org.freedesktop.DBus", "/", "org.freedesktop.DBus", "NameHasOwner", "(s)", name)[0]
    wait("GNOME Shell", lambda: owned(SHELL) and owned(CAPTURE) and owned(REMOTE), 60)

    def is_up():
        try:
            return js("!Main.layoutManager._startingUp")
        except (GLib.Error, RuntimeError):
            return False
    wait("end of its start", is_up, 60)
    js("Main.overview.hide(); 1")
    env = {name: js(f"imports.gi.GLib.getenv('{name}')") or "" for name in ("DISPLAY", "XAUTHORITY")}
    env["WAYLAND_DISPLAY"] = "wayland-try"
    subprocess.run(["dbus-update-activation-environment", "XDG_CURRENT_DESKTOP=GNOME", "XDG_SESSION_TYPE=wayland", *(f"{k}={v}" for k, v in env.items())], check=True)
    js("global._signs = 0; global.backend.get_remote_access_controller().connect('new-handle', (_c, h) => { if (h.is_recording) return; global._signs++; h.connect('stopped', () => { global._signs--; }); }); 1")
    js("global._keymaps = 0; global.backend.connect('keymap-changed', () => { global._keymaps++; }); 1")
    time.sleep(1)
    return shell


def changes(shell, times, last=3):
    for n in range(times):
        try:
            activate((last, 0)[n % 2])
            time.sleep(0.35)
            js("1")
        except (GLib.Error, RuntimeError):
            break
    else:
        n += 1
    time.sleep(1)
    return n, shell.poll()


class AtEdge(ByPortal):
    """Its edge is the right one of the screen that goes, or the left one of the screen that stays."""
    goes = True

    def barriers(self):
        got = self.ask("GetZones", "(oa{sv})", self.session, {})
        zones = sorted(got["zones"], key=lambda z: z[2])
        w, h, x, y = zones[-1] if self.goes else zones[0]
        at = x + w if self.goes else x
        line = {"barrier_id": GLib.Variant("u", 1), "position": GLib.Variant("(iiii)", (at, y, at, y + h - 1))}
        ByPortal.count += 1
        token = f"try{ByPortal.count}"
        self.portal("SetPointerBarriers", "(oa{sv}aa{sv}u)", self.session, {"handle_token": GLib.Variant("s", token)}, [line], got["zone_set"])
        time.sleep(0.5)

    def let_go(self, has_place=False):
        self.portal("Release", "(oa{sv})", self.session, {"cursor_position": GLib.Variant("(dd)", (600.0, 400.0))} if has_place else {})

    def take(self):
        before = self.seen.count(200)
        hand.to(2300 if self.goes else 300, 500)
        end = time.monotonic() + 4
        while self.seen.count(200) == before and time.monotonic() < end:
            hand.by(6 if self.goes else -6, 0)
            time.sleep(0.002)
        time.sleep(0.4)
        return self.seen.count(200) > before


HIDES = """
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk
win = Gtk.Window(title="hides", default_width=500, default_height=400)
win.set_cursor(Gdk.Cursor.new_from_name("none"))
win.present()
GLib.MainLoop().run()
"""


def gone():
    """A screen is unplugged."""
    global hand
    what = VARIANT.split(":")[1]
    shell = boot(["us", "de"])
    note = []
    say = lambda *a: note.append(a)
    hand = globals()["mouse"] = ShellHand()
    screens(2); time.sleep(1)
    watch = open(f"{DIR}/watch.txt", "w")
    rules = [f"type=signal,member={m}" for m in ("MonitorsChanged", "ZonesChanged", "Deactivated", "Disabled", "Closed", "NameOwnerChanged")]
    seen = subprocess.Popen(["dbus-monitor", "--profile", "--session", *rules], stdout=watch)
    try:
        if what == "hidden":
            env = {name: js(f"imports.gi.GLib.getenv('{name}')") or "" for name in ("DISPLAY", "XAUTHORITY")}
            start("hides", ["/usr/bin/python3", "-c", HIDES], GDK_BACKEND="wayland", WAYLAND_DISPLAY="wayland-try", GSK_RENDERER="cairo", GTK_USE_PORTAL="0", GDK_DEBUG="no-portals", GTK_A11Y="none", **env)
            wait("window", lambda: any(w[0] == "hides" for w in windows()), 20); time.sleep(1)
            js("(() => { const w = global.get_window_actors().map(a => a.meta_window).find(w => w.title == 'hides'); w.move_frame(true, 1700, 300); return 1; })()"); time.sleep(0.5)
            hand.to(1900, 500); time.sleep(0.5)
        elif what == "no-session":
            hand.to(2300, 500); time.sleep(0.5)
        elif what.startswith("bare"):
            hand.to(2300, 500); time.sleep(0.5)
        elif what == "nosession-edge":
            hand.to(2559, 500); say("at", hand.where()); time.sleep(1)
        elif what == "never-edge":
            one = AtEdge(); hand.to(2559, 500); time.sleep(1); say("at", hand.where(), "was taken", one.seen.count(200))
        else:
            AtEdge.goes = what != "stays" and not what.startswith("left")
            one = AtEdge()
            if what.startswith("untouched"):
                hand.to(*((600, 400) if what == "untouched" else (2000, 400))); time.sleep(1)
            else:
                say("taken", one.take())
            if what.startswith("homes"):
                one.do("Release"); hand.to(2300, 500); time.sleep(1)
            elif what.startswith("home"):
                _, sec, px, *more = what.split("-")
                one.do("Release")
                if more:
                    one.do("Disable"); one.do("Enable")
                time.sleep(0.2)
                x, y = hand.where()
                if int(px):
                    hand.to(x - int(px), y)
                say("at", hand.where())
                time.sleep(int(sec))
            if what.startswith("release"):
                _, ms, *more = what.split("-")
                one.let_go("Pos" in more)
                if "second" in more:
                    hand.to(2000, 400)
                if "stage" in more:
                    hand.to(600, 400)
                for m in more:
                    if m in ("Disable", "Close"):
                        one.do(m)
                time.sleep(int(ms) / 1000)
        after = what.split("-")[1:] if what.startswith(("after", "bare", "left", "homes")) else []

        def then():
            """As fast as a program can that waits for the news on the bus."""
            for m in after:
                try:
                    if m in ("Disable", "Close"):
                        one.do(m)
                    elif m == "Eis":
                        one.over = True; one.thread.join(); one.ei.ei_unref(one.ctx)
                    elif m == "Wait":
                        time.sleep(2)
                    elif m == "Zones":
                        say("zones", one.ask("GetZones", "(oa{sv})", one.session, {})["zones"])
                    elif m == "Hand":
                        for i in range(40):
                            hand.by(-6 if i < 20 else 6, 0); time.sleep(0.01)
                        say("hand at", hand.where())
                    elif m == "Far":
                        say("before", hand.where())
                        for i in range(200):
                            hand.by(-15 if i < 170 else 5, 0); time.sleep(0.005)
                        say("moved far", hand.where())
                    elif m == "Back":
                        screens(2); time.sleep(1); say("screen is back")
                    elif m == "Window":
                        env = {name: js(f"imports.gi.GLib.getenv('{name}')") or "" for name in ("DISPLAY", "XAUTHORITY")}
                        start("hides", ["/usr/bin/python3", "-c", HIDES.replace('"none"', '"default"')], GDK_BACKEND="wayland", WAYLAND_DISPLAY="wayland-try", GSK_RENDERER="cairo", GTK_USE_PORTAL="0", GDK_DEBUG="no-portals", GTK_A11Y="none", **env)
                        wait("window", lambda: any(w[0] == "hides" for w in windows()), 20); say("window is there"); time.sleep(1)
                    elif m == "Bus":
                        path = call(CAPTURE, PATH, CAPTURE, "CreateSession", "(u)", 3)[0]; say("session on the bus", bool(path)); time.sleep(1); js("1")
                    elif m == "BusOn":
                        Ei(); say("second session is on, without the portal")
                    elif m == "Ask":
                        v = GLib.Variant
                        one.portal("CreateSession", "(sa{sv})", "", {"handle_token": v("s", "ask1"), "session_handle_token": v("s", "asks1"), "capabilities": v("u", 3)})
                        wait("question", lambda: any("Capture" in w[0] for w in windows()), 20); say("question is there"); time.sleep(2); js("1")
                    elif m == "New":
                        AtEdge(); say("a new session is on")
                    else:
                        one.let_go(m == "Pos")
                except Exception as e:
                    say(m, str(e)[-60:])
        if after:
            told = threading.Event(); two = Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)

            def ear():
                context = GLib.MainContext.new(); context.push_thread_default()
                two.signal_subscribe(None, "org.gnome.Mutter.DisplayConfig", "MonitorsChanged", None, None, 0, lambda *a: told.set())
                end = time.time() + 15
                while not told.is_set() and time.time() < end:
                    context.iteration(False); time.sleep(0.0005)
                context.pop_thread_default()
                say("message", told.is_set())
                then(); say("did", *after, round((time.time() - began) * 1000))
            worker = threading.Thread(target=ear, daemon=True); worker.start(); time.sleep(0.5)
        began = time.time()
        try:
            screens(1)
        except (GLib.Error, RuntimeError) as e:
            say("STOPPED", str(e)[60:120])
        died = None
        if after:
            worker.join(40)
            shell.poll() is not None and say("dead before the end of it")
        began_wait = time.time()
        while time.time() < began_wait + 6:
            if shell.poll() is not None:
                died = round((time.time() - began) * 1000); break
            time.sleep(0.001)
        time.sleep(0.5)
        for line in open(f"{DIR}/watch.txt"):
            f = line.split("\t")
            if f[0] == "sig" and float(f[1]) > began and (f[-1].strip() != "NameOwnerChanged" or not any(n[0] == "NameOwnerChanged" for n in note)):
                say(f[-1].strip(), round((float(f[1]) - began) * 1000))
        say("dead after ms", died)
    except (GLib.Error, RuntimeError) as e:
        say("RIG", str(e)[:120])
    seen.kill()
    code = shell.poll()
    res("SECOND", VARIANT, os.environ.get("MALLOC_PERTURB_") and "strict" or "plain", "ALIVE" if code is None else f"CRASHED {code}", *note)


def second():
    global hand
    kind, what = VARIANT.split(":")
    make = {"direct": Ei, "portal": ByPortal}[kind]
    shell = boot(["us", "de", "fr", "pl"])
    note = []
    say = lambda *a: note.append(a)
    screens(1)
    try:
        one = make()
        say("sign", sign())
        say("captures", one.captures())
        ended = lambda: 2 in one.seen
        if what == "disable":
            one.do("Disable"); time.sleep(0.5)
            say("sign", sign()); say("captures", one.captures())
            say("changes", *changes(shell, 20))
            one.renew()
            say("sign", sign()); say("captures again", one.captures()); say("changes", *changes(shell, 20)); say("captures again", one.captures())
            for _ in range(5):
                one.do("Disable"); time.sleep(0.2); one.renew()
            say("captures after 5 times", one.captures())
        elif what == "enable-only":
            one.do("Disable"); time.sleep(0.5); one.do("Enable"); time.sleep(0.5)
            say("sign", sign()); say("captures again", one.captures())
        elif what == "disable-lock":
            one.do("Disable"); time.sleep(0.5)
            lock(True); time.sleep(1); say("GNOME ended it", ended()); lock(False); time.sleep(1)
            say("changes", *changes(shell, 20))
            one.renew()
            say("sign", sign()); say("captures again", one.captures())
        elif what == "leave-lock":
            one.leave()
            lock(True); time.sleep(1); lock(False); time.sleep(1)
            say("sign", sign()); say("changes", *changes(shell, 20))
        elif what == "disable-leave-lock":
            one.do("Disable"); time.sleep(0.5); one.leave()
            lock(True); time.sleep(1); lock(False); time.sleep(1)
            say("sign", sign()); say("changes", *changes(shell, 20))
        elif what == "screens":
            screens(2); time.sleep(1)
            say("GNOME ended it", ended()); say("sign", sign())
            try:
                one.do("Disable")
            except (GLib.Error, RuntimeError) as e:
                say("Disable", str(e)[:60])
            time.sleep(0.5)
            one.renew(); say("sign", sign()); say("captures at the new edge", one.captures())
            say("changes", *changes(shell, 20)); say("captures again", one.captures())
        elif what == "second-beside":
            one.do("Disable"); time.sleep(0.5)
            two = make(); say("the second captures", two.captures()); say("changes", *changes(shell, 20)); say("the second captures", two.captures())
        elif what.startswith(("drop", "keep")):
            how, then = what.split("/")
            began = time.monotonic()
            if how.endswith("screens"):
                screens(2)
                time.sleep(0.3)
            if "disable" in how:
                one.do("Disable")
            if "eis" in how or "both" in how:
                one.over = True; one.thread.join(); one.ei.ei_unref(one.ctx)
            if "slow" in how:
                time.sleep(1.5)
            if "both" in how or "bus" in how:
                one.bus.close_sync(None)
            gone = comes(lambda: sign() == 0, 5)
            say("sign gone", gone, "after ms", round((time.monotonic() - began) * 1000))
            if then == "again":
                two = make()
                say("the next captures", two.captures()); say("sign", sign())
                say("changes", *changes(shell, 20)); say("the next captures", two.captures())
            else:
                say("changes", *changes(shell, 20))
        elif what == "sign":
            look = lambda: js("(() => { const p = Main.panel.statusArea, r = p.quickSettings._remoteAccess, s = p.screenSharing, out = [global._signs]; for (const i of [r, s]) out.push(i ? [i.visible, i._indicator?.visible, i._sharedIndicator?.visible, i._handles ? [...i._handles].length : '-'].join('/') : 'none'); return out.join(' '); })()")
            say("with the hand", look())
            call(REMOTE, hand.session if hasattr(hand, "session") else hand.path, REMOTE + ".Session", "Stop"); time.sleep(0.5)
            say("the hand gone", look())
            one.do("Disable"); time.sleep(0.5); say("disabled", look())
            one.over = True; one.thread.join(); one.ei.ei_unref(one.ctx); time.sleep(0.5); say("EIS gone", look())
            one.bus.close_sync(None); time.sleep(0.5); say("all gone", look())
            globals()["hand"] = Mouse(); say("a hand", look())
        elif what == "what":
            context = GLib.MainContext.default()

            def tell(name, act):
                one.story.clear(); one.told.clear()
                began = time.monotonic()
                act()
                end = time.monotonic() + 1.5
                while time.monotonic() < end:
                    context.iteration(False); time.sleep(0.002)
                both = sorted(one.story + [(t, "BUS " + m) for t, m in one.told])
                res("WHAT", name, "| keymaps", keymaps(), "| thread", one.thread.is_alive(), "| seen", len(one.seen), one.seen[-4:], "|", *[f"{round((t - began) * 1000)} {m};" for t, m in both])
            tell("nothing", lambda: 1)
            for _ in range(3):
                tell("new keymap", lambda: activate(3)); tell("new keymap back", lambda: activate(0))
            tell("a second screen comes", lambda: screens(2)); tell("a new keymap then", lambda: activate(3)); tell("the second screen goes", lambda: screens(1))
            one.do("Disable"); one.renew()
            tell("a second screen comes, enabled again", lambda: screens(2))

            def bigger():
                to = "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig", "org.gnome.Mutter.DisplayConfig"
                serial, monitors, *_ = call(*to, "GetCurrentState")
                monitors.sort()
                m = monitors[0]
                res("WHAT modes", len(m[1]), [(x[0], x[5]) for x in m[1]][:4])
                call(*to, "ApplyMonitorsConfig", "(uua(iiduba(ssa{sv}))a{sv})", serial, 1, [(0, 0, 2.0 if 2.0 in m[1][0][5] else m[1][0][5][-1], 0, True, [(m[0][0], m[1][0][0], {})])], {})
            tell("the screen gets another size", bigger)
        elif what == "race":
            told = subprocess.Popen(["gdbus", "monitor", "--session", "--dest", "org.gnome.ScreenSaver"], stdout=subprocess.PIPE, text=True)
            times = []

            def read():
                for line in told.stdout:
                    if "Changed" in line or "WakeUp" in line:
                        times.append((time.monotonic(), line.strip()[-60:]))
            threading.Thread(target=read, daemon=True).start()
            time.sleep(1)
            start_ = time.monotonic()
            lock(True); time.sleep(1)
            say("signals after ms", [(round((t - start_) * 1000), l) for t, l in times]); say("ended after ms", round((one.at.get(2, 0) - start_) * 1000))
            told.kill()
        else:
            raise SystemExit("unknown " + what)
    except (GLib.Error, RuntimeError) as e:
        say("STOPPED", str(e)[:120])
    code = shell.poll()
    res("SECOND", VARIANT, "ALIVE" if code is None else f"CRASHED {code}", *note)


def main():
    if VARIANT.startswith("gone:"):
        return gone()
    if VARIANT.startswith("fresh:"):
        return fresh()
    if VARIANT.startswith("end:"):
        return endings()
    if VARIANT.startswith("rd:"):
        return control()
    if VARIANT.startswith("relock:"):
        return relock()
    if ":" in VARIANT and not VARIANT.startswith("lock"):
        return second()
    if VARIANT == "when":
        return when()
    if VARIANT.startswith("locks"):
        return locks(int(VARIANT[5]))
    shell = boot(["us", "de", "fr", "pl"])
    note = []
    if VARIANT == "nothing":
        pass
    elif VARIANT == "killed":
        child = subprocess.Popen([sys.executable, "-u", __file__], env={**os.environ, "VARIANT": "child"}, stdout=subprocess.PIPE, text=True)
        child.stdout.readline()
        note.append(("sign", sign()))
        child.send_signal(signal.SIGKILL)
        child.wait()
        time.sleep(1.5)
    elif VARIANT == "child":
        pass
    elif VARIANT.startswith("lock"):
        one = Ei()
        if VARIANT != "lock":
            one.end(VARIANT.split(":")[1])
        lock(True)
        note.append(("GNOME ended it", 2 in one.seen))
        lock(False)
        time.sleep(1)
    else:
        one = Ei()
        note.append(("sign", sign()))
        one.end(VARIANT if VARIANT != "open" else "")if VARIANT != "open" else None
        note.append(("sign after", sign()))
    before = keymaps()
    n, code = changes(shell, 40)
    if code is None:
        note.append(("keymaps", keymaps() - before))
        if VARIANT == "disable":
            one.do("Enable")
            time.sleep(0.3)
            note.append(("sign again", sign()))
            hand = Mouse()
            hand.to(WIDTH // 2, HEIGHT // 2)
            hand.push()
            note.append(("captures again", comes(lambda: 9 in one.seen, 3)))
            hand.rest()
    res("ORDER", VARIANT, os.environ.get("MALLOC_PERTURB_") and "strict" or "plain", "| changes", n, "|", "ALIVE" if code is None else f"CRASHED {code}", *note)


def when():
    shell = boot(["us"])
    one = Ei()
    if os.environ.get("DBUS_SYSTEM_BUS_ADDRESS"):
        res("WHEN interface", *[m.strip()[:90] for m in call(CAPTURE, one.session, "org.freedesktop.DBus.Introspectable", "Introspect")[0].split("\n") if "<method" in m])

    def count(what, act, pause=1.0):
        before, added = keymaps(), one.seen.count(5)
        try:
            act()
            time.sleep(pause)
            res("WHEN", what, "| new keymaps", keymaps() - before, "| new keyboards of the capture", one.seen.count(5) - added)
        except (GLib.Error, RuntimeError, OSError, subprocess.CalledProcessError) as e:
            res("WHEN", what, "| failed", str(e)[:150])
        if shell.poll() is not None:
            res("WHEN GNOME IS DEAD after", what)
            raise SystemExit
    count("one layout, 10 s of nothing", lambda: time.sleep(10))
    count("one layout, chosen again", lambda: activate(0))
    hand = []
    count("a virtual keyboard", lambda: hand.append(Mouse()))
    count("a virtual keyboard types", lambda: [hand[0].do("NotifyKeyboardKeycode", "(ub)", 30, d) for d in (True, False)])
    count("Caps Lock, Num Lock", lambda: [hand[0].do("NotifyKeyboardKeycode", "(ub)", c, d) for c in (58, 58, 69, 69) for d in (True, False)])

    def plug():
        import evdev
        global plugged
        plugged = evdev.UInput(name="another keyboard")
        time.sleep(2)
        res("WHEN devices of the seat", js("imports.gi.Clutter.get_default_backend().get_default_seat().list_devices().map(d => d.get_device_name())"))
    count("another keyboard plugged in", plug)
    count("option compose:ralt", lambda: subprocess.run(["gsettings", "set", "org.gnome.desktop.input-sources", "xkb-options", "['compose:ralt']"], check=True))
    count("option away", lambda: subprocess.run(["gsettings", "set", "org.gnome.desktop.input-sources", "xkb-options", "[]"], check=True))
    count("a second layout added", lambda: sources("us", "de"))
    for i in 1, 0, 1, 0:
        count(f"two layouts, to number {i + 1}", lambda: activate(i))
    count("a third layout added", lambda: sources("us", "de", "fr"))
    for i in 1, 2, 0, 2, 1, 0:
        count(f"three layouts, to number {i + 1}", lambda: activate(i))
    count("a fourth layout added", lambda: sources("us", "de", "fr", "pl"))
    for i in 1, 2, 3, 2, 3, 0:
        count(f"four layouts, to number {i + 1}", lambda: activate(i))
    count("a layout removed", lambda: sources("us", "de", "fr"))
    count("three layouts without us: set", lambda: sources("de", "fr", "pl"))
    for i in 1, 2, 0:
        count(f"three layouts without us, to number {i + 1}", lambda: activate(i))
    count("four layouts without us: set", lambda: sources("de", "fr", "pl", "es"))
    for i in 1, 2, 3, 0:
        count(f"four layouts without us, to number {i + 1}", lambda: activate(i))
    count("back to one", lambda: sources("us"))
    count("us and Chinese by ibus: set", lambda: sources("us", ("ibus", "libpinyin")), 6)
    for i in 1, 0, 1, 0:
        count(f"us and ibus, to number {i + 1}", lambda: activate(i), 3)
    count("us, de, ibus: set", lambda: sources("us", "de", ("ibus", "libpinyin")), 4)
    for i in 1, 2, 0, 2, 1:
        count(f"us, de, ibus, to number {i + 1}", lambda: activate(i), 3)
    count("back to one", lambda: sources("us"))
    count("a second screen size", lambda: js("1"))


def locks(layouts):
    """The capture is opened again after each unlock, so each lock ends one."""
    shell = boot(["us", "de", "fr", "pl"][:layouts])
    before = keymaps()
    ended = n = 0
    try:
        for n in range(60):
            one = Ei()
            lock(True)
            time.sleep(0.3)
            ended += 2 in one.seen
            lock(False)
            if layouts > 1:
                activate(n % min(layouts, 3))
            time.sleep(0.2)
            js("1")
            n += 1
    except (GLib.Error, RuntimeError) as e:
        res("LOCKS", layouts, str(e)[:120])
    time.sleep(1)
    alive = shell.poll() is None
    res("LOCKS", os.environ.get("MALLOC_PERTURB_") and "strict" or "plain", "| layouts", layouts, "| locks", n, "| captures that GNOME ended", ended, "| new keymaps", keymaps() - before if alive else "?", "|", "ALIVE" if alive else "CRASHED")


if VARIANT == "child":
    kept = Ei()
    print("there", flush=True)
    time.sleep(600)
else:
    run(main)

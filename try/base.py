# SPDX-License-Identifier: GPL-3.0-only
"""Drags on GNOME Shell without a screen: what do the edge, XdndSelection and Escape do?

The hand on the mouse is RemoteDesktop.NotifyPointer*. The capture is Mutter's InputCapture, the
interface behind the portal. Escape comes from a second RemoteDesktop session, through libei.
"""
import ctypes as C
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import traceback

import gi
from gi.repository import Gio, GLib
from Xlib import X, display as xdisplay
from Xlib.protocol import event as xevent

OUT = "/tmp/try/out"
FILE = "/tmp/try/from/drag-me.txt"
HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1280, 720
LEFT = 0x110
T0 = time.monotonic()
answers = []


def log(*words):
    print("%9.1f" % ((time.monotonic() - T0) * 1000), *words, flush=True)


def answer(key, what, value):
    """One result. `value` is what was seen, not what was hoped for."""
    line = "ANSWER %-4s %-72s %s" % (key, what, value)
    answers.append(line)
    log(line)


# --- libei, only what is needed

ei = C.CDLL("libei.so.1")
for name in ("ei_new_receiver", "ei_new_sender", "ei_get_event", "ei_event_get_seat", "ei_event_get_device",
             "ei_device_ref", "ei_event_unref"):
    getattr(ei, name).restype = C.c_void_p
ei.ei_new_receiver.argtypes = ei.ei_new_sender.argtypes = [C.c_void_p]
ei.ei_configure_name.argtypes = [C.c_void_p, C.c_char_p]
ei.ei_setup_backend_fd.argtypes = [C.c_void_p, C.c_int]
ei.ei_seat_bind_capabilities.argtypes = [C.c_void_p]
for name in ("ei_dispatch", "ei_get_event", "ei_event_get_type", "ei_event_get_seat", "ei_event_get_device",
             "ei_event_unref", "ei_device_ref", "ei_event_button_get_button", "ei_event_button_get_is_press",
             "ei_event_keyboard_get_key", "ei_event_keyboard_get_key_is_press", "ei_event_pointer_get_dx", "ei_now"):
    getattr(ei, name).argtypes = [C.c_void_p]
ei.ei_event_button_get_is_press.restype = ei.ei_event_keyboard_get_key_is_press.restype = C.c_bool
ei.ei_event_pointer_get_dx.restype = C.c_double
ei.ei_now.restype = C.c_uint64
ei.ei_device_has_capability.argtypes = [C.c_void_p, C.c_int]
ei.ei_device_has_capability.restype = C.c_bool
ei.ei_device_start_emulating.argtypes = [C.c_void_p, C.c_uint32]
ei.ei_device_keyboard_key.argtypes = [C.c_void_p, C.c_uint32, C.c_bool]
ei.ei_device_pointer_motion.argtypes = [C.c_void_p, C.c_double, C.c_double]
ei.ei_device_button_button.argtypes = [C.c_void_p, C.c_uint32, C.c_bool]
ei.ei_device_frame.argtypes = [C.c_void_p, C.c_uint64]
POINTER, KEYBOARD, SCROLL, BUTTON = 1, 4, 16, 32


class Ei:
    def __init__(self, fd, sender):
        self.sender = sender
        self.ctx = (ei.ei_new_sender if sender else ei.ei_new_receiver)(None)
        ei.ei_configure_name(self.ctx, b"try")
        assert ei.ei_setup_backend_fd(self.ctx, fd) == 0
        self.keyboard = self.pointer = self.buttons = None
        self.seen = []

    def dispatch(self):
        ei.ei_dispatch(self.ctx)
        while ev := ei.ei_get_event(self.ctx):
            kind = ei.ei_event_get_type(ev)
            if kind == 3:  # seat added
                caps = [KEYBOARD, POINTER, BUTTON] if self.sender else [KEYBOARD, POINTER, BUTTON, SCROLL]  # Mutter wants all three for a pointer
                ei.ei_seat_bind_capabilities(ei.ei_event_get_seat(ev), *[C.c_int(c) for c in caps], C.c_void_p(None))
            elif kind == 8 and self.sender:  # device resumed
                device = ei.ei_event_get_device(ev)
                if ei.ei_device_has_capability(device, KEYBOARD):
                    self.keyboard = ei.ei_device_ref(device)
                    ei.ei_device_start_emulating(self.keyboard, 1)
                elif ei.ei_device_has_capability(device, POINTER):
                    self.pointer = ei.ei_device_ref(device)
                    ei.ei_device_start_emulating(self.pointer, 1)
            elif kind == 300:
                self.seen.append("motion")
            elif kind == 500:
                what = "press" if ei.ei_event_button_get_is_press(ev) else "release"
                self.seen.append(what)
                log("  capture gets: button %#x %s" % (ei.ei_event_button_get_button(ev), what))
            elif kind == 700:
                what = "press" if ei.ei_event_keyboard_get_key_is_press(ev) else "release"
                self.seen.append("key " + what)
                log("  capture gets: key %d %s" % (ei.ei_event_keyboard_get_key(ev), what))
            elif kind == 2:
                log("  libei: disconnected")
            ei.ei_event_unref(ev)

    def click(self, down):
        ei.ei_device_button_button(self.pointer, LEFT, down)
        ei.ei_device_frame(self.pointer, ei.ei_now(self.ctx))
        ei.ei_dispatch(self.ctx)
        log("libei hand: button", "down" if down else "up")

    def step(self, dx):
        ei.ei_device_pointer_motion(self.pointer, dx, 0.0)
        ei.ei_device_frame(self.pointer, ei.ei_now(self.ctx))

    def escape(self):
        for down in (True, False):
            ei.ei_device_keyboard_key(self.keyboard, 1, down)
            ei.ei_device_frame(self.keyboard, ei.ei_now(self.ctx))
        ei.ei_dispatch(self.ctx)


# --- the main loop, by hand

context = GLib.MainContext.default()
eis = []
apps = []


def turn():
    while context.iteration(False):
        pass
    for e in eis:
        e.dispatch()
    for app in apps:
        app.read()


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        turn()
        time.sleep(0.001)


def wait(what, condition, timeout=5.0, must=True):
    start = time.monotonic()
    while time.monotonic() < start + timeout:
        turn()
        if condition():
            return True
        time.sleep(0.001)
    if must:
        raise RuntimeError("no " + what)
    return False


class App:
    def __init__(self, name, argv, env):
        self.name, self.lines, self.rest = name, [], b""
        self.err = open("%s/%s.err" % (OUT, name), "w")
        self.p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=self.err, env=env)
        os.set_blocking(self.p.stdout.fileno(), False)
        apps.append(self)

    def read(self):
        data = self.p.stdout.read()
        if not data:
            return
        *lines, self.rest = (self.rest + data).split(b"\n")
        for line in lines:
            self.lines.append(line.decode())
            log("  %s says: %s" % (self.name, line.decode()))

    def count(self, start):
        return sum(line.startswith(start) for line in self.lines)


# --- the desktop

shell_log = open(OUT + "/shell.log", "w")
as_unit = []
if os.environ.get("PART") == "no-xwayland":
    keep = ["%s=%s" % (k, os.environ[k]) for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")]
    as_unit = ["env", "-u", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR=/run/user/%d" % os.getuid(),
               "systemd-run", "--user", "--scope", "-q", "--", "env"] + keep
for features in [os.environ.get("FEATURES")]:
    if features:
        subprocess.run(["gsettings", "set", "org.gnome.mutter", "experimental-features", features], check=True)
if "dock" in os.environ.get("MORE", ""):
    subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", "['ubuntu-dock@ubuntu.com']"], check=True)
if "ding" in os.environ.get("MORE", ""):
    home = os.environ["HOME"]
    os.makedirs(home + "/Desktop"), os.makedirs(home + "/.config", exist_ok=True)
    open(home + "/.config/user-dirs.dirs", "w").write('XDG_DESKTOP_DIR="$HOME/Desktop"\n')
    for name, size in {"a.txt": 10, "big one.bin": 3 << 20, "c%20.dat": 200000, "d \u00fcber #1.txt": 5000, "e.txt": 0}.items():
        open(home + "/Desktop/" + name, "wb").write(os.urandom(size))
    subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", "['ding@rastersoft.com']"], check=True)
helped = subprocess.run(["gnome-shell", "--help"], capture_output=True, text=True).stdout
shell = subprocess.Popen(
    as_unit + ["gnome-shell", "--headless"] + ["--wayland"] * ("--wayland " in helped) + [ "--unsafe-mode", "--virtual-monitor", os.environ.get("SIZE") or "%dx%d" % (W, H)] + ["--virtual-monitor", os.environ.get("SIZE2") or "%dx%d" % (W, H)] * (os.environ.get("PARTS") == "wrong" or "two" in os.environ.get("MORE", "")) + [
     "--wayland-display", "wayland-try"], stdout=shell_log, stderr=subprocess.STDOUT)
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def call(name, path, iface, method, sig=None, args=(), fds=False, on=None):
    v = GLib.Variant(sig, args) if sig else None
    if fds:
        res, fdl = (on or bus).call_with_unix_fd_list_sync(name, path, iface, method, v, None, 0, 10000, None, None)
        return fdl.get(res.unpack()[0])
    return (on or bus).call_sync(name, path, iface, method, v, None, 0, 10000, None).unpack()


def js(code):
    ok, text = call("org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell", "Eval", "(s)", (code,))
    if not ok:
        raise RuntimeError("Eval: " + text)
    return json.loads(text) if text else None


def owned(name):
    return call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", "(s)",
                (name,))[0]


def shot(name):
    try:
        call("org.gnome.Shell.Screenshot", "/org/gnome/Shell/Screenshot", "org.gnome.Shell.Screenshot",
             "Screenshot", "(bbs)", (True, False, "%s/%s.png" % (OUT, name)))
    except GLib.Error as e:
        log("no picture:", e.message)


def frame(title):
    return js("(() => { const w = global.get_window_actors().map(a => a.meta_window)"
              ".find(w => w.title === %s); if (!w) return null;"
              "const r = w.get_frame_rect(); return [r.x, r.y, r.width, r.height]; })()" % json.dumps(title))


def place(title, x, y):
    js("(() => { const w = global.get_window_actors().map(a => a.meta_window)"
       ".find(w => w.title === %s); w.move_frame(true, %d, %d); w.raise(); return 1; })()" % (json.dumps(title), x, y))
    pump(0.3)


class Mouse:
    IFACE = "org.gnome.Mutter.RemoteDesktop.Session"

    def __init__(self):
        flags = Gio.DBusConnectionFlags
        self.bus = Gio.DBusConnection.new_for_address_sync(
            os.environ["DBUS_SESSION_BUS_ADDRESS"],
            flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None)
        self.pushing, self.sent = False, 0
        self.path = call("org.gnome.Mutter.RemoteDesktop", "/org/gnome/Mutter/RemoteDesktop",
                         "org.gnome.Mutter.RemoteDesktop", "CreateSession", on=self.bus)[0]
        self.do("Start")

    def do(self, method, sig=None, args=(), fds=False):
        return call("org.gnome.Mutter.RemoteDesktop", self.path, self.IFACE, method, sig, args, fds, self.bus)

    def by(self, dx, dy):
        self.do("NotifyPointerMotionRelative", "(dd)", (dx, dy))

    def keep_pushing(self, step=4):
        """From a thread of its own: outward, `step` px every 2 ms, until stop()."""
        def work():
            due = time.monotonic()
            while self.pushing:
                self.by(step, 0)
                self.sent += 1
                due = max(due + 0.002, time.monotonic() - 0.002)
                time.sleep(max(0, due - time.monotonic()))
        self.pushing = True
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()

    def stop(self):
        if self.pushing:
            self.pushing = False
            self.thread.join()

    def key(self, name, code, down):
        log("hand:", name, "down" if down else "up")
        self.do("NotifyKeyboardKeycode", "(ub)", (code, down))
        pump(0.05)

    def where(self):
        return js("global.get_pointer()")

    def to(self, x, y):
        for _ in range(200):
            px, py, _mods = self.where()
            dx, dy = x - px, y - py
            if abs(dx) < 1 and abs(dy) < 1:
                return
            self.by(max(-25, min(25, dx)), max(-25, min(25, dy)))
            pump(0.006)
        raise RuntimeError("the pointer does not get to %s,%s, it is at %s" % (x, y, self.where()))

    def button(self, down):
        log("hand: button", "down" if down else "up")
        self.do("NotifyPointerButton", "(ib)", (LEFT, down))
        pump(0.05)


class Edge:
    """The capture at the right edge."""
    IFACE = "org.gnome.Mutter.InputCapture.Session"

    def __init__(self):
        self.path = call("org.gnome.Mutter.InputCapture", "/org/gnome/Mutter/InputCapture",
                         "org.gnome.Mutter.InputCapture", "CreateSession", "(u)", (1 | 2,))[0]
        self.activated, self.at, self.active = 0, None, False
        bus.signal_subscribe("org.gnome.Mutter.InputCapture", self.IFACE, None, self.path, None, 0, self.on_signal)
        self.ei = Ei(self.do("ConnectToEIS", fds=True), sender=False)
        eis.append(self.ei)
        pump(0.3)
        serial, zones = self.do("GetZones")
        log("zones:", zones)
        self.do("AddBarrier", "(u(iiii))", (serial, (W, 0, W, H)))
        self.do("Enable")

    def on_signal(self, _bus, _sender, _path, _iface, name, params):
        log("  capture signal:", name, params.unpack())
        if name == "Activated":
            self.activated += 1
            self.at = params.unpack()[2]
            self.active = True
        elif name in ("Deactivated", "Disabled"):
            self.active = False

    def do(self, method, sig=None, args=(), fds=False):
        return call("org.gnome.Mutter.InputCapture", self.path, self.IFACE, method, sig, args, fds)

    def release(self, inside=1, quiet=False):
        x, y = self.at
        self.active = False  # before the call: an Activated may come with its answer
        self.do("Release", "(a{sv})", ({"cursor_position": GLib.Variant("(dd)", (x - inside, y))},))
        if not quiet:
            log("capture: Release, the pointer is at", mouse.where())

    def push(self, must=True):
        """Moves outward until the capture starts."""
        before = self.activated
        for _ in range(100):
            mouse.by(20, 0)
            pump(0.008)
            if self.activated > before:
                return True
        if must:
            raise RuntimeError("no Activated at the edge")
        return False


class List:
    """An X11 client. Its window is never shown, so it cannot be under the pointer."""

    def __init__(self, name):
        self.d = xdisplay.Display(name)
        root = self.d.screen().root
        self.w = root.create_window(0, 0, 1, 1, 0, X.CopyFromParent)
        self.xdnd = self.d.get_atom("XdndSelection")
        self.prop = self.d.get_atom("TRY")
        self.d.flush()

    def ask(self, target="text/uri-list", quiet=False):
        owner = self.d.get_selection_owner(self.xdnd)
        start = time.monotonic()
        self.w.delete_property(self.prop)
        self.w.convert_selection(self.xdnd, self.d.get_atom(target), self.prop, X.CurrentTime)
        self.d.flush()
        result = "timeout"
        while time.monotonic() < start + 1.0:
            turn()
            if not self.d.pending_events():
                time.sleep(0.0005)
                continue
            ev = self.d.next_event()
            if isinstance(ev, xevent.SelectionNotify):
                if ev.property == X.NONE:
                    result = None
                else:
                    p = self.w.get_full_property(self.prop, X.AnyPropertyType)
                    result = [self.d.get_atom_name(a) for a in p.value] if target == "TARGETS" else bytes(p.value)
                break
        if not quiet:
            mapped = self.w.get_attributes().map_state != X.IsUnmapped
            log("list: %s -> %s in %.1f ms (owner %s, our window shown: %s)" % (
                target, "REFUSED" if result is None else result, (time.monotonic() - start) * 1000,
                "none" if owner == X.NONE else hex(owner.id), mapped))
        return result


def has_file(data):
    return isinstance(data, bytes) and b"drag-me.txt" in data


def middle(title):
    x, y, w, h = frame(title)
    return x + w // 2, y + 30 + h // 2


def start_drag(app=None, ready=has_file):
    app = app or source
    mouse.to(*middle(app.name))
    n = app.count("drag-begin")
    mouse.button(True)
    for _ in range(6):
        mouse.by(8, 0)
        pump(0.02)
    wait("drag-begin", lambda: app.count("drag-begin") > n)
    if lister:
        wait("the list", lambda: ready(lister.ask(quiet=True)), 2, must=False)


def escape_and_wait(limit=1.0, step=0):
    """Sends Escape; milliseconds until the list is refused, or None."""
    start = time.monotonic()
    if step:
        hand.step(step)
    hand.escape()
    log("Escape sent through libei")
    while time.monotonic() < start + limit:
        if lister.ask(quiet=True) is None:
            ms = (time.monotonic() - start) * 1000
            log("list refused %.1f ms after Escape" % ms)
            return ms
    log("the list is still there %.0f ms after Escape" % (limit * 1000))
    return None


def scene(name):
    log("")
    log("=== " + name)


def clean():
    """Nothing held, no capture, no drag."""
    mouse.stop()
    pump(0.05)
    if edge.active:
        edge.release()
    if mouse.where()[2] & 256:
        mouse.button(False)
    hand.escape()
    pump(0.15)


ONLY = os.environ.get("ONLY", "").split()


def run(name, what):
    if ONLY and name.split()[0] not in ONLY:
        return
    scene(name)
    try:
        what()
    except Exception as e:  # the next scene still runs
        answers.append("BROKEN %s: %s" % (name, e))
        log("BROKEN", name, e)
        traceback.print_exc()
        shot("broken-" + name.split()[0])
    try:
        clean()
    except Exception as e:
        log("clean:", e)


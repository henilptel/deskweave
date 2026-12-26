import ctypes
import json
import os
import socket
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + "/scripts")
from desktop_test import DIR, log, Daemon, FarMouse, check, comes, far_screen, lines, pair, run, start, wait

HEIGHT = 720
ENTER, ESCAPE, TAB, SPACE, SHIFT, META = 28, 1, 15, 57, 42, 125
BACKEND, PORTAL = "xdg-desktop-portal-kde", "/xdg-desktop-portal( |$)"


class Hand:
    """The mouse and the keyboard of the user, through KWin's protocol for tests (`org_kde_kwin_fake_input`)."""

    def __init__(self, path):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(10)
        self.socket.connect(path)
        self.next = 3
        self.send(1, 1, struct.pack("=I", 2))  # get_registry
        self.fake = None
        self.settle()
        if not self.fake:
            raise RuntimeError("KWin has no fake input")
        self.send(self.fake, 0, self.text("test") + self.text("test"))
        self.settle()

    @staticmethod
    def text(text):
        data = text.encode() + b"\0"
        return struct.pack("=I", len(data)) + data + bytes(-len(data) % 4)

    def send(self, to, what, data=b""):
        self.socket.sendall(struct.pack("=II", to, (8 + len(data)) << 16 | what) + data)

    def read(self, size):
        data = b""
        while len(data) < size:
            more = self.socket.recv(size - len(data))
            if not more:
                raise RuntimeError("KWin has ended")
            data += more
        return data

    def settle(self):
        """Until KWin has done all that was sent."""
        done, self.next = self.next, self.next + 1
        self.send(1, 0, struct.pack("=I", done))
        while True:
            source, what = struct.unpack("=II", self.read(8))
            data = self.read((what >> 16) - 8)
            if source == done:
                return
            if source == 1 and not what & 0xffff:
                raise RuntimeError(f"KWin: {data}")
            if source == 2 and b"org_kde_kwin_fake_input\0" in data:
                self.fake, self.next = self.next, self.next + 1
                name, version = data[:4], min(4, struct.unpack("=I", data[-4:])[0])
                self.send(2, 0, name + self.text("org_kde_kwin_fake_input") + struct.pack("=II", version, self.fake))

    def by(self, dx, dy):
        self.send(self.fake, 1, struct.pack("=ii", int(dx * 256), int(dy * 256)))
        self.settle()

    def to(self, x, y):
        self.send(self.fake, 9, struct.pack("=ii", int(x * 256), int(y * 256)))
        self.settle()

    def keys(self, *codes):
        """Presses them, and lets them go again."""
        for down, order in (1, codes), (0, reversed(codes)):
            for code in order:
                self.send(self.fake, 10, struct.pack("=II", code, down))
            self.settle()
            time.sleep(0.03)

    def push(self, dx, condition, limit):
        def pushed():
            self.by(dx, 0)
            return condition()
        return comes(pushed, limit)




ROUNDS = int(os.environ.get("ROUNDS", "100"))
A, B_KEY, ALT, CTRL = 30, 48, 56, 29


SKEW = 0


def ahead():
    return lines("A", "kvm: driving") - lines("A", "the pointer is back")


def driving():
    return ahead() > SKEW


def capture(daemon):
    return daemon.cli("kvm").partition("capture ")[2].splitlines()[0]


def press(code, down):
    hand.send(hand.fake, 10, struct.pack("=II", code, down)); hand.settle()


def button(down):
    hand.send(hand.fake, 2, struct.pack("=II", 0x110, down)); hand.settle()


def there(far, code):
    keys = ctypes.create_string_buffer(32)
    far.x.XQueryKeymap(far.display, keys)
    code += 8
    return bool(keys.raw[code // 8] >> (code % 8) & 1)


def at_home(code):
    """How often the program here got it pressed."""
    text = open(f"{DIR}/wev.log", errors="replace").read()
    return text.count(f"key: {code + 8}; state: 1")


def tap_goes(far, code, away):
    """Holds the key until it is seen in the right place. And it must not be in the other one."""
    before = at_home(code)
    press(code, 1)
    came = comes(lambda: there(far, code) if away else at_home(code) > before, 2)
    wrong = at_home(code) > before if away else there(far, code)
    press(code, 0)
    gone = comes(lambda: not there(far, code), 2)
    return came and gone and not wrong


def cross(far, y, held=None):
    hand.to(1200, y)
    time.sleep(0.6)
    if held:
        press(held, 1)
    good = hand.push(4, driving, 2)
    if held:
        press(held, 0)
    if not good:
        return None
    time.sleep(0.05)
    return far.where()


def home(far=None):
    time.sleep(0.55)
    return hand.push(-4, lambda: not driving(), 5)


def rounds(far, what, n, held=None):
    good = heights = away = back = 0
    for i in range(n):
        y = 40 + i * 53 % 640
        came = cross(far, y, held)
        if came is None:
            log("ZZ round", i, "not over"); hand.push(-4, lambda: not driving(), 2)
            continue
        heights += abs(came - y / (HEIGHT - 1)) < 0.01
        k = tap_goes(far, A, True); away += k
        h = home()
        b = h and tap_goes(far, B_KEY, False)
        if held:  # the pointer rests at the edge
            time.sleep(0.3)
            b = b and tap_goes(far, B_KEY, False)
        back += bool(b)
        good += bool(h and k and b)
        if not (h and k and b):
            log("ZZ round", i, "home", h, "key away", k, "key home", b)
    check(f"{what}: {n} times", good == n and heights == n, f"good {good} heights {heights} keys away {away} keys home {back}")


def lock(locked):
    saver = ["org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver."]
    ask = lambda what: subprocess.run(["dbus-send", "--session", "--print-reply", f"--dest={saver[0]}", saver[1], saver[2] + what],
                                      capture_output=True, text=True).stdout
    if locked:
        if os.path.exists("/tmp/unlock"):
            os.remove("/tmp/unlock")
        ask("Lock")
    else:
        open("/tmp/unlock", "w").close()
    wait("lock" if locked else "unlock", lambda: f"boolean {str(locked).lower()}" in ask("GetActive"))


def start_kwin():
    global hand
    path = os.environ["XDG_RUNTIME_DIR"] + "/wayland-try"
    if os.path.exists(path):
        os.remove(path)
    kwin = start("kwin", ["kwin_wayland", "--virtual", "--width", "1280", "--height", str(HEIGHT), "--socket", "wayland-try"],
                 QT_QUICK_BACKEND="software", KWIN_WAYLAND_NO_PERMISSION_CHECKS="1")
    wait("KWin", lambda: os.path.exists(path), 60)
    hand = Hand(path)
    return kwin


def wev():
    p = start("wev", ["stdbuf", "-oL", "wev"], WAYLAND_DISPLAY="wayland-try")
    wait("wev has the keyboard", lambda: lines("wev", "wl_keyboard] enter"))
    return p


def main():
    what = sys.argv[2:]
    start("pipewire", ["pipewire"])
    kwin = start_kwin()
    env = dict(WAYLAND_DISPLAY="wayland-try", QT_QUICK_BACKEND="software", KDE_FULL_SESSION="true", KDE_SESSION_VERSION="5")
    subprocess.run(["dbus-update-activation-environment", "XDG_CURRENT_DESKTOP=KDE", "XDG_SESSION_TYPE=wayland",
                    *(f"{k}={v}" for k, v in env.items())], check=True)
    probe = wev()
    a, b = Daemon("A", 1826, **env), Daemon("B", 1827, **far_screen())
    id_a, id_b, linked = pair(a, b)
    b.cli("allow", id_a, "be-controlled")
    a.cli("kvm", "place", id_b, "right")
    far = FarMouse(":77")
    began = time.monotonic()
    a.cli("allow", id_b, "control")
    check("it captures, and nobody is asked", comes(lambda: capture(a).startswith("wayland"), 20), f"{capture(a)} after {time.monotonic() - began:.1f} s")
    check("with strips", comes(lambda: lines("A", "a strip at the"), 5))
    wait("link after the rights", linked)
    if "bare" in what:
        rounds(far, "the bare pointer", ROUNDS)
        check("the strip never grows", not lines("A", "so the strip grows"), lines("A", "so the strip grows"))
    if "keys" in what:
        check("the pointer crosses", cross(far, 300) is not None)
        press(ALT, 1); press(TAB, 1)
        check("Alt+Tab goes to the other computer", comes(lambda: there(far, ALT) and there(far, TAB), 2))
        press(TAB, 0); press(ALT, 0)
        press(META, 1)
        check("the Meta key, too", comes(lambda: there(far, META), 2))
        press(META, 0)
        press(A, 1)
        check("a key is held there", comes(lambda: there(far, A), 2))
        check("and comes home", home())
        check("it is let go there", comes(lambda: not there(far, A), 2))
        press(A, 0)
        check("keys are here again", tap_goes(far, B_KEY, False))
    if "button" in what:
        hand.to(1200, 300); time.sleep(0.6)
        button(1)
        check("with a held button nothing crosses", not hand.push(4, driving, 1.5))
        button(0)
        check("after that it does", hand.push(4, driving, 3))
        check("and comes home", home())
        check("keys are here again", tap_goes(far, B_KEY, False))
    if "lock" in what:
        for i in range(5):
            check("the pointer crosses", cross(far, 300) is not None)
            lock(True)
            check("KDE is locked: it is home", comes(lambda: not driving(), 5))
            check("and the pointer stays there", cross(far, 300) is None)
            press(A, 1); time.sleep(0.2)
            check("the lock has the keys", not there(far, A) and not at_home(0))
            press(A, 0)
            lock(False)
            check("it is unlocked: the pointer crosses", cross(far, 300) is not None)
            check("and comes home", home())
            check("keys are here again", tap_goes(far, B_KEY, False))
        lock(True)
        check("locked with the pointer at home: it stays", cross(far, 300) is None)
        lock(False)
        check("it is unlocked: the pointer crosses", cross(far, 300) is not None)
        check("and comes home", home())
    if "die" in what:
        check("the pointer crosses", cross(far, 300) is not None)
        a.process.kill(); a.process.wait()
        global SKEW
        SKEW = ahead()
        check("Weave is killed: the keys are here", tap_goes(far, B_KEY, False))
        a.start()
        check("Weave starts again: it captures", comes(lambda: capture(a).startswith("wayland"), 20), capture(a))
        wait("link", linked)
        check("the pointer crosses", comes(lambda: cross(far, 300) is not None, 20))
        a.process.send_signal(19)
        time.sleep(1); a.process.send_signal(18)
        check("stopped for a second: it goes on", comes(lambda: tap_goes(far, A, True), 5))
        check("and comes home", home())
    if "kwin" in what:
        check("the pointer crosses", cross(far, 300) is not None)
        kwin.kill(); kwin.wait()
        time.sleep(1)
        log("ZZ KWin is dead:", capture(a), "daemon alive", a.process.poll() is None, "driving", driving())
        kwin = start_kwin()
        log("ZZ KWin is back:", comes(lambda: capture(a).startswith("wayland"), 20), capture(a))
        a.cli("deny", id_b, "control"); a.cli("allow", id_b, "control")
        log("ZZ after the right again:", comes(lambda: capture(a).startswith("wayland"), 20), capture(a))
        wait("link", linked)
        check("the pointer crosses again", comes(lambda: cross(far, 300) is not None, 20))
        check("and comes home", home())
    if "modifier" in what:
        a.process.terminate(); a.process.wait()
        path = a.env["DESKWEAVE_CONFIG_DIR"] + "/config.json"
        c = json.load(open(path)); c.setdefault("kvm", {})["crossModifier"] = "control"
        json.dump(c, open(path, "w"))
        a.start()
        check("it captures", comes(lambda: capture(a).startswith("wayland"), 20), capture(a))
        wait("link", linked)
        check("without Control nothing crosses", cross(far, 300) is None)
        hand.push(-4, lambda: False, 0.1)
        check("keys are here", tap_goes(far, B_KEY, False))
        rounds(far, "with Control", ROUNDS, CTRL)
    check("no panic", not lines("A", "panicked"))


run(main)

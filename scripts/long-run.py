# SPDX-License-Identifier: GPL-3.0-only
"""Hours of everyday use of two daemons: copy, cross over and type, send files, lock, no network for a minute, and long
silence. What to do and when comes from a seed alone, so a run can be repeated. It goes on after a failure.
Started like the test of the desktop it runs on: long-run.py <folder of the programs> <minutes>, with TRY_DIR and
  DESKTOP  x11, gnome or kde       SEED  a number       OUT  a folder for the table, the samples and the logs
  LEAVE_OUT  what it shall not do, such as `lock`
The other computer is always an X server without a screen. On Windows (DESKTOP windows, and `psutil` is needed) it is a second
window station, which has a clipboard of its own but no pointer: only what is copied and sent, and it sleeps for a minute."""
import csv
import ctypes
import importlib.util
import json
import os
import random
import shutil
import struct
import subprocess
import threading
import time
import types
import zlib
from multiprocessing.connection import Client, Listener

import desktop_test
from desktop_test import BIN, DIR, Daemon, FarMouse, comes, driving, far_screen, lines, log, pair, run, start, wait

DESKTOP, SEED, OUT, MINUTES = os.environ["DESKTOP"], int(os.environ["SEED"]), os.environ["OUT"], float(desktop_test.sys.argv[2])
IS_WINDOWS = os.name == "nt"
A_PORT, B_PORT = 1826, 1827
KEYS = range(30, 39)  # a to l
FAR = dict(DISPLAY=":77")


def start_daemon(self):
    """Unlike in the short tests: with the clipboard, and with somebody to call, so that it comes back by itself."""
    home = f"{DIR}/{self.name}"
    os.makedirs(home + "/Downloads", exist_ok=True)
    other = B_PORT if self.port == A_PORT else A_PORT
    self.env.update(DESKWEAVE_TEST_NO_CLIPBOARD=None, HOME=home, XDG_CONFIG_HOME=None,
                    DESKWEAVE_DISCOVERY_TARGETS=f"127.0.0.1:{other}")
    if IS_WINDOWS:
        with open(home + "/config/config.json", "w") as f:
            json.dump({"deviceName": self.name, "mdns": False, "icon": False, "files": {"folder": os.path.abspath(home + "/Downloads")}}, f)
        self.env.update(HOME=None)
    usual_start(self)


def cli(self, *args):
    try:
        return usual_cli(self, *args)
    except RuntimeError as e:
        if args[0] == "connect" and "already connected" in str(e):  # it was found first
            return ""
        raise


usual_start, Daemon.start = Daemon.start, start_daemon
usual_cli, Daemon.cli = Daemon.cli, cli


class Hand(FarMouse):
    """It also counts the keys that arrive."""

    def __init__(self, display):
        super().__init__(display)
        self.x.XGetInputFocus(self.display, ctypes.byref(window := ctypes.c_ulong()), ctypes.byref(ctypes.c_int()))
        self.x.XSelectInput(self.display, window, ctypes.c_long(1))

    def typed(self):
        event, codes = ctypes.create_string_buffer(192), []
        while self.x.XCheckMaskEvent(self.display, ctypes.c_long(1), event):
            codes.append(struct.unpack_from("I", event, 84)[0] - 8)
        return codes


def tool(argv, env, data=None):
    env = {k: v for k, v in {**os.environ, **env}.items() if v is not None}
    try:
        # Not with pipes for what it says: xclip goes on in the background, and would hold them.
        return subprocess.run(argv, env=env, input=data, stderr=subprocess.DEVNULL, timeout=5,
                              stdout=subprocess.PIPE if data is None else subprocess.DEVNULL).stdout or b""
    except subprocess.TimeoutExpired:
        return b""


class Clipboard:
    """Of a display of X11."""

    def __init__(self, env):
        self.env = env

    def copy(self, data, kind):
        tool(["xclip", "-selection", "clipboard", "-t", kind], self.env, data)

    def paste(self, kind):
        return tool(["xclip", "-selection", "clipboard", "-t", kind, "-o"], self.env)


class X11:
    text = "UTF8_STRING"

    def set_up(self):
        start("xvfb-A", ["Xvfb", ":78", "-screen", "0", "1280x800x24", "-nolisten", "tcp"])
        wait("Xvfb", lambda: os.path.exists("/tmp/.X11-unix/X78"))
        env = dict(DISPLAY=":78", WAYLAND_DISPLAY=None, XDG_SESSION_TYPE="x11")
        self.hand, self.clipboard, self.locker = FarMouse(":78"), Clipboard(env), None
        a, b = Daemon("A", A_PORT, **env), Daemon("B", B_PORT, **far_screen())
        id_a, id_b, linked = pair(a, b)
        b.cli("allow", id_a, "be-controlled")
        a.cli("kvm", "place", id_b, "right")
        a.cli("allow", id_b, "control")
        wait("link", linked)
        return a, b, id_a, id_b

    def cross(self):
        for _ in range(8):
            self.hand.by(-40, 0)
        time.sleep(0.6)
        return comes(lambda: self.hand.by(12, 0) or driving(), 5)

    def back(self, limit=5):
        return comes(lambda: self.hand.by(-12, 0) or not driving(), limit)

    def key(self, code):
        self.hand.key(code)

    def lock(self):
        self.locker = subprocess.Popen(["i3lock", "-n"], env={**os.environ, "DISPLAY": ":78"})

    def unlock(self):
        if self.locker:
            self.locker.kill()
            self.locker.wait()
            self.locker = None


def script(name):
    """A test of a desktop, for what it has: it does nothing yet."""
    spec = importlib.util.spec_from_file_location(name, f"{os.path.dirname(os.path.abspath(__file__))}/{name}-desktop-test.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Gnome:
    """Text is copied and pasted by GNOME itself, pictures by a program under XWayland."""
    text = "UTF8_STRING"

    def set_up(self):
        self.it = script("gnome")
        a, b, id_a, id_b, _, env = self.it.set_up()
        self.x11 = Clipboard(env)
        self.clipboard = self
        self.known = {w[0] for w in self.it.windows()}
        return a, b, id_a, id_b

    def answer(self, limit):
        """GNOME up to 50 asks again after each lock, and when the other computer was away for long. The user says yes."""
        if comes(lambda: any(w[0] not in self.known and w[3] > 100 for w in self.it.windows()), limit):
            self.it.say_yes(lambda: None, known=self.known)
            log("     GNOME asked, and the user said yes")

    def copy(self, data, kind):
        if kind != self.text:
            return self.x11.copy(data, kind)
        self.it.js(f"imports.gi.St.Clipboard.get_default().set_text(1, {json.dumps(data.decode())}); 1")

    def paste(self, kind):
        if kind != self.text:
            return self.x11.paste(kind)
        self.it.js("global.pasted = null; imports.gi.St.Clipboard.get_default().get_text(1, (_, t) => { global.pasted = t; }); 1")
        time.sleep(0.1)
        return (self.it.js("global.pasted") or "").encode()

    def cross(self):
        self.answer(0.1)
        self.it.mouse.to(1200, 650)
        time.sleep(0.6)
        self.it.mouse.push()
        try:
            return comes(driving, 5)
        finally:
            self.it.mouse.rest()

    def back(self, limit=5):
        return comes(lambda: self.it.mouse.by(-12, 0) or time.sleep(0.004) or not driving(), limit)

    def key(self, code):
        self.it.mouse.key(code, True)
        self.it.mouse.key(code, False)

    def lock(self):
        self.it.lock(True)

    def unlock(self):
        if not self.it.js("Main.screenShield.locked"):
            return
        self.it.lock(False)
        self.it.mouse = self.it.Mouse()  # GNOME ends it when it locks
        self.answer(20 if self.it.VERSION < 51 else 1)


class Kde:
    text = "text/plain;charset=utf-8"

    def set_up(self):
        self.it = script("kde")
        a, b, _, id_a, id_b, *_ = self.it.set_up()
        self.clipboard = self
        return a, b, id_a, id_b

    def copy(self, data, kind):
        tool(["wl-copy", "-t", kind], dict(WAYLAND_DISPLAY="wayland-try"), data)

    def paste(self, kind):
        return tool(["wl-paste", "-n", "-t", kind], dict(WAYLAND_DISPLAY="wayland-try"))

    def cross(self):
        self.it.hand.to(1200, 300)
        time.sleep(0.6)
        return self.it.hand.push(4, driving, 5)

    def back(self, limit=5):
        return self.it.hand.push(-4, lambda: not driving(), limit)

    def key(self, code):
        self.it.hand.keys(code)

    def lock(self):
        self.it.lock(True)

    def unlock(self):
        self.it.lock(False)


class WindowsClipboard:
    """Of the window station that this program is in."""

    def __init__(self):
        self.user, self.kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
        for of, name, result, *takes in (
                (self.user, "GetClipboardData", ctypes.c_void_p, ctypes.c_uint), (self.user, "OpenClipboard", ctypes.c_int, ctypes.c_void_p),
                (self.user, "SetClipboardData", ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p),
                (self.kernel, "GlobalAlloc", ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t),
                (self.kernel, "GlobalLock", ctypes.c_void_p, ctypes.c_void_p), (self.kernel, "GlobalUnlock", ctypes.c_int, ctypes.c_void_p),
                (self.kernel, "GlobalSize", ctypes.c_size_t, ctypes.c_void_p)):
            getattr(of, name).restype, getattr(of, name).argtypes = result, takes

    def format(self, kind):
        return self.user.RegisterClipboardFormatW("PNG") if kind == "image/png" else 13

    def copy(self, data, kind):
        if kind != "image/png":
            data = data.decode().encode("utf-16-le") + b"\0\0"
        memory = self.kernel.GlobalAlloc(2, len(data))
        ctypes.memmove(self.kernel.GlobalLock(memory), data, len(data))
        self.kernel.GlobalUnlock(memory)
        wait("clipboard", lambda: self.user.OpenClipboard(None), 5)
        self.user.EmptyClipboard()
        self.user.SetClipboardData(self.format(kind), memory)
        self.user.CloseClipboard()

    def paste(self, kind):
        wait("clipboard", lambda: self.user.OpenClipboard(None), 5)
        try:
            memory = self.user.GetClipboardData(self.format(kind))
            if not memory:
                return b""
            data = ctypes.string_at(self.kernel.GlobalLock(memory), self.kernel.GlobalSize(memory))
            self.kernel.GlobalUnlock(memory)
        finally:
            self.user.CloseClipboard()
        if kind == "image/png":
            return data[:data.rfind(b"IEND") + 8]
        return data.decode("utf-16-le", "replace").split("\0")[0].encode()


def in_the_station():
    """The other side of `Station`: it starts the daemon there, and copies and pastes."""
    clipboard, process = WindowsClipboard(), None
    with Listener(("127.0.0.1", 0)) as listener:
        with open(f"{DIR}/station.part", "w") as f:
            f.write(str(listener.address[1]))
        os.replace(f"{DIR}/station.part", f"{DIR}/station.port")
        with listener.accept() as asks:
            try:
                while True:
                    what, *args = asks.recv()
                    try:
                        if what == "start":
                            env = {k: v for k, v in {**os.environ, **args[1]}.items() if v is not None}
                            log_file = open(args[2], "ab")
                            process = subprocess.Popen(args[0], stdout=log_file, stderr=log_file, env=env)
                            answer = process.pid
                        elif what == "poll":
                            answer = process.poll()
                        else:
                            answer = getattr(clipboard, what)(*args)
                        asks.send((True, answer))
                    except Exception as e:
                        asks.send((False, f"{type(e).__name__}: {e}"))
            except (EOFError, ConnectionError):
                if process:
                    process.kill()


class Station:
    def __init__(self):
        user, kernel = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
        user.CreateWindowStationW.restype = user.CreateDesktopW.restype = user.GetProcessWindowStation.restype = ctypes.c_void_p
        user.SetProcessWindowStation.argtypes = [ctypes.c_void_p]
        usual = user.GetProcessWindowStation()
        self.station = user.CreateWindowStationW("weave-b", 0, 0x37F, None)
        if not self.station or not user.SetProcessWindowStation(self.station):
            raise ctypes.WinError(ctypes.get_last_error())
        self.desk = user.CreateDesktopW("desk", None, None, 0, 0x10000000, None)
        user.SetProcessWindowStation(usual)
        if not self.desk:
            raise ctypes.WinError(ctypes.get_last_error())
        self.name = "weave-b\\desk"
        # STARTUPINFOW: its size, and the desktop
        info = ctypes.create_string_buffer(104)
        name = ctypes.create_unicode_buffer(self.name)
        struct.pack_into("I", info, 0, 104)
        struct.pack_into("Q", info, 16, ctypes.addressof(name))
        command = subprocess.list2cmdline([desktop_test.sys.executable, os.path.abspath(__file__), BIN, "0", "station"])
        if not kernel.CreateProcessW(None, ctypes.create_unicode_buffer(command), None, None, False, 0x08000000, None, None, info,
                                     ctypes.create_string_buffer(24)):
            raise ctypes.WinError(ctypes.get_last_error())
        wait("the other window station", lambda: os.path.exists(f"{DIR}/station.port"))
        self.asks, self.lock = Client(("127.0.0.1", int(open(f"{DIR}/station.port").read()))), threading.Lock()

    def ask(self, *what):
        with self.lock:
            self.asks.send(what)
            good, answer = self.asks.recv()
        if not good:
            raise RuntimeError(answer)
        return answer

    def copy(self, data, kind):
        self.ask("copy", data, kind)

    def paste(self, kind):
        return self.ask("paste", kind)


class Windows:
    text = "text"
    leaves_out = {"cross", "lock"}

    def set_up(self):
        self.clipboard, station = WindowsClipboard(), Station()
        self.far_clipboard = station
        usual = desktop_test.start

        def begin(name, argv, **env):
            if name != "B":
                return usual(name, argv, **env)
            pid = station.ask("start", argv, env, f"{DIR}/{name}.log")
            return types.SimpleNamespace(pid=pid, poll=lambda: station.ask("poll"), returncode="?")
        desktop_test.start = begin
        a, b = Daemon("A", A_PORT), Daemon("B", B_PORT)
        id_a, id_b, linked = pair(a, b)
        wait("link", linked)
        return a, b, id_a, id_b

    def unlock(self):
        pass

    def back(self):
        pass


def picture(rng):
    side = rng.randint(40, 200)
    rows = b"".join(b"\0" + rng.randbytes(side * 3) for _ in range(side))
    part = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    head = struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", head) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


class Failed(Exception):
    pass


class Use:
    def __init__(self, near, a, b, id_a, id_b):
        self.near, self.a, self.b, self.ids = near, a, b, {"A": id_a, "B": id_b}
        self.far = None if IS_WINDOWS else Hand(":77")
        self.boards = {"A": near.clipboard, "B": near.far_clipboard if IS_WINDOWS else Clipboard(FAR)}
        self.kinds = {"A": near.text, "B": near.text if IS_WINDOWS else "UTF8_STRING"}

    def linked(self):
        return self.a.peer("connected") and self.b.peer("connected")

    def copy(self, source, data, picture=False):
        to = "B" if source == "A" else "A"
        kind = lambda side: "image/png" if picture else self.kinds[side]
        self.boards[source].copy(data, kind(source))
        got = b""

        def there():
            nonlocal got
            time.sleep(0.25)
            got = self.boards[to].paste(kind(to))
            return got == data
        if not comes(there, 15):
            own = self.boards[source].paste(kind(source)) == data
            raise Failed(f"{to} has {len(got)} other bytes, {source} {'has it' if own else 'has lost it, too'}")

    def text(self, rng, source):
        self.copy(source, f"{source} {rng.getrandbits(64):x} ".encode() + "words \u00e9\u2713 ".encode() * rng.randint(1, 40) + b"end")

    def picture(self, rng, source):
        self.copy(source, picture(rng), True)

    def file(self, rng, source):
        daemon, other = (self.a, "B") if source == "A" else (self.b, "A")
        name, data = f"note {rng.getrandbits(32):x}.bin", rng.randbytes(rng.randint(1, 400_000))
        path, arrives = f"{DIR}/{name}", f"{DIR}/{other}/Downloads/{name}"
        with open(path, "wb") as f:
            f.write(data)
        try:
            daemon.cli("send", self.ids[other], path)
            is_there = lambda: os.path.exists(arrives) and open(arrives, "rb").read() == data
            if not comes(is_there, 15):
                raise Failed(f"{os.listdir(os.path.dirname(arrives))[:5]} in Downloads of {other}")
            os.remove(arrives)
        finally:
            os.remove(path)

    def cross(self, rng, _):
        if not self.near.cross():
            raise Failed("the pointer does not cross")
        time.sleep(0.7)  # the edge back is closed for a moment
        self.far.typed()
        keys, got = [rng.choice(KEYS) for _ in range(rng.randint(3, 12))], []
        for key in keys:
            self.near.key(key)
            time.sleep(0.05)
        if not comes(lambda: got.extend(self.far.typed()) or len(got) >= len(keys), 3) or got != keys:
            raise Failed(f"typed {keys}, there came {got}")
        if not self.near.back():
            raise Failed("the pointer does not come home")

    def lock(self, rng, _):
        if not self.near.cross():
            raise Failed("the pointer does not cross before the lock")
        self.near.lock()
        is_home = comes(lambda: not driving(), 10)
        time.sleep(rng.uniform(1, 20))
        self.near.unlock()
        time.sleep(1)
        if not is_home:
            raise Failed("locked, and the pointer is not home")
        if not comes(self.near.cross, 20):
            raise Failed("unlocked, and the pointer does not cross for 20 s")
        time.sleep(0.7)
        if not self.near.back():
            raise Failed("the pointer does not come home after the lock")

    def offline(self, rng, _):
        """The network is gone without a word, for a minute."""
        rule = lambda what: [subprocess.run([*([] if os.getuid() == 0 else ["sudo"]), "iptables", "-w", what, "INPUT", "-i", "lo", "-p", kind,
                                             "-m", "multiport", "--ports", f"{A_PORT},{B_PORT}", "-j", "DROP"], check=True) for kind in ("tcp", "udp")]
        if IS_WINDOWS:  # its firewall lets everything pass that stays on the computer: the other one sleeps instead
            import psutil
            other = psutil.Process(self.b.process.pid)
            other.suspend()
            time.sleep(60)
            ended = not self.a.peer("connected")
            other.resume()
        else:
            rule("-I")
            time.sleep(60)
            ended = not self.linked()
            rule("-D")
        began = time.monotonic()
        if not comes(lambda: time.sleep(0.5) or self.linked(), 180):
            raise Failed("no link 180 s after the network is back")
        log("     the link", "had ended" if ended else "was kept", f"and is there {time.monotonic() - began:.0f} s after the network")
        self.text(rng, "A")
        self.text(rng, "B")

    def tidy(self):
        """After a failure: everything at home and unlocked."""
        for step in self.near.unlock, self.near.back:
            try:
                step()
            except Exception as e:
                log("     tidy:", e)


def plan(rng, minutes, leaves_out):
    """(seconds of silence, action, side). Only the seed decides."""
    todo = [("text", "A")] * 6 + [("text", "B")] * 6 + [("picture", "A"), ("picture", "B")] + [("cross", "-")] * 6
    todo += [("file", "A")] * 2 + [("file", "B")] * 2 + [("lock", "-")]
    todo = [it for it in todo if it[0] not in leaves_out]
    longest = minutes * 60 / 15  # 20 minutes in a run of five hours
    if minutes < 30:  # a short one is there to try each of them
        for it in rng.sample(once := sorted(set(todo)), len(once)):
            yield rng.uniform(1, 5), *it
    while True:
        low, high = rng.choices([(1, 20), (30, 180), (300, 1200)], (75, 18, 7))[0]
        yield min(rng.uniform(low, high), longest), *rng.choice(todo)


def numbers(pid):
    """Memory in KB, files, threads, wake-ups and ms of CPU until now."""
    if IS_WINDOWS:
        import psutil
        p = psutil.Process(pid)
        cpu = p.cpu_times()
        return (p.memory_info().rss // 1024, p.num_handles(), p.num_threads(), p.num_ctx_switches().voluntary,
                round((cpu.user + cpu.system) * 1000))
    at = f"/proc/{pid}"
    status = dict(line.split(":\t", 1) for line in open(at + "/status") if ":\t" in line)
    wakes = sum(int(line.split()[1]) for task in os.listdir(at + "/task")
                for line in open(f"{at}/task/{task}/status") if line.startswith("voluntary"))
    cpu = sum(map(int, open(at + "/stat").read().rpartition(")")[2].split()[11:13])) * 10
    return int(status["VmRSS"].split()[0]), len(os.listdir(at + "/fd")), int(status["Threads"]), wakes, cpu


def sample(daemons, ends, actions):
    """Once a minute. The wake-ups are those since the last time."""
    began, before, count = time.monotonic(), {}, 0
    with open(OUT + "/samples.csv", "w", buffering=1) as f:
        out = csv.writer(f)
        out.writerow("minute daemon memory_kb files threads wakeups cpu_ms".split())
        while True:
            for daemon in daemons:
                try:
                    *row, wakes, cpu = numbers(daemon.process.pid)
                except Exception:  # it has ended
                    row = None
                if not row:
                    out.writerow([round((time.monotonic() - began) / 60), daemon.name, "gone"])
                    continue
                old = before.get(daemon.name, (wakes, cpu))
                out.writerow([round((time.monotonic() - began) / 60), daemon.name, *row, wakes - old[0], cpu - old[1]])
                before[daemon.name] = wakes, cpu
            count += 1
            if count % 10 == 0 or count == 3:  # a run that is cut off has a table, too
                table(list(actions), (time.monotonic() - began) / 60)
            if ends.wait(60):
                return


def table(actions, minutes):
    said = []
    say = lambda line: said.append("TABLE | " + line)
    failed = [a for a in actions if a["result"] != "ok"]
    say(f"{DESKTOP} | seed {SEED} | {minutes:.0f} min | actions {len(actions)} | failed {len(failed)} | first failure after "
          + (f"{failed[0]['minute']} min: {failed[0]['action']} {failed[0]['side']}, {failed[0]['more']}" if failed else "-"))
    for what in sorted({a["action"] for a in actions}):
        those = [a for a in actions if a["action"] == what]
        good = [float(a["took"]) for a in those if a["result"] == "ok"]
        say(f"{what} | {len(those)} | failed {len(those) - len(good)} | longest good {max(good, default=0):.1f} s")
    rows = [r for r in csv.DictReader(open(OUT + "/samples.csv")) if r["memory_kb"] != "gone"]
    for name in "A", "B":
        mine = [r for r in rows if r["daemon"] == name]
        hour = min(mine, key=lambda r: abs(int(r["minute"]) - 60))
        for when, r in ("start", mine[0]), ("1 h", hour), ("end", mine[-1]):
            say(f"{name} {when} (minute {r['minute']}) | {r['memory_kb']} KB | {r['files']} files | {r['threads']} threads"
                  f" | {r['wakeups']} wake-ups | {r['cpu_ms']} ms CPU in that minute")
    with open(OUT + "/table.part", "w", encoding="utf-8") as f:
        f.write("\n".join(said) + "\n")
    os.replace(OUT + "/table.part", OUT + "/table.txt")


def main():
    near = dict(x11=X11, gnome=Gnome, kde=Kde, windows=Windows)[DESKTOP]()
    a, b, id_a, id_b = near.set_up()
    for one, other in (a, id_b), (b, id_a):
        one.cli("allow", other, "clipboard")
        one.cli("allow", other, "files")
    use = Use(near, a, b, id_a, id_b)
    wait("link by itself", lambda: time.sleep(0.5) or use.linked(), 90)
    leaves_out = {*getattr(near, "leaves_out", ()), *os.environ.get("LEAVE_OUT", "").split()}
    if "cross" not in leaves_out:
        wait("the pointer crosses", lambda: near.cross(), 60)
        time.sleep(1)
        near.back()
    log("clipboard:", a.cli("clipboard").strip(), "|", b.cli("clipboard").strip())

    if "lock" not in leaves_out:
        try:
            near.lock()
            time.sleep(1)
            near.unlock()
        except Exception as e:
            leaves_out.add("lock")
            log("left out: the lock,", e)
    use.tidy()

    ends, actions = threading.Event(), []
    sampler = threading.Thread(target=sample, args=((a, b), ends, actions), daemon=True)
    sampler.start()
    began, down_since = time.monotonic(), None
    each_outage = min(3600, MINUTES * 60 / 2)
    next_outage, rng = each_outage, random.Random(SEED)
    steps = plan(rng, MINUTES, leaves_out)
    out = csv.DictWriter(open(OUT + "/actions.csv", "w", buffering=1), "number minute silence action side result took more".split())
    out.writeheader()
    passed = lambda: time.monotonic() - began
    while passed() < MINUTES * 60:
        silence, action, side = next(steps)
        seed = rng.getrandbits(64)  # what an action takes from its own numbers does not change the plan
        if passed() > next_outage - 1:
            action, side, next_outage = "offline", "-", next_outage + each_outage
        time.sleep(max(1, min(silence, MINUTES * 60 - passed())))
        at, error = passed(), None
        try:
            getattr(use, action)(random.Random(seed), side)
        except Exception as e:
            error = str(e) if isinstance(e, Failed) else f"{type(e).__name__}: {e}"
        took = passed() - at
        linked = use.linked()
        more = "" if error is None else error + ("" if linked else " (no link)")
        actions.append(dict(number=len(actions) + 1, minute=f"{at / 60:.1f}", silence=f"{silence:.0f}", action=action, side=side,
                            result="failed" if error else "ok", took=f"{took:.1f}", more=more))
        out.writerow(actions[-1])
        desktop_test.check(f"{at / 60:.1f} min, after {silence:.0f} s of silence: {action} {side}", not error, more or f"{took:.1f} s")
        if error:
            failure = f"{OUT}/failure-{len(actions)}"
            if len([name for name in os.listdir(OUT) if name.startswith("failure-")]) < 20:
                os.mkdir(failure)
                for name in "A", "B":
                    with open(f"{failure}/{name}.log", "w") as f:
                        f.writelines(open(f"{DIR}/{name}.log", errors="replace").readlines()[-3000:])
            use.tidy()
        for daemon in a, b:
            if daemon.process.poll() is not None:
                desktop_test.check(f"{daemon.name} has ended with {daemon.process.returncode}", False)
                daemon.start()
        down_since = None if linked else down_since or passed()
        if down_since and passed() - down_since > 600:
            desktop_test.check("no link for ten minutes: it is called by hand", False)
            a.cli("connect", f"127.0.0.1:{B_PORT}")
            down_since = None
    ends.set()
    sampler.join()
    table(actions, passed() / 60)
    print(open(OUT + "/table.txt").read(), flush=True)


def main_and_logs():
    try:
        main()
    finally:
        for name in os.listdir(DIR):
            if name.endswith(".log"):
                shutil.copy(f"{DIR}/{name}", OUT)


if __name__ == "__main__":
    if desktop_test.sys.argv[3:] == ["station"]:
        in_the_station()
        desktop_test.sys.exit()
    run(main_and_logs)

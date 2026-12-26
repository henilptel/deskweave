import collections, ctypes, json, os, signal, subprocess, sys, time
from desktop_test import BIN, DIR, Daemon, FarMouse, comes, driving, lines, log, pair, start, wait
ALT, SHIFT, SPACE = 100, 42, 57
N = int(sys.argv[2])
HERE = os.path.dirname(os.path.abspath(__file__))
GTK = dict(GTK_IM_MODULE="gtk-im-context-simple", GSK_RENDERER="cairo", GTK_USE_PORTAL="0", GDK_DEBUG="no-portals", PYTHONIOENCODING="utf-8", LC_ALL="C.UTF-8", GTK_A11Y="none")
# layout: [name, strokes, what a keyboard of that layout writes]
CASES = {
    ("de", ""): [("AltGr+Q", [[ALT, 16]], "@"), ("AltGr+E", [[ALT, 18]], "€"), ("AltGr+7", [[ALT, 8]], "{"), ("dead ^ a", [[41], [30]], "â"),
                 ("dead ´ e", [[13], [18]], "é"), ("y", [[44]], "y")],
    ("fr", ""): [("AltGr+0", [[ALT, 11]], "@"), ("AltGr+E", [[ALT, 18]], "€"), ("dead ^ e", [[26], [18]], "ê"), ("a", [[16]], "a")],
    ("pl", ""): [("AltGr+A", [[ALT, 30]], "ą"), ("AltGr+L", [[ALT, 38]], "ł"), ("Shift+AltGr+A", [[SHIFT, ALT, 30]], "Ą"), ("a", [[30]], "a")],
    ("us", "intl"): [("AltGr+Q", [[ALT, 16]], "ä"), ("AltGr+5", [[ALT, 6]], "€"), ("dead ' e", [[40], [18]], "é"), ("dead ~ n", [[SHIFT, 41], [49]], "ñ")],
    ("in", "eng"): [("AltGr+4", [[ALT, 5]], "₹"), ("a", [[30]], "a")],
}
US = ("us", "")
GROUP = os.environ.get("GROUP", "0")
if GROUP == "1":
    CASES = {k: v for k, v in CASES.items() if k in (("de", ""), ("fr", ""), ("pl", ""))}
if GROUP == "2":
    CASES = {k: v for k, v in CASES.items() if k[1] or k[0] == "de"}


def res(*what):
    print("RES", *what, flush=True)


class Window:
    def __init__(self, name, **env):
        self.name = name
        self.process = start(name, ["/usr/bin/python3", HERE + "/typing_window.py"], **env, **GTK)
        wait("typing window", lambda: lines(name, '["up"'), 40)
        time.sleep(1)

    def said(self):
        out = []
        for line in open(f"{DIR}/{self.name}.log", errors="replace").read().split("\n")[:-1]:
            if line.startswith("["):
                out.append(json.loads(line))
        return out

    def empty(self):
        before = lines(self.name, '["empty"')
        self.process.send_signal(signal.SIGUSR1)
        wait("empty", lambda: lines(self.name, '["empty"') > before)

    def text(self):
        """What was typed, once the space has come."""
        def last():
            said = self.said()
            at = max(i for i, s in enumerate(said) if s[0] == "empty")
            return "".join(s[1] for s in said[at + 1:][-1:])
        ended = comes(lambda: last().endswith((" ", "\u00a0")), 1.5)
        text = last()
        return text[:-1] if ended and text.endswith(" ") else text + ("" if ended and text.endswith("\u00a0") else "[no space]")


class XHand(FarMouse):
    def __init__(self, display):
        self.x, self.xtst = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.display = ctypes.c_void_p(self.x.XOpenDisplay(display.encode()))
        self.name = display

    def press(self, code, down):
        self.xtst.XTestFakeKeyEvent(self.display, code + 8, int(down), 0)
        self.x.XSync(self.display, 0)

    def layout(self, layout, *more):
        subprocess.run(["setxkbmap", "-display", self.name, "-option", "", "-layout", layout[0], "-variant", layout[1], *more], check=True)
        time.sleep(0.3)


def chord(hand, codes, gap=0.02):
    for code in codes:
        hand.press(code, True)
        time.sleep(gap)
    for code in reversed(codes):
        hand.press(code, False)
        time.sleep(gap)


def twice(hand, gap=0.03):
    for down in True, False, True, False:
        hand.press(ALT, down)
        time.sleep(gap)


def write(hand, window, strokes, gap=0.02):
    window.empty()
    for codes in strokes:
        chord(hand, codes, gap)
    chord(hand, [SPACE], gap)
    return window.text()


def many(what, act, n, want=None):
    got = collections.Counter()
    for _ in range(n):
        try:
            got[act()] += 1
        except RuntimeError as e:
            got[f"!! {e}"] += 1
    good = got[want] if want is not None else "-"
    res(what, "| want", repr(want), "|", f"{good}/{n}", "|", dict(got))
    return got


class Way:
    """From one computer to the other."""

    def __init__(self, name, hand, window, own_hand, own_window, enter, push_home, is_there):
        self.name, self.hand, self.window, self.own_hand, self.own_window = name, hand, window, own_hand, own_window
        self.enter, self.push_home, self.is_there = enter, push_home, is_there

    def go(self):
        if not self.is_there():
            time.sleep(0.6)
            self.enter()
            time.sleep(0.2)

    def home(self):
        if self.is_there():
            twice(self.hand)
            wait("home by AltGr twice", lambda: not self.is_there(), 5)
            time.sleep(0.2)

    def there(self, strokes, gap=0.02):
        self.go()
        text = write(self.hand, self.window, strokes, gap)
        return text if self.is_there() else text + "[came home]"


def layouts(way, set_here, set_there):
    """`way.hand` types, `way.window` is at the other computer, whose own hand is `way.own_hand`."""
    for layout, cases in CASES.items():
        name = "+".join(filter(None, layout))
        try:
            way.home()
            set_here(layout)
            set_there(layout)
            for what, strokes, want in cases:
                many(f"{way.name} | {name} | own keyboard there | {what}", lambda: write(way.own_hand, way.window, strokes), 2, want)
            for what, strokes, want in cases:
                many(f"{way.name} | {name} -> {name} | {what}", lambda: way.there(strokes), N, want)
            quick = [s for _, strokes, _ in cases for s in strokes]
            many(f"{way.name} | {name} -> {name} | all, fast", lambda: way.there(quick, 0.004), N, "".join(want for *_, want in cases))
            way.home()
            many(f"{way.name} | {name} | at home after it", lambda: write(way.hand, way.own_window, cases[0][1]), 2, cases[0][2])
            # Another layout at the hand.
            set_here(US)
            for what, strokes, want in cases[:2]:
                many(f"{way.name} | us -> {name} | {what}", lambda: way.there(strokes), 3, want)
            way.home()
            set_here(layout)
            set_there(US)
            for what, strokes, want in cases:
                many(f"{way.name} | {name} -> us | {what}", lambda: way.there(strokes), 3, want)
            many(f"{way.name} | {name} -> us | a plain key after it", lambda: way.there([[30]]), 3, "a")
        except Exception as e:
            res(way.name, "|", name, "| !!", type(e).__name__, e)


def crossing(way, set_here, set_there):
    de, q = ("de", ""), [[ALT, 16]]
    way.home(); set_here(de); set_there(de)
    chord(way.own_hand, [SPACE])  # sway takes a new layout only then

    def held_there():
        way.home()
        time.sleep(0.6)
        way.window.empty()
        way.hand.press(ALT, True)
        try:
            way.enter()
        except RuntimeError:
            return "does not cross"
        finally:
            crossed = way.is_there()
            if not crossed:
                way.hand.press(ALT, False)
        time.sleep(0.2)
        chord(way.hand, [16])
        way.hand.press(ALT, False)
        time.sleep(0.05)
        chord(way.hand, [ALT, 16])
        chord(way.hand, [SPACE])
        return way.window.text() + ("" if way.is_there() else "[came home]")
    many(f"{way.name} | AltGr held while crossing: Q, let go, AltGr+Q", held_there, N, "@@")

    def held_home(slow=0.02):
        way.go()
        time.sleep(0.6)
        way.window.empty()
        way.hand.press(ALT, True)
        chord(way.hand, [16])
        time.sleep(0.1)
        way.push_home()
        wait("home", lambda: not way.is_there(), 5)
        time.sleep(0.2)
        way.own_window.empty()
        chord(way.hand, [16])
        time.sleep(slow)
        way.hand.press(ALT, False)
        time.sleep(slow)
        chord(way.hand, [16])
        chord(way.hand, [SPACE])
        here = way.own_window.text()
        chord(way.own_hand, [16])
        chord(way.own_hand, [SPACE])
        return f"there {way.window.text()} here {here}"
    many(f"{way.name} | AltGr held while coming home", held_home, N, "there @q here @q")
    many(f"{way.name} | AltGr held while coming home, slow hand", lambda: held_home(0.15), N, "there @q here @q")


def taps(way):
    """Is AltGr taken for the way home?"""
    down, up = lambda c: way.hand.press(c, True), lambda c: way.hand.press(c, False)

    def stays(act):
        def one():
            way.go()
            time.sleep(0.5)
            act()
            time.sleep(0.15)
            return "stays" if way.is_there() else "HOME"
        return one

    def twice_with_letters():
        for _ in range(4):
            chord(way.hand, [ALT, 16], 0.01)

    def sloppy():
        for _ in range(4):
            chord(way.hand, [ALT], 0.01)
            chord(way.hand, [16], 0.01)

    def rolled():
        for _ in range(4):
            down(ALT); time.sleep(0.01); down(16); time.sleep(0.01); up(ALT); time.sleep(0.01); up(16); time.sleep(0.01)

    def early_letter():
        # The letter is down a moment before AltGr: it is typed plain.
        for _ in range(4):
            down(16); time.sleep(0.005); down(ALT); time.sleep(0.01); up(16); up(ALT); time.sleep(0.02)

    def changed_mind(gap):
        def act():
            chord(way.hand, [ALT], 0.03)
            time.sleep(gap - 0.06)
            chord(way.hand, [ALT, 16], 0.03)
        return act

    def two(gap):
        def act():
            chord(way.hand, [ALT], 0.03)
            time.sleep(gap - 0.06)
            chord(way.hand, [ALT], 0.03)
        return act
    n = N * 2
    many(f"{way.name} | taps | AltGr+Q four times in 0.2 s", stays(twice_with_letters), n, "stays")
    many(f"{way.name} | taps | AltGr let go before Q, four times", stays(sloppy), n, "stays")
    many(f"{way.name} | taps | AltGr let go before Q is, four times", stays(rolled), n, "stays")
    many(f"{way.name} | taps | Q down just before AltGr, four times", stays(early_letter), n, "stays")
    many(f"{way.name} | taps | AltGr, nothing, 0.2 s, AltGr+Q", stays(changed_mind(0.2)), n, "stays")
    many(f"{way.name} | taps | AltGr alone twice in 0.2 s", stays(two(0.2)), N, "HOME")
    many(f"{way.name} | taps | AltGr alone twice in 0.6 s", stays(two(0.6)), N, "stays")


def far_side():
    """The X11 computer."""
    start("xvfb", ["Xvfb", ":77", "-screen", "0", "1280x800x24", "-nolisten", "tcp"])
    wait("Xvfb", lambda: os.path.exists("/tmp/.X11-unix/X77"))
    env = dict(DISPLAY=":77", WAYLAND_DISPLAY=None, XDG_SESSION_TYPE="x11")
    start("wm77", ["openbox"], **env)
    time.sleep(1)
    return env


def both(system, a_hand, a_window, a_enter, a_home, a_layout, far, b_window):
    entered = [0]

    def b_enter():
        entered[0] = lines("A", "kvm: entered route")
        end = time.monotonic() + 8
        while lines("A", "kvm: entered route") == entered[0]:
            if time.monotonic() > end:
                raise RuntimeError("does not cross")
            far.by(-20, 0)
        for _ in range(5):
            far.by(-20, 0)

    def b_home():
        far.push(20, lambda: not driving("B"))
    a_to_b = Way(f"{system} -> x11", a_hand, b_window, far, a_window, a_enter, a_home, lambda: driving("A"))
    b_to_a = Way(f"x11 -> {system}", far, a_window, a_hand, b_window, b_enter, b_home, lambda: driving("B"))
    for way, here, there in (a_to_b, a_layout, far.layout), (b_to_a, far.layout, a_layout):
        for what in (layouts, crossing):
            try:
                what(way, here, there)
            except Exception as e:
                res(way.name, "| !!", what.__name__, type(e).__name__, e)
        try:
            taps(way)
            way.home()
        except Exception as e:
            res(way.name, "| !! taps", type(e).__name__, e)
    # Right Alt for something else than AltGr, at the other computer.
    try:
        for option, what, strokes, want in (("compose:ralt", "right Alt is Compose: Compose ' e", [[ALT], [40], [18]], "é"),
                                            ("grp:toggle", "right Alt changes the layout: right Alt, y", [[ALT], [21]], "z")):
            a_to_b.home()
            a_layout(US)
            def there(option=option):
                a = ("us,de", ",") if option.startswith("grp") else US
                far.layout(a, "-option", option)
            there()
            many(f"{a_to_b.name} | own keyboard there | {what}", lambda: (there(), write(far, b_window, strokes))[1], 3, want)
            many(f"{a_to_b.name} | {what}", lambda: (there(), a_to_b.there(strokes))[1], 5, want)
        a_to_b.home()
    except Exception as e:
        res(system, "| !! options", type(e).__name__, e)
    for name in "A", "B":
        for text in "panicked", "WARN", "ERROR":
            if lines(name, text):
                res(system, "log of", name, text, lines(name, text))


def soft(act):
    try:
        return act()
    except RuntimeError:
        time.sleep(0.6)

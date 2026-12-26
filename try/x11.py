from common import *
from desktop_test import run
def main():
    env_b = far_side()
    start("xvfb78", ["Xvfb", ":78", "-screen", "0", "1280x800x24", "-nolisten", "tcp"])
    wait("Xvfb", lambda: os.path.exists("/tmp/.X11-unix/X78"))
    env_a = dict(DISPLAY=":78", WAYLAND_DISPLAY=None, XDG_SESSION_TYPE="x11")
    start("wm78", ["openbox"], **env_a)
    time.sleep(1)
    wa, wb = Window("typing-a", **env_a), Window("typing-b", **env_b)
    a, b = Daemon("A", 1826, **env_a), Daemon("B", 1827, **env_b)
    id_a, id_b, linked = pair(a, b)
    for d, i, place in (a, id_b, "right"), (b, id_a, "left"):
        d.cli("allow", i, "be-controlled"); d.cli("allow", i, "control"); d.cli("kvm", "place", i, place)
    time.sleep(1); wait("link", lambda: soft(linked), 30)
    hand, far = XHand(":78"), XHand(":77")
    def push(dx, until):
        end = time.monotonic() + 8
        while not until():
            if time.monotonic() > end:
                raise RuntimeError("does not cross")
            hand.by(dx, 0)
    if GROUP == "7":
        way = Way("as a Mac sends it -> x11", hand, wb, far, wa, lambda: push(20, driving), lambda: push(-20, lambda: not driving()), lambda: driving("A"))
        hand.layout(("de", "")); far.layout(("de", ""))
        for what, strokes, want in (("left Option+L", [[56, 38]], "@"), ("left Option+E", [[56, 18]], "€"), ("right Option+L", [[ALT, 38]], "@"), ("right Option+E", [[ALT, 18]], "€"),
                                    ("left Option+5", [[56, 6]], "["), ("key left of 1", [[86], [30]], "â")):
            many(f"{way.name} | de | {what}", lambda: way.there(strokes), 10, want)
        return
    both("x11", hand, wa, lambda: push(20, driving), lambda: push(-20, lambda: not driving()), hand.layout, far, wb)
run(main)

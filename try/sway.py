from common import *
from desktop_test import run
import evdev
from evdev import ecodes as e
class Hand:
    def __init__(self):
        keys = list(range(1, 128))
        self.k = evdev.UInput({e.EV_KEY: keys}, name="try keyboard", vendor=1, product=1)
        self.m = evdev.UInput({e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT], e.EV_REL: [e.REL_X, e.REL_Y]}, name="try mouse", vendor=1, product=2)
    def press(self, code, down):
        self.k.write(e.EV_KEY, code, int(down)); self.k.syn()
    def by(self, dx, dy):
        self.m.write(e.EV_REL, e.REL_X, dx); self.m.write(e.EV_REL, e.REL_Y, dy); self.m.syn(); time.sleep(0.004)
def main():
    env_b = far_side()
    hand = Hand()
    time.sleep(1.5)
    rt = os.environ["XDG_RUNTIME_DIR"]
    open(DIR + "/sway.conf", "w").write("xwayland disable\noutput * resolution 1280x720\ninput type:pointer accel_profile flat\n")
    start("sway", ["sway", "-c", DIR + "/sway.conf"], WLR_BACKENDS="headless,libinput", LIBSEAT_BACKEND="noop", WLR_RENDERER="pixman", XDG_CURRENT_DESKTOP="sway")
    import glob
    wait("sway", lambda: glob.glob(rt + "/wayland-*[0-9]") and glob.glob(rt + "/sway-ipc*"))
    sock = glob.glob(rt + "/sway-ipc*")[0]
    env_a = dict(WAYLAND_DISPLAY=os.path.basename(glob.glob(rt + "/wayland-*[0-9]")[0]), SWAYSOCK=sock, DISPLAY=None, XDG_SESSION_TYPE="wayland", XDG_CURRENT_DESKTOP="sway")
    msg = lambda *a: subprocess.run(["swaymsg", "-s", sock, *a], capture_output=True, text=True).stdout
    log("inputs", *[i["identifier"] for i in json.loads(msg("-t", "get_inputs", "-r"))])
    wa, wb = Window("typing-a", GDK_BACKEND="wayland", **env_a), Window("typing-b", **env_b)
    a, b = Daemon("A", 1826, **env_a), Daemon("B", 1827, **env_b)
    id_a, id_b, linked = pair(a, b)
    for d, i, place in (a, id_b, "right"), (b, id_a, "left"):
        d.cli("allow", i, "be-controlled"); d.cli("allow", i, "control"); d.cli("kvm", "place", i, place)
    time.sleep(1); wait("link", lambda: soft(linked), 30)
    log(a.cli("kvm"))
    far = XHand(":77")
    def push(dx, until):
        end = time.monotonic() + 8
        while not until():
            if time.monotonic() > end:
                raise RuntimeError("does not cross")
            hand.by(dx, 0)
    def enter():
        # Coming home, the pointer is at the edge: away from it first, as a hand does.
        for _ in range(15):
            hand.by(-20, 0)
        time.sleep(0.3)
        push(20, driving)
    def layout(l):
        log(msg("input", "1:1:try_keyboard", "xkb_variant", '""'), msg("input", "1:1:try_keyboard", "xkb_layout", l[0]), msg("input", "1:1:try_keyboard", "xkb_variant", l[1] or '""'))
        time.sleep(0.3)
    both("sway", hand, wa, enter, lambda: push(-20, lambda: not driving()), layout, far, wb)
    # Two layouts set up, the second one is on.
    for used in 0, 1:
        msg("input", "1:1:try_keyboard", "xkb_variant", '""'); msg("input", "1:1:try_keyboard", "xkb_layout", "us,de")
        msg("input", "1:1:try_keyboard", "xkb_switch_layout", str(used))
        time.sleep(0.3)
        hand.press(42, True); hand.press(42, False)
        want = ["y", "z"][used]
        many(f"sway with us,de, number {used} | own keyboard | place of y", lambda: write(hand, wa, [[21]]), 3, want)
        def one():
            if not driving("B"):
                time.sleep(0.6)
                n = lines("A", "kvm: entered route")
                far.push(-20, lambda: lines("A", "kvm: entered route") > n)
                time.sleep(0.2)
            return write(far, wa, [[21]])
        many(f"x11 -> sway with us,de, number {used} | place of y", one, 5, want)
        twice(far); comes(lambda: not driving("B"), 3)
        many(f"sway with us,de, number {used} | own keyboard after it | place of y", lambda: write(hand, wa, [[21]]), 3, want)
run(main)

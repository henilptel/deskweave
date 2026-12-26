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
    def visit():
        if not driving("B"):
            time.sleep(0.6)
            n = lines("A", "kvm: entered route")
            far.push(-20, lambda: lines("A", "kvm: entered route") > n)
            time.sleep(0.2)
    def leave():
        if driving("B"):
            twice(far); comes(lambda: not driving("B"), 3)
    def far_types(strokes):
        visit()
        return write(far, wa, strokes)
    Y = [[21]]
    if GROUP == "8":
        # The layout is changed by a command, and nobody touches the keyboard of this computer after it.
        for own_key_after in False, True:
            for was, now, want in (US, ("de", ""), "z"), (("de", ""), US, "y"):
                def one():
                    leave(); layout(was); write(hand, wa, Y); far_types(Y); leave()
                    layout(now)
                    if own_key_after:
                        chord(hand, [42])
                    return far_types(Y)
                many(f"x11 -> sway, layout changed from {was[0]} to {now[0]}, own key after it: {own_key_after} | place of y", one, 5, want)
        # The same while the other computer is in control.
        def while_there():
            leave(); layout(US); write(hand, wa, Y); far_types(Y)
            layout(("de", ""))
            return far_types(Y)
        many("x11 -> sway, layout changed from us to de during the control | place of y", while_there, 5, "z")
        def command(*what):
            leave()
            said = msg("input", "type:keyboard", *what).strip()
            now = [(i["identifier"], i.get("xkb_active_layout_name"), i.get("xkb_active_layout_index")) for i in json.loads(msg("-t", "get_inputs", "-r")) if i["type"] == "keyboard"]
            log(what, said, now)
        command("xkb_variant", '""'); command("xkb_layout", '"us,de"'); command("xkb_options", "grp:alt_shift_toggle")
        for used, want in (0, "y"), (1, "z"):
            command("xkb_switch_layout", str(used))
            time.sleep(0.3)
            many(f"sway with us,de, number {used} on | own keyboard | place of y", lambda: write(hand, wa, Y), 3, want)
            many(f"x11 -> sway with us,de, number {used} on | place of y", lambda: far_types(Y), 5, want)
            leave()
            many(f"sway with us,de, number {used} on | own keyboard after it | place of y", lambda: write(hand, wa, Y), 3, want)
        # By the keys, as a person does it.
        command("xkb_switch_layout", "0"); chord(hand, [56, 42]); command("xkb_options", "grp:alt_shift_toggle")
        many("sway, changed by the keys to de | own keyboard | place of y", lambda: write(hand, wa, Y), 3, "z")
        many("x11 -> sway, changed by the keys to de | place of y", lambda: far_types(Y), 5, "z")
        return
    both("sway", hand, wa, enter, lambda: push(-20, lambda: not driving()), layout, far, wb)
run(main)

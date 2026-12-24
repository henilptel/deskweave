# SPDX-License-Identifier: GPL-3.0-only
"""Files are dragged from this desktop over the edge, with the whole program. Runs inside own.py, after real.py."""
MANY = 1000
MORE = os.environ.get("MORE", "")
for word in MORE.split():
    if word.startswith("delay"):
        os.environ["DW_DELAY"] = word[5:]
os.makedirs("/tmp/try/many", exist_ok=True)
for i in range(MANY):
    open("/tmp/try/many/picture %04d.txt" % i, "w").write("%d\n" % i)
many = A("many")
wait("its window", lambda: frame("many"), 20)


def order():
    arrange()
    for title, x, y in (("many", 440, 330), ("marks", 60, 420)):
        place(title, x, y)


def arrived(b):
    return [os.path.join(d, f) for d, _s, fs in os.walk(b.dir + "/Downloads") for f in fs if not f.startswith(".")]


def push(step, every):
    def work():
        due = time.monotonic()
        while mouse.pushing:
            mouse.by(step, 0)
            due = max(due + every, time.monotonic() - every)
            time.sleep(max(0, due - time.monotonic()))
    mouse.pushing = True
    mouse.thread = threading.Thread(target=work, daemon=True)
    mouse.thread.start()


def originals():
    return os.path.exists(FILE) and len(os.listdir("/tmp/try/many")) == MANY


KINDS = {
    "file": (lambda: start_drag(source), 1),
    "1000 files": (lambda: start_drag(many, lambda r: isinstance(r, bytes)), MANY),
    "text": (lambda: start_drag(text, lambda r: r != "timeout"), 0),
    "window": (drag_window, 0),
    "nothing": (lambda: mouse.to(1200, 650), 0),
}


def one(a, b, kind, speed, let_go_after=None):
    """`let_go_after`: the button is let go so many seconds after the push begins, wherever the pointer is."""
    hold, files = KINDS[kind]
    app = many if "1000" in kind else source
    shutil.rmtree(b.dir + "/Downloads", ignore_errors=True)
    hold()
    n, drops, keys = a.count("kvm: driving"), target.count("DROP"), source.count("key")
    deletes = app.count("drag-end delete=True")
    ends = app.count("drag-end")
    has = lambda what: sum(what in line for line in a.lines())
    failed, eaten = has("given up after"), has("DIAG the Escape came to us")
    if len(speed) > 2:
        mouse.to(1240, 300)
        pump(0.1)
    start = time.monotonic()
    push(*speed[:2])
    if let_go_after is not None:
        time.sleep(let_go_after)
        mouse.do("NotifyPointerButton", "(ib)", (LEFT, False))
        pump(0.7)
        mouse.stop()
        out = a.count("kvm: driving") > n
        ms = 0
    else:
        out = wait("driving", lambda: a.count("kvm: driving") > n, 4 if len(speed) > 2 else 1.5, must=False)
        ms = (time.monotonic() - start) * 1000
        pump(0.15)
        mouse.stop()
        if kind != "nothing":
            mouse.button(False)
    if out and files:
        wait("the files", lambda: len(arrived(b)) >= files, 1.5 if let_go_after else 20, must=False)
    pump(0.2)
    got = len(arrived(b))
    still = a.count("kvm: driving") > a.count("the pointer is back")
    late = False
    if out and files and not got:
        # The button is up already, and we were not told: a click over there must not send them.
        mouse.do("NotifyPointerButton", "(ib)", (LEFT, True))
        mouse.do("NotifyPointerButton", "(ib)", (LEFT, False))
        pump(0.4)
        late = len(arrived(b)) > 0
    go_home(a)
    pump(0.3)
    failed, eaten = has("given up after") - failed, has("DIAG the Escape came to us") - eaten
    seen = {"crossed": out, "SENT BY THE NEXT CLICK": late, "AT THE FIRST ATTEMPT": out and not failed, "attempts that failed": failed, "Escapes that came to us": eaten, "files arrived": got == files and files > 0, "too few or too many arrived": got not in (0, files),
            "still there after the drop": still and out, "dropped at home": target.count("DROP") > drops,
            "an original is gone": not originals(), "asked to delete": app.count("drag-end delete=True") > deletes,
            "drag ended for the program": app.count("drag-end") > ends}
    # Does home hold anything?
    seen["a list is left"] = lister.ask("TARGETS", quiet=True) is not None
    mouse.to(*middle("target"))
    clicks, moved = target.count("click-pressed"), frame("target")
    mouse.button(True)
    mouse.button(False)
    pump(0.1)
    seen["the first click counts"] = target.count("click-pressed") > clicks
    seen["DROPPED BY THE NEXT CLICK"] = target.count("DROP") > drops and not seen["dropped at home"]
    seen["window moves on"] = frame("target") != moved
    seen["the program got a key"] = source.count("key") > keys
    return seen, ms


def stuck():
    """The program with the files stands still from now on, and goes on later."""
    start_drag(source)
    source.p.send_signal(19)
    threading.Timer(2, lambda: source.p.send_signal(18)).start()


KINDS["file, its program hangs"] = (stuck, 0)


def many_times(a, b, name, kind, speed, times, **more):
    total, took, broken = {}, [], 0
    for _ in range(times):
        log("--", name)
        try:
            seen, ms = one(a, b, kind, speed, **more)
            for k, v in seen.items():
                total[k] = total.get(k, 0) + int(v)
            if seen["crossed"]:
                took.append(ms)
            want = KINDS[kind][1] > 0 or kind == "nothing"
            if seen["crossed"] != want and "let_go_after" not in more:
                for line in [l for l in a.lines() if "kvm" in l][-14:]:
                    log("  A:", line[:180])
        except Exception as e:
            broken += 1
            log("BROKEN", name, e)
            shot("broken")
            mouse.stop()
            mouse.button(False)
            go_home(a)
        clean()
        order()
    answer("d1", name, "of %d: %s; crossed after median %.0f ms, max %.0f" % (
        times - broken, ", ".join("%s %d" % (k, v) for k, v in total.items() if v), statistics.median(took or [0]), max(took or [0])))


def at_the_jump(a, b, times, goes_on):
    """The button is let go as soon as the drag has ended and the pointer was put back."""
    total, waited = {}, []
    for _ in range(times):
        shutil.rmtree(b.dir + "/Downloads", ignore_errors=True)
        start_drag(source)
        has = lambda what: sum(what in line for line in a.lines())
        jumps, n, drops = has("DIAG put back"), a.count("kvm: driving"), target.count("DROP")
        push(*HAND)
        limit = time.monotonic() + 3
        while has("DIAG put back") == jumps and time.monotonic() < limit:
            pass
        jumped = has("DIAG put back") > jumps
        mouse.do("NotifyPointerButton", "(ib)", (LEFT, False))
        if goes_on:
            pump(0.5)
        mouse.stop()
        pump(0.7)
        out = a.count("kvm: driving") > n
        seen = {"it jumped": jumped, "the pointer went over": out}
        go_home(a)
        # The bare pointer after it.
        mouse.to(1200, 650)
        pump(0.6)
        n, start = a.count("kvm: driving"), time.monotonic()
        push(*HAND)
        if wait("driving", lambda: a.count("kvm: driving") > n, 3, must=False):
            waited.append((time.monotonic() - start) * 1000)
        mouse.stop()
        mouse.button(True)
        mouse.button(False)
        pump(0.4)
        go_home(a)
        seen.update({"the bare pointer crosses after it": len(waited) and True, "FILES ARRIVED": len(arrived(b)) > 0,
                     "DROPPED AT HOME": target.count("DROP") > drops, "AN ORIGINAL IS GONE": not originals()})
        for k, v in seen.items():
            total[k] = total.get(k, 0) + int(v)
        clean()
        order()
    answer("d5", "let go at the jump, the hand " + ("goes on" if goes_on else "stops"), "of %d: %s; bare after it median %.0f ms, max %.0f, %d times" % (
        times, ", ".join("%s %d" % (k, v) for k, v in total.items() if v), statistics.median(waited or [0]), max(waited or [0]), len(waited)))


FAST, HAND = (30, 0.002), (4, 0.002)
SLOW = {125: (1, 0.008, 0), 250: (1, 0.004, 0), 400: (1, 0.0025, 0), 600: (3, 0.005, 0), 1000: (4, 0.004, 0)}


def linked(a, b):
    """New rights can need a new link, and there is no network here to find each other."""
    pump(1)
    for _ in range(8):
        if a.device("connected") and b.device("connected"):
            return
        a.cli("connect", "127.0.0.1:%d" % b.port, must=False)
        pump(1)
    raise RuntimeError("no link")


def drags(version):
    a, b = pair(version, True)
    ida, idb = b.device("device_id") or b.device("id"), a.device("device_id") or a.device("id")
    try:
        first = bare(a, 3)
        answer("d0", "the bare pointer crosses", first)
        if first.startswith("0"):
            raise RuntimeError("the capture does not work: " + " ".join(a.cli("kvm").split()))
        b.cli("allow", ida, "be-controlled", "files")
        linked(a, b)
        order()
        many_times(a, b, "file, may not be dragged", "file", HAND, 3)
        many_times(a, b, "nothing, may not be dragged", "nothing", HAND, 10)
        again = bare(a, 3)
        if again.startswith("0"):
            raise RuntimeError("the bare pointer does not cross any more")
        print(a.cli("allow", idb, "control", "drag"))
        linked(a, b)
        if "quick" in MORE:
            many_times(a, b, "file", "file", HAND, 10)
            many_times(a, b, "file, fast", "file", FAST, 5)
            for line in [l for l in a.lines() if "DIAG" in l or " dragged: " in l]:
                log("  D:", line.split("kvm: ")[-1][-230:] if "DIAG" not in line else line[line.index("DIAG"):][:230])
            return
        for kind in KINDS:
            many_times(a, b, kind, kind, HAND, ROUNDS)
        many_times(a, b, "file, fast", "file", FAST, ROUNDS)
        for px, speed in SLOW.items():
            many_times(a, b, "file, %d px/s" % px, "file", speed, ROUNDS)
        at_the_jump(a, b, ROUNDS, False)
        at_the_jump(a, b, ROUNDS, True)
        for ms in range(600, 760, 10):
            many_times(a, b, "file, let go after %d ms" % ms, "file", HAND, 2, let_go_after=ms / 1000)
        rest(a, version, "after all that")
        answer("d3", "XWayland did not answer in time", a.count("no answer in time"))
    finally:
        names = [l for l in a.lines() + b.lines() if "drag-me" in l or "picture 0" in l]
        answer("d4", "lines of the logs with a name of a file", len(names))
        for line in names[:3]:
            log("  !", line[:200])
        times = [l.split("dragged: ")[1] for l in a.lines() if " dragged: " in l]
        for line in times[::5]:
            log("  A:", line)
        for d in (a, b):
            d.p.terminate()
            d.p.wait(10)


if "managers" not in PARTS:
    drags("own")

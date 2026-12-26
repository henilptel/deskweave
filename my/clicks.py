def trial(env, a, id_b):
    out = [f"GNOME {VERSION}"]
    def at(y):
        go_home(); mouse.to(WIDTH - 301, y); time.sleep(.7)
    for gap in .008, .025:
        for y in 5, 15, 25, 300:
            n = 0
            for _ in range(2):
                at(y); end = time.monotonic() + 2.5
                while not driving() and time.monotonic() < end: mouse.by(10, 0); time.sleep(gap)
                n += driving()
            out.append(f"over {gap * 1000:.0f}ms y{y} {n}/2")
    opened = "Main.panel.statusArea.quickSettings.menu.isOpen"
    for after in .1, .3:
        n = 0
        for _ in range(3):
            at(15)
            for _ in range(34): mouse.by(10, 0); time.sleep(.004)
            time.sleep(after); mouse.click(); time.sleep(.4)
            ok = js(opened); n += bool(ok)
            js("Main.panel.statusArea.quickSettings.menu.close(); 1"); time.sleep(.4)
        out.append(f"menu {after}s {n}/3")
    program = start("edge", [sys.executable, os.path.abspath(desktop_test.__file__), BIN], **env, GDK_BACKEND="wayland")
    wait("program", lambda: "shown" in open(f"{DIR}/edge.log").read()); time.sleep(1.5)
    n = 0
    for _ in range(3):
        at(44); before = open(f"{DIR}/edge.log").read().count("closed")
        for _ in range(34): mouse.by(10, 0); time.sleep(.004)
        time.sleep(.1); mouse.click(); time.sleep(.4); n += open(f"{DIR}/edge.log").read().count("closed") > before
    out.append(f"close button {n}/3"); program.kill(); program.wait()
    at(15); out.append(f"home {not driving()}")
    print("ANSWER", " | ".join(out), flush=True)

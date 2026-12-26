def trial(env, a, id_b):
    out = [f"GNOME {VERSION}"]
    for y in 5, 25, 300:
        go_home(); mouse.to(WIDTH - 301, y); time.sleep(.7); end = time.monotonic() + 2.5
        while not driving() and time.monotonic() < end: mouse.by(10, 0); time.sleep(.008)
        out.append(f"over y{y} {driving()}")
    go_home(); out.append(f"home {not driving()}")
    print("ANSWER", " | ".join(out), flush=True)

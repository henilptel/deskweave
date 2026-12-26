"""Runs in the session of the guest. Commands come on the standard input."""
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
os.environ["VARIANT"] = "guest:x"
source = open(here + "/order.py").read()
exec(compile(source[:source.index('if VARIANT == "child":')], here + "/order.py", "exec"))


def ready():
    owned = lambda name: call("org.freedesktop.DBus", "/", "org.freedesktop.DBus", "NameHasOwner", "(s)", name)[0]
    wait("GNOME Shell", lambda: owned(SHELL) and owned(CAPTURE), 120)

    def is_up():
        try:
            return js("!Main.layoutManager._startingUp")
        except (GLib.Error, RuntimeError):
            return False
    wait("end of its start", is_up, 60)
    js("Main.overview.hide(); 1")
    js("global._signs = 0; global._keymaps = 0; global.backend.connect('keymap-changed', () => { global._keymaps++; }); 1")
    global hand
    hand = globals()["mouse"] = ShellHand()


def look():
    names = js("imports.gi.Clutter.get_default_backend().get_default_seat().list_devices().map(d => d.get_device_name()).filter(n => /eyboard/.test(n))")
    return f"keymaps {keymaps()} | keyboards {len(names)} {names}"


def layouts():
    sources("us", "de", "fr", "pl")
    time.sleep(1)


kept = []
for line in sys.stdin:
    what = line.split()
    try:
        if what[0] == "ready":
            ready(); said = "ok " + str(call(SHELL, "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Get", "(ss)", SHELL, "ShellVersion")[0])
        elif what[0] == "layouts":
            layouts(); said = look()
        elif what[0] == "capture":
            kept.append(ByPortal()); said = f"captures {kept[-1].captures()}"
        elif what[0] == "lock":
            lock(True); time.sleep(1); said = f"GNOME ended it {2 in kept[-1].seen}"
        elif what[0] == "unlock":
            lock(False); time.sleep(1); said = "ok"
        elif what[0] == "quit":
            kept[-1].bus.close_sync(None); time.sleep(1); said = f"GNOME ended it {2 in kept[-1].seen}"
        elif what[0] == "layout":
            activate(int(what[1])); time.sleep(0.6); js("1"); said = look()
        elif what[0] == "look":
            said = look()
    except BaseException as e:
        said = "FAILED " + type(e).__name__ + " " + str(e)[:200].replace("\n", " ")
    print("SAID", said, flush=True)

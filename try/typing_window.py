# A window that writes down the text in it. SIGUSR1 empties it.
import json, signal, gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk
loop = GLib.MainLoop()
win = Gtk.Window(title="typing", default_width=360, default_height=260)
win.set_titlebar(Gtk.HeaderBar())
view = Gtk.TextView()
text = view.get_buffer()
win.set_child(view)
say = lambda what: print(json.dumps(what), flush=True)
text.connect("changed", lambda b: say(["text", b.get_text(b.get_start_iter(), b.get_end_iter(), True)]))
def empty():
    text.set_text("")
    view.get_im_context().reset() if hasattr(view, "get_im_context") else None
    view.grab_focus()
    say(["empty", win.is_active()])
    return True
GLib.unix_signal_add(0, signal.SIGUSR1, empty)
win.connect("close-request", lambda _: loop.quit())
win.present()
view.grab_focus()
say(["up", 0])
loop.run()

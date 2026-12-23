# SPDX-License-Identifier: GPL-3.0-only
"""An X11 program over the whole screen that hides its cursor: argv[1] is blank or xfixes."""
import sys

from Xlib import X, Xatom, display
from Xlib.ext import xfixes  # noqa: F401

d = display.Display()
s = d.screen()
w = s.root.create_window(0, 0, 1280, 720, 0, s.root_depth, X.InputOutput, X.CopyFromParent, background_pixel=0x204060,
                         event_mask=X.PointerMotionMask | X.ButtonPressMask | X.ButtonReleaseMask | X.EnterWindowMask | X.LeaveWindowMask)
w.set_wm_name("hidden")
w.change_property(d.intern_atom("_NET_WM_STATE"), Xatom.ATOM, 32, [d.intern_atom("_NET_WM_STATE_FULLSCREEN")])
if sys.argv[1] == "blank":
    p = w.create_pixmap(1, 1, 1)
    gc = p.create_gc(foreground=0)
    p.fill_rectangle(gc, 0, 0, 1, 1)
    w.change_attributes(cursor=p.create_cursor(p, (0, 0, 0), (0, 0, 0), 0, 0))
else:
    d.xfixes_query_version()
    s.root.xfixes_hide_cursor()
w.map()
d.flush()
names = {X.MotionNotify: "motion", X.ButtonPress: "press", X.ButtonRelease: "release", X.EnterNotify: "enter", X.LeaveNotify: "leave"}
while True:
    e = d.next_event()
    if e.type in names:
        print(names[e.type], e.root_x, e.root_y, flush=True)

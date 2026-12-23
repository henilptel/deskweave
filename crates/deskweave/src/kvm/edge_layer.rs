// SPDX-License-Identifier: GPL-3.0-only

//! The pointer at an edge where the desktop has layer-shell (sway and others): a see-through strip
//! of one pixel. The pointer gets into it only with no button held, and the input stays at home
//! until [`Layer::grab`].

use std::collections::VecDeque;
use std::os::fd::{AsFd, AsRawFd, RawFd};

use tokio::io::Interest;
use tokio::io::unix::AsyncFd;
use wayland_client::globals::{GlobalListContents, registry_queue_init};
use wayland_client::protocol::{
    wl_buffer::WlBuffer,
    wl_compositor::WlCompositor,
    wl_keyboard,
    wl_output::WlOutput,
    wl_pointer, wl_registry,
    wl_seat::{self, WlSeat},
    wl_surface::WlSurface,
};
use wayland_client::{Connection, Dispatch, EventQueue, Proxy, QueueHandle, WEnum, delegate_noop};
use wayland_protocols::wp::keyboard_shortcuts_inhibit::zv1::client::{
    zwp_keyboard_shortcuts_inhibit_manager_v1::ZwpKeyboardShortcutsInhibitManagerV1 as Inhibit,
    zwp_keyboard_shortcuts_inhibitor_v1::ZwpKeyboardShortcutsInhibitorV1 as Inhibitor,
};
use wayland_protocols::wp::pointer_constraints::zv1::client::{
    zwp_locked_pointer_v1::{self, ZwpLockedPointerV1},
    zwp_pointer_constraints_v1::{Lifetime, ZwpPointerConstraintsV1},
};
use wayland_protocols::wp::relative_pointer::zv1::client::{
    zwp_relative_pointer_manager_v1::ZwpRelativePointerManagerV1,
    zwp_relative_pointer_v1::{self, ZwpRelativePointerV1},
};
use wayland_protocols::wp::single_pixel_buffer::v1::client::wp_single_pixel_buffer_manager_v1::WpSinglePixelBufferManagerV1;
use wayland_protocols::wp::viewporter::client::{
    wp_viewport::WpViewport, wp_viewporter::WpViewporter,
};
use wayland_protocols::xdg::xdg_output::zv1::client::{
    zxdg_output_manager_v1::ZxdgOutputManagerV1,
    zxdg_output_v1::{self, ZxdgOutputV1},
};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::{self, ZwlrLayerShellV1},
    zwlr_layer_surface_v1::{self, Anchor, KeyboardInteractivity, ZwlrLayerSurfaceV1},
};

use super::edge_input::{Input, Rect, Seen, outer};
use super::receiver::Edge;

struct Strip {
    edge: Edge,
    surface: WlSurface,
    layer: ZwlrLayerSurfaceV1,
    viewport: WpViewport,
}

struct State {
    seen: VecDeque<Seen>,
    /// Name in the registry, output, its place, its asker for the place.
    outputs: Vec<(u32, WlOutput, Rect, ZxdgOutputV1)>,
    moved: bool,
    strips: Vec<Strip>,
    /// The strip that the pointer is in.
    inside: Option<WlSurface>,
    entered: u32,
    grabbed: bool,
    ended: bool,
    places: ZxdgOutputManagerV1,
    relative: ZwpRelativePointerManagerV1,
    /// A desktop can start without a mouse, or lose it.
    pointer: Option<wl_pointer::WlPointer>,
    keyboard: Option<wl_keyboard::WlKeyboard>,
    /// See-through.
    pixel: WlBuffer,
}

pub struct Layer {
    connection: Connection,
    fd: AsyncFd<RawFd>,
    queue: EventQueue<State>,
    state: State,
    edges: Vec<Edge>,
    compositor: WlCompositor,
    shell: ZwlrLayerShellV1,
    viewporter: WpViewporter,
    constraints: ZwpPointerConstraintsV1,
    inhibit: Option<Inhibit>,
    seat: WlSeat,
    grab: Option<(ZwpLockedPointerV1, Option<Inhibitor>)>,
}

fn text(e: impl std::fmt::Display) -> String {
    e.to_string()
}

impl Layer {
    pub fn open() -> Result<Self, String> {
        let connection = Connection::connect_to_env().map_err(text)?;
        let (globals, mut queue) = registry_queue_init::<State>(&connection).map_err(text)?;
        let qh = queue.handle();
        let shell = globals.bind(&qh, 1..=4, ()).map_err(text)?;
        let constraints = globals.bind(&qh, 1..=1, ()).map_err(text)?;
        let relative: ZwpRelativePointerManagerV1 = globals.bind(&qh, 1..=1, ()).map_err(text)?;
        let pixels: WpSinglePixelBufferManagerV1 = globals.bind(&qh, 1..=1, ()).map_err(text)?;
        let seat: WlSeat = globals.bind(&qh, 5..=8, ()).map_err(text)?;
        let mut state = State {
            seen: VecDeque::new(),
            outputs: Vec::new(),
            moved: false,
            strips: Vec::new(),
            inside: None,
            entered: 0,
            grabbed: false,
            ended: false,
            places: globals.bind(&qh, 1..=3, ()).map_err(text)?,
            relative,
            pointer: None,
            keyboard: None,
            pixel: pixels.create_u32_rgba_buffer(0, 0, 0, 0, &qh, ()),
        };
        for global in globals.contents().clone_list() {
            if global.interface == WlOutput::interface().name {
                state.add_output(globals.registry(), global.name, global.version, &qh);
            }
        }
        queue.roundtrip(&mut state).map_err(text)?;
        state.moved = false;
        let raw = connection.as_fd().as_raw_fd();
        // SAFETY: the connection owns the descriptor, lives in the same struct and is dropped after it.
        let fd = unsafe { AsyncFd::register_with_interest(raw, Interest::READABLE) };
        Ok(Self {
            fd: fd.map_err(text)?,
            compositor: globals.bind(&qh, 4..=6, ()).map_err(text)?,
            shell,
            viewporter: globals.bind(&qh, 1..=1, ()).map_err(text)?,
            constraints,
            inhibit: globals.bind(&qh, 1..=1, ()).ok(),
            seat,
            grab: None,
            connection,
            queue,
            state,
            edges: Vec::new(),
        })
    }

    pub fn watch(&mut self, edges: Vec<Edge>) -> Result<(), String> {
        if self.edges != edges {
            self.edges = edges;
            self.set();
        }
        self.connection.flush().map_err(text)
    }

    fn set(&mut self) {
        self.state.moved = false;
        for strip in self.state.strips.drain(..) {
            strip.viewport.destroy();
            strip.layer.destroy();
            strip.surface.destroy();
        }
        self.state.inside = None;
        let qh = self.queue.handle();
        let screens: Vec<Rect> = self.state.outputs.iter().map(|o| o.2).collect();
        for &edge in &self.edges {
            for (at, from, to) in outer(&screens, edge) {
                let on = self
                    .state
                    .outputs
                    .iter()
                    .find(|(_, _, (x, y, w, h), _)| match edge {
                        Edge::Left => *x == at && (*y..y + h).contains(&from),
                        Edge::Right => x + w == at && (*y..y + h).contains(&from),
                        Edge::Top => *y == at && (*x..x + w).contains(&from),
                        Edge::Bottom => y + h == at && (*x..x + w).contains(&from),
                    });
                let Some((_, output, (x, y, ..), _)) = on else {
                    continue;
                };
                let surface = self.compositor.create_surface(&qh, ());
                let (overlay, name) = (zwlr_layer_shell_v1::Layer::Overlay, "weave".to_owned());
                let layer =
                    self.shell
                        .get_layer_surface(&surface, Some(output), overlay, name, &qh, ());
                let long = to - from;
                let ((w, h), anchor, (top, left)) = match edge {
                    Edge::Left => ((1, long), Anchor::Top | Anchor::Left, (from - y, 0)),
                    Edge::Right => ((1, long), Anchor::Top | Anchor::Right, (from - y, 0)),
                    Edge::Top => ((long, 1), Anchor::Top | Anchor::Left, (0, from - x)),
                    Edge::Bottom => ((long, 1), Anchor::Bottom | Anchor::Left, (0, from - x)),
                };
                layer.set_size(w.cast_unsigned(), h.cast_unsigned());
                layer.set_anchor(anchor);
                layer.set_margin(top, 0, 0, left);
                layer.set_exclusive_zone(-1);
                let viewport = self.viewporter.get_viewport(&surface, &qh, ());
                viewport.set_destination(w, h);
                surface.commit();
                self.state.strips.push(Strip {
                    edge,
                    surface,
                    layer,
                    viewport,
                });
            }
        }
    }

    /// From now on all input is ours.
    pub fn grab(&mut self) {
        let inside = self.state.inside.as_ref();
        let strip = self
            .state
            .strips
            .iter()
            .find(|s| Some(&s.surface) == inside);
        let Some(strip) = strip else { return };
        let qh = self.queue.handle();
        let Some(pointer) = &self.state.pointer else {
            return;
        };
        let surface = &strip.surface;
        pointer.set_cursor(self.state.entered, None, 0, 0);
        strip
            .layer
            .set_keyboard_interactivity(KeyboardInteractivity::Exclusive);
        surface.commit();
        // sway locks the pointer only for what has the keyboard, so in this order.
        let lock =
            self.constraints
                .lock_pointer(surface, pointer, None, Lifetime::Persistent, &qh, ());
        let inhibitor = self.inhibit.as_ref();
        let inhibitor = inhibitor.map(|i| i.inhibit_shortcuts(surface, &self.seat, &qh, ()));
        self.state.grabbed = true;
        self.grab = Some((lock, inhibitor));
        let _ = self.connection.flush();
    }

    pub fn release(&mut self) {
        self.state.grabbed = false;
        self.state.seen.clear();
        let Some((lock, inhibitor)) = self.grab.take() else {
            return;
        };
        lock.destroy();
        if let Some(inhibitor) = inhibitor {
            inhibitor.destroy();
        }
        for strip in &self.state.strips {
            strip
                .layer
                .set_keyboard_interactivity(KeyboardInteractivity::None);
            strip.surface.commit();
        }
        let _ = self.connection.flush();
    }

    pub async fn next(&mut self) -> Result<Seen, String> {
        loop {
            self.queue.dispatch_pending(&mut self.state).map_err(text)?;
            if self.state.moved {
                self.set();
            }
            // What was attached in answer to an event has to go out, too.
            self.connection.flush().map_err(text)?;
            if let Some(seen) = self.state.seen.pop_front() {
                return Ok(seen);
            }
            if self.state.ended {
                return Err("the desktop took the strip at the edge away".to_owned());
            }
            let Some(guard) = self.queue.prepare_read() else {
                continue;
            };
            let mut ready = self.fd.readable().await.map_err(text)?;
            match guard.read() {
                Err(wayland_client::backend::WaylandError::Io(e))
                    if e.kind() == std::io::ErrorKind::WouldBlock =>
                {
                    ready.clear_ready();
                }
                // There may be more: only an empty socket is waited for.
                read => {
                    read.map_err(text)?;
                    ready.retain_ready();
                }
            }
        }
    }
}

impl State {
    fn add_output(
        &mut self,
        r: &wl_registry::WlRegistry,
        name: u32,
        v: u32,
        qh: &QueueHandle<Self>,
    ) {
        let output: WlOutput = r.bind(name, v.min(4), qh, ());
        let place = self.places.get_xdg_output(&output, qh, name);
        self.outputs.push((name, output, (0, 0, 0, 0), place));
    }
}

impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for State {
    fn event(
        state: &mut Self,
        r: &wl_registry::WlRegistry,
        e: wl_registry::Event,
        _: &GlobalListContents,
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        match e {
            wl_registry::Event::Global {
                name,
                interface,
                version,
            } if interface == WlOutput::interface().name => {
                state.add_output(r, name, version, qh);
            }
            wl_registry::Event::GlobalRemove { name } => {
                let before = state.outputs.len();
                state.outputs.retain(|o| o.0 != name);
                state.moved |= state.outputs.len() != before;
            }
            _ => {}
        }
    }
}

impl Dispatch<ZxdgOutputV1, u32> for State {
    fn event(
        state: &mut Self,
        _: &ZxdgOutputV1,
        e: zxdg_output_v1::Event,
        name: &u32,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let Some((_, _, place, _)) = state.outputs.iter_mut().find(|o| o.0 == *name) else {
            return;
        };
        match e {
            zxdg_output_v1::Event::LogicalPosition { x, y } => (place.0, place.1) = (x, y),
            zxdg_output_v1::Event::LogicalSize { width, height } => {
                (place.2, place.3) = (width, height)
            }
            _ => return,
        }
        state.moved = true;
    }
}

impl Dispatch<ZwlrLayerSurfaceV1, ()> for State {
    fn event(
        state: &mut Self,
        layer: &ZwlrLayerSurfaceV1,
        e: zwlr_layer_surface_v1::Event,
        (): &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match e {
            zwlr_layer_surface_v1::Event::Configure { serial, .. } => {
                layer.ack_configure(serial);
                if let Some(strip) = state.strips.iter().find(|s| s.layer == *layer) {
                    strip.surface.attach(Some(&state.pixel), 0, 0);
                    strip.surface.commit();
                }
            }
            // The screen is gone. If it does not say so itself, there is nothing left to wait for.
            zwlr_layer_surface_v1::Event::Closed => {
                state.strips.retain(|s| s.layer != *layer);
                if state.grabbed {
                    state.seen.push_back(Seen::Lost);
                }
            }
            _ => {}
        }
    }
}

impl Dispatch<wl_pointer::WlPointer, ()> for State {
    fn event(
        state: &mut Self,
        _: &wl_pointer::WlPointer,
        e: wl_pointer::Event,
        (): &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        use wl_pointer::{Axis, Event};
        let on = |axis, v: f64| match axis {
            WEnum::Value(Axis::VerticalScroll) => (0.0, v),
            _ => (v, 0.0),
        };
        state.seen.push_back(match e {
            Event::Enter {
                serial, surface, ..
            } => {
                let Some(strip) = state.strips.iter().find(|s| s.surface == surface) else {
                    return;
                };
                state.entered = serial;
                state.inside = Some(surface);
                Seen::Begin(strip.edge)
            }
            Event::Leave { .. } => {
                state.inside = None;
                if !state.grabbed { Seen::Gone } else { return }
            }
            Event::Button { button, state, .. } => {
                let Ok(button) = u16::try_from(button) else {
                    return;
                };
                Seen::Input(Input::Button(
                    button,
                    state == WEnum::Value(wl_pointer::ButtonState::Pressed),
                ))
            }
            Event::Axis { axis, value, .. } => {
                let (x, y) = on(axis, value);
                Seen::Input(Input::Scroll(x, y))
            }
            Event::AxisValue120 { axis, value120 } => {
                let (x, y) = on(axis, value120.into());
                Seen::Input(Input::Wheel(x as i32, y as i32))
            }
            _ => return,
        });
    }
}

impl Dispatch<ZwpRelativePointerV1, ()> for State {
    fn event(
        state: &mut Self,
        _: &ZwpRelativePointerV1,
        e: zwp_relative_pointer_v1::Event,
        (): &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let zwp_relative_pointer_v1::Event::RelativeMotion { dx, dy, .. } = e
            && state.inside.is_some()
        {
            state.seen.push_back(Seen::Input(Input::Motion(dx, dy)));
        }
    }
}

impl Dispatch<wl_keyboard::WlKeyboard, ()> for State {
    fn event(
        state: &mut Self,
        _: &wl_keyboard::WlKeyboard,
        e: wl_keyboard::Event,
        (): &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        state.seen.push_back(match e {
            wl_keyboard::Event::Key { key, state, .. } => {
                let Ok(key) = u16::try_from(key) else { return };
                Seen::Input(Input::Key(
                    key,
                    state == WEnum::Value(wl_keyboard::KeyState::Pressed),
                ))
            }
            wl_keyboard::Event::Modifiers { mods_depressed, .. } => {
                Seen::Input(Input::Modifiers(mods_depressed))
            }
            // Another program, or the lock, took the keyboard.
            wl_keyboard::Event::Leave { .. } if state.grabbed => Seen::Lost,
            _ => return,
        });
    }
}

impl Dispatch<ZwpLockedPointerV1, ()> for State {
    fn event(
        state: &mut Self,
        _: &ZwpLockedPointerV1,
        e: zwp_locked_pointer_v1::Event,
        (): &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if matches!(e, zwp_locked_pointer_v1::Event::Unlocked) && state.grabbed {
            state.seen.push_back(Seen::Lost);
        }
    }
}

delegate_noop!(State: ignore WlOutput);
delegate_noop!(State: ignore WlSurface);
delegate_noop!(State: ignore WlBuffer);
delegate_noop!(State: ignore Inhibitor);
delegate_noop!(State: WlCompositor);
delegate_noop!(State: ZwlrLayerShellV1);
delegate_noop!(State: Inhibit);
delegate_noop!(State: ZwpPointerConstraintsV1);
delegate_noop!(State: ZwpRelativePointerManagerV1);
delegate_noop!(State: WpSinglePixelBufferManagerV1);
delegate_noop!(State: WpViewporter);
delegate_noop!(State: WpViewport);
delegate_noop!(State: ZxdgOutputManagerV1);

impl Dispatch<WlSeat, ()> for State {
    fn event(
        state: &mut Self,
        seat: &WlSeat,
        e: wl_seat::Event,
        (): &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        let wl_seat::Event::Capabilities {
            capabilities: WEnum::Value(has),
        } = e
        else {
            return;
        };
        if !has.contains(wl_seat::Capability::Pointer) {
            state.pointer = None;
        } else if state.pointer.is_none() {
            let pointer = seat.get_pointer(qh, ());
            state.relative.get_relative_pointer(&pointer, qh, ());
            state.pointer = Some(pointer);
        }
        if !has.contains(wl_seat::Capability::Keyboard) {
            state.keyboard = None;
        } else if state.keyboard.is_none() {
            state.keyboard = Some(seat.get_keyboard(qh, ()));
        }
    }
}

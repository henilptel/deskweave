// SPDX-License-Identifier: GPL-3.0-only
//! A capture at the right edge through the portal, driven by lines on stdin. Prints what it sees.
//! Times are CLOCK_MONOTONIC in ms, the same clock as Python's time.monotonic().

/// As it is today.
#[allow(dead_code)]
mod wayland_held;

use std::num::NonZero;
use std::os::unix::net::UnixStream;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering::SeqCst};
use std::time::Duration;

use ashpd::desktop::PersistMode;
use ashpd::desktop::input_capture::*;
use futures_util::StreamExt;
use reis::ei;
use reis::event::{DeviceCapability, EiEvent};
use tokio::io::{AsyncBufReadExt, BufReader};

fn now() -> f64 {
    let mut t = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut t) };
    t.tv_sec as f64 * 1e3 + t.tv_nsec as f64 / 1e6
}

macro_rules! say {
    ($($a:tt)*) => { println!("{:.2} {}", now(), format_args!($($a)*)) };
}

/// A see-through X11 window along the right edge. The pointer gets into it only if no program and
/// no desktop holds it.
fn probe(stop: Arc<AtomicBool>, wide: u16) -> Result<(), Box<dyn std::error::Error>> {
    use x11rb::connection::Connection;
    use x11rb::protocol::{Event, xproto::*};
    let start = now();
    let (conn, screen) = x11rb::connect(None)?;
    let screen = conn.setup().roots[screen].clone();
    let visual = screen
        .allowed_depths
        .iter()
        .find(|d| d.depth == 32)
        .and_then(|d| d.visuals.iter().find(|v| v.class == VisualClass::TRUE_COLOR))
        .ok_or("no visual")?
        .visual_id;
    // The X server believes that the pointer is where it saw it last. If that is in our window, it
    // says "enter" at once, whoever holds the pointer.
    let old = conn.query_pointer(screen.root)?.reply()?;
    let edge = (screen.width_in_pixels - wide) as i16;
    say!("probe old {} {} mask {:#x}", old.root_x, old.root_y, u16::from(old.mask));
    if u16::from(old.mask) & 0x700 != 0 {
        say!("probe held");
        return Ok(());
    }
    if old.root_x >= edge - 1 {
        conn.warp_pointer(x11rb::NONE, screen.root, 0, 0, 0, 0, edge - 40, old.root_y)?;
        let new = conn.query_pointer(screen.root)?.reply()?;
        say!("probe moved to {} {}", new.root_x, new.root_y);
    }
    let map = conn.generate_id()?;
    conn.create_colormap(ColormapAlloc::NONE, map, screen.root, visual)?;
    let win = conn.generate_id()?;
    let aux = CreateWindowAux::new()
        .override_redirect(1)
        .background_pixel(0)
        .border_pixel(0)
        .colormap(map)
        .event_mask(EventMask::ENTER_WINDOW | EventMask::LEAVE_WINDOW | EventMask::EXPOSURE);
    let x = (screen.width_in_pixels - wide) as i16;
    conn.create_window(32, win, screen.root, x, 0, wide, screen.height_in_pixels, 0,
        WindowClass::INPUT_OUTPUT, visual, &aux)?;
    conn.map_window(win)?;
    conn.flush()?;
    say!("probe asked {:.2}", now() - start);
    while !stop.load(SeqCst) {
        while let Some(event) = conn.poll_for_event()? {
            match event {
                Event::EnterNotify(e) => say!("probe enter {:.2} state {:#x} mode {:?}", now() - start, u16::from(e.state), e.mode),
                Event::LeaveNotify(e) => say!("probe leave {:.2} mode {:?}", now() - start, e.mode),
                Event::Expose(_) => say!("probe expose {:.2}", now() - start),
                _ => {}
            }
        }
        std::thread::sleep(Duration::from_micros(200));
    }
    conn.destroy_window(win)?;
    conn.flush()?;
    let _ = conn.get_input_focus()?.reply();
    say!("probe gone");
    Ok(())
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    if let Err(e) = run().await {
        say!("ERROR {e}");
    }
}

async fn run() -> Result<(), Box<dyn std::error::Error>> {
    let portal = InputCapture::new().await?;
    say!("version {}", portal.version());
    let caps = Capabilities::Keyboard | Capabilities::Pointer;
    let token_file = std::env::var("TOKEN").unwrap_or_default();
    let session = if portal.version() >= 2 {
        let session = portal.create_session2(CreateSession2Options::default()).await?;
        let token = std::fs::read_to_string(&token_file).ok();
        say!("token before: {}", token.is_some());
        let options = StartOptions::default()
            .set_capabilities(caps)
            .set_persist_mode(PersistMode::ExplicitlyRevoked)
            .set_restore_token(token);
        let start = now();
        let answer = portal.start(&session, None, options).await?.response()?;
        say!("started after {:.0} ms, token {}", now() - start, answer.restore_token().is_some());
        if let Some(token) = answer.restore_token() {
            std::fs::write(&token_file, token)?;
        }
        session
    } else {
        let start = now();
        let options = CreateSessionOptions::default().set_capabilities(caps);
        let s = portal.create_session(None, options).await?.0;
        say!("started after {:.0} ms", now() - start);
        s
    };
    let fd = portal.connect_to_eis(&session, ConnectToEISOptions::default()).await?;
    let mut context = ei::Context::new(UnixStream::from(fd))?;
    let (mut _connection, mut events) = context
        .handshake_tokio("weave-try", ei::handshake::ContextType::Receiver)
        .await?;
    let mut activated = std::pin::pin!(portal.receive_activated().await?);
    let mut deactivated = std::pin::pin!(portal.receive_deactivated().await?);
    let mut disabled = std::pin::pin!(portal.receive_disabled().await?);
    let mut closed = std::pin::pin!(session.receive_closed().await?);
    let dbus = ashpd::zbus::Connection::session().await?;
    let names = ashpd::zbus::fdo::DBusProxy::new(&dbus).await?;
    let mut owner = names.receive_name_owner_changed_with_args(&[(0, "org.freedesktop.portal.Desktop")]).await?;
    let mut changed = std::pin::pin!(portal.receive_zones_changed().await?);
    let zones = portal.zones(&session, GetZonesOptions::default()).await?.response()?;
    let right = zones.regions().iter().map(|r| r.x_offset() + r.width() as i32).max().ok_or("no zone")?;
    let barriers: Vec<_> = zones
        .regions()
        .iter()
        .filter(|r| r.x_offset() + r.width() as i32 == right)
        .zip(1..)
        .map(|(r, n)| {
            let end = r.y_offset() + r.height() as i32 - 1;
            Barrier::new(NonZero::new(n).unwrap(), (right, r.y_offset(), right, end))
        })
        .collect();
    let set = portal
        .set_pointer_barriers(&session, &barriers, zones.zone_set(), SetPointerBarriersOptions::default())
        .await?
        .response()?;
    say!("zones {:?} failed barriers {:?}", zones.regions(), set.failed_barriers());
    portal.enable(&session, EnableOptions::default()).await?;
    say!("ready");

    let mut lines = BufReader::new(tokio::io::stdin()).lines();
    let (mut at, mut id, mut mode) = ((0.0f64, 0.0f64), None, String::new());
    let mut stop = Arc::new(AtomicBool::new(true));
    let mut auto: Option<f64> = None;
    let mut handle = String::new();
    loop {
        tokio::select! {
            event = events.next() => {
                let Some(event) = event else { say!("ei ended"); return Ok(()) };
                match event? {
                    EiEvent::SeatAdded(e) => {
                        e.seat.bind_capabilities(DeviceCapability::Pointer | DeviceCapability::Keyboard
                            | DeviceCapability::Button | DeviceCapability::Scroll);
                        context.flush()?;
                    }
                    EiEvent::PointerMotion(e) => say!("ei motion {} {}", e.dx, e.dy),
                    EiEvent::Button(e) => say!("ei button {:#x} {:?}", e.button, e.state),
                    EiEvent::KeyboardKey(e) => say!("ei key {} {:?}", e.key, e.state),
                    EiEvent::KeyboardModifiers(e) => say!("ei modifiers {} {} {} {}", e.depressed, e.latched, e.locked, e.group),
                    EiEvent::DeviceStartEmulating(e) => say!("ei start {:?} {}", e.device.name(), e.sequence),
                    EiEvent::DeviceStopEmulating(e) => say!("ei stop {:?}", e.device.name()),
                    EiEvent::Frame(_) => {}
                    EiEvent::DeviceAdded(e) => say!("ei device {:?}", e.device.name()),
                    EiEvent::Disconnected(e) => say!("ei disconnected {:?}", e.reason),
                    other => say!("ei other {}", format!("{other:?}").chars().take(50).collect::<String>()),
                }
            }
            Some(e) = activated.next() => {
                id = e.activation_id();
                handle = e.session_handle().to_string();
                at = e.cursor_position().map_or(at, |(x, y)| (x.into(), y.into()));
                say!("activated {id:?} at {} {} barrier {:?}", at.0, at.1, e.barrier_id());
                if let Some(inside) = auto {
                    let options = ReleaseOptions::default().set_activation_id(id).set_cursor_position((at.0 - inside, at.1));
                    portal.release(&session, options).await?;
                    say!("released");
                }
                if mode.contains("ask") {
                    tokio::spawn(async {
                        let start = now();
                        let held = wayland_held::held_at_home(None, wayland_held::LIMIT).await;
                        say!("ask {held:?} {:.2}", now() - start);
                    });
                }
                if mode.contains("probe") {
                    stop.store(true, SeqCst);
                    stop = Arc::new(AtomicBool::new(false));
                    let (stop, wide) = (stop.clone(), if mode.contains("wide") { 64 } else { 4 });
                    std::thread::spawn(move || if let Err(e) = probe(stop, wide) { say!("probe ERROR {e}") });
                }
            }
            Some(e) = deactivated.next() => say!("deactivated {:?}", e.activation_id()),
            Some(_) = closed.next() => say!("session closed"),
            Some(e) = owner.next() => {
                let there = e.args().is_ok_and(|a| a.new_owner().is_some());
                say!("portal owner now {there}");
                if !there {
                    // Only the socket of the input ends; the program and its bus connection live on.
                    drop(events);
                    drop(_connection);
                    drop(context);
                    say!("dropped the socket");
                    tokio::time::sleep(Duration::from_secs(2)).await;
                    // The part of GNOME lives on, and it holds the session.
                    let closed = dbus.call_method(Some("org.freedesktop.impl.portal.desktop.gnome"), handle.as_str(),
                        Some("org.freedesktop.impl.portal.Session"), "Close", &()).await;
                    say!("closed it at the part of GNOME: {:?}", closed.map(|_| ()));
                    tokio::time::sleep(Duration::from_secs(20)).await;
                    return Ok(());
                }
            }
            Some(_) = disabled.next() => say!("disabled"),
            Some(e) = changed.next() => say!("zones changed {:?}", e.zone_set()),
            line = lines.next_line() => {
                let Some(line) = line? else { return Ok(()) };
                let mut words = line.split(' ');
                match words.next() {
                    Some("release") => {
                        let inside: f64 = words.next().unwrap_or("1").parse()?;
                        let options = ReleaseOptions::default().set_activation_id(id).set_cursor_position((at.0 - inside, at.1));
                        let start = now();
                        portal.release(&session, options).await?;
                        say!("released {inside} {:.2}", now() - start);
                    }
                    Some("mode") => mode = line[4..].to_owned(),
                    Some("auto") => auto = words.next().and_then(|w| w.parse().ok()),
                    Some("unprobe") => stop.store(true, SeqCst),
                    Some("disable") => { portal.disable(&session, DisableOptions::default()).await?; say!("disabled by us") }
                    Some("enable") => { portal.enable(&session, EnableOptions::default()).await?; say!("enabled") }
                    Some("reconnect") => {
                        let fd = portal.connect_to_eis(&session, ConnectToEISOptions::default()).await;
                        say!("connect again: {:?}", fd.is_ok());
                        if let Ok(fd) = fd {
                            context = ei::Context::new(UnixStream::from(fd))?;
                            (_connection, events) = context.handshake_tokio("weave-try", ei::handshake::ContextType::Receiver).await?;
                        }
                    }
                    // The same session, with its edges set once more.
                    Some("barriers") => {
                        portal.disable(&session, DisableOptions::default()).await?;
                        let zones = portal.zones(&session, GetZonesOptions::default()).await?.response()?;
                        let right = zones.regions().iter().map(|r| r.x_offset() + r.width() as i32).max().unwrap_or(0);
                        let r = zones.regions().iter().find(|r| r.x_offset() + r.width() as i32 == right).ok_or("no zone")?;
                        let line = (right, r.y_offset(), right, r.y_offset() + r.height() as i32 - 1);
                        let b = [Barrier::new(NonZero::new(7).unwrap(), line)];
                        let set = portal.set_pointer_barriers(&session, &b, zones.zone_set(), SetPointerBarriersOptions::default()).await?.response();
                        say!("set again at {right}: {:?}", set.map(|s| s.failed_barriers().len()));
                        say!("enable again: {:?}", portal.enable(&session, EnableOptions::default()).await);
                    }
                    Some("quit") => { session.close().await?; say!("closed"); return Ok(()) }
                    _ => {}
                }
            }
        }
    }
}

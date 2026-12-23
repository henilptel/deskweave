// SPDX-License-Identifier: GPL-3.0-only

//! The pointer at an edge, through the InputCapture portal (GNOME, KDE, Hyprland).
//! No task and no timer: all of it happens in `next` and in the calls of the owner.

use std::collections::{HashMap, VecDeque};
use std::num::NonZero;
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::pin::Pin;
use std::rc::Rc;
use std::task::Poll;
use std::time::Duration;

use ashpd::desktop::input_capture::{
    Barrier, Capabilities, ConnectToEISOptions, CreateSession2Options, CreateSessionOptions,
    EnableOptions, GetZonesOptions, InputCapture, Region, ReleaseOptions,
    SetPointerBarriersOptions, StartOptions, Zones,
};
use ashpd::desktop::{PersistMode, Session};
use ashpd::zbus::{self, MessageStream, message::Type, zvariant};
use futures_core::Stream;
use reis::ei;
use reis::event::{DeviceCapability, EiEvent};

use super::edge_input::{Input, Rect, Seen, outer};
use super::receiver::Edge;

/// For each question to the portal that needs no answer of the user.
const ANSWER: Duration = Duration::from_secs(3);
/// So many events wait for the signal that says at which edge it began. It comes over another socket.
const EARLY: usize = 256;

const NAME: &str = "org.freedesktop.portal.Desktop";
const INTERFACE: &str = "org.freedesktop.portal.InputCapture";

pub struct Portal {
    portal: InputCapture,
    session: Rc<Session<InputCapture>>,
    context: ei::Context,
    _connection: reis::event::Connection,
    events: reis::tokio::EiConvertEventStream,
    signals: MessageStream,
    /// The user or the desktop closes the session.
    closed: Pin<Box<dyn Future<Output = ()>>>,
    /// The program of the portal ends.
    owner: MessageStream,
    edges: Vec<Edge>,
    barriers: Vec<Edge>,
    /// The capture that is reported: its number and where it began.
    active: Option<(u32, f64, f64)>,
    edge: Edge,
    /// The one that the events of the socket belong to.
    sending: u32,
    given_back: u32,
    early: VecDeque<Input>,
    ready: VecDeque<Seen>,
}

fn text(e: impl std::fmt::Display) -> String {
    e.to_string()
}

async fn soon<T, E: std::fmt::Display>(
    what: impl Future<Output = Result<T, E>>,
) -> Result<T, String> {
    match tokio::time::timeout(ANSWER, what).await {
        Ok(done) => done.map_err(text),
        Err(_) => Err("the portal does not answer".to_owned()),
    }
}

/// `true`: the user said no.
pub type No = (bool, String);

impl Portal {
    /// Waits as long as the user takes to answer.
    pub async fn open(token: Option<PathBuf>) -> Result<Self, No> {
        let err = |e: String| (false, e);
        // The portal sends its signals only to the connection that asked.
        let bus = soon(zbus::Connection::session()).await.map_err(err)?;
        let portal = soon(InputCapture::with_connection(bus.clone()))
            .await
            .map_err(err)?;
        let wanted = Capabilities::Keyboard | Capabilities::Pointer;
        let refused = |e: ashpd::Error| (matches!(e, ashpd::Error::Response(_)), text(e));
        let session = if portal.version() >= 2 {
            let session = soon(portal.create_session2(CreateSession2Options::default()));
            let session = session.await.map_err(err)?;
            let saved = token.as_ref().and_then(|f| std::fs::read_to_string(f).ok());
            let options = StartOptions::default()
                .set_capabilities(wanted)
                .set_persist_mode(PersistMode::ExplicitlyRevoked)
                .set_restore_token(saved);
            let answer = portal.start(&session, None, options).await;
            let answer = answer.and_then(|a| a.response()).map_err(refused)?;
            if let (Some(file), Some(new)) = (token, answer.restore_token())
                && let Err(e) = std::fs::write(file, new)
            {
                log::warn!("kvm: the permission is not saved: {e}");
            }
            session
        } else {
            let options = CreateSessionOptions::default().set_capabilities(wanted);
            portal
                .create_session(None, options)
                .await
                .map_err(refused)?
                .0
        };
        Self::connect(&bus, portal, session).await.map_err(err)
    }

    async fn connect(
        bus: &zbus::Connection,
        portal: InputCapture,
        session: Session<InputCapture>,
    ) -> Result<Self, String> {
        let fd = soon(portal.connect_to_eis(&session, ConnectToEISOptions::default())).await?;
        let context = ei::Context::new(UnixStream::from(fd)).map_err(text)?;
        let kind = ei::handshake::ContextType::Receiver;
        let (connection, events) = soon(context.handshake_tokio("weave", kind)).await?;
        let rule = |sender, interface| {
            let rule = zbus::MatchRule::builder()
                .msg_type(Type::Signal)
                .sender(sender);
            Ok(rule?.interface(interface)?)
        };
        let signals = rule(NAME, INTERFACE)
            .map_err(|e: zbus::Error| text(e))?
            .build();
        let signals = MessageStream::for_match_rule(signals, bus, None).await;
        let dbus = "org.freedesktop.DBus";
        let owner =
            rule(dbus, dbus).and_then(|r| Ok(r.member("NameOwnerChanged")?.arg(0, NAME)?));
        let owner = owner.map_err(text)?.build();
        let owner = MessageStream::for_match_rule(owner, bus, None).await;
        let session = Rc::new(session);
        let watched = session.clone();
        let closed = Box::pin(async move {
            if let Ok(mut closed) = watched.receive_closed().await.map(Box::pin) {
                std::future::poll_fn(|cx| closed.as_mut().poll_next(cx)).await;
            }
        });
        Ok(Self {
            portal,
            session,
            context,
            _connection: connection,
            events,
            signals: signals.map_err(text)?,
            closed,
            owner: owner.map_err(text)?,
            edges: Vec::new(),
            barriers: Vec::new(),
            active: None,
            edge: Edge::Left,
            sending: 0,
            given_back: 0,
            early: VecDeque::new(),
            ready: VecDeque::new(),
        })
    }

    pub async fn watch(&mut self, edges: Vec<Edge>) -> Result<(), String> {
        if self.edges != edges {
            self.edges = edges;
            self.set().await?;
        }
        Ok(())
    }

    async fn set(&mut self) -> Result<(), String> {
        let options = GetZonesOptions::default();
        let zones = soon(self.portal.zones(&self.session, options)).await?;
        let zones: Zones = zones.response().map_err(text)?;
        self.barriers.clear();
        let rect = |r: &Region| {
            let size = (r.width().cast_signed(), r.height().cast_signed());
            (r.x_offset(), r.y_offset(), size.0, size.1)
        };
        let screens: Vec<Rect> = zones.regions().iter().map(rect).collect();
        let mut barriers = Vec::new();
        for &edge in &self.edges {
            for (at, from, to) in outer(&screens, edge) {
                let line = match edge {
                    Edge::Left | Edge::Right => (at, from, at, to - 1),
                    Edge::Top | Edge::Bottom => (from, at, to - 1, at),
                };
                self.barriers.push(edge);
                let id = u32::try_from(self.barriers.len())
                    .ok()
                    .and_then(NonZero::new);
                barriers.push(Barrier::new(id.expect("a few, from 1"), line));
            }
        }
        let options = SetPointerBarriersOptions::default();
        let set =
            self.portal
                .set_pointer_barriers(&self.session, &barriers, zones.zone_set(), options);
        let failed = soon(set).await?.response().map_err(text)?;
        if !failed.failed_barriers().is_empty() {
            log::warn!(
                "kvm: the desktop refused {} edges",
                failed.failed_barriers().len()
            );
        }
        soon(self.portal.enable(&self.session, EnableOptions::default())).await
    }

    /// Gives the input back, so far inside the edge.
    pub async fn release(&mut self, inside: f64) -> Result<(), String> {
        // A button that was let go is not forgotten: home may still hold it.
        let read = self.ready.drain(..).filter_map(|seen| match seen {
            Seen::Input(input) | Seen::Late(input) => Some(input),
            _ => None,
        });
        let late = read.chain(self.early.drain(..));
        let late: Vec<_> = late.filter(|i| matches!(i, Input::Button(..))).collect();
        self.ready.extend(late.into_iter().map(Seen::Late));
        let Some((id, x, y)) = self.active.take() else {
            return Ok(());
        };
        self.given_back = id;
        let at = match self.edge {
            Edge::Left => (x + inside, y),
            Edge::Right => (x - inside, y),
            Edge::Top => (x, y + inside),
            Edge::Bottom => (x, y - inside),
        };
        let options = ReleaseOptions::default()
            .set_activation_id(id)
            .set_cursor_position(at);
        soon(self.portal.release(&self.session, options)).await
    }

    pub async fn next(&mut self) -> Result<Seen, String> {
        loop {
            if let Some(seen) = self.ready.pop_front() {
                return Ok(seen);
            }
            let Self {
                signals,
                closed,
                owner,
                events,
                ..
            } = self;
            let next = std::future::poll_fn(|cx| {
                if let Poll::Ready(signal) = Pin::new(&mut *signals).poll_next(cx) {
                    return Poll::Ready(Ok(signal));
                }
                let gone = Pin::new(&mut *owner).poll_next(cx).is_ready();
                if gone || closed.as_mut().poll(cx).is_ready() {
                    return Poll::Ready(Ok(None));
                }
                Pin::new(&mut *events).poll_next(cx).map(Err)
            });
            match next.await {
                Ok(Some(signal)) => {
                    if let Some(seen) = self.signal(&signal.map_err(text)?).await? {
                        return Ok(seen);
                    }
                }
                Ok(None) => return Err("the desktop ended the session".to_owned()),
                Err(None) => return Err("the desktop closed the connection".to_owned()),
                Err(Some(event)) => self.event(event.map_err(text)?)?,
            }
        }
    }

    async fn signal(&mut self, signal: &zbus::Message) -> Result<Option<Seen>, String> {
        let (header, body) = (signal.header(), signal.body());
        type Body<'a> = (
            zvariant::ObjectPath<'a>,
            HashMap<&'a str, zvariant::Value<'a>>,
        );
        let (_, more): Body = body.deserialize().map_err(text)?;
        let number = |name| more.get(name).and_then(|v| u32::try_from(v).ok());
        let id = number("activation_id").unwrap_or(self.sending);
        match header.member().map(|m| m.as_str()) {
            Some("Activated") => {
                let at = more.get("cursor_position").and_then(|v| v.try_clone().ok());
                let at = at.and_then(|v| <(f64, f64)>::try_from(v).ok());
                // Older portals do not say which one. Then it is told by the place.
                let barrier =
                    number("barrier_id").and_then(|b| usize::try_from(b).ok()?.checked_sub(1));
                let edge = self.barriers.get(barrier.unwrap_or(0));
                let (Some(&edge), Some((x, y))) = (edge, at) else {
                    return Err("the portal does not say where it began".to_owned());
                };
                self.active = Some((id, x, y));
                self.edge = edge;
                self.ready.push_back(Seen::Begin(edge));
                self.ready.extend(self.early.drain(..).map(Seen::Input));
            }
            Some("Deactivated") if self.active.is_some_and(|a| a.0 == id) => {
                self.active = None;
                return Ok(Some(Seen::Lost));
            }
            Some("Disabled") => return Err("the desktop turned it off".to_owned()),
            Some("ZonesChanged") => self.set().await?,
            _ => {}
        }
        Ok(None)
    }

    fn event(&mut self, event: EiEvent) -> Result<(), String> {
        let input = match event {
            EiEvent::SeatAdded(e) => {
                // GNOME makes no pointer at all if one of the three is missing.
                let pointer = DeviceCapability::Pointer | DeviceCapability::Button;
                let keys = DeviceCapability::Scroll | DeviceCapability::Keyboard;
                e.seat.bind_capabilities(pointer | keys);
                return self.context.flush().map_err(text);
            }
            EiEvent::DeviceStartEmulating(e) => {
                self.sending = e.sequence;
                return Ok(());
            }
            EiEvent::PointerMotion(e) => Input::Motion(e.dx.into(), e.dy.into()),
            EiEvent::Button(e) => {
                let Ok(button) = u16::try_from(e.button) else {
                    return Ok(());
                };
                Input::Button(button, e.state == ei::button::ButtonState::Press)
            }
            EiEvent::ScrollDelta(e) => Input::Scroll(e.dx.into(), e.dy.into()),
            EiEvent::ScrollDiscrete(e) => Input::Wheel(e.discrete_dx, e.discrete_dy),
            EiEvent::KeyboardKey(e) => {
                let Ok(key) = u16::try_from(e.key) else {
                    return Ok(());
                };
                Input::Key(key, e.state == ei::keyboard::KeyState::Press)
            }
            EiEvent::KeyboardModifiers(e) => Input::Modifiers(e.depressed),
            EiEvent::Disconnected(_) => return Err("the desktop closed the connection".to_owned()),
            _ => return Ok(()),
        };
        if self.active.is_some_and(|a| a.0 == self.sending) {
            self.ready.push_back(Seen::Input(input));
        } else if self.sending > self.given_back && self.early.len() < EARLY {
            // Newer than what was given back last, and the portal did not say "activated" yet.
            self.early.push_back(input);
        } else if let Input::Button(..) = input {
            // Of a capture that we just gave back: a release can still be on its way.
            self.ready.push_back(Seen::Late(input));
        }
        Ok(())
    }

    pub async fn close(mut self) {
        let _ = self.release(1.0).await;
        let _ = soon(self.session.close()).await;
    }
}

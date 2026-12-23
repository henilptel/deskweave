// SPDX-License-Identifier: GPL-3.0-only
// Derived from TwinDesk (GPL-3.0-only) @ 1004343: linux-helper/src/capture.c

//! Input capture on Wayland, with Lan Mouse's `input-capture`: the InputCapture portal (GNOME,
//! KDE, Hyprland) or layer-shell (sway and other wlroots). It takes the pointer as soon as that
//! touches an edge, so until a push has crossed, everything here must be ready to give it back.

use std::pin::Pin;
use std::time::{Duration, Instant};

use log::{debug, info};

use super::capture::{Captured, Watch};
use super::crossing::{Held, PUSH_GAP, outward};
use super::edge_input::{Input, Seen as Told};
use super::edge_layer::Layer;
#[cfg(feature = "kvm-portal")]
use super::edge_portal::Portal;
use super::keys::repeats;
use super::lane::{EventKind, ScrollAxis};
use super::receiver::Edge;
use super::wayland_held::{Home, LIMIT, Strip, held_at_home};
use crate::features::Reason;

#[derive(Debug, Clone, Copy, PartialEq)]
enum Mode {
    /// The pointer is not ours.
    Free,
    /// It is at the edge, and is let go if nothing comes until then.
    Pushing(Edge, Instant),
    Driving,
    /// A button was let go while we had the input, and home still believes that it is held.
    Repairing(Repair),
}

/// After XWayland did not answer in time, it is not asked again for this long, and the pointer
/// crosses as if nothing was held. What is held then is noticed when it is let go.
const ASK_PAUSE: Duration = Duration::from_secs(5);

type Answer = Pin<Box<dyn Future<Output = Result<Home, String>>>>;

/// The strip stays for so long after the last push.
const STRIP: Duration = Duration::from_secs(5);
const FREE: Duration = Duration::from_millis(300);

/// How long a [`Repair`] waits for the edge to take the input again, which takes a few milliseconds.
const TAKE_AGAIN: Duration = Duration::from_millis(100);
const TAKE_TRIES: u8 = 3;
/// How long it waits for its own press. If that came later, when the input is given back already,
/// a program at home would see a click, so a desktop that stands still for a moment gets the time.
const OWN_PRESS: Duration = Duration::from_secs(1);
/// The input counts as given back when the edge has not taken it again for this long. The library
/// does not say when the desktop has done it, and the hand may still push.
const QUIET: Duration = Duration::from_millis(30);
/// And if the hand never stops pushing, the button is let go after this.
const GIVE_BACK: Duration = Duration::from_secs(1);

/// Home gets the release that it missed, or a window, a file or a selection hangs on the pointer
/// until the next click. GNOME takes a release only from a device that has pressed the button. So
/// it is pressed while we have the input, where only we see it, and let go when home has it again.
#[derive(Debug, Clone, Copy, PartialEq)]
struct Repair {
    button: u16,
    step: RepairStep,
    until: Instant,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum RepairStep {
    /// The input was given back before we knew. It must come to us once more. So many tries are
    /// left: the desktop may still be giving it back, and then nothing touches the edge.
    TakeAgain(u8),
    Press,
    /// Until then at the latest.
    GiveBack(Instant),
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Seen {
    /// The input is ours.
    Begin,
    Press(u16),
    /// `until` is over.
    Time,
}

#[derive(Debug, PartialEq)]
enum Todo {
    Nothing,
    TakeAgain,
    Press,
    GiveBack,
    LetGo,
    GiveUp,
}

impl Repair {
    fn new(button: u16, captured: bool, now: Instant) -> Self {
        let (step, wait) = match captured {
            true => (RepairStep::Press, OWN_PRESS),
            false => (RepairStep::TakeAgain(TAKE_TRIES - 1), TAKE_AGAIN),
        };
        Self {
            button,
            step,
            until: now + wait,
        }
    }

    fn on(&mut self, seen: Seen, now: Instant) -> Todo {
        match (self.step, seen) {
            (RepairStep::TakeAgain(_), Seen::Begin) => {
                *self = Self::new(self.button, true, now);
                Todo::Press
            }
            // The pointer is not at the edge any more.
            (RepairStep::TakeAgain(0), Seen::Time) => Todo::GiveUp,
            (RepairStep::TakeAgain(tries), Seen::Time) => {
                self.step = RepairStep::TakeAgain(tries - 1);
                self.until = now + TAKE_AGAIN;
                Todo::TakeAgain
            }
            (RepairStep::Press, Seen::Press(button)) if button != self.button => Todo::Nothing,
            (RepairStep::Press, Seen::Press(_) | Seen::Time) => {
                self.step = RepairStep::GiveBack(now + GIVE_BACK);
                self.until = now + QUIET;
                Todo::GiveBack
            }
            (RepairStep::GiveBack(end), Seen::Begin) => {
                self.until = (now + QUIET).min(end);
                Todo::GiveBack
            }
            (RepairStep::GiveBack(_), Seen::Time) => Todo::LetGo,
            _ => Todo::Nothing,
        }
    }
}

pub struct WaylandCapture {
    inner: Inner,
    /// It has ended, and must not be polled again.
    ended: bool,
    watch: Watch,
    mode: Mode,
    held: Held,
    /// Asks whether home holds a button. Only on GNOME: elsewhere a held button is not noticed, and
    /// nothing is repaired.
    ask: Option<fn(Edge) -> Answer>,
    /// Asked for this push, and not answered yet.
    asking: Option<Answer>,
    /// A button is held as long as the pointer does not get into it.
    strip: Option<(Strip, Instant)>,
    /// The pointer got into the strip a moment ago, so until then nothing is held. GNOME 51 lets it in
    /// only when the input is given back, and the next touch of the edge must not ask again.
    free_until: Option<Instant>,
    /// Not asked before this.
    ask_from: Option<Instant>,
    /// The buttons that were pressed since the input is ours.
    pressed: Vec<u16>,
    /// The buttons that home still holds, too, while another one is repaired.
    missed: Vec<u16>,
    /// The edge that took the input last.
    edge: Edge,
}

enum Inner {
    #[cfg(feature = "kvm-portal")]
    Portal(Box<Portal>),
    Layer(Box<Layer>),
}

impl WaylandCapture {
    pub async fn open() -> Result<Self, Reason> {
        info!("kvm: on GNOME and KDE the desktop now asks whether it may capture the input");
        let inner = Self::inner().await?;
        let desktop = std::env::var("XDG_CURRENT_DESKTOP").unwrap_or_default();
        let gnome = desktop.split(':').any(|name| name == "GNOME");
        let ask: fn(Edge) -> Answer = |edge| Box::pin(held_at_home(None, edge, LIMIT));
        Ok(Self::with(inner, gnome.then_some(ask)))
    }

    async fn inner() -> Result<Inner, Reason> {
        #[cfg(feature = "kvm-portal")]
        let why = {
            let token = std::env::var_os("DESKWEAVE_DATA_DIR")
                .map(|d| std::path::PathBuf::from(d).join("capture.token"));
            match Portal::open(token).await {
                Ok(portal) => return Ok(Inner::Portal(Box::new(portal))),
                Err((true, e)) => return Err(Reason::new("portal_refused", e)),
                Err((false, e)) => e,
            }
        };
        #[cfg(not(feature = "kvm-portal"))]
        let why = "this program was built without portal support";
        let layer =
            Layer::open().map_err(|e| Reason::new("not_possible", format!("{why}; {e}")))?;
        Ok(Inner::Layer(Box::new(layer)))
    }

    fn with(inner: Inner, ask: Option<fn(Edge) -> Answer>) -> Self {
        Self {
            inner,
            ended: false,
            watch: Watch::default(),
            mode: Mode::Free,
            held: Held::default(),
            ask,
            asking: None,
            strip: None,
            free_until: None,
            ask_from: None,
            pressed: Vec::new(),
            missed: Vec::new(),
            edge: Edge::Left,
        }
    }

    /// Every edge has one handle for as long as it may be needed: a new one means a new session
    /// of the portal, and another question to the user.
    pub async fn watch(&mut self, watch: &Watch) -> Result<(), String> {
        self.watch = watch.clone();
        let mut edges = watch.placed.clone();
        edges.extend(watch.back.filter(|e| !watch.placed.contains(e)));
        match &mut self.inner {
            #[cfg(feature = "kvm-portal")]
            Inner::Portal(portal) => portal.watch(edges).await,
            Inner::Layer(layer) => layer.watch(edges),
        }
    }

    /// Everything that comes from now on is for the other computer.
    pub fn start(&mut self) -> Result<(), String> {
        if !matches!(self.mode, Mode::Pushing(..)) {
            return Err("the pointer is not at the edge".to_owned());
        }
        if self.asking.is_some() {
            return Err("the desktop has not said whether something is dragged".to_owned());
        }
        self.mode = Mode::Driving;
        if let Inner::Layer(layer) = &mut self.inner {
            layer.grab();
        }
        Ok(())
    }

    /// Gives the pointer and the keyboard back; the pointer is just inside the edge then. During a
    /// repair that happens by itself, in its turn.
    pub async fn release(&mut self) {
        if !matches!(self.mode, Mode::Repairing(_)) {
            self.give_back().await;
        }
    }

    /// Nobody can repair it: this program may not inject input.
    pub async fn cannot_repair(&mut self) {
        self.mode = Mode::Free;
        self.missed.clear();
        self.give_back().await;
    }

    async fn give_back(&mut self) {
        if !matches!(self.mode, Mode::Repairing(_)) {
            self.mode = Mode::Free;
        }
        self.asking = None;
        self.held = Held::default();
        match &mut self.inner {
            #[cfg(feature = "kvm-portal")]
            Inner::Portal(portal) => {
                if let Err(e) = portal.release(1.0).await {
                    debug!("kvm: Wayland: {e}");
                }
            }
            Inner::Layer(layer) => layer.release(),
        }
    }

    pub async fn next(&mut self) -> Captured {
        if self.ended {
            return std::future::pending().await;
        }
        loop {
            let until = match self.mode {
                Mode::Pushing(_, until) => Some(until),
                Mode::Repairing(repair) => Some(repair.until),
                _ => None,
            };
            let inner = &mut self.inner;
            let told = async {
                match inner {
                    #[cfg(feature = "kvm-portal")]
                    Inner::Portal(portal) => portal.next().await,
                    Inner::Layer(layer) => layer.next().await,
                }
            };
            let strip = &self.strip;
            let gone = async {
                match strip {
                    Some((strip, until)) => {
                        let entered = strip.entered();
                        let entered = tokio::time::timeout_at((*until).into(), entered).await;
                        matches!(entered, Ok(Ok(())))
                    }
                    None => std::future::pending().await,
                }
            };
            let event = tokio::select! {
                biased;
                entered = gone => {
                    self.strip = None;
                    self.free_until = entered.then(|| Instant::now() + FREE);
                    continue;
                }
                event = told => event,
                held = answer(&mut self.asking) => {
                    self.asking = None;
                    let held = match held {
                        Ok(Home::Free) => false,
                        Ok(Home::Held(strip)) => {
                            self.strip = strip.map(|s| (s, Instant::now() + STRIP));
                            true
                        }
                        Err(e) => {
                            debug!("kvm: XWayland: {e}");
                            self.ask_from = Some(Instant::now() + ASK_PAUSE);
                            true
                        }
                    };
                    match self.mode {
                        Mode::Pushing(edge, _) if held => return held_push(edge),
                        _ => continue,
                    }
                }
                () = super::service::wait_deadline(until) => {
                    match self.repair(Seen::Time).await {
                        Some(captured) => return captured,
                        None => self.release().await,
                    }
                    continue;
                }
            };
            let event = match event {
                Ok(event) => event,
                Err(e) => {
                    self.ended = true;
                    return Captured::Closed(e.into());
                }
            };
            let captured = match event {
                Told::Begin(edge) => self.begin(edge).await,
                Told::Lost if self.mode == Mode::Driving => {
                    Some(Captured::Lost("the desktop took the input".into()))
                }
                Told::Lost | Told::Gone => {
                    self.release().await;
                    None
                }
                Told::Input(event) | Told::Late(event) => {
                    match (self.button(&event).await, self.mode) {
                        (Some(captured), _) => Some(captured),
                        (_, Mode::Free | Mode::Repairing(_)) => None,
                        (_, Mode::Pushing(edge, _)) => self.push(edge, event).await,
                        (_, Mode::Driving) => captured(event),
                    }
                }
            };
            if let Some(captured) = captured {
                return captured;
            }
        }
    }

    /// Looks for a button that is let go here, but was pressed at home.
    async fn button(&mut self, event: &Input) -> Option<Captured> {
        let &Input::Button(button, pressed) = event else {
            return None;
        };
        if pressed {
            self.pressed.push(button);
            return self.repair(Seen::Press(button)).await;
        }
        if let Some(ours) = self.pressed.iter().position(|b| *b == button) {
            self.pressed.swap_remove(ours);
            return None;
        }
        self.ask?;
        if matches!(self.mode, Mode::Repairing(_)) {
            self.missed.push(button);
            return None;
        }
        let captured = self.mode != Mode::Free;
        self.mode = Mode::Repairing(Repair::new(button, captured, Instant::now()));
        Some(match captured {
            true => Captured::MissedRelease(button),
            false => Captured::TakeAgain(self.edge),
        })
    }

    /// The next step of a repair, if there is one.
    async fn repair(&mut self, seen: Seen) -> Option<Captured> {
        let Mode::Repairing(repair) = &mut self.mode else {
            return None;
        };
        let button = repair.button;
        match repair.on(seen, Instant::now()) {
            Todo::Nothing => {}
            Todo::TakeAgain => return Some(Captured::TakeAgain(self.edge)),
            Todo::Press => return Some(Captured::MissedRelease(button)),
            Todo::GiveBack => {
                self.pressed.clear();
                self.give_back().await;
            }
            Todo::LetGo => {
                self.mode = match self.missed.pop() {
                    Some(next) => {
                        let now = Instant::now();
                        let mut repair = Repair::new(next, false, now);
                        repair.until = now;
                        Mode::Repairing(repair)
                    }
                    None => Mode::Free,
                };
                return Some(Captured::GiveRelease(button));
            }
            Todo::GiveUp => {
                debug!("kvm: Wayland: the edge did not take the input again");
                self.missed.clear();
                self.mode = Mode::Free;
            }
        }
        None
    }

    async fn begin(&mut self, edge: Edge) -> Option<Captured> {
        self.edge = edge;
        self.pressed.clear();
        if matches!(self.mode, Mode::Repairing(_)) {
            return self.repair(Seen::Begin).await;
        }
        if self.mode == Mode::Driving {
            // It starts only once, so the desktop has taken the input in between.
            return Some(Captured::Lost("the desktop took the input".into()));
        }
        if !self.watch.driven && self.watch.open.contains(&edge) {
            self.mode = Mode::Pushing(edge, Instant::now() + PUSH_GAP);
            if let Some((_, until)) = &mut self.strip {
                *until = Instant::now() + STRIP;
                return Some(held_push(edge));
            }
            if self.free_until > Some(Instant::now()) {
                return None;
            }
            let ask = self.ask.filter(|_| self.ask_from <= Some(Instant::now()));
            self.asking = ask.map(|ask| ask(edge));
            return None;
        }
        self.release().await;
        (self.watch.driven && self.watch.back == Some(edge)).then_some(Captured::AtBackEdge)
    }

    /// Input while the pointer is at the edge, but has not crossed.
    async fn push(&mut self, edge: Edge, event: Input) -> Option<Captured> {
        match event {
            Input::Motion(dx, dy) => {
                self.mode = Mode::Pushing(edge, Instant::now() + PUSH_GAP);
                return Some(Captured::Push {
                    edge,
                    outward: outward(edge, dx, dy),
                    position: None,
                    held: self.held,
                });
            }
            Input::Modifiers(depressed) => {
                self.held = held_modifiers(depressed);
            }
            // The user types, clicks or scrolls: the pointer only rests at the edge.
            Input::Key(key, true) if repeats(key) => self.release().await,
            Input::Button(..) | Input::Scroll(..) | Input::Wheel(..) => self.release().await,
            _ => {}
        }
        None
    }

    pub async fn close(self) {
        match self.inner {
            #[cfg(feature = "kvm-portal")]
            Inner::Portal(portal) => portal.close().await,
            Inner::Layer(_) => {}
        }
    }
}

/// Something is held at home: this push does not count, and those before it neither. The answer is
/// [`WaylandCapture::release`], as for each push that must not cross.
fn held_push(edge: Edge) -> Captured {
    Captured::Push {
        edge,
        outward: 0.0,
        position: None,
        held: Held {
            button: true,
            ..Held::default()
        },
    }
}

/// Pending while nothing was asked.
async fn answer(asking: &mut Option<Answer>) -> Result<Home, String> {
    match asking {
        Some(asking) => asking.await,
        None => std::future::pending().await,
    }
}

/// The modifier bits of xkb's usual keymaps.
fn held_modifiers(bits: u32) -> Held {
    Held {
        shift: bits & 1 != 0,
        control: bits & 4 != 0,
        alt: bits & 8 != 0,
        super_key: bits & 64 != 0,
        ..Held::default()
    }
}

fn captured(event: Input) -> Option<Captured> {
    let kind = match event {
        Input::Motion(dx, dy) => return Some(Captured::Motion { dx, dy }),
        Input::Button(code, pressed) => EventKind::Button { code, pressed },
        Input::Key(code, pressed) => EventKind::Key { code, pressed },
        Input::Scroll(0.0, value) => EventKind::ScrollSmooth {
            axis: ScrollAxis::from_wire(0)?,
            value,
        },
        Input::Scroll(value, _) => EventKind::ScrollSmooth {
            axis: ScrollAxis::from_wire(1)?,
            value,
        },
        Input::Wheel(0, v120) => EventKind::Scroll {
            axis: ScrollAxis::from_wire(0)?,
            v120,
        },
        Input::Wheel(v120, _) => EventKind::Scroll {
            axis: ScrollAxis::from_wire(1)?,
            v120,
        },
        Input::Modifiers(_) => return None,
    };
    Some(Captured::Event(kind))
}

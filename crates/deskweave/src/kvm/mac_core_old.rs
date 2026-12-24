#![allow(dead_code)]
// Derived from TwinDesk (GPL-3.0-only) @ 1004343: mac-helper/Sources/macshare-helper/Capture.swift

//! What the capture of a Mac does with each event: report it, let it pass, or keep it from the
//! programs here. No call into the system, so that it is tested on Linux, too. `macos_capture.rs`
//! asks it for each event, on the thread of the tap.

use std::collections::{BTreeSet, VecDeque};
use std::time::{Duration, Instant};

use super::capture::{Captured, Watch};
use super::crossing::{Held, at_outer_edge, outward};
use super::keys::KEY_CAPS_LOCK;
use super::lane::{EventKind, ScrollAxis};
use super::mac_events::{MediaKey, is_down, key_from_mac};
use super::receiver::{Edge, ScreenRect};

/// While driving, a daemon that takes nothing out of the queue for so long does not work any more.
const STUCK: Duration = Duration::from_millis(1500);
const QUEUE_MAX: usize = 1024;
/// The longest wait for the user to let go of what was pressed for the other computer.
pub const RELEASE_WAIT: Duration = Duration::from_secs(3);
/// How old the list of displays may be: one may have been unplugged.
const DISPLAYS_AGE: Duration = Duration::from_millis(500);

/// `CGEventType`. The numbers above these say that the system has turned the tap off.
pub const LEFT_DOWN: u32 = 1;
pub const LEFT_UP: u32 = 2;
const RIGHT_DOWN: u32 = 3;
const RIGHT_UP: u32 = 4;
pub const MOVED: u32 = 5;
const LEFT_DRAGGED: u32 = 6;
const RIGHT_DRAGGED: u32 = 7;
const KEY_DOWN: u32 = 10;
const KEY_UP: u32 = 11;
const FLAGS_CHANGED: u32 = 12;
/// Volume, brightness and the like, and much else (`NX_SYSDEFINED`).
pub const MEDIA: u32 = 14;
const SCROLL: u32 = 22;
const OTHER_DOWN: u32 = 25;
const OTHER_UP: u32 = 26;
const OTHER_DRAGGED: u32 = 27;
const TURNED_OFF: u32 = 0xFFFF;

/// One event, as numbers.
#[derive(Debug, Clone, Copy, Default)]
pub struct Input {
    pub kind: u32,
    pub at: (f64, f64),
    pub delta: (i64, i64),
    pub flags: u64,
    pub key: u16,
    pub repeat: bool,
    pub media: Option<MediaKey>,
    /// 0 left, 1 right, 2 middle.
    pub button: i64,
    /// Down and to the right: points of a trackpad, else lines of a wheel.
    pub scroll: (f64, f64),
    pub smooth: bool,
    /// The fingers are off, and the scrolling runs out.
    pub runs_out: bool,
    /// For a press at home: how often the pasteboard of drags has changed until now.
    pub count: Option<i64>,
}

/// What to do now. Nothing of it may happen while the lock is held.
#[derive(Debug, Default, PartialEq)]
pub struct Answer {
    /// The programs here get the event.
    pub pass: bool,
    pub wake: bool,
    /// Nobody else gives the mouse back: do it now, with the pointer there.
    pub home: Option<(Edge, f64)>,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum State {
    /// At home, or driven: see [`Watch::driven`].
    Free,
    /// The tap that can keep events is there and lets everything pass.
    Starting,
    Driving,
    /// At home again, but something that was pressed for the other computer is still held.
    Leaving(Instant),
}

/// Which events a tap is needed for.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Tap {
    /// Motion without a button, only to look.
    Moves,
    /// The same, and the left button and motion with it: files may be dragged over an edge.
    Drags,
    /// Everything, only to look.
    Look,
    /// Everything, and it can be kept.
    Keep,
}

impl Tap {
    /// One bit for each kind.
    pub fn events(self) -> u64 {
        match self {
            // At home no key and no click is seen.
            Self::Moves => 1 << MOVED,
            Self::Drags => 1 << MOVED | 1 << LEFT_DOWN | 1 << LEFT_UP | 1 << LEFT_DRAGGED,
            // Without gestures and media keys: nobody asks for them.
            Self::Look => 0x0E40_1CFE,
            Self::Keep => u64::MAX,
        }
    }
}

/// A key or a button, for what is held.
type Thing = u32;

fn button(number: i64) -> Thing {
    0x1_0000 + number.clamp(0, 0xFF) as u32
}

fn media(key: MediaKey) -> Thing {
    0x2_0000 + u32::from(key.what)
}

enum What {
    Motion,
    Down(Thing, Option<EventKind>),
    Repeat(Thing),
    Up(Thing, Option<EventKind>),
    CapsLock,
    Scroll,
    /// A media key that the other computer does not have, or no key at all.
    NotOurs,
    Other,
}

pub struct Core {
    state: State,
    watch: Watch,
    displays: Vec<ScreenRect>,
    read_at: Option<Instant>,
    /// Edges where the pointer was with the last motion.
    touched: Vec<Edge>,
    /// Where the pointer touched an edge last.
    left: (Edge, f64),
    /// Pressed while driving. The programs here must not get its release, but that of all others:
    /// they saw the press.
    pressed: BTreeSet<Thing>,
    pub queue: VecDeque<(Instant, Captured)>,
    /// The system has turned off a tap that only looks.
    pub is_dead: bool,
    /// How often the left button was pressed and let go.
    pub clicks: u64,
    /// [`Input::count`] of the press that is still held. It is worth nothing if anything after it was missed.
    pub count: Option<i64>,
}

impl Default for Core {
    fn default() -> Self {
        Self {
            state: State::Free,
            watch: Watch::default(),
            displays: Vec::new(),
            read_at: None,
            touched: Vec::new(),
            left: (Edge::Left, 0.5),
            pressed: BTreeSet::new(),
            queue: VecDeque::new(),
            is_dead: false,
            clicks: 0,
            count: None,
        }
    }
}

impl Core {
    /// While driving and until everything is let go, only [`Self::tap`] afterwards changes.
    pub fn watch(&mut self, watch: &Watch) {
        self.watch = watch.clone();
        self.read_at = None;
        self.touched.clear();
        // What was typed here while another computer controlled this one means something else now.
        if self.state == State::Free {
            self.queue.clear();
        }
    }

    pub fn tap(&self) -> Option<Tap> {
        match self.state {
            State::Free if self.watch.driven => Some(Tap::Look),
            State::Free if !self.watch.drags.is_empty() => Some(Tap::Drags),
            State::Free => (!self.watch.open.is_empty()).then_some(Tap::Moves),
            _ => Some(Tap::Keep),
        }
    }

    pub fn is_driving(&self) -> bool {
        self.state == State::Driving
    }

    /// When to stop waiting for what is held.
    pub fn leaves_at(&self) -> Option<Instant> {
        match self.state {
            State::Leaving(at) => Some(at),
            _ => None,
        }
    }

    pub fn left(&self) -> (Edge, f64) {
        self.left
    }

    pub fn pop(&mut self) -> Option<Captured> {
        Some(self.queue.pop_front()?.1)
    }

    /// Before the tap that can keep events is made.
    pub fn prepare(&mut self) {
        self.state = State::Starting;
        self.pressed.clear();
    }

    /// There is no such tap.
    pub fn give_up(&mut self) {
        self.state = State::Free;
    }

    pub fn begin(&mut self) {
        self.queue.clear();
        self.state = State::Driving;
    }

    /// Whether it drove until now. If not, somebody else has given the mouse back already.
    pub fn leave(&mut self, now: Instant) -> bool {
        let drove = self.is_driving();
        if drove {
            self.queue.clear();
            self.state = State::Leaving(now + RELEASE_WAIT);
        }
        drove
    }

    /// Whether the tap has nothing left to keep.
    pub fn has_left(&mut self, now: Instant) -> bool {
        let over = |at| self.pressed.is_empty() || now >= at;
        let is_over = self.leaves_at().is_some_and(over);
        if is_over {
            self.state = State::Free;
        }
        is_over
    }

    /// Whether the displays must be read before this event.
    pub fn wants_displays(&self, input: &Input, now: Instant) -> bool {
        let is_old = |at| now.saturating_duration_since(at) > DISPLAYS_AGE;
        let looks = match input.kind {
            MOVED => matches!(self.tap(), Some(Tap::Moves | Tap::Drags)),
            LEFT_DRAGGED => self.tap() == Some(Tap::Drags),
            _ => false,
        };
        looks && self.read_at.is_none_or(is_old)
    }

    pub fn set_displays(&mut self, displays: Vec<ScreenRect>, now: Instant) {
        self.displays = displays;
        self.read_at = Some(now);
    }

    pub fn event(&mut self, input: &Input, now: Instant) -> Answer {
        let waiting = self.queue.len();
        let mut answer = Answer {
            pass: true,
            ..Answer::default()
        };
        if input.kind >= TURNED_OFF {
            if self.is_driving() {
                self.lose("macOS turned the capture off", now);
                answer.home = Some(self.left);
            }
            self.is_dead = true;
            answer.wake = true;
            return answer;
        }
        if self.is_driving() && self.is_stuck(now) {
            self.lose(concat!(deskweave_core::name!(), " did not keep up"), now);
            answer.home = Some(self.left);
        }
        if input.kind == LEFT_DOWN || input.kind == LEFT_UP {
            self.clicks += 1;
            self.count = input.count;
        }
        match self.state {
            State::Free if self.watch.driven => self.look(input, now),
            State::Free if [MOVED, LEFT_DRAGGED].contains(&input.kind) => {
                self.at_edges(input, now);
            }
            State::Free | State::Starting => {}
            State::Driving => answer.pass = self.keep(input, now),
            State::Leaving(_) => {
                match what(input) {
                    // Nobody saw its release: it belongs to the programs here now.
                    What::Down(it, _) => {
                        self.pressed.remove(&it);
                    }
                    What::Up(it, _) => answer.pass = !self.pressed.remove(&it),
                    What::Repeat(it) => answer.pass = !self.pressed.contains(&it),
                    _ => {}
                }
                answer.wake = self.pressed.is_empty();
            }
        }
        answer.wake |= answer.home.is_some() || self.queue.len() > waiting;
        answer
    }

    fn is_stuck(&self, now: Instant) -> bool {
        let oldest = self.queue.front();
        self.queue.len() >= QUEUE_MAX
            || oldest.is_some_and(|(at, _)| now.saturating_duration_since(*at) > STUCK)
    }

    fn lose(&mut self, why: &'static str, now: Instant) {
        self.leave(now);
        self.queue.push_back((now, Captured::Lost(why.into())));
    }

    fn report(&mut self, captured: Captured, now: Instant) {
        // Only when the daemon hangs. While driving, `is_stuck` ends it before.
        if self.queue.len() >= QUEUE_MAX {
            self.queue.pop_front();
        }
        self.queue.push_back((now, captured));
    }

    fn report_input(&mut self, kind: impl IntoIterator<Item = EventKind>, now: Instant) {
        for kind in kind {
            self.report(Captured::Event(kind), now);
        }
    }

    /// Motion adds up while nobody takes it, and keeps the time of its beginning.
    fn report_motion(&mut self, (x, y): (i64, i64), now: Instant) {
        if (x, y) == (0, 0) {
            return;
        }
        if let Some((_, Captured::Motion { dx, dy })) = self.queue.back_mut() {
            *dx += x as f64;
            *dy += y as f64;
            return;
        }
        let (dx, dy) = (x as f64, y as f64);
        self.report(Captured::Motion { dx, dy }, now);
    }

    fn at_edges(&mut self, input: &Input, now: Instant) {
        let has = |flag: u64| input.flags & flag != 0;
        let held = Held {
            // With a button it is no `MOVED`.
            button: input.kind != MOVED,
            shift: has(0x2_0000),
            control: has(0x4_0000),
            alt: has(0x8_0000),
            super_key: has(0x10_0000),
            scroll_lock: false,
        };
        let (dx, dy) = (input.delta.0 as f64, input.delta.1 as f64);
        let edges = match held.button {
            true => &self.watch.drags,
            false => &self.watch.open,
        };
        for edge in edges.clone() {
            let position = at_outer_edge(&self.displays, edge, input.at.0, input.at.1);
            let was_there = self.touched.contains(&edge);
            let mut outward = outward(edge, dx, dy);
            if let Some(position) = position {
                self.left = (edge, position);
                if !was_there {
                    self.touched.push(edge);
                }
            } else if was_there {
                // This ends the push.
                self.touched.retain(|e| *e != edge);
                outward = outward.min(-1.0);
            } else {
                continue;
            }
            let push = Captured::Push {
                edge,
                outward,
                position,
                held,
            };
            self.report(push, now);
        }
    }

    /// While driven: what somebody does here.
    fn look(&mut self, input: &Input, now: Instant) {
        match what(input) {
            What::Motion => self.report_motion(input.delta, now),
            What::Down(_, kind) | What::Up(_, kind) => self.report_input(kind, now),
            What::Scroll if !input.runs_out => self.report_input(scrolled(input), now),
            _ => {}
        }
    }

    /// While driving. Returns whether the programs here get it nevertheless.
    fn keep(&mut self, input: &Input, now: Instant) -> bool {
        match what(input) {
            What::Motion => self.report_motion(input.delta, now),
            What::Down(it, kind) => {
                self.pressed.insert(it);
                self.report_input(kind, now);
            }
            What::Up(it, kind) => {
                self.report_input(kind, now);
                return !self.pressed.remove(&it);
            }
            What::CapsLock => {
                let code = KEY_CAPS_LOCK;
                let press = |pressed| EventKind::Key { code, pressed };
                self.report_input([press(true), press(false)], now);
            }
            What::Scroll => self.report_input(scrolled(input), now),
            What::NotOurs => return true,
            // The sender repeats by itself.
            What::Repeat(_) | What::Other => {}
        }
        false
    }
}

fn what(input: &Input) -> What {
    let click = |number: i64, pressed| {
        let code = u16::try_from(number).ok().filter(|n| *n < 5);
        let kind = code.map(|n| EventKind::Button {
            code: 272 + n,
            pressed,
        });
        match pressed {
            true => What::Down(button(number), kind),
            false => What::Up(button(number), kind),
        }
    };
    let typed = |pressed| {
        let code = key_from_mac(input.key);
        let kind = code.map(|code| EventKind::Key { code, pressed });
        match pressed {
            true => What::Down(input.key.into(), kind),
            false => What::Up(input.key.into(), kind),
        }
    };
    match input.kind {
        MOVED | LEFT_DRAGGED | RIGHT_DRAGGED | OTHER_DRAGGED => What::Motion,
        LEFT_DOWN => click(0, true),
        LEFT_UP => click(0, false),
        RIGHT_DOWN => click(1, true),
        RIGHT_UP => click(1, false),
        OTHER_DOWN => click(input.button, true),
        OTHER_UP => click(input.button, false),
        KEY_DOWN if input.repeat => What::Repeat(input.key.into()),
        KEY_DOWN => typed(true),
        KEY_UP => typed(false),
        FLAGS_CHANGED => match key_from_mac(input.key) {
            // It comes once for each switch.
            Some(KEY_CAPS_LOCK) => What::CapsLock,
            Some(code) => is_down(code, input.flags).map_or(What::Other, typed),
            None => What::Other,
        },
        SCROLL => What::Scroll,
        MEDIA => {
            let Some((key, code)) = input.media.and_then(|key| Some((key, key.code()?))) else {
                return What::NotOurs;
            };
            let kind = |pressed| Some(EventKind::Key { code, pressed });
            match key.down {
                true if key.repeat => What::Repeat(media(key)),
                true => What::Down(media(key), kind(true)),
                false => What::Up(media(key), kind(false)),
            }
        }
        _ => What::Other,
    }
}

fn scrolled(input: &Input) -> impl Iterator<Item = EventKind> {
    let (down, right) = input.scroll;
    let smooth = input.smooth;
    [
        (ScrollAxis::Vertical, down),
        (ScrollAxis::Horizontal, right),
    ]
    .into_iter()
    .filter(|(_, value)| *value != 0.0)
    .map(move |(axis, value)| match smooth {
        true => EventKind::ScrollSmooth { axis, value },
        // One line is one notch.
        false => EventKind::Scroll {
            axis,
            v120: (value * 120.0) as i32,
        },
    })
}


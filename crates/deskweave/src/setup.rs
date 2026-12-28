// SPDX-License-Identifier: GPL-3.0-only

//! For ten minutes after a pairing by the number, one of the two computers may choose for both what they share: "Setup
//! packets" in `docs/protocol.md`. The rules are in [`Setup`], without anything around them.

use std::rc::Rc;
use std::time::{Duration, Instant};

use deskweave_core::ipc::{self, ErrorCode};
use log::{debug, info, warn};
use serde_json::{Map, Value};

use crate::app::{AppState, allow};
use crate::changes;
use crate::devices::{LinkMsg, Numbered, Registry, counts};
use crate::features::{self, Features, Refusal};
use crate::json::json;
use crate::packet::{Packet, SETUP_PREFIX};
use crate::task::wait_deadline;
use crate::trust::TrustedDevice;

/// So long after the number a person is taken to sit at both.
const TIME: Duration = Duration::from_secs(600);
/// So often somebody looks while the system asks. macOS tells nobody that a permission was given.
const LOOK: Duration = Duration::from_secs(1);

/// Whether there is anything to choose in this build. Else the program has nothing of this.
pub const HAS: bool = cfg!(any(
    feature = "kvm",
    feature = "screen",
    feature = "clipboard",
    feature = "files"
));

/// What can be chosen. A [`Set`] has one bit for each, in this order.
const THINGS: [&str; 4] = ["control", "screen", "clipboard", "files"];
type Set = u8;
const CONTROL: Set = 1;
const CLIPBOARD: Set = 4;

/// Two for each thing: that the other computer acts on this one, and that this one acts on the other. [`Rights`] has one bit
/// for each, in this order.
const RIGHTS: [&str; 8] = [
    features::KVM_RECEIVE,
    features::KVM_SEND,
    features::SCREEN_LOOK,
    features::SCREEN_SHOW,
    // Until 23e both are for both ways, and the pictures may be missing.
    features::CLIPBOARD,
    features::CLIPBOARD_IMAGES,
    features::FILES_RECEIVE,
    features::FILES_SEND,
];
type Rights = u8;
const IMAGES: Rights = 1 << 5;

const PAGES: [&str; 6] = ["share", "system", "place", "go", "over", "back"];
const ACCESSIBILITY: &str = "accessibility";
const CONTROLLED: &str = "controlled";
const CONTROLS: &str = "controls";
const QUESTIONS: [&str; 4] = ["", ACCESSIBILITY, CONTROLLED, CONTROLS];
const DESKTOPS: [&str; 3] = ["other", "gnome", "kde"];
const DONE: &str = "done";
const OVER: &str = "over";
const CHANGED: &str = "changed";

/// The names of these things.
fn names(set: Set) -> Vec<&'static str> {
    pick(&THINGS, set)
}

fn pick(all: &[&'static str], bits: u8) -> Vec<&'static str> {
    let is_in = |(i, name): (usize, &&'static str)| (bits & 1 << i != 0).then_some(*name);
    all.iter().enumerate().filter_map(is_in).collect()
}

/// The rights for these things, both ways.
fn rights_for(set: Set) -> Rights {
    (0..THINGS.len()).fold(0, |rights, i| rights | ((set >> i & 1) * 3) << (2 * i))
}

/// The things that one of these rights belongs to.
fn things_of(rights: Rights) -> Set {
    (0..THINGS.len()).fold(0, |set, i| set | Set::from(rights >> (2 * i) & 3 != 0) << i)
}

/// Of all the rights those for which this is so.
fn those(is_so: impl Fn(&'static str) -> bool) -> Rights {
    let bit = |rights, (i, right): (usize, &&'static str)| rights | Rights::from(is_so(right)) << i;
    RIGHTS.iter().enumerate().fold(0, bit)
}

/// Nothing at all if one of them is unknown.
fn read_things(from: Option<&Value>) -> Option<Set> {
    let words = from?
        .as_array()
        .filter(|words| words.len() <= THINGS.len())?;
    words.iter().try_fold(0, |set, word| {
        let at = THINGS.iter().position(|thing| word == *thing)?;
        Some(set | 1 << at)
    })
}

fn one_of(from: Option<&Value>, words: &[&'static str]) -> Option<&'static str> {
    let word = from?.as_str()?;
    words.iter().copied().find(|known| *known == word)
}

/// Seen from the computer that says it. `To`: it acts on the other one.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Way {
    Both,
    To,
    From,
}

impl Way {
    fn read(from: Option<&Value>) -> Option<Self> {
        let way = from?.as_str()?;
        [Self::Both, Self::To, Self::From]
            .into_iter()
            .find(|w| w.name() == way)
    }

    fn name(self) -> &'static str {
        match self {
            Self::Both => "both",
            Self::To => "to",
            Self::From => "from",
        }
    }

    /// The same, seen from the other computer.
    fn turned(self) -> Self {
        match self {
            Self::Both => Self::Both,
            Self::To => Self::From,
            Self::From => Self::To,
        }
    }

    /// The rights that this way needs on this computer.
    fn rights(self) -> Rights {
        match self {
            Self::Both => Rights::MAX,
            Self::To => 0b1010_1010,
            Self::From => 0b0101_0101,
        }
    }
}

/// How it stands with a question of the system.
#[cfg_attr(
    not(any(
        all(test, feature = "kvm", feature = "clipboard", feature = "files"),
        all(target_os = "macos", feature = "kvm"),
        all(target_os = "linux", feature = "kvm-portal")
    )),
    expect(dead_code, reason = "no other system asks")
)]
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
enum Answer {
    /// It is answered, or never comes.
    #[default]
    Open,
    Waits,
    Refused,
}

/// What the system of this computer still wants to know from the person here.
#[derive(Debug, Clone, Copy, Default)]
struct System {
    /// One question for both ways.
    is_mac: bool,
    desktop: &'static str,
    /// To be controlled, and to control.
    answers: [Answer; 2],
}

/// What one of the two says of itself.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Is {
    way: Way,
    on: Set,
    locked: Set,
    cannot: Set,
    /// One of [`QUESTIONS`].
    asks: &'static str,
    /// The desktop said no, and has not been asked again.
    refused: bool,
    /// One of [`DESKTOPS`].
    desktop: &'static str,
}

impl Is {
    fn read(from: &Map<String, Value>) -> Option<Self> {
        let set = |name| read_things(from.get(name));
        Some(Self {
            way: Way::read(from.get("way"))?,
            on: set("on")?,
            locked: set("locked")?,
            cannot: set("cannot")?,
            asks: one_of(from.get("asks"), &QUESTIONS)?,
            refused: from.get("refused") == Some(&Value::Bool(true)),
            desktop: one_of(from.get("desktop"), &DESKTOPS)?,
        })
    }

    fn json(self) -> Value {
        json!({
            "way": self.way.name(),
            "on": names(self.on),
            "locked": names(self.locked),
            "cannot": names(self.cannot),
            "asks": self.asks,
            "refused": self.refused,
            "desktop": self.desktop,
        })
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Setup {
    since: Instant,
    /// This computer chooses for both.
    asks_here: bool,
    /// How often that has moved.
    turn: u32,
    page: &'static str,
    /// Whoever chose it, seen from here.
    chosen: Option<(Set, Way)>,
    here: Option<Is>,
    there: Option<Is>,
    /// The person has read the page before the question: to be controlled, and to control.
    read: [bool; 2],
    /// The system has answered.
    answered: [bool; 2],
    ended: Option<&'static str>,
    /// The other one has not heard of the end yet.
    is_untold: bool,
    /// After the end: what is on at one of the two only goes off.
    leaves: bool,
    /// But not what somebody here has changed by hand.
    hand: Rights,
    /// The app here has shown the end.
    is_seen: bool,
    /// More is on, or the other one is done, and nobody has told the person yet.
    has_more: bool,
}

impl Setup {
    fn new(pairing: Numbered) -> Self {
        Self {
            since: pairing.at,
            asks_here: pairing.typed_here,
            turn: 0,
            page: PAGES[0],
            chosen: None,
            here: None,
            there: None,
            read: [false; 2],
            answered: [false; 2],
            ended: None,
            is_untold: false,
            leaves: false,
            hand: 0,
            is_seen: false,
            has_more: false,
        }
    }

    fn is_open(&self) -> bool {
        self.ended.is_none()
    }

    /// Also right if nobody has looked at the clock since.
    fn is_running(&self) -> bool {
        self.is_open() && self.since.elapsed() < TIME
    }

    fn end(&mut self, why: &'static str) {
        self.ended = Some(why);
        self.is_untold = true;
        self.leaves = true;
    }

    fn way(&self) -> Way {
        self.chosen.map_or(Way::Both, |chosen| chosen.1)
    }

    /// What the other one said about the way that is chosen now. Else its answer is still on the way.
    fn there(&self) -> Option<Is> {
        self.there.filter(|there| there.way == self.way().turned())
    }

    /// What is on at both.
    fn shared(&self) -> Set {
        let on = |is: Option<Is>| is.map_or(0, |is| is.on);
        on(self.here.filter(|here| here.way == self.way())) & on(self.there())
    }

    /// This one, without what is not in the newer one, too. What the newer one gives does not count.
    fn less(&self, newer: &Self) -> Self {
        let mut less = self.clone();
        if let (Some(old), Some(new)) = (&mut less.chosen, newer.chosen) {
            old.0 &= if old.1 == new.1 { new.0 } else { 0 };
        }
        if let (Some(old), Some(new)) = (&mut less.there, newer.there) {
            old.on &= if old.way == new.way { new.on } else { 0 };
            old.locked |= new.locked;
            old.cannot |= new.cannot;
        }
        less
    }

    fn take(&mut self) -> bool {
        let is_new = !self.asks_here;
        if is_new {
            self.asks_here = true;
            self.turn += 1;
        }
        is_new
    }

    /// What came from the other computer. `false`: it makes no sense. `is_greater`: this one has the greater ID.
    fn hears(&mut self, what: &str, body: &Map<String, Value>, is_greater: bool) -> bool {
        let heard = match what {
            "take" => self.hears_take(body, is_greater),
            // Only who asks may choose.
            "choice" | "page" if self.asks_here => None,
            "choice" => (|| {
                let set = read_things(body.get("things"))?;
                self.chosen = Some((set, Way::read(body.get("way"))?.turned()));
                Some(())
            })(),
            "page" => one_of(body.get("page"), &PAGES).map(|page| self.page = page),
            "is" => Is::read(body).map(|is| self.there = Some(is)),
            "end" => one_of(body.get("why"), &[DONE, OVER, CHANGED]).map(|why| {
                self.end(why);
                self.has_more |= why == DONE;
                self.is_untold = false;
            }),
            _ => None,
        };
        heard.is_some()
    }

    fn hears_take(&mut self, body: &Map<String, Value>, is_greater: bool) -> Option<()> {
        let turn = u32::try_from(body.get("turn")?.as_u64()?).ok()?;
        // It moves by one each time, so nobody can be further ahead.
        if turn < self.turn || turn > self.turn.saturating_add(1) || turn == 0 {
            return None;
        }
        // At the same turn both have taken it.
        if turn > self.turn || !is_greater {
            self.asks_here = false;
        }
        self.turn = turn;
        Some(())
    }

    /// The things that an administrator locks here, and those that this computer cannot do.
    fn split(way: Way, features: &Features) -> (Set, Set) {
        let needs = way.rights() & !IMAGES;
        let locked = those(|right| features.usable(right).is_err_and(|e| e.2.is_some()));
        let cannot = those(|right| features.usable(right).is_err_and(|e| e.2.is_none()));
        let one_way = if way == Way::Both { 0 } else { CLIPBOARD };
        let locked = things_of(locked & needs) & !one_way;
        (locked, (things_of(cannot & needs) | one_way) & !locked)
    }

    /// What is chosen and possible on both sides.
    fn agreed(&self, features: &Features) -> Set {
        let Some((set, way)) = self.chosen else {
            return 0;
        };
        let (locked, cannot) = Self::split(way, features);
        let there = self.there().map_or(0, |there| there.locked | there.cannot);
        set & !(locked | cannot | there)
    }

    /// Whether this question of the system has to come yet: for to be controlled (0), or to control (1).
    fn waits(&self, i: usize, system: &System) -> bool {
        system.answers[i] != Answer::Open && !self.answered[i]
    }

    /// The question of the system that is next, if its page may be shown now.
    fn asks(&self, features: &Features, system: &System) -> &'static str {
        if self.agreed(features) & CONTROL == 0 {
            return "";
        }
        let way = self.way();
        let controlled = way != Way::To && self.waits(0, system);
        let controls = way != Way::From && self.waits(1, system);
        if system.is_mac {
            return if controlled || controls {
                ACCESSIBILITY
            } else {
                ""
            };
        }
        // The desktop asks for the second one only when the other computer lets this one in.
        let is_ready = self.there().is_some_and(|there| match self.asks_here {
            true => there.on & CONTROL != 0,
            false => there.asks != CONTROLLED,
        });
        match (controlled, controls && is_ready) {
            (true, _) => CONTROLLED,
            (_, true) => CONTROLS,
            _ => "",
        }
    }

    /// What this computer says of itself now.
    fn is(&self, features: &Features, device: &TrustedDevice, system: &System) -> Is {
        let way = self.way();
        let (locked, cannot) = Self::split(way, features);
        let chosen = self.chosen.map_or(0, |chosen| chosen.0) & !(locked | cannot);
        let missing = those(|right| !features::has(device, right)) & way.rights() & !IMAGES;
        let asks = self.asks(features, system);
        // Its right is on by then, or the system would not ask. But nothing works before the yes.
        let waits = if asks.is_empty() { 0 } else { CONTROL };
        Is {
            way,
            on: chosen & !things_of(missing) & !waits,
            locked,
            cannot,
            asks,
            refused: match asks {
                CONTROLLED => system.answers[0] == Answer::Refused,
                CONTROLS => system.answers[1] == Answer::Refused,
                _ => false,
            },
            desktop: system.desktop,
        }
    }

    /// The rights that have to go off now, and those that have to go on.
    fn wants(&self, features: &Features, device: &TrustedDevice, system: &System) -> [Rights; 2] {
        let Some((set, way)) = self.chosen else {
            return [0; 2];
        };
        // At the end each side keeps the chosen things that both have, and nothing goes on any more. The last choice may
        // not have been done yet.
        let stays = if self.is_open() {
            self.agreed(features)
        } else {
            self.shared() & set
        };
        let mut stays = rights_for(stays) & way.rights();
        if features.usable(features::CLIPBOARD_IMAGES).is_err() {
            stays &= !IMAGES;
        }
        let mut may = Rights::MAX;
        if self.asks_here {
            // It goes on only where it is on there, too.
            may = rights_for(self.there().map_or(0, |there| there.on));
            // The desktop asks this one before the other computer is at its own question, and only after its page.
            may |= Rights::from(self.waits(0, system) && !system.is_mac);
        }
        for i in [0, 1] {
            if self.waits(i, system) && !self.read[i] {
                may &= !(1 << i);
            }
        }
        if !self.is_open() {
            may = 0;
        }
        let has = those(|right| features::has(device, right));
        [has & !stays & !self.hand, stays & !has & may]
    }

    /// The person has read the page before the question that is next. Returns the rights that it is about.
    fn reads(&mut self) -> Rights {
        let about = match self.here.map_or("", |here| here.asks) {
            CONTROLLED => 1,
            CONTROLS => 2,
            ACCESSIBILITY => 3 & self.way().rights(),
            _ => 0,
        };
        for i in [0, 1] {
            self.read[i] |= about & 1 << i != 0;
        }
        about
    }

    fn json(&self, features: &Features, now: Instant) -> Value {
        let side = |is: Option<Is>| {
            let asks = is.map(|is| is.asks).filter(|asks| !asks.is_empty());
            json!({
                "asks": asks,
                "desktop": is.map_or(DESKTOPS[0], |is| is.desktop),
                "refused": is.is_some_and(|is| is.refused),
            })
        };
        let both = |set: fn(Is) -> Set| {
            let sides = [self.here, self.there];
            sides.into_iter().flatten().fold(0, |all, is| all | set(is))
        };
        let mut locked = names(both(|is| is.locked));
        if self.asks_here
            && features
                .usable(features::KVM_SEND)
                .is_err_and(|e| e.2.is_some())
        {
            // Where the other one stands cannot be chosen here.
            locked.push("place");
        }
        let left = (self.since + TIME).saturating_duration_since(now);
        json!({
            "asks_here": self.asks_here,
            "page": self.page,
            "on": names(self.shared()),
            "way": self.way().name(),
            "locked": locked,
            "cannot": names(both(|is| is.cannot)),
            "here": side(self.here),
            "there": side(self.there),
            "seconds": if self.is_open() { left.as_secs() } else { 0 },
            "ended": self.ended,
        })
    }
}

fn packet(what: &str, body: &Value) -> Packet {
    let body = body.as_object().cloned().unwrap_or_default();
    Packet::new(format!("{SETUP_PREFIX}{what}"), body)
}

impl Registry {
    fn setup(&mut self, device: &str) -> Option<&mut Setup> {
        self.devices.get_mut(device)?.setup.as_deref_mut()
    }

    fn tell_setup(&self, device: &str, what: &str, body: &Value) -> bool {
        let link = self.devices.get(device).and_then(|d| d.link.as_ref());
        link.is_some_and(|link| link.tx.send(LinkMsg::Send(packet(what, body))).is_ok())
    }

    /// The device is paired by the number, and that is saved.
    pub(crate) fn begin_setup(&mut self, device: &str, pairing: Numbered) {
        if let Some(entry) = self.devices.get_mut(device).filter(|d| HAS && d.paired) {
            info!("for ten minutes one computer may choose for both: this one and {device}");
            entry.setup = Some(Box::new(Setup::new(pairing)));
            self.setup_changed();
        }
    }

    fn setup_changed(&self) {
        self.changes.mark(changes::DEVICES);
        self.setup_news.notify_one();
    }

    /// A new link: what the last one may not have brought there any more.
    pub(crate) fn tell_setup_again(&mut self, device: &str) {
        if !HAS {
            return;
        }
        let Some(setup) = self.setup(device).map(|setup| setup.clone()) else {
            return;
        };
        if setup.asks_here && setup.is_open() {
            if setup.turn > 0 {
                self.tell_setup(device, "take", &json!({ "turn": setup.turn }));
            }
            self.tell_setup(device, "page", &json!({ "page": setup.page }));
            if let Some(chosen) = setup.chosen {
                self.tell_choice(device, chosen);
            }
        }
        if let Some(here) = setup.here.filter(|_| setup.is_open()) {
            self.tell_setup(device, "is", &here.json());
        }
        self.tell_the_end(device);
    }

    fn tell_choice(&self, device: &str, (set, way): (Set, Way)) {
        let body = json!({ "things": names(set), "way": way.name() });
        self.tell_setup(device, "choice", &body);
    }

    /// If it has ended and the other one does not know it. With what was on here at the end, so that both keep the same.
    fn tell_the_end(&mut self, device: &str) {
        let Some(setup) = self.setup(device).filter(|s| s.is_untold) else {
            return;
        };
        let (here, why) = (setup.here, setup.ended.unwrap_or(OVER));
        if let Some(here) = here {
            self.tell_setup(device, "is", &here.json());
        }
        let is_told = self.tell_setup(device, "end", &json!({ "why": why }));
        if let Some(setup) = self.setup(device) {
            setup.is_untold = !is_told;
        }
        self.setup_changed();
    }

    fn end_setup(&mut self, device: &str, why: &'static str) {
        let Some(setup) = self.setup(device).filter(|s| s.is_open()) else {
            return;
        };
        setup.end(why);
        info!("choosing for both ends with {device}: {why}");
        self.tell_the_end(device);
        self.setup_changed();
    }

    /// Somebody here, or the emergency keys, changes these rights of these devices. Nothing takes that back.
    pub(crate) fn changed_by_hand(&mut self, devices: &[String], ids: &[&str]) {
        for device in devices.iter().filter(|_| HAS) {
            self.end_setup(device, CHANGED);
            if let Some(setup) = self.setup(device) {
                setup.hand |= those(|right| ids.contains(&right));
            }
        }
    }

    pub(crate) fn on_setup(&mut self, device: &str, pkt: &Packet) {
        if !HAS {
            return;
        }
        let is_greater = self.our_id.as_str() > device;
        let what = pkt.packet_type.trim_start_matches(SETUP_PREFIX);
        let Some(entry) = self.devices.get_mut(device) else {
            return;
        };
        let setup = entry.setup.as_deref().filter(|setup| setup.is_running());
        let Some(before) = setup else {
            let wants_answer = ["take", "choice", "page"].contains(&what);
            if wants_answer && counts(&mut entry.setups) {
                self.tell_setup(device, "end", &json!({ "why": OVER }));
            }
            return;
        };
        let mut setup = before.clone();
        if !setup.hears(what, &pkt.body, is_greater) {
            debug!("ignoring a setup packet from {device}: {what}");
            return;
        }
        if setup == *before {
            return;
        }
        // The end comes once, and has to arrive.
        if what != "end" && !counts(&mut entry.setups) {
            debug!("too many setup packets from {device}: this one only takes away");
            setup = before.less(&setup);
            if setup == *before {
                return;
            }
        }
        // Ours may have come before the other one had saved the pairing.
        let again = setup
            .here
            .filter(|_| before.there.is_none() && setup.there.is_some());
        entry.setup = Some(Box::new(setup));
        if let Some(here) = again {
            self.tell_setup(device, "is", &here.json());
        }
        self.setup_changed();
    }

    /// What has to change here now. Ends what is over.
    fn setup_wants(&mut self, device: &str, system: &System) -> [Rights; 2] {
        let is_over = |setup: &mut Setup| !setup.is_running();
        if self.setup(device).is_some_and(is_over) {
            self.end_setup(device, OVER);
        }
        let features = Rc::clone(&self.features);
        let trusted = self.trust.get(device).cloned();
        let (Some(trusted), Some(setup)) = (trusted, self.setup(device)) else {
            return Default::default();
        };
        for (is_answered, answer) in setup.answered.iter_mut().zip(system.answers) {
            *is_answered |= answer == Answer::Open;
        }
        if setup.is_open() || setup.leaves {
            return setup.wants(&features, &trusted, system);
        }
        Default::default()
    }

    /// Tells what is so now. Returns when to look again.
    fn setup_is(&mut self, device: &str, system: &System) -> Option<Instant> {
        let features = Rc::clone(&self.features);
        let trusted = self.trust.get(device).cloned()?;
        let setup = self.setup(device)?;
        if !setup.is_open() {
            setup.leaves = false;
            if setup.is_seen && !setup.is_untold {
                self.devices.get_mut(device)?.setup = None;
            }
            return None;
        }
        let is = setup.is(&features, &trusted, system);
        let end = setup.since + TIME;
        let next = match !is.asks.is_empty() && setup.read != [false; 2] {
            true => end.min(Instant::now() + LOOK),
            false => end,
        };
        let before = setup.here.replace(is);
        if before != Some(is) {
            // The same thing the other way is news, too.
            let before = before.filter(|before| before.way == is.way);
            let on = before.map_or(0, |is| is.on);
            setup.has_more |= is.on & !on != 0;
            self.tell_setup(device, "is", &is.json());
            self.setup_changed();
        }
        Some(next)
    }

    /// For the answer of `devices`.
    pub(crate) fn setup_json(&self, setup: Option<&Setup>) -> Value {
        let setup = setup.filter(|setup| HAS && !setup.is_seen);
        setup.map_or(Value::Null, |s| s.json(&self.features, Instant::now()))
    }

    /// The name of one computer that shares more now, and what the two share. Once each time.
    #[cfg(all(feature = "icon", not(target_os = "macos")))]
    pub(crate) fn setup_added(&mut self) -> Option<(String, String)> {
        let (id, words) = self.devices.iter_mut().find_map(|(id, entry)| {
            let setup = entry.setup.as_deref_mut()?;
            std::mem::take(&mut setup.has_more).then(|| (id.clone(), setup.words()))
        })?;
        Some((self.shown_name(&id)?.to_owned(), words))
    }

    /// Whether [`Self::setup_added`] has something to say.
    #[cfg(all(feature = "icon", not(target_os = "macos")))]
    pub(crate) fn has_setup_news(&self) -> bool {
        let mut setups = self.devices.values().filter_map(|d| d.setup.as_deref());
        setups.any(|setup| setup.has_more)
    }
}

#[cfg(all(feature = "icon", not(target_os = "macos")))]
impl Setup {
    fn words(&self) -> String {
        let on = if self.is_open() {
            self.here.map_or(0, |here| here.on)
        } else {
            self.shared() & self.chosen.map_or(0, |chosen| chosen.0)
        };
        if on == 0 {
            return "Nothing is shared yet.".to_owned();
        }
        let names = [
            "mouse and keyboard",
            "screen (it asks each time)",
            "clipboard",
            "files",
        ];
        let way = match self.way() {
            Way::Both => "Both share",
            Way::To => "Only from here to there",
            Way::From => "Only from there to here",
        };
        format!("{way}: {}.", pick(&names, on).join(", "))
    }
}

/// What the system here still has to ask. In a build without mouse and keyboard, on X11, on Windows and on the small Wayland
/// desktops: nothing.
#[cfg_attr(
    not(any(
        all(target_os = "macos", feature = "kvm"),
        all(target_os = "linux", feature = "kvm-portal")
    )),
    expect(clippy::unused_async, unused_variables)
)]
async fn system(app: &AppState) -> System {
    #[cfg_attr(
        not(any(
            all(target_os = "macos", feature = "kvm"),
            all(target_os = "linux", feature = "kvm-portal")
        )),
        expect(unused_mut)
    )]
    let mut system = System {
        desktop: DESKTOPS[0],
        ..System::default()
    };
    #[cfg(all(target_os = "macos", feature = "kvm"))]
    {
        system.is_mac = true;
        if !crate::kvm::macos::may_control() {
            system.answers = [Answer::Waits; 2];
        } else if let Ok(kvm) = &app.kvm {
            // It opens what waited for that.
            kvm.status().await;
        }
    }
    #[cfg(all(target_os = "linux", feature = "kvm-portal"))]
    if let Some((desktop, saved)) = crate::kvm::allowed_for_good()
        && let Ok(kvm) = &app.kvm
        && let Some(status) = kvm.status().await
    {
        system.desktop = desktop;
        let ways = [("backend", "why"), ("capture", "captureWhy")];
        for (i, (open, why)) in ways.into_iter().enumerate() {
            system.answers[i] = match &status[why] {
                _ if saved[i] || status[open] != "none" => Answer::Open,
                why if why == "portal_refused" => Answer::Refused,
                _ => Answer::Waits,
            };
        }
    }
    system
}

/// Does what the open setups want. Returns when to look again.
async fn step(app: &Rc<AppState>) -> Option<Instant> {
    let registry = &app.link_ctx.registry;
    let ids: Vec<String> = {
        let registry = registry.borrow();
        let has_one = registry.devices.values().filter(|d| {
            let setup = d.setup.as_deref();
            setup.is_some_and(|s| s.is_open() || s.leaves || s.is_seen && !s.is_untold)
        });
        has_one.map(|d| d.id.clone()).collect()
    };
    if ids.is_empty() {
        return None;
    }
    let system = system(app).await;
    let mut next: Option<Instant> = None;
    for id in ids {
        let wants = registry.borrow_mut().setup_wants(&id, &system);
        for (rights, on) in wants.into_iter().zip([false, true]) {
            if rights == 0 {
                continue;
            }
            // Somebody may end it while this waits for the disk.
            let still = |registry: &mut Registry| {
                let may = |s: &mut Setup| s.is_running() || !on && (s.is_open() || s.leaves);
                registry.setup(&id).is_some_and(may)
            };
            let rights = pick(&RIGHTS, rights);
            match allow(app, std::slice::from_ref(&id), &rights, on, &still).await {
                Ok(None) => {}
                Ok(Some(reason)) => warn!("{}", reason.text),
                Err(refusal) => warn!("{}", refusal.1),
            }
        }
        let at = registry.borrow_mut().setup_is(&id, &system);
        next = [next, at].into_iter().flatten().min();
    }
    next
}

impl Registry {
    /// Returns the rights that the system asks about now.
    fn does_setup(&mut self, args: &Map<String, Value>) -> Result<Rights, Refusal> {
        let bad = |name| {
            let msg = format!("missing or invalid '{name}'");
            Refusal(ErrorCode::BadArgs, msg, None)
        };
        let refuse = |msg: &str, why| Refusal(ErrorCode::BadState, msg.to_owned(), why);
        let id = args.get("id").and_then(Value::as_str).unwrap_or_default();
        let what = args.get("do").and_then(Value::as_str).unwrap_or_default();
        let is_done = what == DONE;
        let setup = self
            .setup(id)
            .filter(|s| HAS && !s.is_seen && (is_done || s.is_running()));
        let Some(setup) = setup else {
            return Err(refuse("choosing for both computers is over", Some(OVER)));
        };
        if ["choose", "page"].contains(&what) && !setup.asks_here {
            return Err(refuse("the other computer chooses", Some("not_here")));
        }
        let mut about = 0;
        match what {
            "take" => {
                if setup.take() {
                    let turn = setup.turn;
                    self.tell_setup(id, what, &json!({ "turn": turn }));
                }
            }
            "choose" => {
                let set = read_things(args.get("things")).ok_or_else(|| bad("things"))?;
                let way = Way::read(args.get("way")).ok_or_else(|| bad("way"))?;
                setup.chosen = Some((set, way));
                self.tell_choice(id, (set, way));
            }
            "page" => {
                let page = one_of(args.get("page"), &PAGES).ok_or_else(|| bad("page"))?;
                setup.page = page;
                self.tell_setup(id, what, &json!({ "page": page }));
            }
            "ask" => {
                about = setup.reads();
                if about == 0 {
                    return Err(refuse("the system has nothing to ask now", None));
                }
            }
            DONE => {
                self.end_setup(id, DONE);
                if let Some(setup) = self.setup(id) {
                    setup.is_seen = true;
                }
            }
            _ => return Err(bad("do")),
        }
        self.setup_changed();
        Ok(about)
    }
}

/// The `setup` command: what a person here does in an open setup.
pub async fn setup_command(req: &ipc::Request, app: &Rc<AppState>) -> Result<Value, Refusal> {
    let registry = &app.link_ctx.registry;
    let about = registry.borrow_mut().does_setup(&req.args)?;
    let id = req
        .args
        .get("id")
        .and_then(Value::as_str)
        .unwrap_or_default();
    #[cfg(all(target_os = "macos", feature = "kvm"))]
    if about != 0 {
        crate::kvm::macos::ask_for_permission();
    }
    // The desktop said no before, or did not answer. Allowing it once more asks once more.
    let mut about = pick(&RIGHTS, about);
    about.retain(|right| registry.borrow().allows(id, right));
    if !about.is_empty() {
        let still = |registry: &mut Registry| registry.setup(id).is_some_and(|s| s.is_running());
        allow(app, &[id.to_owned()], &about, true, &still).await?;
    }
    let registry = registry.borrow();
    let setup = registry.devices.get(id).and_then(|d| d.setup.as_deref());
    Ok(json!({ "setup": registry.setup_json(setup) }))
}

/// Costs nothing while no setup is open: it waits until one begins.
pub async fn follow(app: Rc<AppState>) {
    let news = Rc::clone(&app.link_ctx.registry.borrow().setup_news);
    loop {
        let next = step(&app).await;
        tokio::select! {
            () = news.notified() => {}
            () = wait_deadline(next) => {}
        }
    }
}

#[cfg(test)]
#[cfg(all(feature = "kvm", feature = "clipboard", feature = "files"))]
mod tests {
    use tokio::sync::mpsc::{UnboundedReceiver, unbounded_channel};

    use super::*;
    use crate::devices::LinkMeta;
    use crate::features::{
        CLIPBOARD_IMAGES, FILES_RECEIVE, FILES_SEND, KVM_RECEIVE, KVM_SEND, NOTIFICATIONS_RECEIVE,
        Policy,
    };
    use crate::identity::{self, Config};
    use crate::trust::{TrustStore, tests::device};

    const IDS: [&str; 2] = [
        "11111111111111111111111111111111",
        "22222222222222222222222222222222",
    ];
    /// Another paired device of both.
    const OTHER: &str = "33333333333333333333333333333333";
    const GNOME: System = System {
        is_mac: false,
        desktop: "gnome",
        answers: [Answer::Waits; 2],
    };
    const MAC: System = System {
        is_mac: true,
        desktop: "other",
        answers: [Answer::Waits; 2],
    };
    const QUIET: System = System {
        is_mac: false,
        desktop: "other",
        answers: [Answer::Open; 2],
    };
    const BOTH_KVM: [&str; 2] = [KVM_RECEIVE, KVM_SEND];

    struct Side {
        registry: Registry,
        link: Option<UnboundedReceiver<LinkMsg>>,
        system: System,
        /// How often a right changed: each time costs the link.
        changes: usize,
        _tmp: tempfile::TempDir,
    }

    /// Two computers that were just paired by the number, and it was typed on the first one.
    struct Two([Side; 2]);

    impl Two {
        fn new(systems: [System; 2], locked: [&[&str]; 2]) -> Self {
            let mut two = Self::strangers(systems, locked);
            for i in [0, 1] {
                let typed_here = i == 0;
                let at = Instant::now();
                let registry = &mut two.0[i].registry;
                registry.begin_setup(IDS[1 - i], Numbered { at, typed_here });
            }
            two.run();
            two
        }

        /// Paired, but by no number.
        fn strangers(systems: [System; 2], locked: [&[&str]; 2]) -> Self {
            let side = |i: usize| {
                let tmp = tempfile::tempdir().expect("tempdir");
                let ours = identity::load_or_create(&tmp.path().join("a"), &tmp.path().join("b"));
                let mut trust = TrustStore::load(tmp.path()).expect("load");
                for id in [IDS[1 - i], OTHER] {
                    let allow: &[&str] = if id == OTHER { &[FILES_SEND] } else { &[] };
                    trust.keep(device(id, allow)).wait().expect("save");
                }
                let locked = locked[i].iter().map(|id| (*id).to_owned()).collect();
                let features = Features::new(Config::default(), Policy::Off(locked));
                let ours = ours.expect("identity");
                let mut registry = Registry::new(trust, &ours, Rc::new(features));
                registry.our_id = IDS[i].to_owned();
                Side {
                    registry,
                    link: None,
                    system: systems[i],
                    changes: 0,
                    _tmp: tmp,
                }
            };
            let mut two = Self([side(0), side(1)]);
            two.link();
            two
        }

        fn link(&mut self) {
            for i in [0, 1] {
                let side = &mut self.0[i];
                let (tx, link) = unbounded_channel();
                let meta = LinkMeta::example(IDS[1 - i], side.registry.capabilities_for(&[]));
                side.link = Some(link);
                side.registry.add_link(meta, tx).expect("accepted");
            }
        }

        fn cut(&mut self) {
            for i in [0, 1] {
                self.0[i].registry.end_links(|_| true);
                self.0[i].link = None;
            }
        }

        fn setup(&self, i: usize) -> &Setup {
            self.0[i].registry.devices[IDS[1 - i]]
                .setup
                .as_deref()
                .expect("a setup")
        }

        fn change(&mut self, i: usize, change: impl FnOnce(&mut Setup)) {
            change(self.0[i].registry.setup(IDS[1 - i]).expect("a setup"));
        }

        fn has(&self, i: usize, right: &str) -> bool {
            let device = self.0[i].registry.trust.get(IDS[1 - i]).expect("paired");
            features::has(device, right)
        }

        /// The rights that each side has given, without those that nobody chooses here.
        fn rights(&self, i: usize) -> Vec<String> {
            let device = self.0[i].registry.trust.get(IDS[1 - i]).expect("paired");
            let mut rights = device.allow.clone().unwrap_or_default();
            rights.sort();
            rights
        }

        fn on(&self, i: usize) -> Value {
            self.json(i)["on"].clone()
        }

        fn json(&self, i: usize) -> Value {
            let registry = &self.0[i].registry;
            registry.setup_json(registry.devices[IDS[1 - i]].setup.as_deref())
        }

        /// One step of the side, as `step` does it.
        fn step(&mut self, i: usize) {
            let (id, side) = (IDS[1 - i], &mut self.0[i]);
            let [off, on] = side.registry.setup_wants(id, &side.system);
            for (rights, is_on) in [(off, false), (on, true)] {
                let rights = pick(&RIGHTS, rights);
                if !rights.is_empty() {
                    side.changes += 1;
                    let trust = &mut side.registry.trust;
                    trust.set_allowed(id, &rights, is_on).expect("save");
                }
            }
            side.registry.setup_is(id, &side.system);
        }

        fn deliver(&mut self, i: usize) -> bool {
            let sent = self.0[i]
                .link
                .as_mut()
                .and_then(|link| link.try_recv().ok());
            let Some(LinkMsg::Send(packet)) = sent else {
                return sent.is_some();
            };
            if packet.packet_type.starts_with(SETUP_PREFIX) {
                self.0[1 - i].registry.on_setup(IDS[i], &packet);
            }
            true
        }

        /// Until both are quiet.
        fn run(&mut self) {
            for _ in 0..100 {
                let is_busy = [0, 1].into_iter().fold(false, |busy, i| {
                    self.step(i);
                    self.deliver(i) || busy
                });
                if !is_busy {
                    return;
                }
            }
            panic!("they never become quiet");
        }

        fn choose(&mut self, i: usize, words: &[&str], way: &str) {
            let set = read_things(Some(&json!(words))).expect("things");
            let way = Way::read(Some(&json!(way))).expect("a way");
            self.change(i, |setup| setup.chosen = Some((set, way)));
            self.0[i].registry.tell_choice(IDS[1 - i], (set, way));
            self.run();
        }

        /// The person has read the page.
        fn ask(&mut self, i: usize) -> Vec<&'static str> {
            let mut about = 0;
            self.change(i, |setup| about = setup.reads());
            self.run();
            pick(&RIGHTS, about)
        }

        fn answers(&mut self, i: usize, answers: [Answer; 2]) {
            self.0[i].system.answers = answers;
            self.run();
        }

        fn sends(&mut self, i: usize, what: &str, body: &Value) {
            let packet = packet(what, body);
            self.0[1 - i].registry.on_setup(IDS[i], &packet);
            self.run();
        }

        fn is_over_for_time(&mut self, i: usize) {
            let long_ago = Instant::now().checked_sub(TIME).expect("a time");
            self.change(i, |setup| setup.since = long_ago);
        }
    }

    const ALL: [&str; 3] = ["control", "clipboard", "files"];

    fn asks(two: &Two, i: usize) -> [Value; 2] {
        let json = two.json(i);
        [json["here"]["asks"].clone(), json["there"]["asks"].clone()]
    }

    #[test]
    fn one_choice_turns_on_the_same_at_both() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        for i in [0, 1] {
            assert!(two.rights(i).is_empty(), "nothing is on before");
            assert_eq!(two.json(i)["asks_here"], i == 0);
        }
        two.choose(0, &ALL, "both");
        for i in [0, 1] {
            assert_eq!(two.on(i), json!(ALL));
            assert!(!two.setup(i).asks_here || i == 0);
            let all = ["clipboard", CLIPBOARD_IMAGES, FILES_RECEIVE, FILES_SEND];
            assert_eq!(two.rights(i), [&all[..], &BOTH_KVM[..]].concat());
            assert_eq!(two.0[i].changes, 1, "the link ends once");
        }
        // Only one way, seen from each of the two.
        two.choose(0, &["control", "files"], "to");
        assert_eq!(two.rights(0), [FILES_SEND, KVM_SEND]);
        assert_eq!(two.rights(1), [FILES_RECEIVE, KVM_RECEIVE]);
        assert_eq!(
            (two.json(0)["way"].clone(), two.json(1)["way"].clone()),
            (json!("to"), json!("from"))
        );
        two.choose(0, &["files"], "from");
        assert_eq!(
            (two.rights(0), two.rights(1)),
            (vec![FILES_RECEIVE.into()], vec![FILES_SEND.into()])
        );
        two.choose(0, &[], "both");
        assert!(two.rights(0).is_empty() && two.rights(1).is_empty());
        for side in &two.0 {
            let other = side.registry.trust.get(OTHER).expect("paired");
            assert_eq!(
                other.allow.as_deref(),
                Some(&[FILES_SEND.to_owned()][..]),
                "nobody else"
            );
        }
    }

    #[cfg(feature = "screen")]
    #[test]
    fn who_chooses_to_sees_the_other_one_and_never_without_a_question() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        two.choose(0, &["screen"], "to");
        assert_eq!(two.rights(0), [features::SCREEN_SHOW]);
        assert_eq!(two.rights(1), [features::SCREEN_LOOK]);
        let trusted = two.0[1].registry.trust.get(IDS[0]).expect("paired");
        assert!(trusted.always_sees.is_none());
    }

    #[test]
    fn the_clipboard_goes_no_single_way_yet() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        two.choose(0, &["clipboard", "files"], "to");
        assert_eq!((two.on(0), two.on(1)), (json!(["files"]), json!(["files"])));
        let cannot = two.json(0)["cannot"].clone();
        assert!(
            cannot
                .as_array()
                .expect("a list")
                .contains(&json!("clipboard"))
        );
    }

    #[test]
    fn what_an_administrator_locks_stays_off_at_both() {
        for i in [0, 1] {
            let mut locked: [&[&str]; 2] = [&[]; 2];
            locked[i] = &[KVM_SEND];
            let mut two = Two::new([QUIET; 2], locked);
            // Known before anybody chooses.
            let word = json!("control");
            for side in [0, 1] {
                let locked = two.json(side)["locked"].clone();
                assert_eq!(locked[0], word);
                // Where the other one stands cannot be chosen here.
                assert_eq!(locked[1] == "place", side == 0 && i == 0);
            }
            two.choose(0, &["control", "files"], "both");
            for side in [0, 1] {
                assert_eq!(two.on(side), json!(["files"]));
                assert!(!BOTH_KVM.iter().any(|right| two.has(side, right)));
            }
            // The other direction is not locked.
            two.choose(0, &["control"], if i == 0 { "from" } else { "to" });
            assert_eq!(
                (two.on(0), two.on(1)),
                (json!(["control"]), json!(["control"]))
            );
            assert!(!two.has(i, KVM_SEND));
        }
        // Pictures are locked, and the text goes all the same.
        let mut two = Two::new([QUIET; 2], [&[], &[CLIPBOARD_IMAGES]]);
        two.choose(0, &["clipboard"], "both");
        assert_eq!(two.on(0), json!(["clipboard"]));
        assert!(!two.has(1, CLIPBOARD_IMAGES));
    }

    #[test]
    fn nothing_changes_without_the_right_to_choose() {
        let choice = json!({ "things": ["control", "files"], "way": "both" });
        // Paired, but not by a number.
        let mut two = Two::strangers([QUIET; 2], [&[]; 2]);
        two.sends(0, "choice", &choice);
        assert!(two.0[1].registry.devices[IDS[0]].setup.is_none() && two.rights(1).is_empty());
        // The one that does not ask.
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        two.sends(1, "choice", &choice);
        two.sends(1, "page", &json!({ "page": "go" }));
        assert_eq!((two.setup(0).chosen, two.setup(0).page), (None, "share"));
        // After ten minutes, even if this computer has not looked at the clock before. Then it takes nothing away, either.
        two.choose(0, &["clipboard"], "both");
        two.is_over_for_time(1);
        two.sends(0, "choice", &choice);
        let is = ["clipboard", CLIPBOARD_IMAGES];
        assert_eq!(
            (two.rights(0), two.rights(1)),
            (
                is.map(str::to_owned).to_vec(),
                is.map(str::to_owned).to_vec()
            )
        );
        assert_eq!(two.json(0)["ended"], "over", "it hears so");
        two.sends(0, "choice", &choice);
        assert_eq!(two.rights(1), is);
        // An unpaired one has no setup any more.
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        let gone = vec![crate::pairing::PairEffect::RemoveTrust];
        drop(two.0[1].registry.apply_effects(IDS[0], gone));
        assert!(two.0[1].registry.devices[IDS[0]].setup.is_none());
    }

    #[test]
    fn a_packet_that_makes_no_sense_changes_nothing() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        let before = two.setup(1).clone();
        let is = |name: &str, value: Value| {
            let mut is = before.there.expect("told").json();
            is[name] = value;
            is
        };
        for (what, body) in [
            (
                "choice",
                json!({ "things": ["control", "all"], "way": "both" }),
            ),
            (
                "choice",
                json!({ "things": ["notifications"], "way": "both" }),
            ),
            ("choice", json!({ "things": ["files"; 5], "way": "both" })),
            ("choice", json!({ "things": "files", "way": "both" })),
            ("choice", json!({ "things": ["files"], "way": "mine" })),
            ("choice", json!({ "things": ["files"] })),
            ("choice", json!({ "way": "both" })),
            ("page", json!({ "page": "elsewhere" })),
            ("page", json!({})),
            ("take", json!({})),
            ("take", json!({ "turn": 0 })),
            ("take", json!({ "turn": 2 })),
            ("take", json!({ "turn": -1 })),
            ("take", json!({ "turn": u64::MAX })),
            ("end", json!({ "why": "because" })),
            ("is", is("asks", json!("password"))),
            ("is", is("desktop", json!("<b>"))),
            ("is", is("on", json!(["everything"]))),
            ("is", json!({})),
            ("more", json!({})),
        ] {
            two.sends(0, what, &body);
            assert_eq!(*two.setup(1), before, "{what} {body:?}");
        }
        assert!(two.rights(1).is_empty());
    }

    #[test]
    fn so_many_packets_count_in_a_minute() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        for i in 0..100 {
            let things: &[&str] = if i % 2 == 0 { &["files"] } else { &[] };
            two.sends(0, "choice", &json!({ "things": things, "way": "both" }));
        }
        assert!(two.0[1].changes <= 30, "{}", two.0[1].changes);
    }

    #[test]
    fn what_is_taken_away_and_the_end_always_count() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        let mut things: [&[&str]; 2] = [&["control", "files"], &["control"]];
        for _ in 0..20 {
            two.choose(0, things[0], "both");
            things.reverse();
        }
        assert_ne!(two.setup(0).chosen, two.setup(1).chosen, "too many");
        // A page that comes now does not count, and more does not come on.
        two.sends(0, "page", &json!({ "page": "go" }));
        assert_eq!(two.setup(1).page, PAGES[0]);
        two.choose(0, &["clipboard"], "both");
        assert!(two.rights(0).is_empty() && two.rights(1).is_empty());

        two.0[0].registry.end_setup(IDS[1], DONE);
        two.run();
        assert_eq!(two.json(1)["ended"], DONE);
        assert!(two.rights(0).is_empty() && two.rights(1).is_empty());
    }

    #[cfg(all(feature = "icon", not(target_os = "macos")))]
    #[test]
    fn the_other_way_is_told_too() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        for (way, says) in [
            ("from", "Only from here to there: mouse and keyboard."),
            ("both", "Both share: mouse and keyboard."),
            ("to", "Only from there to here: mouse and keyboard."),
        ] {
            two.choose(0, &["control"], way);
            let registry = &mut two.0[1].registry;
            let told = registry.setup_added().map(|added| added.1);
            assert_eq!(told.as_deref(), Some(says));
            assert!(
                !registry.has_setup_news() && registry.setup_added().is_none(),
                "once"
            );
        }
    }

    #[test]
    fn a_hand_leaves_nothing_on_that_still_waits() {
        // The desktop of the first one has not been asked yet, so it does not control.
        let mut two = Two::new([GNOME, QUIET], [&[]; 2]);
        two.choose(0, &["control", "clipboard", "files"], "both");
        assert!(two.has(1, KVM_SEND) && !two.has(0, KVM_RECEIVE));
        let registry = &mut two.0[1].registry;
        registry.changed_by_hand(&[IDS[0].to_owned()], &[FILES_SEND]);
        let denied = registry.trust.set_allowed(IDS[0], &[FILES_SEND], false);
        denied.expect("save");
        two.run();
        let copies = ["clipboard", CLIPBOARD_IMAGES];
        assert_eq!(two.rights(1), [&copies[..], &[FILES_RECEIVE]].concat());
        assert_eq!(
            two.rights(0),
            [&copies[..], &[FILES_RECEIVE, FILES_SEND]].concat()
        );
    }

    #[test]
    fn what_the_system_has_not_allowed_is_not_on_and_does_not_stay() {
        for (system, answers) in [
            (GNOME, [Answer::Refused, Answer::Waits]),
            (GNOME, [Answer::Waits; 2]),
            (MAC, [Answer::Waits; 2]),
        ] {
            let mut two = Two::new([QUIET, system], [&[]; 2]);
            two.choose(0, &["control", "files"], "to");
            assert!(!two.ask(1).is_empty(), "the page was read");
            two.answers(1, answers);
            assert!(two.has(1, KVM_RECEIVE), "else the system would not ask");
            for i in [0, 1] {
                assert_eq!(two.on(i), json!(["files"]));
            }
            two.0[0].registry.end_setup(IDS[1], DONE);
            two.run();
            assert_eq!(two.rights(0), [FILES_SEND]);
            assert_eq!(two.rights(1), [FILES_RECEIVE]);
        }
    }

    #[cfg(all(feature = "icon", not(target_os = "macos")))]
    #[test]
    fn of_two_computers_both_are_told() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        let registry = &mut two.0[1].registry;
        let meta = LinkMeta::example(OTHER, registry.capabilities_for(&[]));
        registry
            .add_link(meta, unbounded_channel().0)
            .expect("accepted");
        let (at, typed_here) = (Instant::now(), false);
        registry.begin_setup(OTHER, Numbered { at, typed_here });
        for device in [OTHER, IDS[0]] {
            registry.setup(device).expect("open").has_more = true;
        }
        for _ in 0..2 {
            assert!(registry.has_setup_news() && registry.setup_added().is_some());
        }
        assert!(!registry.has_setup_news() && registry.setup_added().is_none());
    }

    #[test]
    fn who_takes_it_chooses() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        let take = |two: &mut Two, i: usize| {
            two.change(i, |setup| assert!(setup.take()));
            let turn = two.setup(i).turn;
            two.0[i]
                .registry
                .tell_setup(IDS[1 - i], "take", &json!({ "turn": turn }));
        };
        for i in [1, 0, 1] {
            take(&mut two, i);
            two.run();
            assert!(two.setup(i).asks_here && !two.setup(1 - i).asks_here);
            two.choose(i, &["files"], "to");
            assert!(two.has(i, FILES_SEND) && !two.has(i, FILES_RECEIVE));
        }
        // An old one comes once more.
        two.sends(0, "take", &json!({ "turn": 2 }));
        assert!(two.setup(1).asks_here);
        // It is lost with the link, and told at the next one.
        two.cut();
        take(&mut two, 0);
        assert!(two.setup(0).asks_here && two.setup(1).asks_here);
        two.link();
        two.run();
        assert!(two.setup(0).asks_here && !two.setup(1).asks_here);
        // Both at the same turn: the greater ID has it.
        two.change(1, |setup| setup.asks_here = true);
        let turn = json!({ "turn": two.setup(0).turn });
        two.sends(0, "take", &turn);
        two.sends(1, "take", &turn);
        assert!(!two.setup(0).asks_here && two.setup(1).asks_here);
    }

    #[test]
    fn a_choice_that_was_lost_with_the_link_comes_again() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        two.cut();
        two.choose(0, &ALL, "both");
        assert!(
            two.rights(0).is_empty() && two.rights(1).is_empty(),
            "never only one side"
        );
        two.link();
        two.run();
        // The answer is lost, too.
        two.choose(0, &["files"], "both");
        for i in [0, 1] {
            assert_eq!(two.on(i), json!(["files"]));
        }
        let changes = two.0.each_ref().map(|side| side.changes);
        two.cut();
        two.link();
        two.run();
        assert_eq!(
            two.0.each_ref().map(|side| side.changes),
            changes,
            "the same choice twice"
        );
    }

    #[test]
    fn a_desktop_is_asked_only_after_its_page() {
        let mut two = Two::new([QUIET, GNOME], [&[]; 2]);
        two.choose(0, &["control", "files"], "both");
        assert_eq!((two.on(0), two.on(1)), (json!(["files"]), json!(["files"])));
        // The desktop asks as soon as a right is on.
        assert!(
            !BOTH_KVM
                .iter()
                .any(|right| two.has(1, right) || two.has(0, right))
        );
        assert_eq!(asks(&two, 1), [json!(CONTROLLED), Value::Null]);
        assert_eq!(asks(&two, 0), [Value::Null, json!(CONTROLLED)]);
        assert_eq!(two.json(0)["there"]["desktop"], "gnome");
        // No packet can do that.
        for what in ["ask", "is", "page"] {
            two.sends(0, what, &json!({ "page": "go", "asks": "" }));
            assert!(!two.has(1, KVM_RECEIVE));
        }
        assert_eq!(two.ask(1), [KVM_RECEIVE]);
        assert!(two.has(1, KVM_RECEIVE) && !two.has(1, KVM_SEND));
        assert_eq!(
            asks(&two, 1)[0],
            json!(CONTROLLED),
            "it has not answered yet"
        );
        two.answers(1, [Answer::Refused, Answer::Waits]);
        assert_eq!(two.json(0)["there"]["refused"], true);
        assert_eq!(two.ask(1), [KVM_RECEIVE], "once more");
        two.answers(1, [Answer::Open, Answer::Waits]);
        assert_eq!(asks(&two, 1)[0], json!(CONTROLS));
        assert!(!two.has(1, KVM_SEND) && two.on(0) == json!(["files"]));
        assert_eq!(two.ask(1), [KVM_SEND]);
        two.answers(1, [Answer::Open; 2]);
        for i in [0, 1] {
            assert_eq!(two.on(i), json!(["control", "files"]));
            assert_eq!(asks(&two, i), [Value::Null, Value::Null]);
        }
        // Its desktop closes it for a while: that is no new question.
        two.answers(1, [Answer::Waits; 2]);
        assert_eq!(asks(&two, 1)[0], Value::Null);
        assert!(two.ask(1).is_empty());
    }

    #[test]
    fn two_desktops_that_ask_do_so_one_after_the_other() {
        let mut two = Two::new([GNOME; 2], [&[]; 2]);
        two.choose(0, &["control"], "both");
        let mut order = Vec::new();
        while let Some(i) = [0, 1].into_iter().find(|i| !asks(&two, *i)[0].is_null()) {
            let about = two.ask(i);
            order.push((i, about[0]));
            let mut answers = two.0[i].system.answers;
            answers[usize::from(about[0] == KVM_SEND)] = Answer::Open;
            two.answers(i, answers);
            assert!(order.len() <= 4, "{order:?}");
        }
        let is = [
            (0, KVM_RECEIVE),
            (1, KVM_RECEIVE),
            (1, KVM_SEND),
            (0, KVM_SEND),
        ];
        assert_eq!(order, is);
        assert_eq!(
            (two.on(0), two.on(1)),
            (json!(["control"]), json!(["control"]))
        );
    }

    #[test]
    fn a_mac_asks_once_and_after_its_page() {
        for (mac, way) in [
            (0, "both"),
            (0, "to"),
            (0, "from"),
            (1, "both"),
            (1, "to"),
            (1, "from"),
        ] {
            let mut systems = [QUIET; 2];
            systems[mac] = MAC;
            let mut two = Two::new(systems, [&[]; 2]);
            two.choose(0, &["control"], way);
            assert_eq!(asks(&two, mac), [json!(ACCESSIBILITY), Value::Null]);
            assert!(two.rights(mac).is_empty());
            let looks = two.0[mac]
                .registry
                .setup_is(IDS[1 - mac], &MAC)
                .expect("open");
            assert!(
                looks > Instant::now() + LOOK,
                "nobody looks before it is asked"
            );
            assert_eq!(two.ask(mac).len(), if way == "both" { 2 } else { 1 });
            let looks = two.0[mac]
                .registry
                .setup_is(IDS[1 - mac], &MAC)
                .expect("open");
            assert!(looks <= Instant::now() + LOOK);
            two.answers(mac, [Answer::Open; 2]);
            assert_eq!(asks(&two, mac)[0], Value::Null);
            assert_eq!(
                (two.on(0), two.on(1)),
                (json!(["control"]), json!(["control"]))
            );
        }
    }

    #[test]
    fn done_ends_it_for_both() {
        for i in [0, 1] {
            let mut two = Two::new([QUIET; 2], [&[]; 2]);
            two.choose(0, &["files"], "both");
            two.0[i].registry.end_setup(IDS[1 - i], DONE);
            two.change(i, |setup| setup.is_seen = true);
            two.run();
            assert!(two.0[i].registry.devices[IDS[1 - i]].setup.is_none());
            let json = two.json(1 - i);
            assert_eq!(
                (&json["ended"], &json["on"]),
                (&json!(DONE), &json!(["files"]))
            );
            assert_eq!(json["seconds"], 0);
            // It allows nothing any more.
            for what in ["choice", "take"] {
                let body = json!({ "things": ["control"], "way": "both", "turn": 1 });
                two.sends(i, what, &body);
                two.sends(1 - i, what, &body);
            }
            for side in [0, 1] {
                assert_eq!(two.rights(side), [FILES_RECEIVE, FILES_SEND]);
            }
        }
    }

    #[test]
    fn an_end_without_a_link_is_told_at_the_next_one() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        two.choose(0, &["files"], "both");
        two.cut();
        two.0[1].registry.end_setup(IDS[0], DONE);
        two.change(1, |setup| setup.is_seen = true);
        two.run();
        assert!(two.setup(0).is_open());
        two.link();
        two.run();
        assert_eq!(two.json(0)["ended"], DONE);
        assert!(two.0[1].registry.devices[IDS[0]].setup.is_none());
        assert_eq!(
            (two.rights(0), two.rights(1)),
            (two.rights(1), two.rights(0))
        );
    }

    #[test]
    fn a_hand_ends_it_and_nothing_takes_back_what_it_did() {
        for (i, on) in [(0, true), (0, false), (1, true), (1, false)] {
            let mut two = Two::new([QUIET, GNOME], [&[]; 2]);
            two.choose(0, &["control", "files"], "both");
            // As `set_allowed` does it.
            let registry = &mut two.0[i].registry;
            let right = if on { KVM_SEND } else { FILES_SEND };
            registry.changed_by_hand(&[OTHER.to_owned()], &[right]);
            registry.changed_by_hand(&[IDS[1 - i].to_owned()], &[right]);
            registry
                .trust
                .set_allowed(IDS[1 - i], &[right], on)
                .expect("save");
            two.run();
            assert_eq!(two.has(i, right), on, "{i} {on}");
            for side in [0, 1] {
                assert_eq!(two.json(side)["ended"], CHANGED);
            }
            two.sends(
                0,
                "choice",
                &json!({ "things": ["clipboard"], "way": "both" }),
            );
            assert!(!two.has(1, "clipboard"));
        }
    }

    #[test]
    fn a_hand_right_after_the_end_counts() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        two.choose(0, &["files"], "both");
        two.0[0].registry.end_setup(IDS[1], DONE);
        while two.setup(1).is_open() {
            two.step(0);
            assert!(two.deliver(0), "the end comes");
        }
        // Before this side did anything about it.
        let registry = &mut two.0[1].registry;
        registry.changed_by_hand(&[IDS[0].to_owned()], &[KVM_SEND]);
        registry
            .trust
            .set_allowed(IDS[0], &[KVM_SEND], true)
            .expect("save");
        two.run();
        assert!(two.has(1, KVM_SEND) && two.has(1, FILES_SEND));
    }

    #[test]
    fn less_and_done_at_once_takes_it_away() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        two.choose(0, &["clipboard", "files"], "both");
        let choice = (
            read_things(Some(&json!(["clipboard"]))).expect("things"),
            Way::Both,
        );
        two.change(0, |setup| setup.chosen = Some(choice));
        two.0[0].registry.tell_choice(IDS[1], choice);
        two.0[0].registry.end_setup(IDS[1], DONE);
        two.run();
        for i in [0, 1] {
            assert_eq!(two.rights(i), ["clipboard", CLIPBOARD_IMAGES]);
        }
    }

    #[test]
    fn an_end_in_the_middle_leaves_nothing_on_at_one_side_only() {
        // Both have the files, and control waits at a question: at each of the four.
        for questions in 0..4 {
            for ends in [0, 1] {
                for why in [DONE, OVER] {
                    let mut two = Two::new([GNOME; 2], [&[]; 2]);
                    two.choose(0, &["control", "files"], "both");
                    for _ in 0..questions {
                        let i = [0, 1].into_iter().find(|i| !asks(&two, *i)[0].is_null());
                        let i = i.expect("a question");
                        let about = two.ask(i);
                        let mut answers = two.0[i].system.answers;
                        answers[usize::from(about[0] == KVM_SEND)] = Answer::Open;
                        two.answers(i, answers);
                    }
                    if why == DONE {
                        two.0[ends].registry.end_setup(IDS[1 - ends], DONE);
                    } else {
                        two.is_over_for_time(ends);
                    }
                    two.run();
                    for i in [0, 1] {
                        assert_eq!(two.json(i)["ended"], why);
                        let is = [FILES_RECEIVE, FILES_SEND];
                        assert_eq!(two.rights(i), is, "{questions} {ends} {why} {i}");
                    }
                }
            }
        }
    }

    #[test]
    fn what_nobody_chooses_stays_as_it_is() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        let trust = &mut two.0[1].registry.trust;
        trust
            .set_allowed(
                IDS[0],
                &[NOTIFICATIONS_RECEIVE, features::SWAP_CONTROL],
                true,
            )
            .expect("save");
        two.choose(0, &ALL, "both");
        two.choose(0, &[], "both");
        two.0[0].registry.end_setup(IDS[1], DONE);
        two.run();
        assert_eq!(
            two.rights(1),
            [NOTIFICATIONS_RECEIVE, features::SWAP_CONTROL]
        );
    }

    #[cfg(all(feature = "icon", not(target_os = "macos")))]
    #[test]
    fn what_is_added_is_told_once_each_time() {
        let mut two = Two::new([QUIET; 2], [&[]; 2]);
        let told = |two: &mut Two, i: usize| {
            let added = two.0[i].registry.setup_added(false);
            assert!(two.0[i].registry.setup_added(false).is_none(), "once");
            added.map(|(_, words)| words)
        };
        assert_eq!(told(&mut two, 1), None);
        two.choose(0, &["files"], "both");
        assert_eq!(told(&mut two, 1).as_deref(), Some("Both share: files."));
        two.choose(0, &["control", "files"], "to");
        let words = "Only from there to here: mouse and keyboard, files.";
        assert_eq!(told(&mut two, 1).as_deref(), Some(words));
        two.choose(0, &["files"], "to");
        assert_eq!(told(&mut two, 1), None, "less is no news");
        two.choose(0, &["clipboard", "files"], "both");
        // The app is in front and shows it.
        assert!(two.0[1].registry.setup_added(true).is_none());
        assert_eq!(told(&mut two, 1), None);
        // Done over there, and once more what is so now.
        two.0[0].registry.end_setup(IDS[1], DONE);
        two.run();
        let words = "Both share: clipboard, files.";
        assert_eq!(told(&mut two, 1).as_deref(), Some(words));
        assert_eq!(
            two.0[0].registry.setup(IDS[1]).expect("a setup").ended,
            Some(DONE)
        );
    }
}

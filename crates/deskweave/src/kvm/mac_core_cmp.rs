//! Throwaway: the old and the new core get the same, and must say the same.
use std::collections::BTreeMap;
use std::time::{Duration, Instant};

use super::capture::Watch;
use super::mac_core as new;
use super::mac_core_old as old;
use super::mac_events::MediaKey;
use super::receiver::{Edge, ScreenRect};

struct Rng(u64);
impl Rng {
    fn next(&mut self) -> u64 {
        // splitmix64
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
    fn below(&mut self, n: u64) -> u64 { self.next() % n }
    fn one_in(&mut self, n: u64) -> bool { self.below(n) == 0 }
    fn of<T: Copy>(&mut self, all: &[T]) -> T { all[self.below(all.len() as u64) as usize] }
}

const EDGES: [Edge; 4] = [Edge::Left, Edge::Right, Edge::Top, Edge::Bottom];

struct Both { old: old::Core, new: new::Core, now: Instant, seen: BTreeMap<&'static str, u64>, seed: u64, step: u64 }

macro_rules! same {
    ($b:expr, $what:expr, $old:expr, $new:expr) => {{
        let (o, n) = ($old, $new);
        assert!(o == n, "{}: old {:?}, new {:?}, seed {} step {}", $what, o, n, $b.seed, $b.step);
        o
    }};
}

impl Both {
    fn saw(&mut self, what: &'static str) { *self.seen.entry(what).or_default() += 1; }

    fn check(&mut self) {
        same!(self, "tap", self.old.tap().map(|t| (t.events(), format!("{t:?}"))), self.new.tap().map(|t| (t.events(), format!("{t:?}"))));
        same!(self, "driving", self.old.is_driving(), self.new.is_driving());
        same!(self, "leaves", self.old.leaves_at(), self.new.leaves_at());
        same!(self, "left", self.old.left(), self.new.left());
        same!(self, "rest", (self.old.is_dead, self.old.clicks, self.old.count), (self.new.is_dead, self.new.clicks, self.new.count));
        same!(self, "queue length", self.old.queue.len(), self.new.queue.len());
        same!(self, "front", self.old.queue.front(), self.new.queue.front());
        same!(self, "back", self.old.queue.back(), self.new.queue.back());
    }

    fn event(&mut self, i: old::Input) {
        let input = new::Input { kind: i.kind, at: i.at, delta: i.delta, flags: i.flags, key: i.key, repeat: i.repeat, media: i.media, button: i.button, scroll: i.scroll, smooth: i.smooth, runs_out: i.runs_out, count: i.count };
        same!(self, "wants displays", self.old.wants_displays(&i, self.now), self.new.wants_displays(&input, self.now));
        let (drove, leaving) = (self.old.is_driving(), self.old.leaves_at().is_some());
        let (len, full) = (self.old.queue.len(), self.old.queue.len() >= 1024);
        let (o, n) = (self.old.event(&i, self.now), self.new.event(&input, self.now));
        let o = same!(self, format!("answer to {i:?}"), (o.pass, o.wake, o.home), (n.pass, n.wake, n.home));
        if o.2.is_some() { self.saw(if i.kind >= 0xFFFF { "home: turned off" } else if full { "home: too much waits" } else { "home: silence" }); }
        if drove && o.0 && o.2.is_none() { self.saw("driving: passes (from home, or only here)"); }
        if drove && !o.0 { self.saw("driving: kept"); }
        if leaving && !o.0 { self.saw("leaving: kept"); }
        if leaving && o.0 { self.saw("leaving: passes"); }
        if !drove && !leaving && self.old.queue.len() > len { self.saw("home or driven: told"); }
        self.check();
    }

    fn pop(&mut self) -> bool {
        same!(self, "pop", self.old.pop(), self.new.pop()).is_some()
    }

    fn has_left(&mut self) {
        let by_time = self.old.leaves_at().is_some_and(|at| self.now >= at);
        if same!(self, "has left", self.old.has_left(self.now), self.new.has_left(self.now)) {
            self.saw(if by_time { "left: after 3 s" } else { "left: nothing held" });
        }
    }

    fn watch(&mut self, r: &mut Rng) {
        let some = |r: &mut Rng| EDGES.into_iter().filter(|_| r.one_in(2)).collect::<Vec<_>>();
        let w = Watch { open: some(r), drags: if r.one_in(2) { some(r) } else { vec![] }, driven: r.one_in(3), ..Watch::default() };
        self.old.watch(&w); self.new.watch(&w);
    }

    /// As `start` of the capture, also where the tap is refused. Events come in between.
    fn start(&mut self, r: &mut Rng) {
        self.old.prepare(); self.new.prepare(); self.check();
        for _ in 0..r.below(4) { let i = input(r); self.event(i); }
        if r.one_in(10) { self.saw("start refused"); self.old.give_up(); self.new.give_up(); }
        else { self.saw("start"); self.old.begin(); self.new.begin(); }
    }

    fn stop(&mut self) {
        same!(self, "leave", self.old.leave(self.now), self.new.leave(self.now));
    }
}

fn input(r: &mut Rng) -> old::Input {
    let kind = match r.below(20) {
        0 => r.below(40) as u32,
        1 if r.one_in(10) => r.of(&[0xFFFE, 0xFFFF, 0xFFFF_FFFE, 0xFFFF_FFFF]),
        2..=6 => 5,
        7 => r.of(&[6, 7, 27]),
        8 | 9 => r.of(&[1, 2]),
        10 => r.of(&[3, 4, 25, 26]),
        11 => 22,
        12 => 14,
        13 | 14 => 12,
        _ => r.of(&[10, 11]),
    };
    let x = r.of(&[0.0, 0.5, 1.0, 400.0, 999.0, 999.9, 1000.0, 1500.0, 1799.0, -3.0]);
    let y = r.of(&[0.0, 1.0, 250.0, 500.0, 500.9, 501.0, 799.0]);
    let step = |r: &mut Rng| if r.one_in(3) { 0 } else { r.below(41) as i64 - 20 };
    let flags = if r.one_in(3) { 0 } else { [0x2_0002, 0x2_0004, 0x4_0001, 0x4_2000, 0x8_0020, 0x8_0040, 0x10_0008, 0x10_0010, 0x1_0000, 0x80_0000].iter().filter(|_| r.one_in(3)).fold(0, |a, f| a | f) };
    let media = (!r.one_in(5)).then(|| MediaKey { what: r.of(&[0, 1, 7, 14, 16, 200]), down: r.one_in(2), repeat: r.one_in(3) });
    let wheel = |r: &mut Rng| r.of(&[0.0, 0.0, 1.0, -1.0, 2.5, -0.004]);
    old::Input {
        kind, at: (x, y), delta: (step(r), step(r)), flags,
        key: r.of(&[0, 1, 2, 0x38, 0x3C, 0x3B, 0x37, 0x36, 0x3A, 0x3D, 0x39, 0x3F, 0x7F, 0x35, 0xFFFF]),
        repeat: r.one_in(4), media, button: r.of(&[0, 1, 2, 3, 4, 5, 6, 255, 300, -1]),
        scroll: (wheel(r), wheel(r)), smooth: r.one_in(2), runs_out: r.one_in(3),
        count: r.one_in(2).then(|| r.below(9) as i64),
    }
}

/// Four kinds of runs: a daemon as it works, one that falls silent, one that is too slow, and pure chaos.
fn run(seed: u64, begin: Instant, seen: BTreeMap<&'static str, u64>) -> BTreeMap<&'static str, u64> {
    let mut r = Rng(seed);
    let mut b = Both { old: old::Core::default(), new: new::Core::default(), now: begin, seen, seed, step: 0 };
    let screens = vec![ScreenRect { x: 0, y: 0, width: 1000, height: 501 }, ScreenRect { x: 1000, y: 0, width: 800, height: 800 }];
    b.old.set_displays(screens.clone(), begin); b.new.set_displays(screens.clone(), begin);
    b.watch(&mut r); b.check();
    let kind = seed % 4;
    let long = seed % 64 == 2;
    let steps = if long { 6000 } else { 60 + r.below(300) };
    let mut silent = false;
    for step in 0..steps {
        b.step = step;
        let ms = match if long { 199 } else { r.below(200) } { 0 => r.of(&[1499, 1500, 1501, 2999, 3000, 3001]), 1 if r.one_in(3) => { b.saw("a long sleep"); 3_600_000 * (1 + r.below(100)) } 2..=60 => r.below(12), 61..=64 => r.below(400), _ => 0 };
        if kind == 3 && r.one_in(50) { b.now = b.now.checked_sub(Duration::from_millis(ms.min(5000))).unwrap_or(b.now); } else { b.now += Duration::from_millis(ms); }
        if r.one_in(40) { let same_or_not = if r.one_in(9) { vec![] } else { screens.clone() }; b.old.set_displays(same_or_not.clone(), b.now); b.new.set_displays(same_or_not, b.now); }
        if kind == 3 {
            match r.below(40) {
                0 => b.start(&mut r), 1 => b.stop(), 2 | 3 => b.has_left(), 4 => b.watch(&mut r),
                5 => { b.old.prepare(); b.new.prepare(); } 6 => { b.old.begin(); b.new.begin(); } 7 => { b.old.give_up(); b.new.give_up(); }
                8..=14 => { b.pop(); } 15 => { b.old.is_dead = false; b.new.is_dead = false; b.old.count = None; b.new.count = None; }
                _ => { let i = input(&mut r); b.event(i); }
            }
        } else {
            let i = input(&mut r);
            if long && i.kind >= 0xFFFF { continue; }
            b.event(i);
            if kind == 1 && r.one_in(80) { silent = !silent; }
            // `next`: takes what waits, then asks whether it has left, and makes the tap again.
            if !silent && !(kind == 2 && !r.one_in(3000)) && r.one_in(2) {
                while b.pop() {}
                b.has_left();
                if b.old.is_dead { b.old.is_dead = false; b.new.is_dead = false; b.old.count = None; b.new.count = None; }
            }
            match r.below(60) {
                0 | 1 if !b.old.is_driving() && (kind != 2 || r.one_in(4)) => b.start(&mut r),
                2 if kind != 2 => { b.stop(); }
                3 if r.one_in(6) && kind != 2 => { b.saw("permission taken, or closed"); b.stop(); b.old.watch(&Watch::default()); b.new.watch(&Watch::default()); }
                4 | 5 if kind != 2 => b.watch(&mut r),
                _ => {}
            }
        }
        b.check();
    }
    // What is held, and all that waits, shows itself at the end.
    b.stop();
    for (kind, key) in [0u16, 1, 2, 0x38, 0x3C, 0x35, 0x7F, 0xFFFF].iter().flat_map(|k| [(10, *k), (11, *k)]) {
        b.event(old::Input { kind, key, repeat: kind == 10, ..old::Input::default() });
    }
    same!(b, "queue", &b.old.queue, &b.new.queue);
    b.seen
}

#[test]
fn old_and_new_say_the_same() {
    let from: u64 = std::env::var("FROM").map_or(0, |n| n.parse().unwrap());
    let many: u64 = std::env::var("MANY").map_or(4000, |n| n.parse().unwrap());
    let begin = Instant::now() + Duration::from_secs(3600);
    let mut seen = BTreeMap::new();
    for seed in from..from + many { seen = run(seed, begin, seen); }
    for (what, times) in seen { eprintln!("{times:>12} {what}"); }
}

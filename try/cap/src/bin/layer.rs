// SPDX-License-Identifier: GPL-3.0-only
//! The strip at the edge on sway without a screen, with a hand of our own (a virtual pointer).

#[path = "../../../../crates/deskweave/src/kvm/edge_input.rs"]
#[allow(dead_code)]
mod edge_input;
#[path = "../../../../crates/deskweave/src/kvm/edge_layer.rs"]
#[allow(dead_code)]
mod edge_layer;
mod receiver {
    #[derive(Debug, Clone, Copy, PartialEq, Eq)]
    #[allow(dead_code)]
    pub enum Edge { Left, Right, Top, Bottom }
}

use std::time::{Duration, Instant};

use edge_input::{Input, Seen};
use edge_layer::Layer;
use receiver::Edge;
use wayland_client::globals::{GlobalListContents, registry_queue_init};
use wayland_client::protocol::{wl_pointer::ButtonState, wl_registry, wl_seat::WlSeat};
use wayland_client::{Connection, Dispatch, EventQueue, QueueHandle, delegate_noop};
use wayland_protocols_wlr::virtual_pointer::v1::client::{
    zwlr_virtual_pointer_manager_v1::ZwlrVirtualPointerManagerV1 as Manager,
    zwlr_virtual_pointer_v1::ZwlrVirtualPointerV1 as Pointer,
};

struct No;
impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for No {
    fn event(_: &mut Self, _: &wl_registry::WlRegistry, _: wl_registry::Event, _: &GlobalListContents, _: &Connection, _: &QueueHandle<Self>) {}
}
delegate_noop!(No: ignore WlSeat);
delegate_noop!(No: Manager);
delegate_noop!(No: Pointer);

struct Hand { pointer: Pointer, queue: EventQueue<No>, start: Instant }
impl Hand {
    fn new() -> Self {
        let c = Connection::connect_to_env().unwrap();
        let (globals, queue) = registry_queue_init::<No>(&c).unwrap();
        let qh = queue.handle();
        let m: Manager = globals.bind(&qh, 1..=2, ()).unwrap();
        let seat: WlSeat = globals.bind(&qh, 1..=5, ()).unwrap();
        let mut h = Self { pointer: m.create_virtual_pointer(Some(&seat), &qh, ()), queue, start: Instant::now() };
        h.sync();
        h
    }
    fn sync(&mut self) { self.queue.roundtrip(&mut No).unwrap(); }
    fn by(&mut self, dx: f64, dy: f64) {
        self.pointer.motion(self.start.elapsed().as_millis() as u32, dx, dy);
        self.pointer.frame();
        self.sync();
    }
    fn button(&mut self, down: bool) {
        let s = if down { ButtonState::Pressed } else { ButtonState::Released };
        self.pointer.button(self.start.elapsed().as_millis() as u32, 0x110, s);
        self.pointer.frame();
        self.sync();
    }
}

/// What the strip tells within `ms`.
async fn told(layer: &mut Layer, ms: u64) -> Vec<Seen> {
    let mut all = Vec::new();
    let end = tokio::time::Instant::now() + Duration::from_millis(ms);
    while let Ok(seen) = tokio::time::timeout_at(end, layer.next()).await {
        match seen { Ok(s) => all.push(s), Err(e) => { println!("ERROR {e}"); break } }
    }
    all
}

fn count(all: &[Seen]) -> String {
    let n = |f: &dyn Fn(&Seen) -> bool| all.iter().filter(|s| f(s)).count();
    format!("begin {}, motion {}, buttons {}, left {}, lost {}",
        n(&|s| matches!(s, Seen::Begin(_))), n(&|s| matches!(s, Seen::Input(Input::Motion(..)))),
        n(&|s| matches!(s, Seen::Input(Input::Button(..)))), n(&|s| *s == Seen::Gone), n(&|s| *s == Seen::Lost))
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let mut layer = Layer::open().unwrap();
    layer.watch(vec![Edge::Right]).unwrap();
    let mut hand = Hand::new();
    println!("ANSWER at the start: {}", count(&told(&mut layer, 300).await));
    let (mut crossed, mut held, mut after) = (0, 0, 0);
    for round in 0..20 {
        hand.by(-600.0, 0.0);
        told(&mut layer, 30).await;
        for _ in 0..40 { hand.by(20.0, 0.0); }
        let push = told(&mut layer, 60).await;
        layer.grab();
        let mut taken = told(&mut layer, 60).await;
        for _ in 0..10 { hand.by(-5.0, 3.0); }
        hand.button(true);
        hand.button(false);
        taken.extend(told(&mut layer, 60).await);
        layer.release();
        for _ in 0..5 { hand.by(-20.0, 0.0); }
        let home = told(&mut layer, 60).await;
        crossed += usize::from(push.contains(&Seen::Begin(Edge::Right)) && taken.contains(&Seen::Input(Input::Button(0x110, false))) && home.contains(&Seen::Gone));
        if round < 4 { println!("raw {taken:?}"); println!("push: {} | taken: {} | given back: {}", count(&push), count(&taken), count(&home)); }
        // The same with a button held in the window under the pointer.
        hand.by(-600.0, 0.0);
        told(&mut layer, 30).await;
        hand.button(true);
        for _ in 0..40 { hand.by(20.0, 0.0); }
        let push = told(&mut layer, 60).await;
        held += usize::from(push.is_empty());
        hand.button(false);
        hand.by(1.0, 0.0);
        let then = told(&mut layer, 60).await;
        after += usize::from(then.contains(&Seen::Begin(Edge::Right)));
        if round < 4 { println!("held: {} | let go: {}", count(&push), count(&then)); }
    }
    println!("ANSWER of 20: taken, used and given back {crossed}; a held button stayed at home {held}, after it was let go the edge worked {after}");
}

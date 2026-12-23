// SPDX-License-Identifier: GPL-3.0-only

//! Files that are dragged on GNOME: which ones, and how their drag ends here before the pointer crosses.
//! GNOME lets the program know, and drops nothing, when Escape is pressed. While the input is ours, that
//! would come to us. So it is given back first, far inside the edge, because the hand still pushes.
//! Then GNOME refuses the list, and with the next touch of the edge the pointer may cross. The numbers
//! were measured, see `docs/plan/07c-drag.md`.

use std::sync::Arc;
use std::sync::atomic::AtomicBool;
use std::time::{Duration, Instant};

use log::info;
use tokio::sync::{mpsc, oneshot};

use super::carry::{Files, MAX_FILES, Taken};
use super::receiver::Edge;
use super::wayland_held::{Home, LIMIT, MAX_LIST, dragged_list, held_at_home};
use crate::features::Reason;

/// To read the list. It takes about 1 ms, and a program that has to write 10 000 files longer.
const READ_WAIT: Duration = Duration::from_millis(100);
/// How far inside the pointer is given back.
pub const INSIDE: f64 = 200.0;
/// Until the desktop says that it has the input again.
const HOME_WAIT: Duration = Duration::from_secs(1);
/// From Escape until the drag has ended. It took 3 ms.
const END_WAIT: Duration = Duration::from_millis(100);
/// From then until the pointer is at the edge again. After an ordinary drop GNOME refuses the list, too,
/// so later something else may be dragged.
const REACH_WAIT: Duration = Duration::from_millis(500);
/// Between two questions whether it has ended.
pub const PAUSE: Duration = Duration::from_millis(5);

/// To the capture: end what is dragged, and say so when the pointer may cross. Not if the first is set.
pub type End = (Arc<AtomicBool>, oneshot::Sender<Result<(), Reason>>);

/// The paths of a `text/uri-list`. `None` if anything in it is no file of this computer.
fn paths(list: &[u8]) -> Option<Vec<String>> {
    let lines = str::from_utf8(list).ok()?.lines();
    let lines = lines.filter(|line| !line.is_empty() && !line.starts_with('#'));
    // One more than may be sent, so that it is refused.
    let paths: Option<Vec<_>> = lines.take(MAX_FILES + 1).map(path).collect();
    paths.filter(|paths| !paths.is_empty())
}

fn path(address: &str) -> Option<String> {
    let path = address.strip_prefix("file://")?;
    let path = path.strip_prefix("localhost").unwrap_or(path);
    let mut bytes = path.starts_with('/').then(|| path.bytes())?;
    let mut path = Vec::with_capacity(path.len());
    while let Some(byte) = bytes.next() {
        path.push(match byte {
            b'%' => {
                let mut digit = || char::from(bytes.next()?).to_digit(16);
                u8::try_from(digit()? * 16 + digit()?).ok()?
            }
            byte => byte,
        });
    }
    String::from_utf8(path).ok()
}

/// Asks everything that can say no, and then ends the drag here. `files`: or why none may cross at all.
pub async fn take(
    ends: mpsc::UnboundedSender<End>,
    files: Result<Files, Reason>,
    device: String,
    is_over: Arc<AtomicBool>,
) -> Result<Taken, Reason> {
    let begin = Instant::now();
    let after = || begin.elapsed().as_millis();
    let list = dragged_list(None, READ_WAIT).await?;
    if list.len() >= MAX_LIST as usize {
        return Err(Reason::new("too_many", "too many files are dragged"));
    }
    let no_file = || Reason::new("drag_no_file", "what is dragged is no file");
    let paths = paths(&list).ok_or_else(no_file)?;
    drop(list);
    let asked = after();
    files?(device, paths.clone(), false).await?;
    let checked = after();
    // The list of a program that has ended in the middle of it may be cut.
    if !matches!(held_at_home(None, None, LIMIT).await?, Home::Files) {
        return Err("it is not dragged any more".into());
    }
    let (done, ended) = oneshot::channel();
    let _ = ends.send((is_over, done));
    let ended = ended
        .await
        .unwrap_or_else(|_| Err("the push has ended".into()));
    info!(
        "kvm: {} dragged: known after {asked} ms, checked after {checked}, {} after {}",
        paths.len(),
        if ended.is_ok() { "ended" } else { "given up" },
        after()
    );
    // The capture itself knows whether the button was let go, so nobody has to compare clicks.
    ended.map(|()| (paths, 0))
}

/// The end of a drag, step by step.
#[derive(Debug)]
pub struct Ending {
    edge: Edge,
    step: Step,
    /// The pointer is at the edge again.
    is_back: bool,
    /// It is only ended, and nothing crosses.
    is_let_go: bool,
    pub until: Instant,
}

#[derive(Debug, PartialEq)]
enum Step {
    GivingBack,
    Escaped,
    /// It was refused, so the drag has ended.
    Ended,
}

#[derive(Debug, Clone, Copy)]
pub enum Seen {
    /// The desktop has the input again.
    Home,
    /// The pointer touched this edge.
    Edge(Edge),
    /// The answer to [`Todo::Ask`]: whether nothing is dragged. No answer is a no.
    Nothing(bool),
    /// The Escape came to us.
    Escape,
    /// The button was let go while the input went back, and home does not know it.
    LetGo,
    /// `until` is over.
    Time,
}

#[derive(Debug, PartialEq)]
pub enum Todo {
    /// Press it, and then ask.
    Escape,
    /// Ask whether something is dragged. An older question does not count any more.
    Ask,
    Wait,
    Cross,
    GiveUp(Reason),
}

impl Ending {
    pub fn new(edge: Edge, now: Instant) -> Self {
        Self {
            edge,
            step: Step::GivingBack,
            is_back: false,
            is_let_go: false,
            until: now + HOME_WAIT,
        }
    }

    pub fn on(&mut self, seen: Seen, now: Instant) -> Todo {
        let no_end = || Todo::GiveUp(Reason::new("drag_no_end", "the drag did not end here"));
        match (&self.step, seen) {
            (Step::GivingBack, Seen::Home) => {
                (self.step, self.until) = (Step::Escaped, now + END_WAIT);
                Todo::Escape
            }
            (_, Seen::LetGo) => {
                self.is_let_go = true;
                Todo::Wait
            }
            (Step::Escaped | Step::Ended, Seen::Nothing(true)) if self.is_let_go => {
                Todo::GiveUp("the button was let go".into())
            }
            (Step::Escaped | Step::Ended, Seen::Edge(edge)) if edge == self.edge => {
                self.is_back = true;
                Todo::Ask
            }
            (Step::Escaped, Seen::Nothing(false)) => Todo::Ask,
            (Step::Escaped | Step::Ended, Seen::Nothing(true)) => {
                if self.is_back {
                    return Todo::Cross;
                }
                (self.step, self.until) = (Step::Ended, now + REACH_WAIT);
                Todo::Wait
            }
            (Step::Ended, Seen::Nothing(false)) => {
                Todo::GiveUp("something else is dragged now".into())
            }
            (Step::Ended, Seen::Time) => Todo::GiveUp("the hand does not push any more".into()),
            (_, Seen::Home) => Todo::Wait,
            _ => no_end(),
        }
    }
}

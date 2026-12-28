// SPDX-License-Identifier: GPL-3.0-only
//! One of two computers chooses for both, right after the number: "Setup packets" in `docs/protocol.md`. The rules are
//! tested in `src/setup.rs`; here two services do what they say.
#![cfg(all(feature = "kvm", feature = "clipboard", feature = "files", unix))]

mod common;

use std::path::PathBuf;

use common::peer::RawLinkPeer;
use common::{DaemonGuard, DaemonOptions, Gate, pair_by_number, wait_until};
use deskweave::packet::Packet;
use serde_json::{Value, json};

const ID: &str = "5123456789abcdef0123456789abcdef";

fn packet(what: &str, body: &Value) -> Packet {
    let body = body.as_object().expect("an object").clone();
    Packet::new(format!("deskweave.setup.{what}"), body)
}

fn setup(d: &DaemonGuard, id: &str) -> Value {
    d.find_device(id)
        .map_or(Value::Null, |d| d["setup"].clone())
}

fn does(d: &DaemonGuard, id: &str, what: &str, more: Value) -> Result<Value, Option<String>> {
    let mut args = more;
    (args["id"], args["do"]) = (json!(id), json!(what));
    let answer = d.ipc_call("setup", args);
    answer
        .result
        .ok_or_else(|| answer.error.expect("an error").why)
}

/// The features that this device may use, as they are saved.
fn rights(d: &DaemonGuard, id: &str) -> Vec<String> {
    let saved = d.saved_choice(id);
    let mut rights: Vec<String> = serde_json::from_value(saved).expect("a list");
    rights.sort();
    rights
}

#[test]
fn a_choice_without_a_number_changes_nothing() {
    let daemon = DaemonGuard::start(DaemonOptions::default());
    let peer = RawLinkPeer::connect_and_pair(&daemon, ID, "Laptop");
    let hears_the_end = || {
        let packets = peer.packets.lock().expect("lock");
        packets
            .iter()
            .any(|p| p.packet_type == "deskweave.setup.end" && p.body_str("why") == Some("over"))
    };
    assert!(!hears_the_end());
    peer.send(&packet(
        "choice",
        &json!({ "things": ["control", "files"], "way": "both" }),
    ));
    wait_until("the answer", hears_the_end);
    assert!(rights(&daemon, ID).is_empty());
    assert_eq!(setup(&daemon, ID), Value::Null);
    let refused = does(
        &daemon,
        ID,
        "choose",
        json!({ "things": ["files"], "way": "both" }),
    );
    assert_eq!(refused, Err(Some("over".to_owned())));
}

/// Two services that were connected with the number. The first one chooses.
struct Two(DaemonGuard, DaemonGuard);

impl Two {
    fn new(asks: DaemonOptions, other: DaemonOptions) -> Self {
        let two = Self(DaemonGuard::start(asks), DaemonGuard::start(other));
        two.link();
        pair_by_number(&two.0, &two.1);
        two.until("both know each other", || {
            two.setups()
                .iter()
                .all(|setup| setup["there"]["desktop"].is_string())
        });
        // The one where the number was typed.
        let asks = two.setups().map(|setup| setup["asks_here"] == true);
        assert!(asks[0] != asks[1], "{asks:?}");
        if !asks[0] {
            does(&two.0, &two.1.device_id, "take", json!({})).expect("taken");
            two.until("it moved", || two.setups()[1]["asks_here"] == false);
        }
        two
    }

    /// A right that changes ends the link. No test hears the calls that bring it back, so it is made here.
    fn link(&self) {
        let is_linked = |a: &DaemonGuard, b: &DaemonGuard| {
            let device = a.find_device(&b.device_id);
            device.is_some_and(|d| d["connected"] == true)
        };
        if !is_linked(&self.0, &self.1) || !is_linked(&self.1, &self.0) {
            let address = format!("127.0.0.1:{}", self.1.tcp_port);
            self.0.run_cli(&["connect", &address]);
        }
    }

    fn until(&self, what: &str, is_so: impl Fn() -> bool) {
        wait_until(what, || {
            self.link();
            is_so()
        });
    }

    fn setups(&self) -> [Value; 2] {
        [
            setup(&self.0, &self.1.device_id),
            setup(&self.1, &self.0.device_id),
        ]
    }

    fn rights(&self) -> [Vec<String>; 2] {
        [
            rights(&self.0, &self.1.device_id),
            rights(&self.1, &self.0.device_id),
        ]
    }

    fn choose(&self, things: &[&str], way: &str) {
        let args = json!({ "things": things, "way": way });
        does(&self.0, &self.1.device_id, "choose", args).expect("chosen");
    }

    fn until_on(&self, things: &[&str]) {
        self.until("the same at both", || {
            self.setups()
                .iter()
                .all(|setup| setup["on"] == json!(things))
        });
    }
}

const ALL: [&str; 6] = [
    "clipboard",
    "clipboard-images",
    "files-receive",
    "files-send",
    "kvm-receive",
    "kvm-send",
];

#[test]
fn one_choice_counts_on_both_and_stays_after_done() {
    let mut two = Two::new(DaemonOptions::default(), DaemonOptions::default());
    let [here, there] = two.setups();
    assert_eq!(
        (&here["asks_here"], &there["asks_here"]),
        (&json!(true), &json!(false))
    );
    assert!(
        here["seconds"]
            .as_u64()
            .is_some_and(|left| (500..=600).contains(&left))
    );
    assert_eq!(
        two.rights(),
        [Vec::<String>::new(), Vec::new()],
        "nothing is on before"
    );
    // Only one of them chooses.
    let args = json!({ "things": ["files"], "way": "both" });
    let refused = does(&two.1, &two.0.device_id, "choose", args);
    assert_eq!(refused, Err(Some("not_here".to_owned())));

    two.choose(&["control", "clipboard", "files"], "both");
    two.until_on(&["control", "clipboard", "files"]);
    assert_eq!(
        two.rights(),
        [ALL.map(str::to_owned), ALL.map(str::to_owned)]
    );
    does(&two.0, &two.1.device_id, "page", json!({ "page": "place" })).expect("told");
    two.until("the page", || two.setups()[1]["page"] == "place");

    // "Choose here" on the other one, and only one way.
    does(&two.1, &two.0.device_id, "take", json!({})).expect("taken");
    two.until("it moved", || two.setups()[0]["asks_here"] == false);
    let args = json!({ "things": ["files"], "way": "to" });
    does(&two.1, &two.0.device_id, "choose", args).expect("chosen");
    two.until("one way", || {
        two.rights() == [["files-receive"], ["files-send"]]
    });
    two.until_on(&["files"]);

    does(&two.0, &two.1.device_id, "done", json!({})).expect("done");
    two.until("the end", || two.setups()[1]["ended"] == "done");
    assert_eq!(two.setups()[0], Value::Null, "it was seen here");
    does(&two.1, &two.0.device_id, "done", json!({})).expect("seen");
    two.until("nothing is left", || two.setups()[1].is_null());
    assert_eq!(two.rights(), [["files-receive"], ["files-send"]]);
    // After a restart, too.
    two.1.stop();
    let again = two.1.again(DaemonOptions::default());
    two.1 = again;
    assert_eq!(two.rights()[1], ["files-send"]);
    assert_eq!(two.setups()[1], Value::Null);
}

#[test]
fn a_restart_ends_it() {
    let mut two = Two::new(DaemonOptions::default(), DaemonOptions::default());
    two.choose(&["files"], "both");
    two.until_on(&["files"]);
    two.1.stop();
    let again = two.1.again(DaemonOptions::default());
    two.1 = again;
    two.until("the end", || two.setups()[0]["ended"] == "over");
    assert_eq!(two.setups()[1], Value::Null);
    assert_eq!(two.rights(), [["files-receive", "files-send"]; 2]);
}

#[test]
fn a_hand_on_one_side_ends_it_for_both() {
    let two = Two::new(DaemonOptions::default(), DaemonOptions::default());
    two.choose(&["clipboard", "files"], "both");
    two.until_on(&["clipboard", "files"]);
    two.1.choose("deny", &two.0.device_id, &["files"]);
    two.until("the end", || {
        two.setups().iter().all(|setup| setup["ended"] == "changed")
    });
    let refused = does(
        &two.0,
        &two.1.device_id,
        "choose",
        json!({ "things": ["files"], "way": "both" }),
    );
    assert_eq!(refused, Err(Some("over".to_owned())));
    assert_eq!(two.rights()[1], ["clipboard", "clipboard-images"]);
}

#[test]
fn turning_everything_off_ends_it() {
    let two = Two::new(DaemonOptions::default(), DaemonOptions::default());
    two.choose(&["files"], "both");
    two.until_on(&["files"]);
    assert!(two.1.run_cli(&["pause", "on"]).status.success());
    two.until("the end", || {
        two.setups().iter().all(|setup| setup["ended"] == "changed")
    });
    let more = json!({ "things": ["control", "files"], "way": "both" });
    let refused = does(&two.0, &two.1.device_id, "choose", more);
    assert_eq!(refused, Err(Some("over".to_owned())));
    assert!(two.1.run_cli(&["pause", "off"]).status.success());
    assert_eq!(two.rights()[1], ["files-receive", "files-send"]);
}

/// The disk holds what was chosen, and meanwhile somebody here ends it.
#[test]
fn what_is_still_being_saved_at_the_end_does_not_come_on() {
    for by_hand in [false, true] {
        let gate = Gate::new();
        let slow = DaemonOptions {
            env: vec![(
                "DESKWEAVE_TEST_SYNC_GATE",
                gate.path().display().to_string(),
            )],
            ..DaemonOptions::default()
        };
        let two = Two::new(DaemonOptions::default(), slow);
        gate.close();
        two.choose(&["control"], "both");
        gate.wait();
        let id = &two.0.device_id;
        std::thread::scope(|scope| {
            let hand = scope.spawn(|| match by_hand {
                true => two.1.choose("allow", id, &["files-receive"]),
                false => drop(does(&two.1, id, "done", json!({})).expect("done")),
            });
            // It is over before the disk goes on.
            wait_until("the end", || {
                !setup(&two.1, id)["ended"].is_null() || !by_hand && hand.is_finished()
            });
            gate.open();
        });
        let left: &[&str] = if by_hand { &["files-receive"] } else { &[] };
        two.until("it is saved so", || two.rights()[1] == left);
        let features = two.1.find_device(id).expect("paired")["features"].clone();
        assert_ne!(features["kvm-receive"], "on", "{features}");
        assert_ne!(features["kvm-send"], "on", "{features}");
    }
}

fn locks(what: &str) -> (tempfile::TempDir, DaemonOptions) {
    let tmp = DaemonGuard::new_temp();
    let policy: PathBuf = tmp.path().join("policy.json");
    std::fs::write(&policy, format!(r#"{{"off": ["{what}"]}}"#)).expect("write");
    let options = DaemonOptions {
        policy: Some(policy),
        ..DaemonOptions::default()
    };
    (tmp, options)
}

#[test]
fn a_lock_on_either_side_wins() {
    for i in [0, 1] {
        let (_tmp, locked) = locks("kvm-receive");
        let two = match i {
            0 => Two::new(locked, DaemonOptions::default()),
            _ => Two::new(DaemonOptions::default(), locked),
        };
        assert!(
            two.setups()
                .iter()
                .all(|setup| setup["locked"] == json!(["control"]))
        );
        two.choose(&["control", "files"], "both");
        two.until_on(&["files"]);
        let is = ["files-receive".to_owned(), "files-send".to_owned()];
        assert_eq!(two.rights(), [is.clone(), is]);
    }
}

/// A Mac is not tried here: the one that runs the tests has given the permission already.
#[cfg(all(target_os = "linux", feature = "kvm-portal"))]
#[test]
fn a_desktop_that_asks_waits_for_its_page_and_the_place_is_not_lost() {
    // No such desktop is there, but the service believes that it would ask.
    let asks = DaemonOptions {
        env: vec![
            ("XDG_CURRENT_DESKTOP", "GNOME".to_owned()),
            ("XDG_SESSION_TYPE", "wayland".to_owned()),
        ],
        ..DaemonOptions::default()
    };
    let two = Two::new(DaemonOptions::default(), asks);
    let (typed, shown) = (&two.0.device_id, &two.1.device_id);
    two.choose(&["control", "files"], "to");
    two.until_on(&["files"]);
    two.until("the question", || {
        two.setups()[0]["there"]["asks"] == "controlled"
    });
    assert_eq!(
        two.setups()[1]["here"],
        json!({ "asks": "controlled", "desktop": "gnome", "refused": false })
    );
    assert_eq!(two.rights(), [["files-send"], ["files-receive"]]);
    // The side is chosen first.
    let place = json!({ "place": { "device": shown, "edge": "right" } });
    assert!(two.0.ipc_call("kvm", place).ok);
    does(&two.1, typed, "ask", json!({})).expect("asked");
    two.until_on(&["control", "files"]);
    two.until("the opposite place", || {
        let kvm = two.1.ipc_call("kvm", json!({})).result.expect("kvm");
        kvm["neighbours"] == json!({ "left": typed })
    });
}

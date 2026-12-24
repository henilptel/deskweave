
#[test]
fn bench_being_driven() {
    let Some(_guard) = on_windows("windows_bench") else {
        return;
    };
    use std::os::windows::io::AsRawHandle;
    use windows_sys::Win32::System::Threading::GetProcessTimes;
    for round in 0..3 {
        for (name, program) in [("before", "before"), ("with", "with"), ("without", "without")] {
            let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../target");
            let mut daemon = DaemonGuard::start(DaemonOptions {
                allow: &["be-controlled"],
                program: Some(root.join(program).join("release/deskweaved.exe")),
                log_filter: Some("info".to_owned()),
                ..DaemonOptions::default()
            });
            let mut driver = Driver::new(&daemon);
            driver.enter("left", 0.5);
            let handle = daemon.child.as_ref().expect("child").as_raw_handle();
            let spent = || unsafe {
                let mut t: [windows_sys::Win32::Foundation::FILETIME; 4] = zeroed();
                let [a, b, c, d] = &mut t;
                assert_ne!(GetProcessTimes(handle.cast(), a, b, c, d), 0);
                (t[2].dwLowDateTime + t[3].dwLowDateTime) as f64 / 1e4
            };
            for (what, rate) in [("still", 0), ("500 moves a second", 500)] {
                let (before, start) = (spent(), std::time::Instant::now());
                let mut sent = 0;
                while start.elapsed() < Duration::from_secs(20) {
                    let due = (start.elapsed().as_secs_f64() * f64::from(rate)) as i32;
                    while sent < due {
                        sent += 1;
                        driver.step(if sent % 2 == 0 { 1.0 } else { -1.0 }, 0.0);
                    }
                    if start.elapsed().as_millis() % 250 < 3 {
                        driver.done();
                    }
                    std::thread::sleep(Duration::from_millis(2));
                }
                driver.done();
                let took = start.elapsed().as_secs_f64();
                println!("BENCH {round} {name} | {what} | {sent} moves | {:.0} ms in {took:.1} s = {:.2} %", spent() - before, (spent() - before) / took / 10.0);
            }
            daemon.stop();
        }
    }
}

/// How long until a hand here is noticed while the other computer moves the pointer: then a held key is let go.
#[test]
fn bench_how_late_a_hand_is_noticed() {
    let Some(_guard) = on_windows("windows_late") else {
        return;
    };
    for name in ["before", "with"] {
        let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../target");
        let mut daemon = DaemonGuard::start(DaemonOptions {
            allow: &["be-controlled"],
            program: Some(root.join(name).join("release/deskweaved.exe")),
            log_filter: Some("info".to_owned()),
            ..DaemonOptions::default()
        });
        let mut driver = Driver::new(&daemon);
        let mut late = Vec::new();
        for round in 0..40u64 {
            driver.enter("left", 0.5);
            driver.key(SHIFT, true);
            driver.done();
            let hand = std::thread::spawn(move || {
                std::thread::sleep(Duration::from_micros(400_000 + round * 700));
                let start = std::time::Instant::now();
                // SAFETY: only numbers go in.
                unsafe { mouse_event(MOUSEEVENTF_MOVE, 20, 0, 0, 0) };
                while is_down(VK_LSHIFT) {
                    assert!(start.elapsed() < Duration::from_secs(3));
                    std::hint::spin_loop();
                }
                start.elapsed().as_secs_f64() * 1e3
            });
            let mut sent = 0;
            while !hand.is_finished() {
                sent += 1;
                driver.step(if sent % 2 == 0 { 1.0 } else { -1.0 }, 0.0);
                std::thread::sleep(Duration::from_millis(2));
            }
            late.push(hand.join().expect("a time"));
            driver.is_given_back(None);
            std::thread::sleep(Duration::from_millis(1050));
        }
        late.sort_by(f64::total_cmp);
        println!("LATE {name} | median {:.1} ms, 9 of 10 within {:.1} ms, at most {:.1} ms", late[20], late[35], late[39]);
        daemon.stop();
    }
}

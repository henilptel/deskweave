# Only for a trial: pictures of each page before the real steps.
import sys
if sys.argv[1]=='win':
    p='crates/deskweave-ui/src/windows_real.rs'; t=open(p).read()
    a='    for (theme, is_front) in [\n        (Theme::Light, true),'; assert t.count(a)==1
    b='''    let r0 = rect();
    for (theme, front) in [(Theme::Light, true), (Theme::Dark, true), (Theme::Light, false)] {
        if !front {
            // SAFETY: It is the desktop itself.
            let _ = unsafe { SetForegroundWindow(GetShellWindow()) };
        }
        let mut all = vec![(Page::Pair, Tone::Leaf), (Page::Map, Tone::Leaf)];
        all.extend([Tone::Slate, Tone::Coral, Tone::Leaf, Tone::Sand, Tone::Sky, Tone::Plum, Tone::None].map(|t| (Page::Side, t)));
        for (page, tone) in all {
            for asks in [false, true] {
                for _ in 0..3 {
                    let _ = slint::invoke_from_event_loop(move || {
                        let app = DESK.with_borrow(|desk| desk.as_ref()?.app.upgrade());
                        let app = app.expect("a window");
                        app.global::<Look>().set_theme(theme);
                        app.set_page(page);
                        let mut right = app.get_right();
                        right.tone = tone;
                        app.set_right(right);
                        app.set_question(if asks { "Really?".into() } else { "".into() });
                        windows_shell::tint(&app);
                    });
                    sleep(Duration::from_millis(150));
                }
                let name = format!("{theme:?}-{page:?}-{tone:?}-{asks}-{front}");
                let at = [r0.left, r0.top, r0.right, r0.bottom].map(|n| n.to_string());
                let done = Command::new("python").arg("grab.py").arg(name).args(at).current_dir(std::env::var("TRY").expect("TRY")).status();
                assert!(done.expect("python").success());
            }
        }
    }
    // SAFETY: It is only asked to come.
    let _ = unsafe { SetForegroundWindow(HWND(handle() as _)) };
    sleep(Duration::from_millis(500));
'''
    open(p,'w').write(t.replace(a,b+a))
else:
    p='crates/deskweave-ui/src/mac_bar_real.rs'; t=open(p).read()
    a='    stands("at the start");\n'; assert t.count(a)==1
    b='''    for front in [true, false] {
        if !front {
            let _ = Command::new("open").args(["-a", "Finder"]).status();
            sleep(Duration::from_secs(2));
        }
        use deskweave_ui::{Page, Theme, Tone};
        for (theme, page, tone, wide) in [
            (Theme::Light, Page::Map, Tone::Leaf, 1000.0),
            (Theme::Light, Page::Pair, Tone::Leaf, 1000.0),
            (Theme::Light, Page::Side, Tone::Slate, 1000.0),
            (Theme::Light, Page::Side, Tone::Slate, 700.0),
            (Theme::Light, Page::Side, Tone::Leaf, 700.0),
            (Theme::Dark, Page::Side, Tone::Slate, 700.0),
            (Theme::Dark, Page::Map, Tone::Leaf, 700.0),
        ] {
            mac(move |window| window.setContentSize(objc2_foundation::NSSize::new(wide, 672.0)));
            for _ in 0..4 {
                let _ = slint::invoke_from_event_loop(move || {
                    let app = DESK.with_borrow(|desk| desk.as_ref()?.app.upgrade());
                    let app = app.expect("a window");
                    crate::mac_bar::look(&app, theme);
                    app.global::<deskweave_ui::Look>().set_theme(theme);
                    app.set_page(page);
                    let mut right = app.get_right();
                    right.tone = tone;
                    app.set_right(right);
                });
                sleep(Duration::from_millis(300));
            }
            let name = format!("{}/mac-{theme:?}-{page:?}-{tone:?}-{wide}-{front}.png", std::env::var("TRY").expect("TRY"));
            let _ = Command::new("screencapture").args(["-x", &name]).status();
            println!("PICTURE {theme:?} {page:?} {wide} {}", mac(|w| w.isKeyWindow()));
        }
    }
    if true {
        return;
    }
'''
    open(p,'w').write(t.replace(a,b+a))

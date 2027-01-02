# Only for a trial: pictures of the round buttons, and then the end. picsmac.py <before|after>
import sys
p='crates/deskweave-ui/src/mac_bar_real.rs'; t=open(p).read()
a='    stands("at the start");\n'; assert t.count(a)==1
old=sys.argv[1]=='before'
b='''    {
        use deskweave_ui::{Page, Theme, Tone};
        let (l, d, s) = (Theme::Light, Theme::Dark, Theme::System);
        let (map, pair, side) = (Page::Map, Page::Pair, Page::Side);
        let rows = [
            (l, false, map, Tone::Leaf, 1000.0, false),
            (l, false, map, Tone::Leaf, 1000.0, true),
            (l, false, pair, Tone::Leaf, 1000.0, false),
            (l, false, pair, Tone::Leaf, 1000.0, true),
            (l, false, side, Tone::Slate, 1000.0, false),
            (l, false, side, Tone::Slate, 700.0, false),
            (l, false, side, Tone::Slate, 700.0, true),
            (l, false, side, Tone::Leaf, 700.0, false),
            (l, false, side, Tone::Leaf, 700.0, true),
            (l, false, side, Tone::Coral, 700.0, false),
            (l, false, side, Tone::Coral, 700.0, true),
            (l, false, side, Tone::Plum, 700.0, true),
            (d, false, side, Tone::Slate, 700.0, false),
            (d, false, side, Tone::Leaf, 700.0, false),
            (d, false, map, Tone::Leaf, 700.0, false),
            (d, false, pair, Tone::Leaf, 1000.0, false),
            (l, true, map, Tone::Leaf, 1000.0, false),
            (l, true, side, Tone::Slate, 700.0, false),
            (l, true, side, Tone::Leaf, 700.0, false),
            (l, true, pair, Tone::Leaf, 1000.0, false),
            (s, true, map, Tone::Leaf, 1000.0, false),
            (s, true, side, Tone::Slate, 700.0, false),
            (s, false, map, Tone::Leaf, 1000.0, false),
            (s, false, side, Tone::Slate, 700.0, false),
        ];
        for front in [true, false] {
            if !front {
                let _ = Command::new("open").args(["-a", "Finder"]).status();
                sleep(Duration::from_secs(2));
            }
            for (k, (theme, system_dark, page, tone, width, asks)) in rows.into_iter().enumerate() {
                let _ = slint::invoke_from_event_loop(move || {
                    let name = if system_dark { "NSAppearanceNameDarkAqua" } else { "NSAppearanceNameAqua" };
                    let name = NSString::from_str(name);
                    // SAFETY: This is the main thread, and there is a look with each of these names.
                    unsafe {
                        let look: *mut AnyObject = msg_send![class!(NSAppearance), appearanceNamed: &*name];
                        let app: *mut AnyObject = msg_send![class!(NSApplication), sharedApplication];
                        let _: () = msg_send![app, setAppearance: look];
                    }
                    let app = DESK.with_borrow(|desk| desk.as_ref()?.app.upgrade()).expect("a window");
                    let window = of_macos(&app);
                    let mut frame = window.frame();
                    (frame.origin.x, frame.size.width) = (0.0, width);
                    window.setFrame_display(frame, true);
                });
                for _ in 0..3 {
                    sleep(Duration::from_millis(200));
                    let _ = slint::invoke_from_event_loop(move || {
                        let app = DESK.with_borrow(|desk| desk.as_ref()?.app.upgrade()).expect("a window");
                        OLD
                        app.global::<deskweave_ui::Look>().set_theme(theme);
                        app.set_page(page);
                        let mut right = app.get_right();
                        right.tone = tone;
                        app.set_right(right);
                        app.set_question(if asks { "Really?".into() } else { "".into() });
                        NEW
                    });
                }
                sleep(Duration::from_millis(400));
                let asks = if asks { "-question" } else { "" };
                let system = if system_dark { "dark" } else { "light" };
                let name = format!("{}/{k:02}-{theme:?}-on-{system}-{page:?}-{tone:?}-{width}{asks}-{front}.png", std::env::var("TRY").expect("TRY"));
                let _ = Command::new("screencapture").args(["-x", &name]).status();
            }
        }
        println!("PICTURES DONE");
        std::process::exit(0);
    }
'''.replace('OLD','crate::mac_bar::look(&app, theme);' if old else '').replace('NEW','' if old else 'crate::mac_bar::look(&app);')
open(p,'w').write(t.replace(a,b+a))

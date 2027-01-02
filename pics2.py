# Only for a trial: pictures at the first step with the buttons, and then the end. pics2.py <as-it-is|turned>
import re,sys
p='crates/deskweave-ui/src/windows_real.rs'; t=open(p).read()
m=re.search(r'(?:pub )?fn the_buttons_of_the_app\([^)]*\)[^{]*\{\n',t); assert m
b='''    {
        use deskweave_ui::{Page, Theme, Tone};
        let r0 = rect();
        // SAFETY: It is only asked to come.
        let _ = unsafe { SetForegroundWindow(HWND(handle() as _)) };
        for theme in [Theme::Light, Theme::Dark] {
            let mut all = vec![(Page::Pair, Tone::Leaf), (Page::Map, Tone::Leaf)];
            all.extend([Tone::Slate, Tone::Coral, Tone::Leaf, Tone::Sand, Tone::Sky, Tone::Plum, Tone::None].map(|t| (Page::Side, t)));
            for (page, tone) in all {
                for asks in [false, true] {
                    for hover in [false, true] {
                        // SAFETY: Only numbers go in.
                        let _ = unsafe { if hover { SetCursorPos(r0.right - 110, r0.top + 14) } else { SetCursorPos(r0.left + 300, r0.bottom - 20) } };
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
                        let name = format!("{theme:?}-{page:?}-{tone:?}-{asks}-{hover}");
                        let at = [r0.left, r0.top, r0.right, r0.bottom].map(|n| n.to_string());
                        let done = Command::new("python").arg("grab.py").arg(name).args(at).current_dir(std::env::var("TRY").expect("TRY")).status();
                        assert!(done.expect("python").success());
                    }
                }
            }
        }
        println!("PICTURES DONE");
        std::process::exit(0);
    }
'''
t=t[:m.end()]+b+t[m.end():]; open(p,'w').write('#![allow(unreachable_code)]\n'+t if False else t)
p='crates/deskweave-ui/src/windows_bar.rs'; t=open(p).read()
a='        set(DWMWA_USE_IMMERSIVE_DARK_MODE, is_dark.into());\n'; assert t.count(a)==1
n='!is_dark' if sys.argv[1]=='turned' else 'is_dark'
t=t.replace(a,f'''        println!("FLAG {{}} {{ground:06x}}", {n});
        set(DWMWA_USE_IMMERSIVE_DARK_MODE, ({n}).into());
'''); open(p,'w').write(t)

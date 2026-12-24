# Throwaway: writes what the daemon sees of a held key while a program with more rights is in front.
def sub(p,a,b):
    s=open(p,encoding='utf8').read(); assert s.count(a)==1,(p,a,s.count(a)); open(p,'w',encoding='utf8',newline='').write(s.replace(a,b))
W='crates/deskweave/src/kvm/windows.rs'; H='crates/deskweave/src/kvm/windows_watch.rs'; T='crates/deskweave/tests/kvm/windows.rs'
sub(W,'    if !is_down(number) && !is_raised() {','    log::info!("LOOK after: {number} down {} raised {}", is_down(number), is_raised());\n    if !is_down(number) && !is_raised() {')
sub(W,'fn try_again() {\n','fn try_again() {\n    HELD.with_borrow(|h| for (n, _) in h { log::info!("LOOK again: {n} down {} raised {}", is_down(*n), is_raised()); });\n')
sub(H,'    match (pipe::level(process.as_raw_handle()), own) {','    log::info!("LOOK level {:?} own {:?}", pipe::level(process.as_raw_handle()), own);\n    match (pipe::level(process.as_raw_handle()), own) {')
sub(T,'    assert!(is_down(VK_LSHIFT), "it could not be let go");\n','    assert!(is_down(VK_LSHIFT), "it could not be let go");\n    std::thread::sleep(Duration::from_secs(4));\n    println!("LOOK the test: down {}", is_down(VK_LSHIFT));\n    assert!(is_down(VK_LSHIFT));\n')
sub(T,'    wait_until("Shift is let go", || !is_down(VK_LSHIFT));\n','    wait_until("Shift is let go", || !is_down(VK_LSHIFT));\n    println!("{}", daemon.stderr_text());\n')

// What macOS says about the session, and when. Each line: seconds since the start, what, its new value.
import AppKit
import IOKit
import SystemConfiguration
import notify
setvbuf(stdout, nil, _IOLBF, 0)
let way = CommandLine.arguments[1]
if way.hasPrefix("go-") {
    let lib = dlopen("/System/Library/PrivateFrameworks/login.framework/Versions/Current/login", RTLD_NOW)
    let name = way == "go-switch" ? "SACSwitchToLoginWindow" : "SACLockScreenImmediate"
    guard let f = dlsym(lib, name) else { FileHandle.standardError.write("no \(name)\n".data(using: .utf8)!); exit(1) }
    typealias F = @convention(c) () -> Int32
    let r = unsafeBitCast(f, to: F.self)()
    FileHandle.standardError.write("\(name) says \(r)\n".data(using: .utf8)!)
    exit(0)
}
let began = Date()
var zero: Date? = nil
func say(_ what: String, _ value: String) {
    let t = Date().timeIntervalSince(zero ?? began)
    print(String(format: "AT %+.3f %@ %@", t, what, value))
}
var last: [String: String] = [:]
func see(_ what: String, _ value: String) {
    if last[what] != value { last[what] = value; say(what, value) }
}
func look() {
    let t = Date()
    let s = CGSessionCopyCurrentDictionary() as? [String: Any]
    see("session.onConsole", "\(s?["kCGSSessionOnConsoleKey"] ?? "-")")
    see("session.locked", "\(s?["CGSSessionScreenIsLocked"] ?? "-")")
    see("session.keys", "\((s ?? [:]).keys.sorted().count)")
    see("session.id", "\(s?["kCGSSessionIDKey"] ?? "-")")
    var uid: uid_t = 0
    let user = SCDynamicStoreCopyConsoleUser(nil, &uid, nil) as String?
    see("store.consoleUser", "\(user == nil ? "none" : user == "loginwindow" ? "loginwindow" : "somebody") \(uid)")
    var st = stat()
    stat("/dev/console", &st)
    see("dev.console.owner", "\(st.st_uid)")
    let root = IORegistryGetRootEntry(kIOMainPortDefault)
    let users = IORegistryEntryCreateCFProperty(root, "IOConsoleUsers" as CFString, nil, 0)?.takeRetainedValue() as? [[String: Any]] ?? []
    IOObjectRelease(root)
    see("registry.users", users.map { "\($0["kCGSSessionUserIDKey"] ?? "-"):\($0["kCGSSessionOnConsoleKey"] ?? "-"):\($0["CGSSessionScreenIsLocked"] ?? "-")" }.joined(separator: " "))
    see("display.asleep", "\(CGDisplayIsAsleep(CGMainDisplayID()))")
    see("display.active", "\(CGDisplayIsActive(CGMainDisplayID()))")
    see("display.main", "\(CGMainDisplayID())")
    var n: UInt32 = 0
    CGGetActiveDisplayList(0, nil, &n)
    see("display.count", "\(n)")
    let spent = Date().timeIntervalSince(t)
    if spent > 0.05 { say("slow", String(format: "%.3f", spent)) }
}
let center = NSWorkspace.shared.notificationCenter
for n in [NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.sessionDidBecomeActiveNotification, NSWorkspace.screensDidSleepNotification, NSWorkspace.screensDidWakeNotification, NSWorkspace.activeSpaceDidChangeNotification, NSWorkspace.didActivateApplicationNotification, NSWorkspace.didDeactivateApplicationNotification] {
    center.addObserver(forName: n, object: nil, queue: nil) { m in
        let app = (m.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication)?.bundleIdentifier ?? ""
        say("workspace", "\(n.rawValue) \(app)")
    }
}
DistributedNotificationCenter.default().addObserver(forName: nil, object: nil, queue: nil) { say("distributed", $0.name.rawValue) }
for n in ["com.apple.coregraphics.GUIConsoleSessionChanged", "com.apple.coregraphics.GUISessionUserChanged", "com.apple.system.console_mode_changed", "com.apple.screenIsLocked", "com.apple.sessionDidMoveOffConsole", "com.apple.springboard.lockstate", "com.apple.loginwindow.sessionDidMoveOffConsole", "com.apple.system.loginwindow.desktopUp", "com.apple.screensaver.didstart", "com.apple.displayingLoginWindow", "com.apple.sessionagent.screenIsLocked", "com.apple.fus.switch"] {
    var token: Int32 = 0
    notify_register_dispatch(n, &token, DispatchQueue.main) { _ in say("darwin", n) }
}
CGDisplayRegisterReconfigurationCallback({ id, flags, _ in say("reconfigured", "\(id) \(String(flags.rawValue, radix: 16))") }, nil)
// The questions on a thread of their own, so that a slow answer does not hold up what is heard.
Thread.detachNewThread { while true { look(); usleep(20_000) } }
DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
    if way == "none" { return }
    let p = Process()
    p.executableURL = URL(fileURLWithPath: CommandLine.arguments[0])
    p.arguments = ["go-" + way]
    zero = Date()
    say("GO", way)
    try! p.run()
}
DispatchQueue.main.asyncAfter(deadline: .now() + 23) { say("END", ""); exit(0) }
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
app.run()

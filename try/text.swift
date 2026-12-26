// A window with a text field. Lines on stdin: "layout ID", "empty", "text". Answers each with one line.
import AppKit
import Carbon
let app = NSApplication.shared
app.setActivationPolicy(.regular)
let window = NSWindow(contentRect: NSRect(x: 200, y: 200, width: 400, height: 300), styleMask: [.titled], backing: .buffered, defer: false)
let view = NSTextView(frame: NSRect(x: 0, y: 0, width: 400, height: 300))
view.isAutomaticTextReplacementEnabled = false
view.isAutomaticSpellingCorrectionEnabled = false
view.isAutomaticQuoteSubstitutionEnabled = false
view.isAutomaticTextCompletionEnabled = false
window.contentView = view
window.makeKeyAndOrderFront(nil)
window.level = .floating
window.makeFirstResponder(view)
app.activate(ignoringOtherApps: true)
func say(_ s: String) { print(s); fflush(stdout) }
func layout(_ id: String) -> String {
  let want = [kTISPropertyInputSourceID: id as CFString] as CFDictionary
  guard let list = TISCreateInputSourceList(want, true)?.takeRetainedValue() as? [TISInputSource], let one = list.first else { return "none" }
  let e = TISEnableInputSource(one), s = TISSelectInputSource(one)
  let now = TISCopyCurrentKeyboardInputSource().takeRetainedValue()
  let nowId = Unmanaged<CFString>.fromOpaque(TISGetInputSourceProperty(now, kTISPropertyInputSourceID)).takeUnretainedValue() as String
  return "\(e) \(s) \(nowId)"
}
Thread {
  while let line = readLine() {
    DispatchQueue.main.async {
      if line.hasPrefix("layout ") { say("layout " + layout(String(line.dropFirst(7)))) }
      else if line == "empty" {
        app.activate(ignoringOtherApps: true); window.makeKeyAndOrderFront(nil); window.makeFirstResponder(view)
        view.unmarkText(); view.inputContext?.discardMarkedText(); view.string = ""
        say("empty \(app.isActive) \(window.isKeyWindow)")
      } else { say("text " + view.string.replacingOccurrences(of: "\n", with: "\\n")) }
    }
  }
  exit(0)
}.start()
app.run()

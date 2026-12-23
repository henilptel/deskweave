// see [text]: prints what stands on the screen; with a text, clicks the highest place where it stands alone.
import Vision
import CoreGraphics
import Foundation
import ImageIO
let png = "/tmp/see.png"
let p = Process(); p.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture"); p.arguments = ["-x", png]; try! p.run(); p.waitUntilExit()
let image = CGImageSourceCreateImageAtIndex(CGImageSourceCreateWithURL(URL(fileURLWithPath: png) as CFURL, nil)!, 0, nil)!
let request = VNRecognizeTextRequest(); request.recognitionLevel = .accurate
try! VNImageRequestHandler(cgImage: image).perform([request])
let size = CGDisplayBounds(CGMainDisplayID()).size
var at: CGPoint?
for it in request.results ?? [] {
  let text = it.topCandidates(1)[0].string, box = it.boundingBox
  print("|", text)
  if CommandLine.arguments.count > 1, text == CommandLine.arguments[1], (1 - box.midY) * size.height < (at?.y ?? .infinity) { at = CGPoint(x: box.midX * size.width, y: (1 - box.midY) * size.height) }
}
if let at {
  for type in [CGEventType.mouseMoved, .leftMouseDown, .leftMouseUp] {
    CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: at, mouseButton: .left)!.post(tap: .cghidEventTap); usleep(150_000)
  }
  print("clicked", CommandLine.arguments[1], at)
}

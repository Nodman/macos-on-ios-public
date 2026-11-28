// gc_list.swift - deckwire Phase 0, test 3: what does the GameController framework see?
//
// Built and run on a hosted macOS 26 VM by CI (deckwire-mac-tools workflow); not yet run on real hardware.
//
// Build:  swiftc -O -target arm64-apple-macos14 gc_list.swift -o gc_list   (not script mode;
//         do not add -swift-version 6)
// Run:    ./gc_list [--seconds 4] [--json FILE]
//
// Lists every GCController (vendor name, product category, DualSense or not, extended
// gamepad profile, battery) and every GCMouse, and says whether a keyboard is present.
// Discovery is asynchronous, so the tool listens for a few seconds before printing.
// No special permission is needed to list devices.

import AppKit
import Foundation
import GameController

setvbuf(stdout, nil, _IOLBF, 0)

var seconds = 4.0
var jsonPath: String?
var argv = Array(CommandLine.arguments.dropFirst())
while !argv.isEmpty {
    let a = argv.removeFirst()
    switch a {
    case "--seconds":
        guard !argv.isEmpty, let v = Double(argv.removeFirst()) else { print("error: --seconds needs a number"); exit(2) }
        seconds = v
    case "--json":
        guard !argv.isEmpty else { print("error: --json needs a path"); exit(2) }
        jsonPath = argv.removeFirst()
    case "-h", "--help":
        print("usage: gc_list [--seconds 4] [--json FILE]   lists game controllers, mice and keyboards")
        exit(0)
    default:
        print("error: unknown argument \(a)")
        exit(2)
    }
}

// A launched (if windowless) app: GameController may not deliver connect events to a process
// whose NSApplication never finished launching.
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
app.finishLaunching()
GCController.shouldMonitorBackgroundEvents = true

let center = NotificationCenter.default
var events: [String] = []
for (name, label) in [(Notification.Name.GCControllerDidConnect, "controller connected"),
                      (Notification.Name.GCControllerDidDisconnect, "controller disconnected"),
                      (Notification.Name.GCMouseDidConnect, "mouse connected"),
                      (Notification.Name.GCKeyboardDidConnect, "keyboard connected")] {
    center.addObserver(forName: name, object: nil, queue: .main) { n in
        var who = ""
        if let d = n.object as? GCDevice { who = " \(d.vendorName ?? "?") [\(d.productCategory)]" }
        events.append(label + who)
        print("event: " + label + who)
    }
}

print("listening for \(Int(seconds)) s ...")
RunLoop.main.run(until: Date().addingTimeInterval(seconds))

var controllers: [[String: Any]] = []
for c in GCController.controllers() {
    var d: [String: Any] = [
        "vendor_name": c.vendorName ?? "?",
        "product_category": c.productCategory,
        "attached_to_device": c.isAttachedToDevice,
        "extended_gamepad": c.extendedGamepad != nil,
        "dualsense": c.physicalInputProfile is GCDualSenseGamepad,
        "player_index": c.playerIndex.rawValue,
    ]
    if let b = c.battery {
        d["battery_level"] = b.batteryLevel
        d["battery_state"] = b.batteryState.rawValue
    }
    if c.physicalInputProfile is GCDualSenseGamepad || c.extendedGamepad is GCDualSenseGamepad {
        d["dualsense"] = true
    }
    controllers.append(d)
}
var mice: [[String: Any]] = []
for m in GCMouse.mice() {
    mice.append(["vendor_name": m.vendorName ?? "?", "product_category": m.productCategory])
}
let keyboard = GCKeyboard.coalesced

print("\nGame controllers: \(controllers.count)")
for d in controllers {
    let battery = (d["battery_level"] as? Float).map { String(format: "%.2f", $0) } ?? "n/a"
    let vendor = d["vendor_name"] as? String ?? "?"
    let category = d["product_category"] as? String ?? "?"
    let ds = (d["dualsense"] as? Bool) == true ? "yes" : "no"
    let ext = (d["extended_gamepad"] as? Bool) == true ? "yes" : "no"
    print("  - " + vendor + " | category " + category + " | DualSense profile: " + ds +
          " | extended gamepad: " + ext + " | battery: " + battery)
}
print("Mice (GCMouse): \(mice.count)")
for m in mice { print("  - \(m["vendor_name"]!) | category \(m["product_category"]!)") }
print("Keyboard (GCKeyboard.coalesced): \(keyboard != nil ? "present" : "none") " +
      "(a MacBook's own keyboard counts; use mac_usb_check.sh / hidutil for the Deck's keyboard)")

if let path = jsonPath {
    let out: [String: Any] = ["controllers": controllers, "mice": mice, "keyboard_present": keyboard != nil,
                              "events": events, "listen_seconds": seconds]
    if let data = try? JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]) {
        FileManager.default.createFile(atPath: path, contents: data)
        print("wrote \(path)")
    }
}
exit(0)

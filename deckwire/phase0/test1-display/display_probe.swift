// display_probe.swift - deckwire Phase 0, test 1: does a macOS virtual display really run
// at 90 Hz (and 120)? Measures instead of trusting settings.
//
// Built and run on a hosted macOS 26 VM by CI (deckwire-mac-tools workflow); not yet run on real hardware.
//
// Build:  swiftc -O -target arm64-apple-macos14 display_probe.swift -o display_probe
//         Build it this way only: script mode (`swift display_probe.swift`) uses an older
//         deployment target and fails on macOS 14 APIs. Do not add -swift-version 6.
//
// Subcommands
//   list                         online displays: id, name, built-in, Punktfunk virtual
//                                display or not, current mode, nominal refresh, max fps,
//                                refresh rates offered at the current size
//   vsync  [--display ID|all] [--seconds 10]
//                                measures the vsync callback rate per display with
//                                CADisplayLink (NSScreen.displayLink, macOS 14+) and
//                                CVDisplayLink (deprecated but still the second opinion),
//                                while a small window animates on each measured display
//   capture --display ID [--seconds 10]
//                                ScreenCaptureKit: counts COMPLETE frames per second
//                                delivered from that display while a window animates on it.
//                                Asks for Screen Recording permission on first use.
//   all    [--seconds 10]         list + vsync on all displays + capture on each display
// Common: --json FILE (write results), --no-window (do not open the animating window),
//         --request-hz N (frame rate asked of CADisplayLink / ScreenCaptureKit, default 240)
//
// Punktfunk's virtual display is named "Punktfunk" with vendor 0x7fff, product 0x5046
// (punktfunk 0.48.0, crates/host/pf-vdisplay/src/vdisplay/macos.rs).

import AppKit
import CoreGraphics
import CoreMedia
import CoreVideo
import Foundation
import QuartzCore
import ScreenCaptureKit

setvbuf(stdout, nil, _IOLBF, 0)

let punktfunkVendor: UInt32 = 0x7fff
let punktfunkProduct: UInt32 = 0x5046

// MARK: - Options

struct Options {
    var command = "list"
    var display: String = "all"
    var seconds: Double = 10
    var json: String?
    var window = true
    var requestHz: Int = 240
}

func usage() -> Never {
    print("""
    display_probe - deckwire Phase 0, test 1 (measure real display refresh and capture rates)

    usage: display_probe list
           display_probe vsync   [--display ID|all] [--seconds 10]
           display_probe capture  --display ID      [--seconds 10]
           display_probe all     [--seconds 10]
    options: --json FILE   --no-window   --request-hz N (default 240)

    'capture' and 'all' need Screen Recording permission for the app running this tool
    (Terminal, iTerm, ...). macOS asks on first use; grant it in System Settings >
    Privacy & Security > Screen & System Audio Recording, then quit and reopen the terminal.
    """)
    exit(0)
}

func parseOptions() -> Options {
    var o = Options()
    var args = Array(CommandLine.arguments.dropFirst())
    if args.isEmpty { usage() }
    o.command = args.removeFirst()
    if o.command == "-h" || o.command == "--help" || o.command == "help" { usage() }
    while !args.isEmpty {
        let a = args.removeFirst()
        func value() -> String {
            guard !args.isEmpty else { fail("\(a) needs a value") }
            return args.removeFirst()
        }
        switch a {
        case "--display": o.display = value()
        case "--seconds": o.seconds = Double(value()) ?? 10
        case "--json": o.json = value()
        case "--no-window": o.window = false
        case "--request-hz": o.requestHz = Int(value()) ?? 240
        case "-h", "--help": usage()
        default: fail("unknown option \(a) (see --help)")
        }
    }
    if !["list", "vsync", "capture", "all"].contains(o.command) { fail("unknown command \(o.command)") }
    if o.seconds < 2 { fail("--seconds must be at least 2") }
    return o
}

func fail(_ msg: String) -> Never {
    FileHandle.standardError.write(("error: " + msg + "\n").data(using: .utf8)!)
    exit(1)
}

// MARK: - Display enumeration

func onlineDisplays() -> [CGDirectDisplayID] {
    var count: UInt32 = 0
    guard CGGetOnlineDisplayList(0, nil, &count) == .success, count > 0 else { return [] }
    var ids = [CGDirectDisplayID](repeating: 0, count: Int(count))
    guard CGGetOnlineDisplayList(count, &ids, &count) == .success else { return [] }
    return Array(ids.prefix(Int(count)))
}

func screen(for id: CGDirectDisplayID) -> NSScreen? {
    NSScreen.screens.first {
        ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value == id
    }
}

func hz(_ v: Double) -> String { String(format: "%.2f", v) }

func describe(_ id: CGDirectDisplayID) -> [String: Any] {
    var d: [String: Any] = ["id": Int(id)]
    let scr = screen(for: id)
    let vendor = CGDisplayVendorNumber(id), model = CGDisplayModelNumber(id)
    let builtin = CGDisplayIsBuiltin(id) != 0
    let isPF = vendor == punktfunkVendor && model == punktfunkProduct
    d["name"] = scr?.localizedName ?? "(no NSScreen: mirrored or inactive)"
    d["builtin"] = builtin
    d["main"] = CGDisplayIsMain(id) != 0
    d["active"] = CGDisplayIsActive(id) != 0
    d["asleep"] = CGDisplayIsAsleep(id) != 0
    let mirrorOf = CGDisplayMirrorsDisplay(id)
    d["mirrors_display"] = Int(mirrorOf)   // 0 (kCGNullDirectDisplay) when not mirroring
    d["vendor"] = String(format: "0x%04x", vendor)
    d["model"] = String(format: "0x%04x", model)
    d["serial"] = Int(CGDisplaySerialNumber(id))
    d["punktfunk_virtual"] = isPF
    d["kind"] = builtin ? "built-in panel" : (isPF ? "Punktfunk virtual display" : "external or other virtual")
    if let mode = CGDisplayCopyDisplayMode(id) {
        d["mode_points"] = "\(mode.width)x\(mode.height)"
        d["mode_pixels"] = "\(mode.pixelWidth)x\(mode.pixelHeight)"
        d["nominal_hz"] = mode.refreshRate   // 0 means "not reported", common on built-in panels
        let opts = [kCGDisplayShowDuplicateLowResolutionModes as String: true] as CFDictionary
        if let modes = CGDisplayCopyAllDisplayModes(id, opts) as? [CGDisplayMode] {
            let same = modes.filter { $0.pixelWidth == mode.pixelWidth && $0.pixelHeight == mode.pixelHeight }
            let rates = Set(same.map { ($0.refreshRate * 100).rounded() / 100 }).sorted()
            d["rates_at_current_size"] = rates
            d["mode_count"] = modes.count
        }
    }
    if let s = scr {
        d["max_fps"] = s.maximumFramesPerSecond                 // macOS 12+
        d["min_refresh_interval_ms"] = s.minimumRefreshInterval * 1000
        d["max_refresh_interval_ms"] = s.maximumRefreshInterval * 1000
        d["backing_scale"] = s.backingScaleFactor
    }
    return d
}

func printList(_ list: [[String: Any]]) {
    print("Online displays:")
    for d in list {
        let rates = (d["rates_at_current_size"] as? [Double])?.map { hz($0) }.joined(separator: ", ") ?? "?"
        let id = d["id"] as? Int ?? 0
        let name = d["name"] as? String ?? "?"
        let kind = d["kind"] as? String ?? "?"
        let isMain = (d["main"] as? Bool) == true
        let mirrors = d["mirrors_display"] as? Int ?? 0
        var head = "  [" + String(id) + "] " + name + " - " + kind
        if isMain { head += ", main" }
        if mirrors != 0 { head += ", MIRRORS display " + String(mirrors) }
        print(head)
        let points = d["mode_points"] as? String ?? "?"
        let pixels = d["mode_pixels"] as? String ?? "?"
        let nominal = hz(d["nominal_hz"] as? Double ?? 0)
        let maxFps = (d["max_fps"] as? Int).map { String($0) } ?? "?"
        print("      mode " + points + " points, " + pixels + " pixels; nominal " + nominal +
              " Hz (0 = not reported); NSScreen max fps " + maxFps)
        print("      rates offered at this size: " + rates + "; vendor " + (d["vendor"] as? String ?? "?") +
              " model " + (d["model"] as? String ?? "?"))
    }
    if !list.contains(where: { $0["punktfunk_virtual"] as? Bool == true }) {
        print("  (no Punktfunk virtual display online: is a stream running?)")
    }
}

// MARK: - Statistics

func intervalStats(_ t: [Double]) -> [String: Any] {
    guard t.count >= 3 else { return ["count": t.count, "error": "too few callbacks"] }
    var iv: [Double] = []
    for i in 1..<t.count { iv.append(t[i] - t[i - 1]) }
    let sorted = iv.sorted()
    let mean = iv.reduce(0, +) / Double(iv.count)
    let sd = (iv.map { ($0 - mean) * ($0 - mean) }.reduce(0, +) / Double(iv.count)).squareRoot()
    func pct(_ p: Double) -> Double { sorted[min(sorted.count - 1, max(0, Int((p * Double(sorted.count)).rounded(.up)) - 1))] }
    let median = pct(0.5)
    let late = iv.filter { $0 > 1.5 * median }.count
    let span = t.last! - t.first!
    return [
        "count": t.count,
        "seconds": span,
        "mean_hz": Double(t.count - 1) / span,
        "interval_mean_ms": mean * 1000,
        "interval_sd_ms": sd * 1000,
        "interval_p1_ms": pct(0.01) * 1000,
        "interval_median_ms": median * 1000,
        "interval_p99_ms": pct(0.99) * 1000,
        "interval_min_ms": sorted.first! * 1000,
        "interval_max_ms": sorted.last! * 1000,
        "intervals_over_1_5x_median": late,
    ]
}

func statLine(_ s: [String: Any]) -> String {
    guard let mhz = s["mean_hz"] as? Double else { return "n/a (\(s["error"] ?? "no data"))" }
    return String(format: "%.2f Hz mean over %ld callbacks; interval median %.3f ms, sd %.3f ms, p1 %.3f, p99 %.3f, max %.3f; %ld late (>1.5x median)",
                  mhz, s["count"] as! Int, s["interval_median_ms"] as! Double, s["interval_sd_ms"] as! Double,
                  s["interval_p1_ms"] as! Double, s["interval_p99_ms"] as! Double, s["interval_max_ms"] as! Double,
                  s["intervals_over_1_5x_median"] as! Int)
}

var timebase = mach_timebase_info_data_t()
mach_timebase_info(&timebase)
func machSeconds(_ t: UInt64) -> Double { Double(t) * Double(timebase.numer) / Double(timebase.denom) / 1e9 }

// MARK: - Animated window (gives the display, and capture, changing content)

final class Animator {
    var windows: [NSWindow] = []
    var frame: UInt64 = 0

    func open(on scr: NSScreen) {
        let size = NSSize(width: 320, height: 180)
        let origin = NSPoint(x: scr.frame.midX - size.width / 2, y: scr.frame.midY - size.height / 2)
        let w = NSWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless],
                         backing: .buffered, defer: false)
        w.setFrameOrigin(origin)            // global coordinates: centre of the target screen
        // Show on every Space, including over a full-screen game in its own Space; otherwise
        // capture would count the game's frames instead of this window's.
        w.level = .statusBar
        w.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        w.ignoresMouseEvents = true
        w.isReleasedWhenClosed = false
        let v = NSView(frame: NSRect(origin: .zero, size: size))
        v.wantsLayer = true
        v.layer?.backgroundColor = NSColor.black.cgColor
        let bar = CALayer()
        bar.frame = CGRect(x: 0, y: 0, width: 24, height: size.height)
        bar.backgroundColor = NSColor.white.cgColor
        v.layer?.addSublayer(bar)
        w.contentView = v
        w.orderFrontRegardless()
        windows.append(w)
    }

    // Called once per vsync of any measured display: move the bar and cycle the colour.
    func step() {
        frame &+= 1
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for w in windows {
            guard let root = w.contentView?.layer, let bar = root.sublayers?.first else { continue }
            let width = root.bounds.width - bar.bounds.width
            bar.frame.origin.x = CGFloat(frame % 64) / 63 * width
            let hue = CGFloat(frame % 90) / 90
            root.backgroundColor = NSColor(hue: hue, saturation: 0.8, brightness: 0.6, alpha: 1).cgColor
        }
        CATransaction.commit()
    }
}

let animator = Animator()

// MARK: - vsync probes

final class CADisplayLinkProbe: NSObject {
    var stamps: [Double] = []
    var frameDurations: [Double] = []   // targetTimestamp - timestamp: the rate the link runs at
    var link: CADisplayLink?
    var requested: Float = 0
    let drivesAnimation: Bool

    init(drivesAnimation: Bool) { self.drivesAnimation = drivesAnimation }

    @objc func tick(_ link: CADisplayLink) {
        stamps.append(link.timestamp)
        frameDurations.append(link.targetTimestamp - link.timestamp)
        if drivesAnimation { animator.step() }
    }

    func reset() { stamps.removeAll(); frameDurations.removeAll() }

    func stats() -> [String: Any] {
        var s = intervalStats(stamps)
        s["requested_hz"] = Double(requested)
        if !frameDurations.isEmpty {
            let d = frameDurations.sorted()
            let fd = d[d.count / 2]
            s["link_frame_duration_median_ms"] = fd * 1000
            if fd > 0 {
                // The rate of the vsync grid the link is locked to: the display's own rate.
                s["link_hz"] = 1 / fd
                if let cb = s["mean_hz"] as? Double {
                    s["callbacks_below_link_rate"] = cb < 0.95 / fd
                }
            }
        }
        return s
    }
}

// Ask for the display's own maximum (or --request-hz if lower), so the request is one the
// display can honour.
//
// Callbacks are not always delivered at the link's rate. On a hosted macOS 26 VM, a link on a
// 90 Hz secondary display reported 11.1 ms frames and vsync timestamps on an 11.1 ms grid, but
// the callbacks reached the process at the 60 Hz of the main display (intervals of 11 and 22 ms),
// with or without the animated window. The probe therefore reports both: callbacks per second
// (mean_hz) and the link's own rate (link_hz).
@available(macOS 14.0, *)
func makeDisplayLink(on s: NSScreen, probe p: CADisplayLinkProbe, requestHz: Int) -> CADisplayLink {
    let link = s.displayLink(target: p, selector: #selector(CADisplayLinkProbe.tick(_:)))
    let screenMax = Float(max(1, s.maximumFramesPerSecond))
    let r = min(Float(requestHz), screenMax)
    link.preferredFrameRateRange = CAFrameRateRange(minimum: min(30, r), maximum: r, preferred: r)
    link.add(to: .main, forMode: .common)
    p.link = link
    p.requested = r
    return link
}

final class CVDisplayLinkProbe {
    let lock = NSLock()
    var stamps: [UInt64] = []
    var link: CVDisplayLink?

    func start(_ id: CGDirectDisplayID) -> Bool {
        var l: CVDisplayLink?
        guard CVDisplayLinkCreateWithCGDisplay(id, &l) == kCVReturnSuccess, let link = l else { return false }
        self.link = link
        let ctx = Unmanaged.passUnretained(self).toOpaque()
        CVDisplayLinkSetOutputCallback(link, { _, _, _, _, _, ctx in
            let now = mach_absolute_time()
            let me = Unmanaged<CVDisplayLinkProbe>.fromOpaque(ctx!).takeUnretainedValue()
            me.lock.lock()
            me.stamps.append(now)
            me.lock.unlock()
            return kCVReturnSuccess
        }, ctx)
        return CVDisplayLinkStart(link) == kCVReturnSuccess
    }

    func stop() -> [String: Any] {
        guard let link = link else { return ["error": "CVDisplayLink unavailable"] }
        CVDisplayLinkStop(link)
        let nominal = CVDisplayLinkGetNominalOutputVideoRefreshPeriod(link)
        let actual = CVDisplayLinkGetActualOutputVideoRefreshPeriod(link)
        lock.lock()
        let t = stamps.map(machSeconds)
        lock.unlock()
        var s = intervalStats(t)
        if nominal.timeValue > 0 { s["cv_nominal_hz"] = Double(nominal.timeScale) / Double(nominal.timeValue) }
        if actual > 0 { s["cv_actual_hz"] = 1.0 / actual }
        return s
    }
}

func runVsync(ids: [CGDirectDisplayID], seconds: Double, opt: Options,
              done: @escaping ([[String: Any]]) -> Void) {
    var ca: [CGDirectDisplayID: CADisplayLinkProbe] = [:]
    var cv: [CGDirectDisplayID: CVDisplayLinkProbe] = [:]
    for id in ids {
        if opt.window, let s = screen(for: id) { animator.open(on: s) }
        if #available(macOS 14.0, *), let s = screen(for: id) {
            // Every link steps the animation: its content then changes at least as often as the
            // fastest link fires (see mainDisplayDriver).
            let p = CADisplayLinkProbe(drivesAnimation: true)
            _ = makeDisplayLink(on: s, probe: p, requestHz: opt.requestHz)
            ca[id] = p
        }
        let c = CVDisplayLinkProbe()
        if c.start(id) { cv[id] = c }
    }
    let mainDriver = mainDisplayDriver(measured: ids, opt: opt)
    let caProbes = ca, cvProbes = cv
    print("measuring vsync on \(ids.map { String($0) }.joined(separator: ", ")) for \(Int(seconds)) s ...")
    // Discard the first second (window appearing, links settling).
    DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
        for p in caProbes.values { p.reset() }
        for c in cvProbes.values { c.lock.lock(); c.stamps.removeAll(); c.lock.unlock() }
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 1.0 + seconds) {
        var out: [[String: Any]] = []
        mainDriver?.link?.invalidate()
        for id in ids {
            var r: [String: Any] = ["id": Int(id)]
            if let p = caProbes[id] {
                p.link?.invalidate()
                r["cadisplaylink"] = p.stats()
            } else {
                r["cadisplaylink"] = ["error": "no NSScreen for this display, or macOS < 14"]
            }
            r["cvdisplaylink"] = cvProbes[id]?.stop() ?? ["error": "CVDisplayLink could not start"]
            out.append(r)
            let name = (screen(for: id)?.localizedName) ?? "display"
            print("[\(id)] \(name)")
            let cas = r["cadisplaylink"] as! [String: Any]
            print("    CADisplayLink: \(statLine(cas))")
            if let req = cas["requested_hz"] as? Double, let fd = cas["link_frame_duration_median_ms"] as? Double {
                print("    CADisplayLink asked for \(hz(req)) Hz; link rate \(hz(1000 / fd)) Hz (frame duration \(String(format: "%.3f", fd)) ms)")
            }
            if (cas["callbacks_below_link_rate"] as? Bool) == true {
                print("    NOTE: callbacks arrived slower than the link's own rate: this process was not woken for")
                print("    every vsync. Record both numbers; see phase0/README.md, test 1, \"Reading CADisplayLink\".")
            }
            let cvs = r["cvdisplaylink"] as! [String: Any]
            print("    CVDisplayLink: \(statLine(cvs))")
            if let n = cvs["cv_nominal_hz"] as? Double, let a = cvs["cv_actual_hz"] as? Double {
                print("    CVDisplayLink says: nominal \(hz(n)) Hz, actual \(hz(a)) Hz")
            }
        }
        done(out)
    }
}

// MARK: - ScreenCaptureKit probe

final class CaptureProbe: NSObject, SCStreamOutput, SCStreamDelegate {
    let lock = NSLock()
    var complete: [Double] = []
    var statusCounts: [String: Int] = [:]
    var scStream: SCStream?   // keeps the stream alive while capturing
    let queue = DispatchQueue(label: "capture-probe")
    var stopError: String?
    // Frames count only while the window is open: from 1 s after the start until the stop is
    // requested. Frames still delivered while the stream winds down are not counted, and the
    // rate divides by the window's real length (not the nominal seconds).
    var counting = false
    var windowStart: Double = 0
    var windowEnd: Double = 0

    func openWindow() {
        lock.lock()
        complete.removeAll(); statusCounts.removeAll()
        counting = true; windowStart = machSeconds(mach_absolute_time())
        lock.unlock()
    }

    func closeWindow() {
        lock.lock()
        counting = false; windowEnd = machSeconds(mach_absolute_time())
        lock.unlock()
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen else { return }
        let now = mach_absolute_time()
        var statusName = "no-info"
        var displayTime: UInt64 = 0
        if let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
           let info = arr.first {
            if let raw = info[.status] as? Int, let st = SCFrameStatus(rawValue: raw) {
                switch st {
                case .complete: statusName = "complete"
                case .idle: statusName = "idle"
                case .blank: statusName = "blank"
                case .suspended: statusName = "suspended"
                case .started: statusName = "started"
                case .stopped: statusName = "stopped"
                @unknown default: statusName = "other"
                }
            }
            if let dt = info[.displayTime] as? UInt64 { displayTime = dt }
        }
        lock.lock()
        if counting {
            statusCounts[statusName, default: 0] += 1
            if statusName == "complete" { complete.append(machSeconds(displayTime != 0 ? displayTime : now)) }
        }
        lock.unlock()
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        lock.lock()
        stopError = error.localizedDescription
        lock.unlock()
    }
}

func makeAnimationDriver(id: CGDirectDisplayID, requestHz: Int) -> CADisplayLinkProbe? {
    guard #available(macOS 14.0, *), let s = screen(for: id) else { return nil }
    let p = CADisplayLinkProbe(drivesAnimation: true)
    _ = makeDisplayLink(on: s, probe: p, requestHz: requestHz)
    return p
}

// CADisplayLink callbacks for a secondary display can arrive at the MAIN display's rate (hosted
// macOS 26 VM: 60 per second for a 90 Hz display beside a 60 Hz main one; about 82 once the 90 Hz
// display was made main). When the main display is not being measured, put an animated window on
// it too, stepped by its own link: a ProMotion main panel then stays at its top rate instead of
// idling down and slowing the callbacks for every display, and the animation gets every wakeup.
// Not recorded; returns nil when the main display is measured anyway or windows are off.
func mainDisplayDriver(measured: [CGDirectDisplayID], opt: Options) -> CADisplayLinkProbe? {
    let main = CGMainDisplayID()
    guard opt.window, !measured.contains(main), let s = screen(for: main) else { return nil }
    animator.open(on: s)
    return makeAnimationDriver(id: main, requestHz: opt.requestHz)
}

func runCapture(id: CGDirectDisplayID, seconds: Double, opt: Options, done: @escaping ([String: Any]) -> Void) {
    if opt.window, let s = screen(for: id), animator.windows.isEmpty { animator.open(on: s) }
    // Drive the animation from this display's own vsync, and from the main display's.
    let driver = makeAnimationDriver(id: id, requestHz: opt.requestHz)
    let mainDriver = mainDisplayDriver(measured: [id], opt: opt)
    SCShareableContent.getExcludingDesktopWindows(false, onScreenWindowsOnly: true) { content, error in
        DispatchQueue.main.async {
            guard let content = content else {
                print("""
                ScreenCaptureKit refused: \(error?.localizedDescription ?? "unknown error").
                Grant Screen Recording to your terminal app in System Settings > Privacy & Security >
                Screen & System Audio Recording, quit and reopen the terminal, then run this again.
                """)
                driver?.link?.invalidate(); mainDriver?.link?.invalidate()
                done(["id": Int(id), "error": "no shareable content: \(error?.localizedDescription ?? "?")"])
                return
            }
            guard let display = content.displays.first(where: { $0.displayID == id }) else {
                driver?.link?.invalidate(); mainDriver?.link?.invalidate()
                done(["id": Int(id), "error": "display \(id) is not capturable (not in SCShareableContent)"])
                return
            }
            let filter = SCContentFilter(display: display, excludingWindows: [])
            let cfg = SCStreamConfiguration()
            let modeNow = CGDisplayCopyDisplayMode(id)
            let pw = modeNow?.pixelWidth ?? display.width
            let ph = modeNow?.pixelHeight ?? display.height
            cfg.width = pw
            cfg.height = ph
            cfg.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(opt.requestHz))
            cfg.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
            cfg.queueDepth = 6
            cfg.showsCursor = false
            let probe = CaptureProbe()
            let stream = SCStream(filter: filter, configuration: cfg, delegate: probe)
            probe.scStream = stream
            do {
                try stream.addStreamOutput(probe, type: .screen, sampleHandlerQueue: probe.queue)
            } catch {
                done(["id": Int(id), "error": "addStreamOutput: \(error.localizedDescription)"])
                return
            }
            print("capturing display \(id) at \(pw)x\(ph), asking for up to \(opt.requestHz) fps, for \(Int(seconds)) s ...")
            stream.startCapture { err in
                if let err = err {
                    DispatchQueue.main.async {
                        driver?.link?.invalidate(); mainDriver?.link?.invalidate()
                        done(["id": Int(id), "error": "startCapture: \(err.localizedDescription)"])
                    }
                    return
                }
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) { probe.openWindow() }
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.0 + seconds) {
                    probe.closeWindow()
                    stream.stopCapture { _ in
                        DispatchQueue.main.async {
                            driver?.link?.invalidate(); mainDriver?.link?.invalidate()
                            probe.lock.lock()
                            var r = intervalStats(probe.complete)
                            let counts = probe.statusCounts
                            let nComplete = probe.complete.count
                            let window = probe.windowEnd - probe.windowStart
                            probe.lock.unlock()
                            r["id"] = Int(id)
                            r["status_counts"] = counts
                            r["window_seconds"] = window
                            r["complete_fps"] = window > 0 ? Double(nComplete) / window : 0
                            r["capture_size"] = "\(pw)x\(ph)"
                            probe.lock.lock()
                            let stopErr = probe.stopError
                            probe.lock.unlock()
                            if let e = stopErr { r["stream_error"] = e }
                            print("[\(id)] capture: \(String(format: "%.1f", r["complete_fps"] as! Double)) complete frames/s; \(statLine(r))")
                            print("    frame status counts: \(counts)")
                            if driver == nil {
                                print("    note: no CADisplayLink on this display (macOS < 14?); the animation may not run at its rate")
                            }
                            done(r)
                        }
                    }
                }
            }
        }
    }
}

// MARK: - Main

let opt = parseOptions()
let app = NSApplication.shared
// No App Nap or timer throttling while measuring, even when the terminal is hidden or occluded.
let activity = ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .latencyCritical],
                                                     reason: "display_probe measurement")
app.setActivationPolicy(.accessory)

var results: [String: Any] = [
    "tool": "display_probe",
    "os": ProcessInfo.processInfo.operatingSystemVersionString,
    "date": ISO8601DateFormatter().string(from: Date()),
]

func sanitizeForJSON(_ v: Any) -> Any {
    switch v {
    case let d as Double: return d.isFinite ? d : NSNull()
    case let f as Float: return f.isFinite ? Double(f) : NSNull()
    case let dict as [String: Any]: return dict.mapValues { sanitizeForJSON($0) }
    case let arr as [Any]: return arr.map { sanitizeForJSON($0) }
    default: return v
    }
}

func finish() {
    ProcessInfo.processInfo.endActivity(activity)
    if let path = opt.json {
        do {
            // JSONSerialization raises an Objective-C exception (which `try` cannot catch) on NaN
            // or infinity, so replace non-finite numbers first and check before writing.
            let clean = sanitizeForJSON(results)
            guard JSONSerialization.isValidJSONObject(clean) else {
                print("could not write \(path): results are not valid JSON")
                exit(1)
            }
            let data = try JSONSerialization.data(withJSONObject: clean, options: [.prettyPrinted, .sortedKeys])
            try data.write(to: URL(fileURLWithPath: path))
            print("wrote \(path)")
        } catch {
            print("could not write \(path): \(error.localizedDescription)")
            exit(1)
        }
    }
    // A capture that produced no measurement is a failed run, not a result: say so and exit 1,
    // so a script (or a person skimming) cannot take it for a measurement.
    let failedCaptures = (results["capture"] as? [[String: Any]] ?? []).filter { $0["complete_fps"] == nil }
    for c in failedCaptures {
        print("CAPTURE FAILED for display \(c["id"] ?? "?"): \(c["error"] ?? "unknown error") - no capture rate was measured")
    }
    exit(failedCaptures.isEmpty ? 0 : 1)
}

func selectedIDs() -> [CGDirectDisplayID] {
    let all = onlineDisplays()
    if opt.display == "all" { return all }
    guard let v = UInt32(opt.display), all.contains(v) else {
        fail("display \(opt.display) is not online; run 'display_probe list' for ids")
    }
    return [v]
}

DispatchQueue.main.async {
    let list = onlineDisplays().map(describe)
    results["displays"] = list
    switch opt.command {
    case "list":
        printList(list)
        finish()
    case "vsync":
        printList(list)
        runVsync(ids: selectedIDs(), seconds: opt.seconds, opt: opt) { r in
            results["vsync"] = r
            finish()
        }
    case "capture":
        if opt.display == "all" { fail("capture needs --display ID (see 'list')") }
        let ids = selectedIDs()
        printList(list)
        runCapture(id: ids[0], seconds: opt.seconds, opt: opt) { r in
            results["capture"] = [r]
            finish()
        }
    case "all":
        printList(list)
        let ids = onlineDisplays()
        runVsync(ids: ids, seconds: opt.seconds, opt: opt) { r in
            results["vsync"] = r
            for w in animator.windows { w.orderOut(nil) }
            animator.windows.removeAll()
            var caps: [[String: Any]] = []
            func next(_ i: Int) {
                if i >= ids.count {
                    results["capture"] = caps
                    finish()
                    return
                }
                for w in animator.windows { w.orderOut(nil) }
                animator.windows.removeAll()
                runCapture(id: ids[i], seconds: opt.seconds, opt: opt) { c in
                    caps.append(c)
                    next(i + 1)
                }
            }
            next(0)
        }
    default:
        usage()
    }
}

app.run()

# Input split: controller over USB, trackpads as a Mac mouse

Research notes, 1 December 2026. Read-only study of Punktfunk 0.48.0 and the plugin. Nothing here
was run on hardware.

- Punktfunk paths are in a checkout of `https://github.com/punktfunk/punktfunk` at
  `4fb92611eac04de42009196f62ead68315d12347` (the pin in `upstream.lock` and `mac-host/apply.sh`).
- Tags: **[source]** = read in code, with path and line. **[measured]** = from `STATUS.md`
  (test 3, 1 December). **[inference]** = my reasoning, not checked.

## Short answer

- The owner's idea works on the Mac side: a self-built host injects mouse input with CGEvent and
  needs only the Accessibility grant, no entitlement.
- It does **not** work with today's grab: the plugin unbinds the controller from Linux, so the
  Punktfunk client never sees the trackpads.
- Best fix: keep the grab and the Sony identity; the plugin turns trackpad data into a **uinput
  mouse on the Deck**. The client then sees an ordinary mouse and sends it to the host.

## 1. Mouse and keyboard on a macOS host

- API: CoreGraphics events posted at the HID tap. `CGEvent::post(CGEventTapLocation::HIDEventTap, …)`
  is the only injecting call. **[source]** `crates/host/pf-inject/src/inject/macos/cgevent.rs:188-195`
- Covers keyboard, mouse, scroll, text, touch gestures and pen (`touch_plan`, `pen_plan`).
  **[source]** `cgevent.rs:1-8`, `:156-186`
- macOS has one backend, `Backend::CgEvent`, always the default. **[source]**
  `crates/host/pf-inject/src/lib.rs:98-102`, `:150-155`, `:461-464`
- Permission: **Accessibility** (macOS 27: "Device Control and Data Access").
  `CgEventInjector::open` fails without `CGPreflightPostEventAccess`. **[source]** `cgevent.rs:94-120`;
  `packaging/macos/README.md:103`
- No Input Monitoring needed for injection. No entitlement. **[source]** same files; the grant table
  lists only Accessibility for input, `packaging/macos/README.md:98-105`
- Without the grant the host retries every 2 s and drops input meanwhile. **[source]**
  `crates/host/pf-inject/src/inject/service.rs:51`, `:112-132`
- Optional virtual HID mouse/keyboard (`PUNKTFUNK_HID_INPUT=1`) needs the entitlement; without it
  everything stays on CGEvent. **[source]** `crates/host/pf-inject/src/inject/macos/hid_input.rs:1-4`
- Ad-hoc, self-built host: should work. **[inference]** TCC keys an ad-hoc grant to the exact build,
  so each new build needs Accessibility granted again (`mac-host/README.md:146-150` says this for
  the other grants).
- Nothing in deckwire turns it off:
  - `pf-inject` is an unconditional dependency of `punktfunk-host`; no input feature flag.
    **[source]** `crates/host/punktfunk-host/Cargo.toml:56`, `:335-342`
  - No patch in `mac-host/patches/` touches `pf-inject` or input. **[source]** `diff --git` headers
    of all nine patches
  - CI builds with default features. **[source]** `mac-host/README.md:85`
- Not yet checked on the real Mac: that the patched host moves the pointer from client input.
  That is `HANDOFF.md` next step 2. **[source]** `HANDOFF.md` "Next steps"

## 2. Gamepads on a macOS host

- Each virtual pad is an `IOHIDUserDevice` created **inside the host process**. **[source]**
  `crates/host/pf-inject/src/inject/macos/hid_user_device.rs:1-8`, `:102-131`;
  `crates/host/punktfunk-host/src/native/input/macos.rs:1-31`
- No helper, broker, XPC service or system extension. The only other launch item is the menu bar
  login agent (`SMAppService.agent`). **[source]** grep of `crates/` and `packaging/macos/`;
  `packaging/macos/HostUI/Sources/PunktfunkHostUI/System.swift:17`
- Entitlement `com.apple.developer.hid.virtual.device` on the main app, read at run time with
  `SecTaskCopyValueForEntitlement`. **[source]** `packaging/macos/host.entitlements`;
  `hid_user_device.rs:277-295`; `lib.rs:845-860`
- It needs a provisioning profile for `<team>.io.unom.punktfunk.host`. Ad-hoc mode signs with
  only `disable-library-validation`, and macOS refuses the pads. **[source]**
  `packaging/macos/bundle.sh:13-16`, `:74-98`, `:185-194`; `packaging/macos/README.md:62-70`
- Reuse the stock app's pad code with our own video? **No realistic way.**
  - There is no separate signed component to call; pads live in the same binary as capture and
    encode. **[source]** above
  - Changing the stock binary breaks its signature and the entitlement with it. **[inference]**
  - Two hosts at once clash: same bundle id, ports, config folder and lock file. **[source]**
    `mac-host/README.md` step 2. A client also connects to one host per session. **[inference]**
- Only real way: an Apple developer team that Apple grants this entitlement, and a profile for it.
  Whether a personal team can get it is unknown. **[inference]**

## 3. The Linux client on the Deck

- Pads come from **SDL3** (`sdl3` crate), in a worker thread. **[source]**
  `crates/client/pf-client-core/src/gamepad/worker.rs:1-25`
- The Deck controller: in a session the client turns on SDL's **HIDAPI Steam Deck driver**, which
  reads the raw `28de:1205` over **hidraw**. It clears lizard mode, so the firmware trackpad mouse
  stops. Outside a session it is off. **[source]** `pf-client-core/src/gamepad/mod.rs:59-70`;
  `worker.rs:119-126`, `:1348-1368`
- Without the raw device it falls back to Steam Input's virtual pad (`28de:11ff`), which has no
  trackpads. **[source]** `worker.rs:155-167`, `:620-636`
- Flatpak has `--device=all` for hidraw. **[source]** `packaging/flatpak/io.unom.punktfunk.yml:71-76`
- Trackpads go on the wire as `RichInput::TouchpadEx` (left pad = surface 1, right = 2). **[source]**
  `worker.rs:1165-1190`
- Trackpads as mouse: the client's **controller mouse** has a `Touchpad` mode: "keeps a pad in the
  game and moves the pointer with its touchpads". Right pad moves and clicks, left pad scrolls.
  It sends ordinary `MouseMove`/scroll events, so the host's CGEvent path handles them.
  **[source]** `crates/core/punktfunk-core/src/input.rs:461-470`;
  `crates/core/punktfunk-core/src/client/pad_mouse.rs:1-4`; `client/pad_touch.rs:1-7`;
  `client/pump/input_task.rs:14-21`
  - Needs only the pointer grant, not the gamepad grant. So it should work even when the host
    refuses to create the pad. **[source]** `pad_mouse.rs:128-143`; `input_task.rs:14-21`
  - Off by default. Turned on per session from the ring menu or a pad shortcut. **[source]**
    `client/mod.rs:2164-2179`; `pf-presenter/src/run/stream.rs:464-468`. No setting to start in
    this mode found in `clients/shared/settings-catalog.json`. **[source]** grep
- Ordinary mice: SDL mouse events, relative motion in capture mode, sent as `MouseMove`. Under
  gamescope a real mouse comes via Xwayland's relative pointer. **[source]**
  `crates/client/pf-presenter/src/input.rs:1-18`; `pf-presenter/src/run/events.rs:1028-1032`
- What it needs to see the trackpads: the Deck controller bound to Linux's HID driver, so a
  `hidraw` node exists. **[inference]** from the HIDAPI path above.

## 4. The plugin's grab

- How it grabs: unbinds `usbhid` from all three controller interfaces (keyboard, mouse, gamepad),
  then claims interface 2 over usbfs and reads endpoint 0x83 itself. Steam, SDL and the desktop
  lose the controller. **[source]** `deck-plugin/py_modules/sdcd/deck.py:1-4`, `:17-19`, `:234-253`,
  `:276-287`
- It also clears digital mappings, lizard mode and Steam's watchdog, every 5 s. **[source]**
  `deck.py:255-260`; `daemon.py:637-639`
- So with today's grab the Punktfunk client has **no** Deck pad and no trackpads. The owner's idea
  needs a change on the Deck. **[inference]** from the two facts above and section 3.
- Trackpads today: `PadRouter` sends them to the DualSense touchpad (default) or, in mouse mode,
  to the gadget mouse via `mousekbd.move(dx, dy, wheel, pan, buttons)`. **[source]**
  `pointer.py:42-43`, `:207-245`; `daemon.py:658-665`; `mousekbd.py:224`
- Under the Sony identity macOS ignores that gadget mouse. **[measured]** `STATUS.md` test 3 and
  item 9

### Option A: keep the grab, add a uinput mouse on the Deck

- Change: a second sink beside `mousekbd` that writes the same `MouseOutput` to `/dev/uinput`
  (REL_X, REL_Y, REL_WHEEL, REL_HWHEEL, BTN_LEFT/RIGHT/MIDDLE). `pointer.py` stays as is.
  **[inference]**
- Path: uinput → gamescope (libinput) → focused Punktfunk client as an SDL mouse → `MouseMove` →
  host CGEvent. **[inference]** for the gamescope step; client and host steps **[source]** above.
- Needs: root for `/dev/uinput` (the plugin already writes sysfs as root); the client focused and
  capturing; Accessibility on the Mac. **[inference]**
- Good:
  - The controller stays grabbed, so Steam gets no double input. **[inference]**
  - The plugin's tuned pointer feel (`pointer.py`) is kept.
  - The gadget keeps one fixed function set; the mouse function can be dropped. **[inference]**
- Risks:
  - Gamescope or Steam may treat a new pointer differently (cursor shown, focus change on first
    move). **[inference]**, untested
  - Steam overlay open: the mouse goes to Steam, not the stream. Expected behaviour. **[inference]**
  - The mouse travels over the network, not USB. A few ms more; same path as stock Punktfunk.
    **[inference]**
  - A uinput mouse also moves the Deck's own pointer when the client is not focused (Desktop
    Mode). Create it only while a stream runs. **[inference]**

### Option B: no grab, read in parallel

- Change: plugin reads the controller through `hidraw` (read-only, shared) instead of usbfs. Steam
  and the client keep it. The client's `Touchpad` controller mouse drives the Mac pointer; the
  plugin feeds sticks, buttons and triggers to the USB DualSense. **[inference]**
- Several readers on one hidraw node each get every report. **[inference]** (Linux hidraw
  behaviour, not checked here)
- Risks:
  - Steam sees every press: Steam button, ⋯ and Steam chords act in SteamOS too. **[inference]**
  - Three writers of controller settings (Steam, SDL, plugin): lizard mode, IMU, rumble can fight.
    The plugin should send nothing but rumble. **[inference]**
  - The client forwards the pad to the host too. Harmless today (ad-hoc host refuses pads,
    **[source]** section 2), but a signed host would give the game two controllers. **[inference]**
  - Controller mouse must be turned on by hand every session (section 3). **[source]**
  - The plugin's hold-⋯ escape and ⋯ + R1 chord also reach Steam. **[inference]**
  - Trackpads also reach the DualSense touchpad unless the plugin zeroes them. **[inference]**

## 5. Alternatives

### (a) Another controller identity

- Measured only: Sony `054c:0df2` = controller yes, mouse ignored; neutral `1d6b:0104` = mouse
  yes, no controller. **[measured]** `STATUS.md` test 3
- macOS created both HID interfaces under Sony, but the pointer did not move. **[measured]** same
- Identities Punktfunk presents to macOS as pads: Xbox Wireless, Xbox One S, Elite, DualSense,
  DualSense Edge, DualShock 4, Switch Pro. **[source]** `native/input/macos.rs:10-31`. These are
  candidates only: Punktfunk makes them as separate virtual devices, never beside a mouse.
- Untested ideas, no evidence either way:
  - DualShock 4 or Switch Pro ids with the same mouse interface. If macOS ignores the mouse because
    of a known game-controller id, these fail the same way. **[inference]**
  - Plain DualSense `054c:0ce6` instead of the Edge. **[inference]**
  - A second gadget configuration or a separate device. One USB-C port gives one device. **[inference]**

### (b) Mac-side helper

- Idea: plugin stays in "touchpad" mode. It already maps the left pad to the left half and the
  right pad to the right half of the DualSense touchpad. **[source]**
  `deck-plugin/py_modules/sdcd/profiles/dualsense.py:79-87`
- A small Mac app reads the touchpad through the GameController framework
  (`GCDualSenseGamepad` touchpad fingers) and posts CGEvents. **[inference]**
- Permissions: **Accessibility** to post events, as the host needs (section 1). Reading a game
  controller through GameController should need no prompt; Input Monitoring is for keyboards.
  **[inference]**, from Apple docs as I remember them, not checked
- Background: GameController delivers input to the frontmost app unless
  `shouldMonitorBackgroundEvents` is set (macOS 11.3+). **[inference]**, untested
- Good: works with the stock host too; no Deck change; the grant stays while the helper binary
  is unchanged. **[inference]**
- Risks: the game also sees touchpad touches and clicks; a new app to sign, start and grant.
  **[inference]**
- Prior art for reading GameController on macOS: `crates/host/pf-inject/examples/mac_gc_reader.swift`
  (MIT/Apache, Punktfunk). **[source]**

## Recommendation, ranked

1. **Option A: Sony identity + grab + uinput mouse on the Deck.** Keeps what works, no Steam
   double input, keeps the plugin's pointer feel. Depends on the host's CGEvent path, which only
   needs Accessibility.
2. **Option 5b: Mac helper reading the DualSense touchpad.** No Deck change and no Punktfunk
   dependency, but a second Mac app and an unchecked background-input question.
3. **Option B: no grab, client's controller mouse.** Uses Punktfunk's own feature, but Steam sees
   every press, settings fights, and a manual toggle each session.
4. **Option 5a: another identity.** No evidence it helps.

## Smallest hardware test for option A

Each step is a pass/fail. Stop at the first fail.

1. **Host takes mouse input.** Patched host on the Mac, Accessibility granted to this build. Deck
   in Game Mode, stock client over Wi-Fi. A USB or Bluetooth mouse on the Deck (the port is free
   over Wi-Fi). Pass: the Mac pointer moves and clicks. This is also `HANDOFF.md` next step 2.
2. **A uinput mouse reaches the host.** Same setup, no mouse. A ~30-line Python script on the Deck
   (ctypes, raw uinput ioctls; SteamOS may lack `python-evdev`) creates a mouse and moves it in a
   circle for 10 s. Start it while the stream is focused. Pass: the Mac pointer circles; Steam's
   own UI does not react.
3. **With the grab.** Over the cable: `up --grab`, Sony identity, network. Run the same script.
   Pass: `gc_list` shows the DualSense, sticks work in a game, and the pointer circles.

## Could not determine

- Whether gamescope forwards a uinput mouse to the client without side effects (cursor, focus).
- Whether TCC accepts Accessibility for each new ad-hoc build without trouble on macOS 27.
- Why macOS ignores the mouse interface under the Sony id (device-level match or a filter).
- Whether a personal Apple developer team can get `com.apple.developer.hid.virtual.device`.
- GameController background delivery and permissions for the helper (5b): from memory only.

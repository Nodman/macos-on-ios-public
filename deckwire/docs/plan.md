# Steam Deck as a wired Mac display: project plan

Written 28 November 2026. Based on reading the source of Punktfunk 0.48.0, PyroWave (commit a32b05e), Deck as Controller 0.6.8 and deckjoy, plus web research. Nothing here has been run on the owner's hardware; every "should" is a claim to test in Phase 0.

## Where the work stands against this plan

Updated the same day, after the first round of work. `../STATUS.md` has the evidence.

- **Phases 1 and 2 are written ahead of Phase 0**, because the hardware was not available and the code could be built and tested on hosted machines. Phase 0 still decides whether they stand.
- **Phase 1** is a 9-patch series in `mac-host/`. It builds natively on macOS 26, and the bundled host streamed PyroWave to Punktfunk's reference client on a hosted Mac. A ready-built app is a CI artifact.
- **Phase 2** is `deck-plugin/`. The gadget, the network and the controller grab pass 59 tests on a real Linux kernel with a simulated USB controller. A ready-built plugin zip is a CI artifact.
- **Phase 0's test kit** is `phase0/`. Its Mac tools build and run on a hosted Mac. The four tests themselves are not run.
- **Phase 3** is not started, apart from two preparations: the host can advertise the cable address (patch 9), and the plugin writes the Mac's address to `/run/deckwire/link.json` for a future auto-launch.
- **New risks found on the way** are listed as problems 10 and 11 below.

## The short version

Almost everything you described already exists as permissively licensed code. The project is integration plus four hardware unknowns, not invention.

| Piece | Where it comes from | State |
|---|---|---|
| PyroWave encoder on a Mac | Upstream PyroWave repo, `metal/` directory (MIT) | Exists. Native Metal, takes capture frames directly. Untested by anyone I could find outside its author. |
| Virtual display sized to the Deck, capture, audio, transport, pairing | Punktfunk macOS host (MIT / Apache 2.0) | Exists. Declares the client's exact resolution and refresh rate. |
| Deck client with PyroWave decode, HDR, frame pacing | Punktfunk Linux client (same licence) | Exists. |
| Deck USB device mode and DualSense emulation | Deck as Controller (MIT) | Exists, and you have confirmed it works with your Mac. |
| PyroWave wired into the Mac host | Written, `mac-host/` | Punktfunk compiles PyroWave out on macOS. |
| Network over the same USB cable | Written, `deck-plugin/` | Deck as Controller builds a controller-only gadget. |
| Trackpads as a mouse | Written, `deck-plugin/` | Deck as Controller already reads the raw pad data. |
| Lid-closed operation | New | Punktfunk has no handling for it. |
| Connect-and-go automation | New | |

## What about PyroWave on the Mac

This turned out to be the easy part. The PyroWave author's repository now ships a native Metal port with both encoder and decoder, about 3,000 lines of Objective-C++ plus generated Metal shaders, under the MIT licence.

- **Input:** it accepts an NV12 or P010 IOSurface, which is exactly what ScreenCaptureKit hands out. No colour-conversion pass is needed for 4:2:0.
- **Rate control:** one number, the maximum bytes per frame, resolved on the GPU in a single command buffer.
- **Bitstream:** frozen as "v1" on 3 October 2026 and documented, so the Mac encoder and the Deck's Vulkan decoder are meant to interoperate.
- **Speed:** upstream says it is about twice as fast as the Vulkan version running through a translation layer. There are no absolute Apple timings anywhere; this has to be measured on your M5.

Caveats, all from upstream's own notes or the code:

- It is described as an AI-assisted port with minimal support that may be removed. Pin the commit and vendor it.
- There are no Metal tests in the repo. Validation means encoding on the Mac, decoding on the Deck, and comparing quality against a known-good encode.
- The 4:2:0 path will soften coloured text on the desktop. Games are fine. 4:4:4 needs three separate planes and a small conversion pass you would write.
- The stream header always says "full range", so capture must use the full-range pixel format.

Punktfunk knows about this port: its vendoring script deletes the `metal/` directory when importing PyroWave. It has not wired it into the Mac host; `mac-host/` vendors the port at the pinned commit and adds the glue. It may still arrive upstream on its own.

Bitrate at 1280×800, using Punktfunk's default of 1.6 bits per pixel: about 98, 147 and 197 Mbit/s at 60, 90 and 120 Hz. At the host's maximum quality setting (4 bits per pixel) it is about 370 Mbit/s at 90 Hz.

## Recommended approach

Keep a **private fork of Punktfunk**, pinned to one version, and a **private fork of Deck as Controller** for the Deck side. In this repository the Punktfunk fork is carried as a patch series against the pinned commit, not as a copy of its source. This is not a contribution upstream; both licences allow private and later public forks as long as the copyright notices stay.

Why a fork instead of a new app: the Mac host is about 9,500 lines of platform code sitting on a very large core, and the only thing missing is one encoder backend that plugs into an existing interface. Writing capture, virtual display, audio, pacing, HDR and a Deck client again would cost months and produce something worse than what you already use.

The cost of a fork: Punktfunk is large, fast-moving and by its own README largely AI-written, with design documents that are referenced in comments but not in the repo. Pin a version and do not chase upstream. Keep your own pieces (encoder wrapper, link manager, Deck plugin) in separate modules so they survive if you later extract a slim standalone app.

**All input goes over the USB gadget, not the network.** This is a consequence of forking: Punktfunk's virtual gamepads on a Mac host need a restricted Apple entitlement that a self-signed build does not get. A USB gadget is real hardware to macOS, so it needs no entitlement, no Accessibility permission and no Mac-side input code.

Do not copy code from deckjoy. It has no licence file, so it is all rights reserved. Its ideas (a combined gamepad, keyboard and mouse gadget) are free to reimplement.

## Phase 0: four truth tests (a weekend, scripts only)

These decide whether the plan holds. Tests 1, 2 and 4 need no product code; test 3 uses the plugin's `deckwire-gadget` command.

| Test | How | If it fails |
|---|---|---|
| **Virtual display at 90 Hz** | Run stock Punktfunk Mac host to the Deck over any network with HEVC. Read the client's frame-rate overlay with WoW running. | Capture the built-in 120 Hz panel instead, or use an HDMI dummy plug. The maintainer of BetterDisplay said in November 2025 that virtual screens above 60 Hz "might not work properly". Punktfunk's own test script exercises 120 Hz, so there is evidence both ways. |
| **Lid closed** | Same session, `sudo pmset -a disablesleep 1`, close the lid, watch frame rate and temperature for 15 minutes. | An HDMI dummy plug makes it Apple's supported closed-lid mode (power, external display, keyboard and mouse). Apple's requirement is a real display; nothing I found says a virtual one counts. |
| **Network and controller on one gadget** | Bring up the combined gadget with `deckwire-gadget up` (NCM network next to the DualSense, SuperSpeed requested). Check that the Mac still sees a DualSense, that a network service appears, what speed System Information reports, and throughput in both directions with `nettest.py`. | If macOS rejects the combination, use a neutral device identity and a different controller profile. If the link stays at USB 2.0 speed, see "Link speed" below. |
| **PyroWave Metal round trip** | Build upstream `metal/` on the Mac with a small harness, encode test frames to a file, decode on the Deck with upstream's tool, compare quality, time the encode at 1280×800. | Fall back to running the Vulkan encoder through a translation layer, at roughly half the speed. |

## Phase 1: PyroWave from the Mac (about 1–2 weeks)

- Pin Punktfunk at 0.48.0 and get a clean build of the Mac host. The Deck keeps the stock client at the matching version.
- Add a macOS PyroWave encoder backend wrapping the upstream Metal encoder through its C header. It implements Punktfunk's existing `Encoder` interface (`submit`, `poll`, `flush`, bitrate changes).
- Remove the platform gates that hide PyroWave on macOS and advertise the codec to clients.
- The Deck client needs no change; it already decodes PyroWave.

**Done when:** WoW runs at 1280×800 and 90 Hz with PyroWave selected, over Wi-Fi or Ethernet first, then over the USB link with the address typed by hand. Record the overlay numbers.

## Phase 2: one cable (about 1–2 weeks)

- Fork Deck as Controller. Generalise its gadget builder from one function to three: NCM network, DualSense, and a combined mouse-and-keyboard interface.
- Build all functions once at connect time. Changing functions later re-enumerates the device and drops the network.
- Run a small DHCP server on the Deck's USB interface so the Mac gets an address with no configuration.
- Trackpad-as-mouse, first version: right pad moves the pointer, pad click is left button, left pad scrolls. A button combination toggles the pads between "DualSense touchpad" and "mouse".
- Use the DualSense Edge profile so the Deck's back paddles map to something.

**Done when:** one cable carries video, controller and mouse at the same time.

## Phase 3: plug and play (about 1–2 weeks)

- **Mac:** make the host advertise on the USB interface (today its discovery only names the main network address), start a session when the Deck's gadget appears, default the virtual display to primary, and apply whichever lid-closed method Phase 0 proved.
- **Deck:** the plugin already polls for a connected host, brings up the network and takes the controller on connect, and gives it back on unplug. Still to build: launching the stream client full screen on connect, and a way to enter and leave a stream without the touchscreen.
- **One-time setup:** install the Mac app and grant Screen Recording and System Audio; install the Deck plugin, switch the port to device mode (one reboot), pair once.

**Done when:** plugging the cable produces a picture with nothing typed on either machine.

## Phase 4: iterations, in the order I would do them

1. **Trackpad feel:** acceleration, momentum, tap versus click, haptic ticks.
2. **Supersampling:** a HiDPI virtual display (2560×1600 backing) with ScreenCaptureKit scaling to 1280×800 before the encoder. The scaling is free; Punktfunk currently forces HiDPI off.
3. **120 Hz and other handhelds:** the pipeline follows whatever mode the client reports. The Deck OLED 120 Hz unlock is a 2023 community script that reportedly reaches 120 Hz on BOE panels and about 96 Hz on Samsung ones; I found no confirmation on current SteamOS.
4. **4:4:4** for sharp desktop text.
5. **Frame pacing:** the Deck panel has no variable refresh, and the Mac's display clock and the Deck's drift apart. Feeding the Deck's refresh timing back to the Mac removes the periodic stutter and about half a frame of wait.
6. **Audio as a USB sound card** on the same gadget, replacing in-band audio. Optional; Punktfunk's audio already works.
7. **HDR** on the OLED.
8. **Input hot path in Rust or C** if the Python daemon's timing is ever felt.

## Phase 5: release decision

Decide then whether to publish the fork or extract a slim wired-only app. A public release needs a paid Apple developer account for signing and notarisation, licence notices for Punktfunk, PyroWave and Deck as Controller, and device-mode support for more Deck firmware versions.

## Problems, ranked

1. **Link speed in device mode.** Deck as Controller sets the gadget to USB 2.0 speed, and nobody has reported the Deck's port running at USB 3 speed as a device. deckwire asks for the fastest speed and reports what the link actually trained at. USB 2.0 networking realistically carries around 200–300 Mbit/s (my estimate). That covers default-quality PyroWave at 90 Hz with no headroom, and rules out maximum quality, 120 Hz and 4:4:4. One measurement on other hardware also showed the host-to-device direction, which is the direction video travels, running three times slower than the reverse.
2. **Virtual display above 60 Hz.** Conflicting evidence, cheap to test, has fallbacks.
3. **Lid closed.** Probably needs either a `sudo` power setting or a dummy plug. The dummy plug weakens "one cable", though it stays in the Mac permanently.
4. **macOS accepting a DualSense that also has a network interface.** Untested by anyone. A real DualSense is itself a multi-interface device, which is encouraging.
5. **The Metal encoder's maturity.** New, lightly supported, no tests. Mitigated by pinning and by the round-trip check.
6. **GPU contention.** WoW at full load and the encoder share one GPU, and Metal gives no way to prioritise the encoder. Cap WoW at the stream's frame rate.
7. **Device mode on the Deck is unsupported by Valve.** The automatic switch is mapped for one OLED firmware version only. While it is on, docks, hubs and USB drives may not work, and the Deck charges at roughly 15 W from the Mac. Firmware or SteamOS updates can break it.
8. **Controller ownership.** While streaming, the plugin takes the controller away from Steam entirely, so Steam's own overlay navigation is touch-only, and neither the Punktfunk panel nor the client's leave chord can be reached with buttons. Holding ⋯ for two seconds gives the controls back and keeps the cable up; an option delays taking the controller until a panel switch is used.
9. **Private macOS API.** The virtual display uses an undocumented interface. Punktfunk's code notes a WindowServer crash when declaring more than one display mode.
10. **Mouse and keyboard under the DualSense's identity.** Found in the real-kernel tests: Linux's DualSense driver claims every interface of a device with Sony's IDs, fails on the mouse/keyboard interface and leaves it unbound. macOS may or may not do the same. If it does, the choice is between the neutral identity (mouse and keyboard work, but the Mac may no longer treat the pad as a DualSense) and sending the mouse another way. Test 3 answers it.
11. **Living beside the stock Punktfunk host.** The patched app shares the stock app's bundle id, ports and config folder, and an ad-hoc signed build loses its macOS permissions on every rebuild. Workable for a pet project; a public release needs its own identity and signing.

## Two things worth knowing

- **Deck as Controller's README lists "Deck screen as secondary screen" as a requested feature under research.** Its author may be heading the same way.
- **A correction to my previous message:** I said Punktfunk's Mac host has no documented gamepad support. The source shows it does, for DualSense, Xbox and Switch Pro pads, in the official signed build. It is only a self-built fork that loses it.

## Sources

- [PyroWave Metal port](https://github.com/Themaister/pyrowave/tree/master/metal)
- [PyroWave bitstream and README](https://github.com/Themaister/pyrowave)
- [Punktfunk source (GitHub copy)](https://github.com/punktfunk/punktfunk)
- [Punktfunk support matrix](https://docs.punktfunk.unom.io/docs/support-matrix)
- [Deck as Controller](https://github.com/jmedina21/deck-as-controller)
- [deckjoy](https://github.com/Lucaber/deckjoy)
- [BetterDisplay maintainer on 120 Hz virtual screens](https://github.com/waydabber/BetterDisplay/discussions/3625)
- [Apple: closed-lid requirements](https://support.apple.com/en-us/102501)
- [Apple: allowing accessories to connect](https://support.apple.com/en-us/102282)
- [Steam Deck OLED 120 Hz unlock coverage](https://www.notebookcheck.net/Third-party-mod-enables-120-Hz-refresh-on-the-new-Steam-Deck-OLED.775472.0.html)

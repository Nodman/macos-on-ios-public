# Verification ledger

Levels, weakest first:

- **written**: code exists.
- **unit-tested**: pure logic tested off-device.
- **type-checked**: compiles or type-checks for the target, not run.
- **CI-run**: built and run on a hosted machine that is not the owner's hardware: a GitHub macOS 26
  runner (an M1 virtual machine with a paravirtual GPU) or a Linux virtual machine with a real kernel
  and a simulated USB controller (`dummy_hcd`).
- **device-verified**: run on the real Mac and the real Steam Deck.

The test Mac is an M4 Pro MacBook Pro (16 GPU cores) on macOS 27.2; earlier documents say M5. CI ran on
macOS 26, so macOS 27 behaviour is known only from the runs recorded below.

No component below is device-verified yet. The first hardware results are in the Phase 0 table: the
Mac half of test 4 and the display baseline. Nothing has run on the Steam Deck.
Timings from the hosted runners say nothing about the real Mac.

| Component | Level | Notes |
|---|---|---|
| Phase 0 test kit | CI-run | Every macOS tool builds without warnings on macOS 26, with full Xcode and with the Command Line Tools alone, and runs on the hosted Mac; the Deck scripts run against a live gadget in the Linux VM. A read-through found 16 defects and the first real runs found 10 more (wrong measurements, false passes and fails, a restore that could be cut short), all fixed. The lid, the gadget on macOS, a battery and a real GPU cannot be tested there. |
| Deck plugin: composite gadget | CI-run (Linux 7.2, `dummy_hcd`) | Builds, enumerates and tears down for every function set, both identities and three speeds; Linux's `hid-playstation` accepts the DualSense; HID back-pressure and host-absent behaviour checked. Two reviews and the first kernel runs found defects (among them: feature reports never preloaded, the LED reader dying, `down` hanging, a stuck key), all fixed except one documented gap: `up --grab` killed with SIGKILL cannot clean up, and `down` recovers it. The Deck's own USB controller, USB 3 speed in device mode and macOS acceptance not run. |
| Deck plugin: trackpad mouse and controller grab | CI-run (stand-in controller) | Grab, hand-back, hold-⋯ and report flow checked with a simulated Deck controller. Feel not tried. **Open risk:** under the Sony identity Linux leaves the mouse/keyboard interface unbound; what macOS does is unknown. |
| Deck plugin: USB network bring-up | CI-run (Linux hosts) | `dhcpcd` and `systemd-networkd` lease 10.77.90.2 with no router and no DNS; renewal, re-plug, ping and `nettest.py` work across the link. macOS DHCP and SteamOS's own NetworkManager configuration not run. |
| Deck plugin: panel and Decky backend | type-checked | Type check and build pass in CI. The Decky entry point (`main.py`) has no tests. Not loaded in Decky. |
| Deck plugin: packaging | CI-built | `deckwire.zip` is a workflow artifact. Not installed on a Deck; Decky's menu names are from its documentation. |
| Mac host: PyroWave Metal encoder backend | CI-run | 9-patch series in `mac-host/`. Compiles, links, passes tests, lint and Punktfunk's own gates natively. Encodes on the hosted Mac only with a CI-only relaxation of the GPU-family check (the shipped build refuses that GPU cleanly); upstream's Metal decoder reads the output back at 35.7 dB or better. Not run on an Apple-family GPU. |
| Mac host: whole streaming path | CI-run (loopback) | The bundled host, on the hosted Mac, created a 1280×800 virtual display, captured it, encoded PyroWave and streamed to Punktfunk's reference client on the same machine: 818 frames, 0 mismatched, 600 decoded. At 60 Hz, with permissions the runner image pre-grants. Not run at 90 Hz, under a game, or to the Deck. |
| Mac host: app bundle | CI-built | Ad-hoc signed, not notarised, downloadable as a workflow artifact. Never opened on a real Mac: coexistence with the stock host and the permission prompts are untested. |
| Mac host: cable address in the mDNS advert (patch 9) | unit-tested | With the Deck's Wi-Fi on, the stock client may still dial the Wi-Fi address. |
| Bitstream compatibility, Mac encoder to Deck decoder | CI-run (software Vulkan) | Streams encoded by the Metal encoder decode with upstream's Vulkan decoder on Mesa 26.3's software driver, at the same quality as upstream's own Vulkan encode to within 0.01 dB, at five bitrates. Patched and unpatched encoders code identical blocks, so the byte-budget guard never fires. Not run on the Deck's GPU driver. |
| Negotiation with the Deck's stock client | source-analysed | PyroWave is already in the pinned protocol and the stock Linux client prefers it. True only while the Deck's client matches host version 0.48.0; the Flatpak updates itself unless masked. |
| Lid-closed handling, auto-launch on plug-in (Phase 3) | not started | Waits for the Phase 0 results. |

## Phase 0 results (fill in from the real hardware)

| Test | Result | Date | Notes |
|---|---|---|---|
| 1. Virtual display at 90 Hz | baseline only (step 1) | 2026-11-29 | Built-in panel alone, 3024×1964: 120.00 Hz display link, 0 late. ScreenCaptureKit delivered 111.4 complete frames/s at full resolution (92 of 1188 late). So capturing the built-in panel above 90 fps (fallback 1b) is plausible. The virtual display with a stream running is not measured. |
| 2. Lid closed | not run | | |
| 3. Network + controller on one gadget, link speed | not run | | |
| 4. PyroWave Metal round trip and timing | Mac half passes; Deck half not run | 2026-11-29 | Owner's Mac (reported by the local run as an M4 Pro). No frame over budget in any run; structure check OK at 150 Mbit/s. **With WoW running** (the deciding run), paced at 90 fps, 150 Mbit/s: total median 1.20 ms, p99 2.07 ms (limit 5 ms), max 3.1 ms, GPU median 0.55 ms; worst frame at any bitrate 5.6 ms. **GPU otherwise idle** (three runs): paced total median about 2.0 ms, p99 5.96 to 6.15 ms, GPU median about 1.05 ms; back to back 0.45 ms total, 0.25 ms GPU. The encoder is slower on an idle GPU than on a busy one, so the idle figure is recorded for information and no longer decides the test. Self-decode PSNR equals the hosted Mac's to two decimals at every bitrate. At 300 and 400 Mbit/s one block per frame is larger than a 1400-byte packet; Punktfunk's framing carries such a block as a fragment chain, so this is expected, not a fault. Decoding these streams on the Deck is still to do. |

## Where the CI evidence lives

| Workflow | What it checks | First fully green run |
|---|---|---|
| `deckwire mac tools` | Phase 0 Mac tools, Metal bench, cross-decode on Linux | [46172020532](https://github.com/Nodman/macos-on-ios-public/actions/runs/46172020532) |
| `deckwire mac-host` | Patch series, native build, smoke test, app bundle, loopback session | [46173271862](https://github.com/Nodman/macos-on-ios-public/actions/runs/46173271862) |
| `deckwire gadget` | Plugin unit tests on Python 3.11 to 3.14, panel build and zip, 59 real-kernel tests | [46176594321](https://github.com/Nodman/macos-on-ios-public/actions/runs/46176594321) |

The real-kernel suite is not yet reliably green: `test_replug_gets_the_same_lease` failed once, in run
46177164175, on a commit that changed only a README. Not investigated.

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

The bitstream and Mac host rows are device-verified, each only as far as its note says. The hardware results are in the Phase 0 table. On the Steam
Deck the stock Punktfunk client, the test 3 gadget and upstream's PyroWave decoder have run.
Timings from the hosted runners say nothing about the real Mac.

| Component | Level | Notes |
|---|---|---|
| Phase 0 test kit | CI-run | Every macOS tool builds without warnings on macOS 26, with full Xcode and with the Command Line Tools alone, and runs on the hosted Mac; the Deck scripts run against a live gadget in the Linux VM. A read-through found 16 defects and the first real runs found 10 more (wrong measurements, false passes and fails, a restore that could be cut short), all fixed. The lid, the gadget on macOS, a battery and a real GPU cannot be tested there. |
| Deck plugin: composite gadget | CI-run (Linux 7.2, `dummy_hcd`) | Builds, enumerates and tears down for every function set, both identities and three speeds; Linux's `hid-playstation` accepts the DualSense; HID back-pressure and host-absent behaviour checked. Two reviews and the first kernel runs found defects (among them: feature reports never preloaded, the LED reader dying, `down` hanging, a stuck key), all fixed except one documented gap: `up --grab` killed with SIGKILL cannot clean up, and `down` recovers it. The Deck's own USB controller, USB 3 speed in device mode and macOS acceptance not run. |
| Deck plugin: trackpad mouse and controller grab | CI-run (stand-in controller) | Grab, hand-back, hold-⋯ and report flow checked with a simulated Deck controller. Feel not tried. **Open risk:** under the Sony identity Linux leaves the mouse/keyboard interface unbound; what macOS does is unknown. |
| Deck plugin: USB network bring-up | CI-run (Linux hosts) | `dhcpcd` and `systemd-networkd` lease 10.77.90.2 with no router and no DNS; renewal, re-plug, ping and `nettest.py` work across the link. macOS DHCP and SteamOS's own NetworkManager configuration not run. |
| Deck plugin: panel and Decky backend | type-checked | Type check and build pass in CI. The Decky entry point (`main.py`) has no tests. Not loaded in Decky. |
| Deck plugin: packaging | CI-built | `deckwire.zip` is a workflow artifact. Not installed on a Deck; Decky's menu names are from its documentation. |
| Mac host: PyroWave Metal encoder backend | device-verified (runs, 2026-12-01) | 9-patch series in `mac-host/`. Compiles, links, passes tests, lint and Punktfunk's own gates natively. Encodes on the hosted Mac only with a CI-only relaxation of the GPU-family check (the shipped build refuses that GPU cleanly); upstream's Metal decoder reads the output back at 35.7 dB or better. On the owner's M4 Pro it encodes a live session at about 1 ms GPU time per frame (see "Patched host, first live stream"). |
| Mac host: whole streaming path | device-verified over the cable (2026-12-01) | The bundled host, on the hosted Mac, created a 1280×800 virtual display, captured it, encoded PyroWave and streamed to Punktfunk's reference client on the same machine: 818 frames, 0 mismatched, 600 decoded. At 60 Hz, with permissions the runner image pre-grants. On the real Mac it streams 1280×800@90 PyroWave to the Deck's stock client over Wi-Fi. Over the cable with WoW: 85 fps received and presented, 184 Mbit/s, no loss (see "The stream over the cable"). |
| Mac host: app bundle | device-verified (opens, 2026-12-01) | Ad-hoc signed, not notarised, downloadable as a workflow artifact. Opens on macOS 27.2 after the quarantine flag is cleared; grants work. Coexistence with the stock host is fragile: product item 12. |
| Mac host: cable address in the mDNS advert (patch 9) | unit-tested | With the Deck's Wi-Fi on, the stock client may still dial the Wi-Fi address. |
| Bitstream compatibility, Mac encoder to Deck decoder | device-verified (file decode, 2026-12-01) | Streams encoded by the Metal encoder decode with upstream's Vulkan decoder on Mesa 26.3's software driver, at the same quality as upstream's own Vulkan encode to within 0.01 dB, at five bitrates. Patched and unpatched encoders code identical blocks, so the byte-budget guard never fires. On the Deck's GPU (RADV) the owner's Mac streams decode at the reference quality at all five bitrates: Phase 0 test 4. Not yet as a live stream through the Punktfunk client. |
| Negotiation with the Deck's stock client | device-verified (2026-12-01) | PyroWave is already in the pinned protocol and the stock Linux client prefers it. True only while the Deck's client matches host version 0.48.0; the Flatpak updates itself unless masked. |
| Lid-closed handling, auto-launch on plug-in (Phase 3) | not started | Waits for the Phase 0 results. |

## Phase 0 results (fill in from the real hardware)

| Test | Result | Date | Notes |
|---|---|---|---|
| 1. Virtual display at 90 Hz | PARTIAL at 90 Hz (display passes; capture and received just under the limit); 120 Hz not requestable (owner: the Deck panel is not overclocked to 120) | 2026-11-30 | Stock Punktfunk over Wi-Fi, HEVC 10-bit HDR, WoW on the virtual display, macOS 27.2. **Virtual display, 1280×800:** nominal 90 Hz, NSScreen max 90, CADisplayLink 90.00 Hz with link rate 90.00 and 0 late, CVDisplayLink 90.00 Hz. So a virtual display really runs at 90 Hz on macOS 27. **Probe capture:** 75.4 complete frames/s (limit 88); 804 complete and 94 idle frames, median interval 11.1 ms, 156 double intervals. Not known whether the probe's own window or the capture path lost them; what WoW was drawing during the run is not recorded. **Deck overlay (one photo, game world):** `1280×800@90`, received 87 fps, decoded 87, presented 82, lost 0.0%, skipped 5.7%, host 6.8 ms, decode 2.2 ms, 2.3 Mb/s. **Deck overlay (53 s video, 13 readings 4 s apart, read from 480×360 frames):** received 82 to 91, median 86, with one reading of 6 at 0.0 Mb/s (cause unknown); lost 0.0% throughout. So received sits just under the 88 limit, not near 60. Presented was far lower than in the photo: 37, 37, 5, 5 in the first 16 s, then 53 to 72; skipped 20% to 64%, qdrop 16 to 58. The Deck client is discarding received frames before display; cause not investigated. The probe's NOTE (callbacks slower than the link rate) appeared for the built-in panel only: 90 callbacks/s on a 120 Hz link while the virtual display was main. **Baseline, 2026-11-29:** built-in panel alone, 3024×1964: 120.00 Hz display link, 0 late; ScreenCaptureKit 111.4 complete frames/s (92 of 1188 late). |
| 2. Lid closed | PASS, with two short freezes not attributed | 2026-11-30 | `disablesleep` variant, no external display or dummy plug, stock Punktfunk over Wi-Fi at 1280×800@90, WoW in the game world. Lid closed 22:49:10 to 23:05:53 (16.7 min), on AC. 0 Sleep or DarkWake lines in the window. Punktfunk virtual display online in all 100 lid-closed samples. Thermal pressure 0 (nominal) in every sample and in all 117 `powermetrics` readings. Battery 48% to 55%. Deck overlay, lid still closed (owner's note): received 86, decoded 86, presented 85, lost 0, picture kept updating. Lid-open received earlier the same evening: 82 to 91, median 86, so within 3 fps. Owner saw 2 freezes and believes one also happened with the lid open; they suspect the Wi-Fi link. Not measured. `SleepDisabled` restored to 0, running and on disk. The beep was not heard. Evidence: `~/deckwire-phase0/test2/20261130-224813-disablesleep/`. |
| 3. Network + controller on one gadget, link speed | link, network and throughput pass; **controller and USB mouse do not work under one identity**; power not run | 2026-12-01 | Sony identity (`054c:0df2`), USB 3 cable verified at 10 Gbit/s with an SSD. Link speed read from the Mac's `UsbLinkSpeed`. **Row 1 `ctrl-high`:** 480 Mbit/s, DualSense in the GameController framework. **Row 2 `ctrl-ss`:** 5 Gbit/s, DualSense seen; first attempt hung until a replug (product item 3). **Row 3 `ctrl-ssp`:** 10 Gbit/s, DualSense seen. So the Deck's port trains at SuperSpeed+ in device mode. **Row 5 `ncm-best`** (network + DualSense at 10 Gbit/s): DualSense still seen; Mac got 10.77.90.2 from 10.77.90.1 only after `usb0` was put in the firewall's trusted zone (product item 2); ping 10/10, 1.05 ms. `nettest.py`: TCP Mac→Deck 2021 Mbit/s, Deck→Mac 5704; UDP clean (0.000% loss) at 150, 300, 500 and 1000 Mbit/s in both directions, smooth and frames patterns, jitter under 0.03 ms; no end near 100% CPU in the Mac→Deck UDP rows. Limit for a pass was 300. **Row 6 `all-best`** (network + DualSense + mouse/keyboard at 10 Gbit/s, Sony identity): macOS created both HID interfaces (gamepad; mouse, pointer and keyboard), the DualSense is still recognised, the Mac got 10.77.90.2, ping 10/10. So macOS does not lose the mouse/keyboard interface under the Sony identity as Linux does; the neutral identity (row 7) is not needed. `gc_list` does not list the gadget under mice; whether the pointer moves is the grab check. **Grab, Sony identity** (`--grab --pad-mode mouse`): sticks and buttons work on the Mac; the trackpad does not move the pointer although macOS lists the mouse interface and the Deck was in mouse mode with a lease. ⋯ + R1 and hold-⋯ behaved as designed. **Grab, neutral identity** (`1d6b:0104`): the trackpad moves the pointer and `gc_list` lists the gadget under mice, but macOS shows no game controller. So macOS takes the whole `054c:0df2` device as a controller and ignores its mouse, and does not treat the same descriptors as a controller under another id. Row 7 is answered: neutral fixes the mouse and loses the controller. Row 4 (USB 2 throughput) skipped for now. The Mac's `en12` shows address `02:00:00:00:00:00` in `ifconfig` while the port's hardware address is the gadget's `host_mac`; cause unknown, no effect seen. Evidence: `~/deckwire-phase0/test3/` on the Mac and on the Deck. |
| 4. PyroWave Metal round trip and timing | **PASS** (Mac half 2026-11-29, Deck half 2026-12-01) | 2026-12-01 | Owner's Mac (reported by the local run as an M4 Pro). No frame over budget in any run; structure check OK at 150 Mbit/s. **With WoW running** (the deciding run), paced at 90 fps, 150 Mbit/s: total median 1.20 ms, p99 2.07 ms (limit 5 ms), max 3.1 ms, GPU median 0.55 ms; worst frame at any bitrate 5.6 ms. **GPU otherwise idle** (three runs): paced total median about 2.0 ms, p99 5.96 to 6.15 ms, GPU median about 1.05 ms; back to back 0.45 ms total, 0.25 ms GPU. The encoder is slower on an idle GPU than on a busy one, so the idle figure is recorded for information and no longer decides the test. Self-decode PSNR equals the hosted Mac's to two decimals at every bitrate. At 300 and 400 Mbit/s one block per frame is larger than a 1400-byte packet; Punktfunk's framing carries such a block as a fragment chain, so this is expected, not a fault. **Deck half, 2026-12-01:** the Mac's streams (checksums equal on both machines; the idle and WoW sets are byte-identical) decoded with upstream `pyrowave-decode` at the pinned commit on the Deck's GPU: `AMD Custom GPU 0932 (RADV VANGOGH)`, SteamOS 3.9.5, kernel 7.2.7-valve2. All five bitrates: decode ok, 90 of 90 frames, structure check OK, weighted PSNR equal to the Vulkan reference encoded on the Deck (difference under 0.01 dB; worst frame also): 29.00, 32.31, 34.23, 38.34, 42.40 dB at 100, 150, 200, 300, 400 Mbit/s. Decoder GPU time per frame: iDWT 0.22 ms and dequant 0.25 ms at every bitrate. Frame 45 at 150 Mbit/s looked at beside the source: text, colours, line patterns and chroma right, no misplaced blocks. The decoder was shown to use RADV, not the software driver also present: with only RADV loaded the output is byte-identical to the default run (0.2 s); with only llvmpipe it differs and takes 5.4 s. **Limits:** the Mesa is the build container's (Ubuntu 24.04, Mesa 25.2.8), not SteamOS's own or the Punktfunk Flatpak's; a file decode, not a live stream. Evidence: `~/deckwire-test4/` on the Deck, `~/deckwire-phase0/test4/deck/` on the Mac. |

Built overnight on 2026-12-01, after the hardware run, by sub-agents with an independent review (9
findings, all fixed): items 1, 2, 3 and 5 above, and a fix for a lease race. Level: unit-tested and
CI-run on a real Linux kernel (run 46536784322: unit tests 274 passed on Python 3.11 to 3.14; real-kernel
suite 61 passed, 1 failed on a log-text check unrelated to the change; with that check loosened, run
46538500130 is fully green: 62 passed). None of it has run on a Deck.
`docs/research-notes/input_split.md` answers item 9 from the Punktfunk source: recommended is a uinput
mouse on the Deck fed by the plugin, with the Sony identity and the grab kept.

Checked on 2026-12-01 (owner, stock host 0.48.0 on macOS 27.2): the web console's Encoder list offers
PyroWave (and NVENC and VA-API, which a Mac cannot run). With PyroWave selected, the Deck's overlay still
says HEVC. So the stock Mac host does not stream PyroWave, as the source says; the patched host is needed.

**Patched host, first live stream, 2026-12-01** (README section C; Wi-Fi, CI build d958863 on macOS 27.2,
stock client on the Deck). Level: device-verified that it streams; rate and picture quality not judged.
- Host log: `video codec negotiated codec=PyroWave`, `host_codecs=0x0b` (stock: `0x03`), mode 1280×800@90,
  8-bit, 4:2:0, full range, BT.709. Deck overlay: `1280x800@90 PyroWave 8-bit`, `4:4:4 -> 4:2:0`.
- Encoder on the M4 Pro, 152 two-second reports: GPU compute 0.83 to 1.32 ms per frame, median 0.98.
  Encode step p50 about 2.3 ms; p99 median 4.7 ms, worst 21.8 ms (one report).
- The app built on macOS 26 opens and runs on macOS 27.2; Screen Recording and Accessibility granted.
- Wi-Fi: 184 Mbit/s requested, loss up to 11% in a window, adaptive bitrate settled at 46 to 86 Mbit/s.
  Mac send drops 0.
- Deck overlay (owner): received 23 to 75 fps, floating; host 8.1 ms, decode 2.6 ms, display 0.6 ms,
  lost 0, skipped 4.2%, rtt 12 ms. The screen was mostly still (host: median 1 new frame/s, 27 repeats/s,
  WoW not running), so these fps say nothing about a game.
- Virtual DualSense refused (no entitlement), as expected. Input injector ready (`CgEvent`); the web
  console says keyboard and mouse work. Not tried: pointer from the Deck, colours not yet reported.
- The login agent restarted the **stock** host once after a permission prompt, because Start at Login
  was still on (product item 12).

**The stream over the cable, 2026-12-01** (README section D; first proof of the whole idea). Gadget
`up --functions ncm` at 10 Gbit/s, Mac 10.77.90.2, patched host d958863, stock client added by address,
WoW in the game world on the virtual display. Level: device-verified for a 6-minute session.
- Path: host log `handshake complete — streaming peer=10.77.90.1`.
- Deck overlay (photo): `1280×800@90 · PyroWave 8-bit · 4:4:4→4:2:0`, received 85 fps, decoded 86,
  presented 85, 156.1 Mb/s, target 184 (auto); host 9.9 ms (min 5.4, max 18.3), decode 1.9 ms,
  display 4.5 ms; lost 0.0%, skipped 0.0%, rtt 2.8 ms; audio buffer 23 ms, a/v +35 ms.
- Host log: in the game world 77 to 86 new frames/s, typical 82 to 85. Bitrate held at 184 Mbit/s the whole
  session, no backoff; egress 172 Mbit/s; loss 0.00% in every one-minute report; Mac send drops 0.
  The same evening over Wi-Fi: loss up to 11%, bitrate 46 to 86 Mbit/s.
- Encoder with WoW running: GPU compute median 0.98 ms (max 1.88). Wait for the bitstream: p50 median
  2.0 ms, p99 median 5.4 ms, worst 19.6 ms. The spikes are not explained.
- Owner: picture and frame rate clearly more stable than Wi-Fi HEVC; picture quality not clearly better.
- No sound on the Deck: the host captured and sent audio (peak about -14 dB, 6000 packets per 30 s); the
  client's stream was playing into the Deck's speaker sink, which was muted at 0% volume. Not a fault.
- After an unplug and replug the same `up` gave the lease again with 0 reconnects, nothing retyped.
- **Not proven in this run** (proven later, see below): the firewall code. `usb0` was still in the trusted zone from the manual command
  (`"opened": false`); needs a Deck restart. Controller input was not part of this run.
- **Pointer from the Deck works** (owner, same session): input from the stock client moves the Mac's
  pointer through the patched host's injector. So mouse and keyboard can go over the stream; which
  Deck control drove it (touchscreen or trackpad) is not recorded.
- **Quality ceiling:** 184 Mbit/s is the stock client's maximum for an 8-bit 4:2:0 session (2.0 bits per
  pixel, `BPP_MAX`; its settings show 344 Mbit/s, the same 2.0 for the 4:4:4 HDR it asks for). Patch 10
  (0df45d3, device-verified, see below) lets `PUNKTFUNK_PYROWAVE_BPP` in `host.env` go to 4.0. The link
  carried 1000 Mbit/s in test 3. The patched host refuses 4:4:4, 10-bit and HDR for PyroWave (patch 6).

**Quality override in Game Mode, 2026-12-01** (round 1: patches 10 and 11 in a local build). Host is
`~/Applications/deckwire-next`, built on this Mac from the series at 45cf69c and ad-hoc signed, because
CI `deckwire mac-host` was cancelled three times with no steps (GitHub: no hosted macOS arm64 runner).
So patches 10 and 11 have no CI run yet. Client is the stock Flatpak, started from Steam in Game Mode.

- **Patch 10 works: device-verified.** Log: "PyroWave quality from PUNKTFUNK_PYROWAVE_BPP, not the
  client's pyrowave_bpp=4.0 client_bpp=Some(2.0)", `resolved_kbps=368640`. Sent: 345 Mbit/s.
- `peer=10.77.90.1`, 84 to 85 new fps, loss 0.00%, `send_dropped_total=0`. Format still 8-bit 4:2:0 BT.709.
- Encoder GPU 1.28 ms per frame. Wait p99 about 6 ms, worst seen 7.3 ms in the lines read.
- **Firewall code proven** after a Deck restart: "usb0 moved to the trusted zone (was no zone)",
  `"opened": true`, DHCP lease given, no manual command.
- **Gadget as a system service works:** `sudo systemd-run --unit=deckwire-gadget ... up --functions ncm`
  kept the link through the switch from Desktop to Game Mode (item 14).
- **Sound works in Game Mode** (owner). The silence before was the muted speaker in Desktop Mode.
- **Controller does not work, as expected.** Over the stream the Deck sends it (`controller uplink`,
  no loss) but the host cannot make the virtual pad: "needs the HID virtual device entitlement". Over
  USB the gadget ran with `ncm` only. Sticks and buttons over USB with trackpads left to Steam: not built.
- **Shared controller mode works: device-verified** (6fc3fdb, later the same evening). `up --functions
  ncm,dualsense --shared` as a systemd unit in Game Mode: "controller shared with Steam", 250 reports/s,
  macOS lists "DualSense Edge Wireless Controller" (DualSense profile), owner played WoW with sticks
  and buttons, client's "Forward controllers" off. Not checked one by one: trackpad pointer, STEAM and
  QAM, rumble, motion. Found there: items 15 and 16.
- **Patch 13 (capture interval) works: device-verified.** Host `~/Applications/deckwire-13` (13 patches,
  local build, ad-hoc). Cable session, HDR 10-bit 4:2:0: `new_fps` 89 to 90 with `repeat_fps` 0 for 28 s
  in a row, 181 encodes per 2 s. Before: 84 to 85. Loss 0.00%. Wait p99 1.1 to 1.7 ms, GPU 0.33 ms.
  The first 35 s of that session were lower (6 to 70); the owner was not yet in the game world then (not confirmed).
- **Patch 12 (4:4:4 SDR) works: device-verified.** Same host and cable, client HDR off, Full chroma on.
  Log: encoder open `bit_depth=8 chroma="4:4:4" colour="BT.709"`, `resolved_kbps=599040`, sent up to
  594 Mbit/s, loss 0.00% over two full minutes, no warnings. Owner: "this looks the best so far".
  - `new_fps` 87 to 90 for long runs, with stretches at 75 to 84 and two short dips; cause of the
    stretches not known (game load or the host).
  - **Cost on the Mac:** the BGRA to Y'CbCr pass with its CPU wait takes 0.6 ms on an idle GPU and
    3.5 to 4.6 ms with WoW running (`submit_us` p50 3.6 to 4.8 ms, p99 6.8 ms). It fits the 11.1 ms
    frame but adds delay. Open: run it without the wait.
  - Deck-side decode time and presented fps at this rate: not read yet.
- **Patch 14 (no CPU wait in the 4:4:4 conversion) runs: device-verified, gain smaller than hoped.**
  Host `~/Applications/deckwire-14`, cable, 4:4:4 at 599 Mbit/s, loss 0.00%, sent 578 to 585 Mbit/s.
  - `submit_us` p50 0.23 to 0.25 ms (patch 12: 3.6 to 4.8 ms). Conversion `cpu_us` about 0.2 ms.
  - The delay moved to the GPU queue: `wait_us` p50 1.8 to 4.9 ms (patch 12: 0.6 ms), p99 7 to 9 ms.
    Typical encode total about 2.3 to 5 ms against 4.3 to 5.4 ms before. Worst cases unchanged.
  - **Busy scenes at 4:4:4 lose frames:** `new_fps` 71 to 79 while `wait_us` p50 is 7 to 8 ms and p99
    16 ms (over the 11.1 ms frame); our own GPU work is 0.9 to 1.4 ms, the rest is queueing behind the
    game. Calm scenes hold 89 to 90. Owner while playing: "it honestly felt pretty good".
  - `new_fps` 86 to 90 with WoW showing 90 fps. Lower values (46 to 81) early in the session went
    away by themselves; taken as the game, not proven.
- **Boot service installed and running: device-verified as "installs and starts"** (135e98c).
  `deckwire-cable` enabled and active, code root-owned in `/var/lib/deckwire/app`, flags in
  `/etc/deckwire/cable.env`, the manual unit stopped, link and lease back with no replug. **Not yet
  checked:** start at boot, charging, dock, sleep and wake, a SteamOS update.
- "Cable" preset written by hand to the client's `client-presets.json`; not yet shown to load.
- **Seen once, cause unknown:** the first plug-in stayed in USB state `default` (attached, not set up)
  with no Mac prompt. A replug fixed it.
- **Seen, cause unknown:** the host logs "client connected" from the Deck every 10 s during the stream.
- Picture (owner): clearly better than before; still not fully sharp. 4:2:0 colour is the likely cause.
- **Patch 11 (HDR) runs: device-verified as "negotiates and streams", colour not right yet** (round 2,
  same build). Log: `bit_depth: 10, hdr: true`, encoder open `colour="BT.2020 PQ"`, "sent HDR10 static
  metadata", virtual display `hdr=true`, `resolved_kbps=423935`, loss 0.00%. Encoder GPU 0.45 to 0.84 ms.
  - Owner: **colours look a bit washed out**; no colour fringes on text. Cause open: SDR game shown
    inside an HDR desktop, or a fault in the patch's colour path. Not yet told apart.
  - Later, same day: the owner turned on HDR output in WoW with an addon; the picture "looks better
    now". So the flat look came from an SDR game inside an HDR desktop. The colour path has still not
    been checked against a known HDR reference.
  - New frames from the Mac: median 56 fps, best 84 over the first 100 s (includes menus). Deck's
    Steam overlay showed 70 to 85 fps. Round 1 held 84 to 85. Neither round reached 90; cause open.

## Found on the real hardware: the product must handle these

Each item stopped or misled a manual run. A user of the finished plugin must never hit them by hand.
Add to this list as soon as a workaround is typed into a console.

| # | Found | What happened | What the product must do | State |
|---|---|---|---|---|
| 1 | 2026-11-30, test 3 | USB device mode (BIOS "USB Dual Role Device") was off, although Deck as Controller had been used over USB before. `up` refused to start. Fixed by `sdcd --drd on` and a restart. | Check the mode on every start. If off, say so in the panel, offer the switch and the restart, and confirm it after the restart. Keep the `AmdSetup` backup somewhere that survives a reboot (the default `/tmp/deckwire` does not). | built 2026-12-01 (a89bc39): `deckwire-gadget usb-mode`, the `up` error gives the console command, backup in the Decky settings folder. Unit-tested. Not run on a Deck; the panel's first-run flow is not done |
| 2 | 2026-11-30, test 3 | SteamOS's firewall (firewalld rules in `nft`, input chain ends in `reject ... admin-prohibited`) rejected the Mac's DHCP DISCOVER on `usb0`. The Mac stayed on a 169.254 address with "no server". It would also block any port the Deck listens on over the cable. CI did not catch it: the test VMs have no firewall. Manual workaround: `firewall-cmd --zone=trusted --change-interface=usb0` (runtime only). | Open the cable interface in the firewall when the link comes up and undo it on `down` and restore. Detect a rejected DHCP request and report it instead of waiting. Add a firewall to the real-kernel CI tests. | built 2026-12-01 (a89bc39): `firewall.py` opens the interface on link-up and undoes it on stop, `down`, restore and after a crash; `status` warns when no DHCP request arrives in 20 s. CI-run: 3 real-kernel tests with firewalld pass. Not run on a Deck |
| 3 | 2026-11-30, test 3 | After changing the gadget's speed with the cable left in, the Mac did not enumerate the new gadget once out of three times: Deck `host: default`, kernel `dwc3: wait for SETUP phase timed out`. Unplug and replug fixed it. | After binding, wait for `configured`; if it does not come, force a disconnect and reconnect from the Deck side, then tell the user to replug only if that fails. | built 2026-12-01 (a89bc39): soft reconnect from the Deck after 45 s, then 15 s, at most twice, with a hint to click Allow first. Unit-tested only (the simulated controller cannot do it). **Timings are guesses:** what the Deck sees while macOS shows its prompt is unknown |
| 4 | 2026-11-30, test 3 | macOS asked "Allow accessory to connect?" for the first gadget and again when the network function was added. Unanswered, nothing enumerates. | Keep one fixed function set and identity so macOS asks once. Say in the setup guide that the prompt comes and must be allowed. | not done |
| 5 | 2026-11-30, test 3 | Three of the owner's four USB-C cables carry only USB 2 (480 Mbit/s), measured with a USB 3 SSD. They look the same as the good one. | Show the negotiated link speed in the panel and warn when it is 480 Mbit/s. Say in the guide how to check a cable. | built 2026-12-01 (a89bc39): warning in `status`, the state data and the panel. Unit-tested. Not run on a Deck |
| 6 | 2026-11-30, test 3 | `mac_usb_check.sh` read macOS's `USBSpeed` with the wrong numbering and would have called a 480 Mbit/s link SuperSpeed. | Fixed: it prints all three speed fields and trusts the bit rate. | fixed, 363ddf8 |
| 7 | 2026-11-30, test 3 | SteamOS has no `tcpdump`. | Diagnostics must use only what SteamOS ships (Python, `ss`, `nft`, `nstat`). `deck_dhcp_debug.py` does. | done for this tool |
| 8 | 2026-11-30, test 1 | With the stock client the Deck presented about 60 of 87 received frames for most of a minute (skipped 20% to 64%), then 82 to 85 in other readings. | Find the cause before judging smoothness; check the Deck's refresh setting and the client's present mode. | not investigated |
| 9 | 2026-12-01, test 3 | One USB device cannot be both on macOS: as `054c:0df2` the controller works and the mouse is ignored; as `1d6b:0104` the mouse works and there is no controller. | Decide the input split before Phase 3. Candidates: Sony identity for the controller and Punktfunk's own mouse from the trackpads (needs the patched host to accept it and a grab that leaves the trackpads to the client); or a Mac-side helper that turns DualSense touchpad data into pointer events; or another controller identity macOS accepts beside a mouse. | open; design decision |
| 10 | 2026-12-01, test 4 | `archive.ubuntu.com` and `security.ubuntu.com` time out from the owner's network (Mac and Deck). The distrobox setup failed with "Unable to locate package tzdata". `de.archive.ubuntu.com` works. | Nothing the user installs may need a compiler or a package mirror on the Deck: ship built binaries. For the test kit: create the container with a `--pre-init-hooks` line that switches the mirror. | worked around by hand; README not updated |
| 11 | 2026-12-01, test 4 | `sudo deck_snapshot.sh` (test 3) left `~/deckwire-phase0` owned by root, so test 4 could not write there as `deck`. Test 4 ran in `~/deckwire-test4`. | Anything run as root must hand its files and folders back to the user. | fixed in `deck_snapshot.sh` (not re-run on the Deck); the existing folder still needs `sudo chown deck ~/deckwire-phase0` |
| 12 | 2026-12-01, section C | With the stock host's Start at Login still on, "Quit & Reopen" after a permission grant started the stock app, not the patched one. Nothing on screen shows which copy runs. | The product's host must not share the stock app's bundle id and login agent, or must take the agent over and say so. Show the build (PyroWave yes or no) in the UI. | open |
| 13 | 2026-12-01, section D | With the cable up and the Deck's Wi-Fi also on, the client's settings say "PyroWave needs a wired link; this device is on Wi-Fi". The stream still ran over the cable at the full rate. In the pinned source the text is a warning only (`pyrowave.rs` `link_shortfall`, used for captions); it does not change the rate. | The client must see the cable as its link: make the cable the route the client reports, or turn Wi-Fi off while the cable is up. Check what the client reports with Wi-Fi off. | open; cosmetic so far |
| 14 | 2026-12-01, round 1 | `deckwire-gadget up` stays in the foreground of Konsole. Switching to Game Mode ends the desktop session and takes the gadget down. Workaround: start it with `sudo systemd-run`. | The gadget must run as a system service, not in a user's terminal, and survive the Desktop/Game Mode switch. | open; the Decky plugin's daemon is meant to do this, never loaded yet |
| 15 | 2026-12-01, shared controller | With cable and Wi-Fi both up, a reconnect from the client's host list went to the Mac over Wi-Fi (`peer=` was the Deck's Wi-Fi address, loss up to 15.9%, rate cut to about 150 Mbit/s). The cable was healthy the whole time. Nothing on screen says which path is in use. | The product must pin the stream to the cable address (10.77.90.2) and show the path; never fall back to Wi-Fi without saying so. | open |
| 16 | 2026-12-01, shared controller | With "Forward controllers" off (needed for the shared controller mode) the client's own pad shortcuts are gone: no statistics overlay, no leave chord. | The product needs its own way to reach the client's overlay and to leave the stream (Steam Input key bindings, or the plugin). | open |

## Where the CI evidence lives

| Workflow | What it checks | First fully green run |
|---|---|---|
| `deckwire mac tools` | Phase 0 Mac tools, Metal bench, cross-decode on Linux | [46172020532](https://github.com/Nodman/macos-on-ios-public/actions/runs/46172020532) |
| `deckwire mac-host` | Patch series, native build, smoke test, app bundle, loopback session | [46173271862](https://github.com/Nodman/macos-on-ios-public/actions/runs/46173271862) |
| `deckwire gadget` | Plugin unit tests on Python 3.11 to 3.14, panel build and zip, 59 real-kernel tests | [46176594321](https://github.com/Nodman/macos-on-ios-public/actions/runs/46176594321) |

`test_replug_gets_the_same_lease` failed once, in run 46177164175. Cause found on 2026-12-01: a product
race. The lease was reset when the 0.5 s poll noticed the link come up, which could be after a fast client
was already acknowledged. Fixed in a89bc39 (reset on link down). Not yet confirmed by repeated runs.
`test_systemd_networkd_gets_the_lease` failed in runs 46522158999 and 46536784322 on the exact log text
"T1 expires in 11h 59min"; the check now accepts about 12 h (cb876bc) and passed in run 46538500130.
The text networkd really printed in the failing runs was not captured. The `deckwire mac tools` run
46522159038 failed because GitHub gave its macOS jobs no runner; the re-run passed.

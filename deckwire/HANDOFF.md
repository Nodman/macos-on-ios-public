# Handoff: state on 1 December 2026

For a new session picking this project up with no memory of the earlier ones. Read this file, then
`README.md` (the ordered checklist) and `STATUS.md` (what is verified and how). `docs/plan.md` has the
phases and the ranked risks.

## What the owner wants

A Steam Deck used as a wired display and controller for a MacBook Pro over one USB-C cable, to play
World of Warcraft: the Mac renders, the Deck shows the picture and sends its controls back. Their words:
plug-and-play, "install something on the Deck, install software on the Mac, connect, play".

- Video is Punktfunk with the PyroWave codec. They dislike Sunshine and do not want it.
- It is a personal pet project, not a contribution to upstream Punktfunk. It may be released publicly
  later if it works. Use other projects' code where the licence allows and credit them.
- Wanted features: Deck trackpads usable as a mouse (their main complaint about Deck as Controller),
  the Mac running with its lid closed, a virtual display sized to the Deck, the Deck's refresh rate
  matched (90 Hz OLED), with supersampling and 120 Hz as later options.
- Working style they asked for: the lead session delegates code, tests and reviews to sub-agents
  (Opus-class, high effort), reviews their work, verifies claims against logs, and keeps `STATUS.md`
  honest. Several agents in parallel hit the usage limit once; pace accordingly.

## Where things are

| Thing | Where |
|---|---|
| Repository and branch | `Nodman/macos-on-ios-public`, branch `claude/festive-brown-b3qf7x`. All work is under `deckwire/` plus `.github/workflows/deckwire-*.yml`. The other top-level folders are an unrelated project. |
| Owner's local clone on the Mac | `~/repos/deckwire-src` (sparse: only `deckwire/` is checked out). Commands run from `~/repos/deckwire-src/deckwire`. |
| Test results on the Mac | `~/deckwire-phase0/` (outside the clone). `mac-first-run.txt` there summarises the first session. |
| Mac app, built by CI | Actions → **deckwire mac-host** → newest green run → artifact `punktfunk-host-deckwire-<commit>` (first: run 46173271862). |
| Deck plugin zip, built by CI | Actions → **deckwire gadget** → newest green run → artifact `deckwire-plugin` (run 46176594321). |

The owner asked about a separate repository because they dislike the current name, then chose to stay
local for now. Revisit once the idea is proven on the cable. A cloud session cannot create
repositories on their account; they would create an empty one and the session moves `deckwire/` into it.

## Rules that must carry over

- Push only to `claude/festive-brown-b3qf7x`. No pull request unless the owner asks. Never force-push
  or rebase the shared branch; on a rejected push, fetch and merge.
- The repository is public. Keep the owner's personal details out of it and out of any request to an
  outside service.
- `AGENTS.md` at the repository root applies: no game files, saves, certificates or build outputs in
  git; nothing that bypasses DRM or licence checks; verify on the device before calling anything fixed.
- deckjoy has no licence: ideas only, never its code. Keep every upstream copyright notice.
- A result counts only at the level it was actually checked. `STATUS.md` defines the levels. When an
  agent reports success, check the log or run it before recording it.
- A cloud session cannot run anything on the owner's Mac or Deck. Either the owner pastes output, or a
  local Claude Code session on the Mac runs the steps. That is how the first Mac session was done.

## The hardware

- **Mac:** MacBook Pro, **M4 Pro**, 16 GPU cores, **macOS 27.2**. Early documents say M5; that was
  wrong. CI runs on macOS 26, so macOS 27 behaviour is known only from the owner's own runs.
- **Deck:** Steam Deck OLED, BIOS `F7G0114`, panel not overclocked (90 Hz maximum). USB device mode
  (DRD) was off and was switched on with `sdcd --drd on` on 30 November; the `AmdSetup` backup is in
  `~/deckwire-backup` on the Deck. The branch is cloned on the Deck at `~/deckwire-src`.
- **Cables:** of the owner's four USB-C cables only one carries USB 3 (10 Gbit/s, checked with an
  SSD). Check a cable with an SSD and `system_profiler SPUSBHostDataType` before trusting it.
- The owner already runs the stock Punktfunk host on the Mac and the stock client on the Deck.

## What is built

1. **`mac-host/`**: nine patches against Punktfunk 0.48.0 that add a Metal PyroWave encoder to the
   macOS host. Builds natively in CI; the bundled host streamed PyroWave to Punktfunk's reference
   client on a hosted Mac (60 Hz, same machine). Patch 8 fixes the menu bar UI for the current Xcode;
   patch 9 advertises the cable address.
2. **`deck-plugin/`**: fork of Deck as Controller. One USB gadget with network, DualSense and
   mouse/keyboard; a built-in DHCP server (Deck 10.77.90.1, Mac 10.77.90.2); trackpad mouse
   (⋯ + R1 switches the pads between touchpad and mouse); the `bin/deckwire-gadget` command for
   Desktop Mode. 213 unit tests and 59 tests on a real Linux kernel with a simulated USB controller.
3. **`phase0/`**: the four hardware tests and their tools.
4. **Three CI workflows** that build and run all of the above on hosted machines.

Design decisions already made: Punktfunk is carried as a patch series, not copied in. All input goes
over the USB gadget, not the network, because a self-built host loses Punktfunk's virtual gamepads.
The Deck keeps the stock Punktfunk client.

## Results from the real hardware (29 November to 1 December)

Details and numbers are in `STATUS.md`, Phase 0 table.

- **Test 1: PARTIAL at 90 Hz.** The virtual display really runs at 90 Hz on macOS 27 (display link
  90.00 Hz). Probe capture 75.4 frames/s and Deck received 82 to 91 (median 86), both just under the
  88 limit. Nothing near 60. 120 Hz is not requestable.
- **Test 2: PASS.** Lid closed 16.7 minutes with no dummy plug: no sleep, virtual display online,
  thermal pressure nominal, Deck received 86. Two short freezes, not attributed (Wi-Fi suspected).
- **Test 3: link, network and throughput pass.** The Deck's port runs as a USB device at 10 Gbit/s.
  Network plus DualSense on one gadget work; the Mac gets 10.77.90.2; UDP is clean at 1000 Mbit/s
  both ways (pass limit 300). Power was not measured. Row 4 (USB 2 throughput) was skipped.
- **Test 3, input: one USB device cannot be both controller and mouse on macOS.** As Sony
  `054c:0df2` the controller works and the trackpad mouse is ignored. As neutral `1d6b:0104` the
  mouse works and there is no controller.
- **Test 4, Mac half: passes** (29 November). With WoW running, 150 Mbit/s at 90 fps: median 1.20 ms,
  slowest 1% 2.07 ms (limit 5 ms).
- **Test 4, Deck half: passes** (1 December). The Mac's streams decode on the Deck's GPU (RADV) at the
  reference quality at all five bitrates; decoder GPU time about 0.5 ms per frame. So test 4 is a PASS.
- **Stock host and PyroWave:** the stock host's web console lists PyroWave, but the Deck's overlay
  still says HEVC. The patched host is needed.

`STATUS.md` has a table "Found on the real hardware: the product must handle these" (11 items). The
owner asked that every console workaround found in testing is added there at once.

## Built overnight on 1 December (not run on a Deck)

- Plugin (a89bc39): firewall handling, enumeration recovery, USB 2 and "no DHCP request" warnings,
  `deckwire-gadget usb-mode`, lease reset on link down. Sub-agent work, independently reviewed (9
  findings, all fixed), unit-tested and CI-run on the real-kernel VM. See `STATUS.md`.
- The Deck's clone needs `git pull` to get it. With it, the manual `firewall-cmd` line below should
  no longer be needed: check that first, it is the quickest proof of the firewall code.
- To check on the Deck: the firewall opens and closes by itself (`status` has a `firewall:` line);
  what `status` shows while macOS asks "Allow accessory to connect?" (the recovery timing depends
  on it); the USB 2 warning with one of the slow cables.
- `docs/research-notes/input_split.md`: the answer to the input question, from the Punktfunk source.
  Recommended: keep the Sony identity and the grab, and let the plugin make a uinput mouse on the
  Deck that the Punktfunk client sends to the Mac. It lists a three-step hardware test.

## State after the evening of 1 December (read this first)

All of this ran on the real Deck over the cable, in Game Mode. Details and log lines: `STATUS.md`,
"Quality override in Game Mode".

- **Video:** 14 host patches. 4:4:4 SDR at 599 Mbit/s (patches 10, 12), HDR 10-bit 4:2:0 at 424
  (patch 11), 90 new fps (patch 13). All device-verified, loss 0.00%. Overlay: end-to-end 26.5 ms,
  Deck decode 1.5 ms. Patch 14 (4:4:4 conversion without the CPU wait): built, **not yet run**.
- **Hosts on the Mac** (local builds, ad-hoc signed; CI had no macOS runner all day, so patches
  10 to 14 have **no CI run**): `~/Applications/deckwire-13` (in use), `deckwire-14` (patch 14),
  `deckwire-next` (old). `PUNKTFUNK_PYROWAVE_BPP=4` is in `~/.config/punktfunk/host.env`.
  Each new copy needs Screen Recording and Accessibility again.
- **Controller:** shared mode works (`deckwire-gadget up --functions ncm,dualsense --shared`). Sticks
  and buttons go over USB as a DualSense; Steam keeps trackpads, STEAM and QAM. The client needs
  "Forward controllers" off. `--mask l4,r4,l5,r5` keeps the back buttons off USB: unit-tested only.
- **Input split is decided** (product item 9): controller over USB, mouse over the stream.
- **Firewall auto-open is proven.** No manual `firewall-cmd` any more.
- **HDR:** needs the game itself to output HDR (the owner uses a WoW addon); else the picture is flat.
  HDR with 4:4:4 is not possible with macOS capture today.

## Next steps, in order

1. **Owner runs the boot service installer** (unit-tested, never run on a Deck):
   `sudo python3 ~/deckwire-src/deckwire/deck-plugin/scripts/deckwire-service.py install`.
   Then check: starts at boot, charging, dock, sleep and wake.
2. **Pin the saved host to the cable** (product item 15). The owner does **not** want a one-click
   Steam shortcut; they like Punktfunk's own host list and settings. So: host card menu → "Keep this
   address" on the 10.77.90.2 entry (or `"keep_addr": true` in `client-known-hosts.json`, client
   closed). A "Cable" preset (PyroWave, 4:4:4, HDR off, forwarding off) is already written to
   `client-presets.json`; not yet shown to load.
3. ~~Test `deckwire-14`~~ done: submit 0.23 ms, but the wait moved to the GPU queue. In busy scenes
   at 4:4:4 the wait passes one frame and `new_fps` falls to 71 to 79; the owner did not notice it.
   Research on GPU queueing is with the host agent.
4. **Back buttons as client shortcuts** in Steam Input (product item 16): Ctrl+Alt+Shift+S stats,
   +O menu, +Q release, +D leave. Until then: three-finger tap = stats, two-finger twist = menu
   (from the source, not confirmed by the owner).
5. **Signing:** the owner picks an own bundle ID; switch to Developer ID so grants survive builds
   (fixes item 12). The owner may file the "HID Virtual Device" capability request; not needed for
   the cable product.
6. **CI:** get one green `deckwire mac-host` run for patches 10 to 14 when GitHub has runners.
   `deckwire gadget`: race fix 16bcaf2 pushed, result not read yet.
7. Latency: host pacing 4.2 ms and client display pace 8.3 ms are the next places to look.
8. First try of the Decky plugin in Game Mode; later the panel should drive the boot service.

If the Mac shows no device after the gadget starts, replug the cable (product item 3; seen again
once on 1 December).

## Working on the Deck from the Mac (since 1 December)

- SSH is on: `ssh deck@<deck-address>` from the Mac, key login. Ask the owner for the address (DHCP);
  `sshd` was started, not enabled, so it is off after a restart of the Deck.
- `sudo` on the Deck needs the owner's password: the session cannot run root commands there.
- `~/deckwire-phase0` on the Deck is root-owned (product item 11); test 4 is in `~/deckwire-test4`.
- The `pwbuild` distrobox on the Deck has the compiler and upstream's PyroWave tools
  (`~/deckwire-test4/pyrowave-build/build`). Enter without a terminal: `distrobox enter -T pwbuild -- <cmd>`.
- `archive.ubuntu.com` is unreachable from the owner's network; use `de.archive.ubuntu.com` (item 10).

## Open problems

- **Input split on macOS** (above). The main design question now.
- **The new plugin code is untested on the Deck** (firewall, recovery, warnings). See above.
- **Deck presented far fewer frames than it received** for most of a minute with the stock client
  (about 60 of 87), then 82 to 85 later. Not investigated.
- **CI:** the replug failure was a real lease race, fixed in a89bc39; confirm with repeated runs.
  GitHub sometimes gives the macOS jobs no runner (cancelled after 15 minutes with no step run).
- **macOS 27.** The downloadable app was built and tested on macOS 26. Untested on 27.
- **The patched app shares the stock app's identity.** Quit the stock host and turn its Start at Login
  off first. Every new build needs its permissions granted again.
- **While the plugin holds the controls, only the touchscreen reaches SteamOS.** Hold ⋯ for 2 seconds
  to give them back; in console mode this also ends `up`.
- **The Mac's cable interface shows address `02:00:00:00:00:00`** in `ifconfig`. No effect seen.
- **Virtual gamepads in a self-built host** need Apple's `com.apple.developer.hid.virtual.device`
  entitlement. The owner asked why; whether the stock app's signed part can be reused is not checked.
- **Pushing from the Mac:** the HTTPS remote has no credentials. Push with
  `git push git@github.com:Nodman/macos-on-ios-public.git claude/festive-brown-b3qf7x`.
- **Commit trailers differ.** Sub-agents used their own co-author line; it was left as pushed.

## Not built yet

- Starting the stream automatically when the cable is plugged in, and entering or leaving a stream
  without the touchscreen. The Deck side does not depend on any test result and could be written now;
  the owner was offered this and has not answered.
- Lid-closed handling on the Mac. Depends on test 2.
- Phase 4 items in `docs/plan.md`: trackpad feel, supersampling, 120 Hz, 4:4:4, frame pacing.

## Starting the next session

Paste this as the first message:

> Read `deckwire/HANDOFF.md`, then `deckwire/README.md` and `deckwire/STATUS.md`, on branch
> `claude/festive-brown-b3qf7x`. I'm at my Mac with the Steam Deck and the USB 3 cable. Continue from
> "Next steps" in the handoff, starting with the Deck half of test 4. Tell me exactly what to do on
> each device, one step at a time, and record results in `STATUS.md` as we go.

In a session running on the Mac itself (Claude Code started in `~/repos/deckwire-src`), the session can
run the Mac-side commands directly. A cloud session can only read pasted output.

# Handoff: state on 30 November 2026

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
- **Deck:** Steam Deck OLED, USB-C port already in device mode from Deck as Controller, which the
  owner uses over USB with this Mac. The owner has the Deck and a USB 3 data cable with them.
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

## Results from the real Mac so far (29 November)

- **Test 4, Mac half: passes.** The encoder runs on the M4 Pro with correct output and no frame over
  budget. With WoW running, at 150 Mbit/s paced at 90 fps: median 1.20 ms, slowest 1% 2.07 ms
  (limit 5 ms). With the GPU idle it is slower (slowest 1% about 6 ms), apparently because an idle GPU
  powers down between frames; the idle figure is now informational only.
- **Test 1, step 1 only:** the built-in panel runs at 120 Hz and screen capture delivers 111 frames
  per second from it.
- Nothing has run on the Deck. Tests 1 (with a stream), 2 and 3 and the Deck half of test 4 are open.

## Next steps, in order

The owner stopped for the night with the Deck and cable at hand. Resume at `README.md` section B:

1. **Test 1, steps 2 to 5** (`phase0/README.md`, "Test 1"): stock Punktfunk stream over Wi-Fi at
   1280×800 and 90 Hz with WoW, read the Deck's Detailed overlay, run `display_probe all` on the Mac
   while it streams. This answers whether a virtual display really runs at 90 Hz on macOS 27.
2. **Test 2** (lid closed). It uses `sudo pmset -a disablesleep 1`, which survives a reboot; the script
   restores it. Confirm with the owner before anything that needs sudo.
3. **Test 3** (the gadget on macOS): Deck in Desktop Mode, needs a sudo password on the Deck and a clone
   of the branch there. Check the open risk below while doing it.
4. **Test 4, Deck half:** decode the Mac's streams on the Deck's own GPU driver.
5. Then sections C, D and E of `README.md`: the patched host over Wi-Fi, the same stream over the
   cable (the moment the idea is proven), then the plugin.

Record every result in `STATUS.md`, in the Phase 0 table.

## Open problems

- **CI: one real-kernel test failed once.** `test_replug_gets_the_same_lease` (the Mac getting the same
  address after unplug and replug) failed in run 46177164175, on a commit that changed only a README,
  after passing in run 46176594321. Not investigated. It is either a timing-dependent test or an
  intermittent fault in the DHCP path; find out which before relying on replug.
- **Mouse and keyboard under the DualSense identity.** Linux's DualSense driver claims the
  mouse/keyboard interface and leaves it unusable. macOS is unknown. Test 3 answers it; the fallback is
  `--identity neutral`, which may cost DualSense recognition on the Mac.
- **USB 3 speed in device mode.** Nobody has reported the Deck's port above USB 2.0 as a device. USB 2.0
  carries default-quality PyroWave at 90 Hz with no headroom.
- **macOS 27.** The downloadable app was built and tested on macOS 26. Untested on 27.
- **The patched app shares the stock app's identity.** Quit the stock host and turn its Start at Login
  off first, or opening the patched app silently brings up the stock one. Every new build needs its
  permissions granted again.
- **While the plugin holds the controls, only the touchscreen reaches SteamOS.** Hold ⋯ for 2 seconds
  to give them back; the cable and the stream stay up.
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
> `claude/festive-brown-b3qf7x`. I'm at my Mac with the Steam Deck and a USB 3 cable. Continue from
> "Next steps" in the handoff, starting with test 1 steps 2 to 5. Tell me exactly what to do on each
> device, one step at a time, and record results in `STATUS.md` as we go.

In a session running on the Mac itself (Claude Code started in `~/repos/deckwire-src`), the session can
run the Mac-side commands directly. A cloud session can only read pasted output.

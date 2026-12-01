# deckwire (working name)

A Steam Deck as a plug-and-play wired display and controller for an Apple Silicon Mac, over one USB-C cable.
The Mac renders; the Deck shows the picture (PyroWave codec) and sends its controls back as real USB devices.

The work happens in the `deckwire/` folder of another repository (`macos-on-ios-public`, a different
project it shares nothing with). `github.com/Nodman/deckwire` is a mirror of that folder alone.

`STATUS.md` records what has been verified and how. `docs/plan.md` has the phases and the ranked risks.
`HANDOFF.md` is the summary for picking the work up in a new session.

## Where it stands

Everything was written without the Mac or the Deck at hand, then built and run on hosted machines:
a GitHub macOS 26 runner and a Linux virtual machine with a simulated USB controller.

- **Checked there:** the patched Mac host builds and streams PyroWave to a reference client on the same
  machine; streams from the Mac encoder decode with the Deck-side decoder on a software GPU; the Deck's
  USB gadget (network, DualSense, mouse and keyboard) enumerates, gets an address and passes input on a
  real Linux kernel.
- **Not checked anywhere:** the Mac host itself on the real Mac (only the encoder has run there), the Deck's USB controller or its GPU driver, macOS
  meeting the gadget, 90 Hz, the lid, and how any of it feels.

Both downloads below are built by CI, so nothing has to be compiled on the Mac except the small test tools.

## When you are back at the hardware

Work through the steps in order. Each one names the document section that has the commands.
Expect first-run fixes: write down what fails and where.

### A. Prepare both machines

1. **Mac.** Install the Command Line Tools (`xcode-select --install`), clone this branch, fetch the pinned
   upstreams and build the test tools: `phase0/README.md`, "Before you start".
   ```sh
   git clone -b claude/festive-brown-b3qf7x https://github.com/Nodman/macos-on-ios-public
   cd macos-on-ios-public/deckwire && scripts/fetch-upstream.sh
   ```
2. **Deck, Desktop Mode.** Set a sudo password (`passwd`) if there is none and clone the same branch.
   Check that Decky Loader is installed and the USB-C port is in device mode, as set up for Deck as
   Controller. Turn Deck as Controller's own **Use as controller** off so it does not hold the port.
3. **Record and hold the versions.** Note the stock Punktfunk host's version on the Mac. On the Deck,
   note the client's version and stop it updating (`flatpak mask`): `mac-host/README.md`, step 6.
   The patched host is pinned at 0.48.0 and the client must keep speaking the same protocol.
4. **Use a real USB 3 data cable**, marked 5 Gbps or faster. A charging cable limits the link to USB 2.0
   and would fake a failure in test 3.

### B. The four hardware tests, with the stock Punktfunk host

These decide whether the plan holds and which fallbacks apply. All commands are in `phase0/README.md`.

5. **Test 1, virtual display at 90 Hz**, then **test 2, lid closed**. Both stream over Wi-Fi with the
   host you already use. About an hour together.
6. **Test 3, one gadget with network and controller, and the link speed.** Deck in Desktop Mode, using
   `deck-plugin/bin/deckwire-gadget` from the clone. While here, check the open risk: with the default
   (Sony) identity, does the Mac see the mouse and keyboard as well as the DualSense? If not, repeat
   with `--identity neutral` and note which devices work.
7. **Test 4, PyroWave on the Mac and the round trip to the Deck.** Mac half first; the Deck half builds
   the decoder in a distrobox (15 to 30 minutes).
8. **Write the results into `STATUS.md`** and read the decision table at the end of `phase0/README.md`.
   If test 1 or test 3 fails outright, stop there and report; the later steps assume they passed or
   that a fallback was chosen.

### C. The patched host, over Wi-Fi first

All in `mac-host/README.md`, "On the Mac: get the app, run it, stream".

9. **Download the app** from the newest green **deckwire mac-host** run (Actions tab, artifact
   `punktfunk-host-deckwire-<commit>`), unzip it into `~/Applications/deckwire` and remove the
   quarantine flag (step 1).
10. **Quit the stock host and turn its Start at Login off**, then open the patched app (step 2). If the
    stock host is still running, opening the patched app silently brings up the stock one.
11. **Grant Screen Recording, System Audio, Local Network and Accessibility** to the patched app
    (step 3). Accessibility lets the Deck's trackpad and keyboard reach the Mac through the Punktfunk
    client. Every new build needs the grants again. After "Quit & Reopen", check the right copy runs:
    `pgrep -lf punktfunk-host` must show `~/Applications/deckwire`.
12. **Add the settings to `~/.config/punktfunk/host.env`** and restart the host (step 4).
13. **Check the Deck is still paired**; pair by PIN if not (step 5).
14. **Stream over Wi-Fi with PyroWave.** On the Deck: Settings → Video codec → "PyroWave (wired LAN)".
    The client will warn that PyroWave wants a wired link; this run only checks that a picture arrives
    with correct colours. Read the host log for the lines listed in step 8 and note the encoder's GPU
    timings.

### D. The same stream over the cable

15. **Deck, Desktop Mode:** `sudo deck-plugin/bin/deckwire-gadget up --functions ncm`, leave it running,
    plug in the Mac.
16. **Turn the Deck's Wi-Fi off**, add the host by its cable address `10.77.90.2` and pair by PIN
    (`mac-host/README.md`, step 7). Start the stream.
17. **Confirm the path and the rate:** the host log's `client connected` line must show
    `peer=10.77.90.1`, and the client's Detailed overlay should hold 90 fps with PyroWave. This is the
    first moment the whole idea is proven.

### E. The plugin: controls and one-plug use

All in `deck-plugin/README.md`.

18. **Download `deckwire.zip`** from the newest green **deckwire gadget** run (artifact
    `deckwire-plugin`) and install it through Decky's "Install Plugin from ZIP File"
    ("Installing on a Deck").
19. **Set the Deck to view-only on the Mac host** so touches on the Deck's screen are not sent twice
    ("Starting and leaving a stream").
20. **Gaming Mode stream:** turn on **Cable to the computer**, plug in, start Punktfunk. The Deck's
    controls go to the Mac as a DualSense; ⋯ + R1 switches the trackpads between touchpad and mouse.
    To leave, hold ⋯ for 2 seconds, then use the client's Stop. While the plugin holds the controls,
    only the touchscreen reaches SteamOS.
21. **Work through the device test checklist** at the end of `deck-plugin/README.md` and record what
    fails.

Not built yet: starting the stream automatically on plug-in, and lid-closed handling. Both wait for the
results of tests 1 to 3.

## Layout

| Path | What |
|---|---|
| `docs/` | Plan, research report, raw research notes |
| `upstream.lock` | Pinned upstream repositories and commits |
| `scripts/fetch-upstream.sh` | Clones the pins into `.upstream/` (not committed) |
| `deck-plugin/` | Decky plugin for the Deck: USB gadget (network + DualSense + mouse/keyboard), trackpad mouse, and the `deckwire-gadget` command. Fork of Deck as Controller. |
| `mac-host/` | Patch series against the pinned Punktfunk: a Metal PyroWave encoder for the Mac host |
| `phase0/` | The four hardware truth tests: scripts and harnesses to run on the real Mac and Deck |
| `STATUS.md` | Verification ledger |
| `NOTICE.md` | Credits and licences of the projects this builds on |
| `../.github/workflows/deckwire-*.yml` | CI: builds the app and the plugin, runs everything a hosted machine can |

## Rules

- Nothing counts as working until it is verified on the real devices. `STATUS.md` records the level reached:
  written, unit-tested, type-checked, CI-run, device-verified.
- Upstream code is pinned in `upstream.lock`; large upstreams are carried as patches, not copied in.
- Keep every upstream copyright notice. No code from projects without a licence (deckjoy has none).
- All input from the Deck goes over the USB gadget, not the network. See `docs/plan.md` for why.

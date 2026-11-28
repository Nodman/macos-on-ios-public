# Phase 0 hardware test kit

Four tests that decide whether the deckwire plan holds (see `docs/plan.md`, "Phase 0: four truth
tests" and "Problems, ranked"). Each test records evidence to files and ends in pass or fail, with
the fallback to take on a fail.

**Nothing here has been run on a Mac or a Steam Deck.** The kit was written in a Linux container.
Every macOS tool is marked **not run by its author: expect first-run fixes**. What was checked in
the container is listed per file below and in "What was verified before shipping" at the end.

## Files

| Path | Runs on | What | Checked so far |
|---|---|---|---|
| `test1-display/display_probe.swift` | Mac | Lists displays; measures real vsync rate (CADisplayLink and CVDisplayLink) and ScreenCaptureKit frame delivery | Not run, not compiled. **Expect first-run fixes** |
| `test2-lid/lid_closed_test.sh` | Mac | Applies `pmset -a disablesleep 1` after you type yes, logs from lid close to lid open (at least 15 min), tracks the Punktfunk virtual display, always restores | Not run on a Mac. shellcheck clean; full run, lid-open detection, Ctrl-C/TERM/decline paths run against stub `pmset`/`ioreg` (realistic `ioreg` lines) in Linux |
| `test3-gadget/mac_usb_check.sh` | Mac | Records what macOS sees of the gadget: USB link speed, HID interfaces, network service and address, GameController | Not run on a Mac. shellcheck clean; summary parser run on synthetic macOS data |
| `test3-gadget/gc_list.swift` | Mac | Lists GameController controllers and mice | Not run, not compiled. **Expect first-run fixes** |
| `test3-gadget/nettest.py` | Mac + Deck | TCP and UDP throughput, loss and jitter, each direction separately. Python 3.7+, no dependencies | Run here over loopback (`test3-gadget/reference/loopback_sanity.json`) |
| `test3-gadget/deck_snapshot.sh` | Deck | Records the gadget, UDC speed, network and kernel log on the Deck | shellcheck clean; run in Linux without a UDC |
| `test3-gadget/deck_power_log.sh` | Deck | Logs battery and USB power supply for 15 min; charge or drain | Run here against a fake `/sys/class/power_supply` |
| `test4-pyrowave/gen_frames.py` | Mac + Deck | Deterministic 1280x800 4:2:0 test clip (y4m) | Run here; output hash below |
| `test4-pyrowave/mac/pw_metal_bench.mm`, `build.sh`, `patch_metal.py` | Mac | PyroWave Metal encode from NV12 IOSurfaces: PWV1 files, Mac self-decode PSNR, budget-overshoot check, per-frame and GPU timing. `build.sh` builds the encoder **with the Mac host's RDO-saving clamp guard** (mac-host series patch 2; at the pinned commit it never changes a value); `UNPATCHED=1` builds stock upstream for comparison | Not run, not compiled against the real SDK. Syntax/ARC-checked with clang against stub headers. `patch_metal.py` run here: output identical to patch 0002. **Expect first-run fixes** |
| `test4-pyrowave/deck/build_pyrowave.sh` | Deck (distrobox) | Builds upstream `pyrowave-encode/decode/bench` at the pinned commit | Run here from scratch in Ubuntu 24.04: builds |
| `test4-pyrowave/pwv1_tool.py` | Mac + Deck | PWV1 structure check, PSNR, PNG snapshot, and the Deck-side Metal vs Vulkan comparison | Run here on real Vulkan-encoded files |
| `test4-pyrowave/reference/lavapipe_vulkan_encode.json` | - | Reference frame sizes from the upstream Vulkan encoder (lavapipe) for the default clip | Measured here |

## Before you start

**Hardware**

- MacBook Pro (M5), on its charger, Low Power Mode off.
- Steam Deck OLED in USB device mode, as already set up for Deck as Controller.
- **A real USB 3.x data cable, USB-C to USB-C**, marked 5, 10 or 20 Gbps (or with the SuperSpeed
  logo). The cable that came with an external SSD is a good choice. A phone charging cable is
  usually USB 2.0 only and silently limits the link to 480 Mbit/s, which would fake a "fail" in
  test 3. If you have a second cable known to be USB 2.0, keep it for one comparison run.
- A network both machines can use for test 1. For the Deck that means **Wi-Fi**: while its USB-C
  port is in device mode, docks and USB Ethernet adapters may not work.
- Optional, for the fallbacks: an HDMI dummy plug ("headless ghost"). The MacBook Pro has an
  HDMI port. For a 120 Hz try, the plug must advertise a 120 Hz mode.

**Software on the Mac**

- Xcode Command Line Tools: `xcode-select --install`. This provides `swiftc`, `clang++`, `git` and
  `python3` (3.9). Nothing else is installed by this kit.
- Punktfunk host (as you use it today), World of Warcraft.
- This repository. `deckwire/` exists only on the project branch, so clone that branch, then fetch
  the pinned upstreams (test 4 compiles `.upstream/pyrowave/metal` from there):
  ```sh
  git clone -b claude/festive-brown-b3qf7x https://github.com/Nodman/macos-on-ios-public
  cd macos-on-ios-public/deckwire
  scripts/fetch-upstream.sh
  ```

**Software on the Deck** (Desktop Mode, Konsole)

- A sudo password: `passwd` if you have never set one.
- This repository, the same branch (git is on SteamOS), or copy the `deckwire` folder:
  `git clone -b claude/festive-brown-b3qf7x https://github.com/Nodman/macos-on-ios-public`
- Punktfunk client, as today. Its stats overlay cycles **Off, Compact, Normal, Detailed** with a
  three-finger tap on the touchscreen or **Select (View) + X**. Use **Detailed**.
- For test 4 only: distrobox (part of SteamOS 3.5 and later).

**Results** go to `~/deckwire-phase0/test1` .. `test4` on each machine (outside the repository).
Copy both machines' folders somewhere together at the end. Fill in the results template at the
bottom of this file and `STATUS.md`.

**Working directory:** every command in this file is run from the repository's `deckwire` folder
(`macos-on-ios-public/deckwire`), on both machines, unless it says otherwise; paths are relative to
it.

**Order:** test 1, test 2, test 3, test 4. Test 4's Mac half can be done at any time. Allow
about an hour for tests 1 and 2, an hour for test 3, and an hour for test 4 (the Deck build takes
15 to 30 minutes).

Build the Mac tools once:

```sh
swiftc -O -target arm64-apple-macos14 phase0/test1-display/display_probe.swift -o phase0/test1-display/display_probe
swiftc -O -target arm64-apple-macos14 phase0/test3-gadget/gc_list.swift -o phase0/test3-gadget/gc_list
phase0/test4-pyrowave/mac/build.sh
mkdir -p ~/deckwire-phase0/test1 ~/deckwire-phase0/test2 ~/deckwire-phase0/test3 ~/deckwire-phase0/test4
```

Build exactly this way: `swiftc` with `-target arm64-apple-macos14` (script mode, `swift file.swift`,
uses an older deployment target and fails), and do not add `-swift-version 6`. If a build fails,
copy the full error into a note; that is the expected first-run fix.

---

## Test 1: does a macOS virtual display really run at 90 Hz (and 120)?

**Why:** the plan captures a virtual display sized to the Deck. If macOS runs virtual displays at
60 Hz whatever they claim, the stream is capped at 60.

**Tools:** stock Punktfunk (Mac host, Deck client, HEVC, over the normal network: Wi-Fi on the
Deck, see "Before you start") and
`display_probe`, which measures rather than trusting settings:

- `list`: every online display, whether it is the built-in panel or Punktfunk's virtual display
  (Punktfunk names it "Punktfunk", vendor 0x7fff, product 0x5046), its mode, the refresh rate the
  mode claims, the maximum fps macOS reports, and the rates offered at that size.
- `vsync`: the real rate of vsync callbacks per display over 10 s from CADisplayLink, with mean
  Hz, interval spread and late frames. CVDisplayLink is also reported, for information only: on
  Apple Silicon it is a software timer and can tick at the nominal rate whatever the display does.
  A small animated window is opened in the middle of each measured display, on every Space
  (also over a full-screen game).
- `capture`: ScreenCaptureKit, the API Punktfunk uses, counting how many **complete** (changed)
  frames per second it delivers from one display while that window animates on it.
- `all`: all three, every display.

**Permission:** `capture` and `all` need **Screen Recording** for your terminal app. macOS asks on
first use; allow it in System Settings > Privacy & Security > Screen & System Audio Recording,
then quit and reopen the terminal. `list` and `vsync` need no permission.

### Steps

Run the probe on a display with nothing else animating on it first (step 1, and step 4 before
WoW draws anything busy, e.g. at the character screen or with WoW paused in a menu): ScreenCaptureKit
counts every changed frame on the display, so a game drawing faster than the probe's window would
inflate or confuse the capture count.

1. Lid open, no stream running:
   `phase0/test1-display/display_probe all --json ~/deckwire-phase0/test1/t1-baseline.json`
   This records the built-in
   panel alone. Write down its vsync Hz (expect 120 on the ProMotion panel when animating).
2. Start Punktfunk on the Mac and the client on the Deck, codec **HEVC**, 1280x800 at **90 Hz**
   (the Deck OLED's panel rate). Start WoW on the virtual display; in WoW's graphics settings set
   the frame rate limit to 90 or higher, vsync off.
3. On the Deck, set the overlay to **Detailed**. After a minute in the game world, write down:
   - line 1: the mode, e.g. `1280×800@90`
   - line 2: `received N fps · decoded N · presented N`
   - `lost` if shown.
4. On the Mac, with the stream still running:
   `phase0/test1-display/display_probe all --json ~/deckwire-phase0/test1/t1-stream-90.json | tee ~/deckwire-phase0/test1/t1-stream-90.txt`
   Find the display marked "Punktfunk virtual display". Write down: nominal Hz, NSScreen max fps,
   CADisplayLink Hz, capture complete frames/s, and (for information) CVDisplayLink Hz.
5. **120 Hz:** in the Punktfunk client's settings, set the refresh rate to 120 if it offers it,
   reconnect, and repeat steps 3 and 4 into `t1-stream-120.*`. The Deck panel still shows at most
   90, so read **received** fps (what the Mac sent), not presented. If the client will not ask for
   120, write "120 not requestable" and move on: 120 Hz only matters for Phase 4.

### Pass / fail

| Result | Condition (all at 1280x800@90 with WoW running) |
|---|---|
| **PASS** | Virtual display: CADisplayLink mean at least 89 Hz, capture at least 88 complete frames/s, and Deck **received** at least 88 fps for a minute. (CVDisplayLink is not used for the verdict) |
| **PARTIAL** | vsync about 90 but capture or received fps clearly lower (75 to 87): the display is fine, the capture or encode path is not; note which |
| **FAIL** | Any of the three sits near 60 (or below 75) |

For 120: the same with 119 / 118 / 118.

### If it fails: the fallbacks (optional sub-tests)

**1b. Capture the built-in 120 Hz panel instead.** Step 1 already measured its vsync and capture
rate. Additionally stream the built-in display with Punktfunk (choose that monitor instead of a
virtual one) at 1280x800 output and read the Deck's received fps. Record as `t1b-*`.
Passes with the same thresholds; note that the panel is 16:10 at a higher resolution and is scaled.

**1c. HDMI dummy plug.** Plug it in. `display_probe list` shows it as "external or other virtual"
with the modes it offers. In System Settings > Displays set it to 1280x800 (or the closest 16:10
mode) and the highest refresh rate offered, then run `display_probe all` and stream that display
with Punktfunk. Record as `t1c-*`. Same thresholds.

---

## Test 2: does the Mac keep streaming with the lid closed when the only other display is virtual?

**Why:** a MacBook normally sleeps when the lid closes unless a real display, power and input are
attached (Apple's clamshell mode). A virtual display may not count.

**Tool:** `test2-lid/lid_closed_test.sh` (run with sudo). It records the power settings first,
prints exactly what it will change, applies `pmset -a disablesleep 1` **only after you type
`yes`**, logs every 10 s (lid state, power source, battery, thermal pressure level,
sleep-preventing assertions, and whether **Punktfunk's virtual display** is still online) plus
`powermetrics` (thermal pressure, CPU/GPU power), and puts the original setting back on any exit it
can catch, including Ctrl-C. The measurement window runs from the lid closing until the lid opens
again. Build `display_probe` (test 1) first: the script uses it to see the virtual display. Fan
speed, temperatures and a CPU speed limit are not readable on Apple Silicon without third-party
tools (`pmset -g therm` reports nothing useful there); the thermal pressure level is the built-in
signal (0 nominal, 1 moderate, 2 heavy, 3 trapping, 4 sleeping).

**The setting may survive a reboot.** After every run, check `pmset -g | grep SleepDisabled`
shows your original value (usually 0, or the line is absent). If the script was ever killed hard,
or the Mac crashed during the test, restore by hand:

```sh
sudo pmset -a disablesleep 0
```

(the exact command with your original value is printed at the start and saved as
`RESTORE_COMMANDS.txt` in the results folder).

### Safety

- MacBook on its charger, on a hard flat surface, vents clear. Never in a bag or on a bed.
- Stay nearby for the 15 minutes. If it gets very hot, open the lid and press Ctrl-C.
- Have paper and a pen: with the lid closed the keyboard is under it.

### Steps

1. Stream running as in test 1 (HEVC, 1280x800@90), WoW in the game world, overlay on Detailed.
   No external display or dummy plug attached.
2. On the Mac: `sudo phase0/test2-lid/lid_closed_test.sh`
   Read the plan it prints, type `yes`. Write down on paper the overlay lines 1 and 2 (lid open).
3. Press Enter, close the lid within 60 s. Leave it closed for 15 minutes. Watch the Deck.
4. When it beeps (time over), with the lid **still closed**, write on paper what the Deck overlay
   shows (line 1, received / decoded / presented fps, lost) and whether the picture kept updating.
   Then open the lid: that ends the measurement window. Type your notes into the prompts. The
   script restores the setting and prints a summary.
5. Evidence: `~/deckwire-phase0/test2/<time>-disablesleep/` (`summary.txt` first).

### Pass / fail

| Result | Condition over the 15 minutes with the lid closed |
|---|---|
| **PASS** | No Sleep or DarkWake lines in the window, the Punktfunk virtual display online in every lid-closed sample, the picture kept updating, received fps within 3 fps of the lid-open reading, thermal pressure never above 1 (moderate) |
| **PASS with heat** | As PASS, but thermal pressure reached 2 (heavy) or more: works, note it for Phase 3 |
| **FAIL** | The Mac slept, the stream froze or dropped, the **virtual display** went offline, or fps collapsed |

The total number of displays drops when the lid closes (the built-in panel goes offline). That is
expected and is not a fail.

### Fallback: dummy-plug variant

Plug in the HDMI dummy plug, so the Mac has a "real" external display (Apple's supported
clamshell mode). Run `sudo phase0/test2-lid/lid_closed_test.sh --no-apply --label dummy`
(changes nothing, only logs) and repeat steps 1 to 5. Apple's clamshell mode also expects a
keyboard and mouse; if the Mac sleeps with the dummy plug alone, plug in a USB keyboard or mouse
and repeat once (the deckwire gadget will provide both later).

---

## Test 3: one gadget carrying network and controller, and at what speed?

**Why:** the plan puts video (network), the controller and mouse/keyboard on one USB gadget.
Unknowns: does macOS accept a DualSense that also has a network interface, does the Deck's port
train at USB 3 speed in device mode, and how fast is the Mac to Deck direction (the one video
uses), which can be several times slower than the reverse on some gadget controllers.

**Deck side:** `deck-plugin/bin/deckwire-gadget` (root, Desktop Mode, no Decky):

```sh
sudo deck-plugin/bin/deckwire-gadget up --functions dualsense --speed high-speed --identity sony --no-net
sudo deck-plugin/bin/deckwire-gadget status
sudo deck-plugin/bin/deckwire-gadget down
```

`up` stays in the foreground until Ctrl-C: run it in one Konsole tab and everything else in a
second tab. Closing that Konsole tab also stops it cleanly. `up` refuses (exit 1) while the
deckwire Decky plugin or another `up` owns the cable: turn the plugin's cable/controller use off
(or run `down`) first; `status --json` shows the current `owner`. If `down` cannot stop the owner
within 10 s it exits 1 and leaves the gadget alone. With `--net` (the default) the Deck takes **10.77.90.1** and serves DHCP, and the Mac
should get **10.77.90.2**. The neutral identity is USB id `1d6b:0104`. Without `--grab` the Deck's
controls are not taken, which is right for enumeration and speed tests.

**Mac side:** `phase0/test3-gadget/mac_usb_check.sh LABEL [--deck-ip 10.77.90.1] [--vid 0x1d6b]` records
the USB entry and negotiated link speed (ioreg `USBSpeed`: 2 = high speed 480 Mbit/s, 3 =
SuperSpeed 5 Gbit/s, 4 = SuperSpeed+ 10 Gbit/s), the HID interfaces (gamepad, mouse, keyboard),
whether a new network interface appeared and what address and DHCP server it got, a ping, and the
GameController framework's view (`gc_list`: vendor name, product category, DualSense or not).
It changes nothing.

**Throughput:** `phase0/test3-gadget/nettest.py`, server on the Deck, client on the Mac. It runs TCP
each way, then UDP at 150, 300, 500 and 1000 Mbit/s each way, 10 s per test, in two patterns:
*smooth* (evenly paced) and *frames* (each 1/90 s frame's bytes sent back to back, as video does).
Results are per direction; the Mac to Deck rows are the video direction. Every row shows both
ends' CPU use (100 = one core); if one end sits near 100, Python is the limit, not the link.
About 4 minutes per run. If macOS asks whether Python may accept incoming connections, allow it.

### Steps

0. Cable unplugged, on the Mac: `phase0/test3-gadget/mac_usb_check.sh baseline`
1. Plug the USB 3 cable in. If macOS asks "Allow accessory to connect?", click **Allow** (note that
   it asked). macOS may ask **again for every new identity or function set** (each row below);
   unanswered, the device never enumerates, so watch for the prompt on every row. When the
   keyboard function first appears, macOS will probably open **Keyboard Setup Assistant**: close it
   (or follow it; either is fine) and note that it appeared.
2. For each row of the matrix below, in order:
   - Deck tab 1: `sudo deck-plugin/bin/deckwire-gadget up <flags>`
   - Deck tab 2: `sudo deck-plugin/bin/deckwire-gadget status` and
     `sudo phase0/test3-gadget/deck_snapshot.sh <label>`
   - Mac: `phase0/test3-gadget/mac_usb_check.sh <label> --deck-ip 10.77.90.1`
     (add `--vid 0x1d6b` for neutral rows). It waits up to 20 s for DHCP. If the summary says an
     interface has only a 169.254 address, DHCP has not finished: wait 10 s and run it again before
     calling the network missing. If `gc_list` shows no controller, check the HID section of the
     summary for a gamepad interface and run it again before calling the controller missing.
   - Rows with `ncm`: Deck tab 2: `python3 phase0/test3-gadget/nettest.py server`;
     Mac: `python3 phase0/test3-gadget/nettest.py client 10.77.90.1 --client-name mac --server-name deck --label <label> --json ~/deckwire-phase0/test3/nettest-<label>.json`
   - Write down: speed from `status`, USBSpeed from the Mac summary, controller seen (yes/no,
     category), network address (yes/no), and the nettest summary lines.
   - Deck tab 1: Ctrl-C (or `sudo deck-plugin/bin/deckwire-gadget down`).

| # | Label | `up` flags | What it answers |
|---|---|---|---|
| 1 | `ctrl-high` | `--functions dualsense --speed high-speed --no-net` | Known-good baseline: same as Deck as Controller. Must show a DualSense on the Mac |
| 2 | `ctrl-ss` | `--functions dualsense --speed super-speed --no-net` | Does the port train at 5 Gbit/s at all? |
| 3 | `ctrl-ssp` | `--functions dualsense --speed super-speed-plus --no-net` | 10 Gbit/s? |
| 4 | `ncm-high` | `--functions ncm,dualsense --speed high-speed` | Network + controller accepted? USB 2 throughput |
| 5 | `ncm-best` | `--functions ncm,dualsense --speed <fastest that trained in 2-3>` | Throughput at USB 3 (skip if 2 and 3 stayed at high speed) |
| 6 | `all-best` | `--functions ncm,dualsense,mousekbd --speed <same as 5, or high-speed>` | The full set: controller, mouse and keyboard all enumerate? Throughput unchanged? |
| 7 | `neutral` | as row 6 plus `--identity neutral` | **Only if** rows 4 or 6 lost the controller or the network: does a neutral identity fix it? |
| 8 | `usb2-cable` | as row 6, with the USB 2 cable | Optional: shows what a charging cable does |

Finish with one run of the full set with `--grab` (`up --functions ncm,dualsense,mousekbd --speed
<best> --grab`) and check on the Mac that buttons and sticks work (e.g. a game, or the Steam
controller test) and the trackpad moves the pointer in mouse mode (in mouse mode the back paddles
stay controller buttons by default). Hold ⋯ for 2 s to stop.

3. **Power** (during row 6, or while a Punktfunk stream runs over the cable): on the Deck,
   `phase0/test3-gadget/deck_power_log.sh --label all-best` for 15 minutes. It logs
   `/sys/class/power_supply` every 10 s and says whether the battery charged or drained, and how
   fast (% per hour). Write down the summary line.

### Pass / fail

| Question | PASS | FAIL |
|---|---|---|
| Combination accepted | Row 6: the Mac shows the DualSense in `gc_list` (and a game or Steam sees it), the network got 10.77.90.2, mouse and keyboard HID interfaces present | Controller missing or network missing; then run row 7 |
| Link speed | Rows 2-3 report SuperSpeed (USBSpeed 3 or 4, `status` speed `super-speed[-plus]`) | Stays at high speed (480 Mbit/s): record it; this is plan problem 1 |
| Throughput (video direction) | Mac to Deck UDP *frames* clean (under 0.1 % loss) at 300 Mbit/s or more: default-quality PyroWave at 90 Hz (147 Mbit/s) with 2x headroom | **Marginal**: clean at 150 but not 300. **Fail**: not clean at 150 |
| Power | Recorded either way: "charges at N W" or "drains N %/h" | - |

---

## Test 4: PyroWave Metal encoder round trip and timing

**Why:** the plan uses upstream PyroWave's new Metal encoder on the Mac. It is lightly supported
and has no tests. This checks that its output decodes correctly with upstream's Vulkan decoder on
the Deck, at quality matching upstream's Vulkan encoder, and how long it takes at 1280x800.

**Budgets:** bytes per frame = Mbit/s x 1,000,000 / 8 / fps, rounded down to a multiple of 4.
At 90 fps: 100 Mbit/s = 138,888 B; 150 = 208,332 B; 200 = 277,776 B; 300 = 416,664 B;
400 = 555,552 B. (`pwv1_tool.py budget --mbps 150 --fps 90` prints it.)

### Mac half

1. Make the test clip (8 s, deterministic):
   `python3 phase0/test4-pyrowave/gen_frames.py -o ~/deckwire-phase0/test4/clip.y4m --sha256`
   Expected hash for the defaults (1280x800, 90 frames):
   `93f2a025464cd08d656a42bf4ce6419a438312fff4ffbb8e44131a55756a5e5c`.
   It contains 1-pixel text, coloured text, fine line patterns, a scrolling gradient, panning
   foliage-like texture, moving sprites, a box of per-frame noise and a HUD.
   Optional real content: record WoW with macOS screen recording, then
   `ffmpeg -i capture.mov -an -frames:v 180 -vf "scale=1280:800:flags=lanczos:out_range=full,format=yuv420p" -color_range pc -f yuv4mpegpipe wow.y4m`
   (ffmpeg from Homebrew or elsewhere; any 8-bit 4:2:0 y4m works).
2. Build: `phase0/test4-pyrowave/mac/build.sh` (clang++ only). It copies upstream `metal/` from
   `.upstream/pyrowave` into `phase0/test4-pyrowave/mac/build/`, applies the RDO-saving clamp the
   Mac host ships (mac-host series patch 2, `mac-host/patches/0002-*`), and builds
   `pw_metal_bench`. The clamp is a guard that keeps the Metal and Vulkan rate control identical;
   at the pinned PyroWave commit it never changes a value (`mac-host/README.md`, "Patch 2 is a
   guard, not a fix"). The bench prints and records which encoder it runs (`encoder_variant` in
   `manifest.json` / `summary.json`).
3. **GPU idle run.** Quit WoW and other GPU-heavy apps, then:
   `phase0/test4-pyrowave/mac/pw_metal_bench ~/deckwire-phase0/test4/clip.y4m --out ~/deckwire-phase0/test4/metal-idle --label idle`
   About 2 minutes. For each bitrate it (a) encodes every clip frame from an NV12 full-range
   IOSurface (the format ScreenCaptureKit delivers), writes `metal_<N>mbps.pwv1`, decodes each frame
   back on the Mac with the Metal decoder and prints a PSNR (a self-check only), then (b) times 900
   frames after 60 warm-up frames, paced at 90 fps and back to back, with each frame's GPU time.
   Every frame's size is read from the encoder before packetizing: frames over budget are counted,
   and a frame that ran past the GPU buffer stops the run with an "encoder overshoot" error. Neither
   is expected (the overshoot was shown unreachable at this commit); the check is cheap and would
   catch a wrong analysis. If it fires, that is a FAIL result, not a broken kit. At the end it runs one separate short pass with per-pass
   GPU timestamps (`--no-pass-report` skips it). It prints the GPU utilisation it saw before
   starting (if macOS reports it).
4. **Contended run.** WoW in the game world (frame limit 90), then the same command with
   `--out ~/deckwire-phase0/test4/metal-wow --label wow-running`.
5. Structure check, on the Mac:
   `python3 phase0/test4-pyrowave/pwv1_tool.py inspect ~/deckwire-phase0/test4/metal-idle/metal_150mbps.pwv1 --budget 208332 --deep`
   must end `RESULT OK`.
6. Write down from the final table: for each bitrate and mode the `total ms` median, p99 and max,
   the GPU ms, and the `over budget` count; and the self-check PSNR.
7. Optional comparison with stock upstream: `UNPATCHED=1 phase0/test4-pyrowave/mac/build.sh`, then
   run `phase0/test4-pyrowave/mac/pw_metal_bench_unpatched` with `--out ~/deckwire-phase0/test4/metal-unpatched --label unpatched`.
   Expect the same frame sizes and quality as the patched build (the clamp never fires at this
   commit). An over-budget frame or an overshoot stop there would mean the guard matters after
   all: note it, it is not a test-4 fail.

### Deck half

1. Build upstream's Vulkan tools in a distrobox (SteamOS has no compiler):
   ```sh
   distrobox create --name pwbuild --image docker.io/library/ubuntu:24.04
   distrobox enter pwbuild
   sudo apt-get update && sudo apt-get install -y build-essential cmake ninja-build git python3 mesa-vulkan-drivers libvulkan1 vulkan-tools
   cd <where you cloned it>/macos-on-ios-public/deckwire     # your home folder is shared with the distrobox
   phase0/test4-pyrowave/deck/build_pyrowave.sh ~/deckwire-phase0/pyrowave-build
   ```
   15 to 30 minutes. Run the decode steps below inside the same distrobox (it sees the Deck's GPU
   through RADV; `vulkaninfo --summary` should name the Deck's AMD GPU and RADV). Check with
   `ls ~/deckwire-phase0/pyrowave-build/build/pyrowave-*`.
2. Make the same clip on the Deck and check the hash matches the Mac's:
   `python3 phase0/test4-pyrowave/gen_frames.py -o ~/deckwire-phase0/test4/clip.y4m --sha256`
   (for a WoW capture, copy `wow.y4m` instead).
3. Copy the Mac's `metal-idle` folder to `~/deckwire-phase0/test4/` on the Deck. Easiest: on the
   Mac, `cd ~/deckwire-phase0/test4 && python3 -m http.server 8000` (Ctrl-C it afterwards); on the Deck,
   `mkdir -p ~/deckwire-phase0/test4/metal-idle && cd ~/deckwire-phase0/test4/metal-idle && for f in manifest.json metal_100mbps.pwv1 metal_150mbps.pwv1 metal_200mbps.pwv1 metal_300mbps.pwv1 metal_400mbps.pwv1; do curl -fO http://<mac-ip>:8000/metal-idle/$f; done`
   (`<mac-ip>`: the Mac's Wi-Fi address, or 10.77.90.2 while the test 3 gadget is up).
4. Compare:
   ```sh
   cd <where you cloned it>/macos-on-ios-public/deckwire
   python3 phase0/test4-pyrowave/pwv1_tool.py compare --source ~/deckwire-phase0/test4/clip.y4m \
       --metal ~/deckwire-phase0/test4/metal-idle --bin ~/deckwire-phase0/pyrowave-build/build \
       --out ~/deckwire-phase0/test4/compare-idle
   ```
   For each bitrate it checks the Metal file's structure, decodes it with upstream
   `pyrowave-decode`, encodes the same clip at the same budget with upstream `pyrowave-encode` (the
   Vulkan reference), decodes that, computes PSNR (Y, Cb, Cr and 6:1:1 weighted) of both against
   the source, and prints a verdict table. Logs, decoded y4m files and `compare.json` go to
   `compare-idle/`. It also prints a structure check of the Vulkan reference stream (stock upstream,
   without Punktfunk's twin of the clamp guard): a reference frame over budget is worth noting but
   does not fail the Metal stream.
5. Look at the pictures:
   `python3 phase0/test4-pyrowave/pwv1_tool.py snapshot ~/deckwire-phase0/test4/compare-idle/metal_150mbps_decoded.y4m --frame 45 -o ~/deckwire-phase0/test4/metal150.png`
   and the same for `vulkan_150mbps_decoded.y4m` and `clip.y4m`; open them in Gwenview. Check text
   edges, colours, no blocks out of place, no shifted or swapped chroma.

### Pass / fail

| Result | Condition |
|---|---|
| **PASS** | On the Deck, at every bitrate: decodes without error, right frame count, looks right, weighted PSNR no more than **0.5 dB** below the Vulkan reference (and worst frame no more than 1.0 dB below); on the Mac (patched build): no frame over budget and no overshoot stop, and in the final table's **`total ms` p99 column, `paced` row, 150 Mbit/s**: at most 3 ms idle and at most 5 ms with WoW running (a 90 Hz frame is 11.1 ms) |
| **FAIL (interop)** | Decode errors, wrong frames, visible corruption, or PSNR clearly below the reference |
| **FAIL (speed)** | Correct output, but the timing limits above are exceeded |

---

## Decision table

| Result | What the project does next |
|---|---|
| T1 pass at 90 | Keep the plan: stream Punktfunk's virtual display at 90 Hz |
| T1 pass at 120 too | 120 Hz stays a Phase 4 option for 120 Hz handhelds |
| T1 fail, 1b pass | Stream the built-in panel (scaled to 1280x800); revisit lid-closed (the panel must stay on) |
| T1 fail, 1c pass | Use an HDMI dummy plug; it also answers test 2 (Apple's clamshell mode) |
| T1 fail, 1b and 1c fail | Stop and rethink: macOS capture is limited to 60 Hz for us; 60 Hz streaming only |
| T2 pass | Phase 3 applies `disablesleep` while a Deck is connected, and restores it after (needs a privileged helper) |
| T2 fail, dummy variant pass | Lid-closed use requires the dummy plug; document it |
| T2 fail, dummy fail | Lid-closed use is out of scope; the lid stays open |
| T3 combination accepted (sony) | Keep the Sony identity with network + mouse/keyboard on one gadget (Phase 2 as planned) |
| T3 rejected with sony, accepted with neutral | Use the neutral identity and a different controller profile (plan, test 3 fallback) |
| T3 rejected both ways | Network and controller cannot share a gadget on macOS; rethink Phase 2 |
| T3 SuperSpeed and Mac to Deck clean at 300+ | Full plan, including higher quality settings |
| T3 high speed only, clean at 150 not 300 | Default-quality PyroWave at 90 Hz with no headroom; no max quality, no 120 Hz, no 4:4:4 (plan problem 1). Consider 60 Hz or lower bits per pixel |
| T3 not clean at 150 | PyroWave at 90 Hz over the cable is not viable; decide between HEVC over the cable and Wi-Fi/Ethernet for video |
| T4 pass | Phase 1: wrap the Metal encoder in a Punktfunk encoder backend |
| T4 interop fail | Report upstream with the evidence; meanwhile fall back to the Vulkan encoder through a translation layer (about half the speed) |
| T4 speed fail | Same fallback, or lower the frame rate |

## Results template

Copy into `STATUS.md` ("Phase 0 results"). Result is one of pass, partial, fail, not run.

```
| Test | Result | Date | Notes |
|---|---|---|---|
| 1. Virtual display at 90 Hz | | | CADisplayLink __ Hz (CVDisplayLink __, info), capture __ fps, Deck received/presented __/__; 120: __; 1b: __; 1c: __ |
| 2. Lid closed | | | disablesleep: slept? __, virtual display stayed online __, fps open/closed __/__, max thermal pressure __; SleepDisabled restored __; dummy variant: __ |
| 3. Network + controller on one gadget, link speed | | | identity __, controller seen __, Mac got 10.77.90.2 __, link __ (USBSpeed __); Mac->Deck UDP frames clean to __, TCP __/__ Mbit/s (Mac->Deck/Deck->Mac); power: __ |
| 4. PyroWave Metal round trip and timing | | | encoder patched (clamp guard, mac-host series patch 2); decodes __, PSNR W Metal/Vulkan at 150: __/__ dB; total ms p99 paced at 150: idle __, WoW __; GPU ms __; over budget __; self-check Y __ dB |
```

Keep the evidence folders: `~/deckwire-phase0/test1..4` from both machines.

## What was verified before shipping (Linux container, 28 Nov 2026)

- `nettest.py`: full default run over loopback, both directions, all rates and patterns
  (`test3-gadget/reference/loopback_sanity.json`: TCP about 19-20 Gbit/s, UDP clean to 1000 Mbit/s).
  This only shows the tool works; it says nothing about USB.
- `gen_frames.py`: default clip generated in 8 s, viewed, hash above. Integer arithmetic only, so
  the bytes should be identical on macOS.
- `deck/build_pyrowave.sh`: built all three upstream tools from scratch.
- Upstream `pyrowave-encode` on lavapipe (Mesa 25.2.8, with `LP_NATIVE_VECTOR_WIDTH=512` for
  16-wide subgroups): all five budgets encode the default clip; every frame passes
  `pwv1_tool.py inspect --deep`, sizes within budget (`test4-pyrowave/reference/lavapipe_vulkan_encode.json`).
- Upstream `pyrowave-decode` **crashed on lavapipe** (segfault inside llvmpipe's compiled shader
  code, at every subgroup width and precision tried). So no PSNR round trip was possible here;
  the decode half is first validated on the Deck. The comparison script's logic was exercised
  with a stand-in decoder, for both the pass and the fail path.
- `pwv1_tool.py psnr` checked against itself with and without numpy (identical results), and its
  PNG output against ffmpeg's rendering.
- The ffmpeg conversion command above, with ffmpeg 6.1.
- Shell scripts: `bash -n` and shellcheck clean. The macOS scripts target bash 3.2 by review
  only (no bash 3.2 was available). The lid script was run end to end against stub macOS
  commands, with `ioreg` output in its real tree-drawing format; the lid parser was checked on
  lines with and without the `|` prefix.
- `mac/patch_metal.py`: the patched `pyrowave_msl.h` differs from upstream by exactly the lines in
  `mac-host/patches/0002`; it refuses a missing, repeated or already-applied anchor; the stock
  copy is byte-identical to upstream.
- Swift files: **not compiled or even parsed** (no Swift toolchain was usable). Objective-C++
  harness: parsed and type-checked with clang (both with and without the bench hook) against
  hand-written stub headers, which checks the harness's own code but not that the Apple API calls
  match the real SDK.

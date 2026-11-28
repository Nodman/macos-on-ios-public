# deckwire Deck plugin

> **Fork of [Deck as Controller](https://github.com/jmedina21/deck-as-controller) 0.6.8 by jmedina21,
> at commit `95ac7b9` (`95ac7b91f32f240f198140e6eb48dec9b093c340`), MIT licence.**
> Upstream's `LICENSE` and copyright notice are kept unchanged in this folder; the changes are under
> the same licence. What changed is listed below.

A [Decky Loader](https://decky.xyz) plugin that makes the Steam Deck one end of a single USB-C cable to
an Apple Silicon Mac: the Deck's port becomes one composite USB device with

- a **CDC-NCM network** interface, with the Mac's address handed out by a built-in DHCP server;
- the **DualSense** controller that Deck as Controller already presents;
- a **mouse and keyboard** on one HID interface, with the **trackpads usable as a mouse**.

**Nothing here has run on a Steam Deck or a Mac yet.** It was written and unit-tested in a Linux
container without either device. See [Device test checklist](#device-test-checklist).

## What differs from upstream

| Area | Upstream 0.6.8 | deckwire |
|---|---|---|
| Identity | Plugin "Deck as Controller", gadget `deck_as_controller`, `/run/sd-controller*`, `/run/sdcd-debug` | Plugin "deckwire", gadget `deckwire`, `/run/deckwire-bt*`, `/run/deckwire-debug`, own sleep-timer backup key and Decky component name. Both plugins can be installed side by side; don't run both at once (deckwire refuses to bind while upstream's gadget holds the port). One deckwire process owns the cable at a time (`/run/deckwire/owner.json`): the plugin and `deckwire-gadget` refuse to start, and clean-up leaves the gadget alone, while the other is running. |
| USB gadget | One HID function `hid.usb0`, `/dev/hidg0` assumed, `max_speed` high-speed | Composite: `ncm.usb0`, `hid.dualsense`, `hid.mousekbd`, any subset; speed and identity selectable; `/dev/hidgN` resolved per function; generic teardown (`py_modules/sdcd/gadget.py`) |
| Network | none | NCM interface kept away from NetworkManager, fixed address, single-lease DHCP server in pure Python (`net.py`, `dhcp.py`, `wired.py`) |
| Trackpads | DualSense touchpad only | Also a mouse: right pad pointer, left pad scroll, clicks as buttons; switch at runtime with ⋯ + R1 or in the panel (`pointer.py`, `mousekbd.py`) |
| Keyboard | none | Keyboard reports (modifiers + 6 keys, LED output report read back); "Type on the computer" box in the panel |
| CLI | none | `bin/deckwire-gadget up/down/status` for Desktop Mode, without Decky |
| Default connection | Bluetooth | USB cable (Bluetooth mode still works as upstream) |
| Panel | | New "Cable" and "Trackpads" sections; "About" shows the version only (upstream's update check asks jmedina21's releases, so it is left out) |
| Removed from the copy | | `.github/` (upstream's release workflow and issue templates), `docs/` (demo video), build output |

Unchanged on purpose: the USB-mode (DRD) switch and all its checks and UEFI-variable backup
(`usb.py` above the gadget part is byte-for-byte upstream), the controller grab and its release on
unplug, exit and crash (`--restore` at plugin load), the **hold ⋯ for 2 s** escape, the DualSense
encoding, rumble, haptics and every Bluetooth path. No new UEFI offsets were added.

## Layout

| Path | What |
|---|---|
| `main.py` | Decky backend: supervises the daemon, persists options |
| `py_modules/sdcd/daemon.py` | The daemon (system Python, root). Wired mode wiring is in `_start_usb`, `_usb_loop`, `_read_deck` |
| `py_modules/sdcd/gadget.py` | Composite gadget builder (configfs), UDC helpers, MAC derivation. All paths injectable |
| `py_modules/sdcd/mousekbd.py` | Mouse/keyboard report descriptor, report encoders, writer, LED reader, US-layout typing |
| `py_modules/sdcd/pointer.py` | Trackpad-as-mouse logic, mode router and toggle chord. Pure, no I/O |
| `py_modules/sdcd/net.py` | Address and NetworkManager handling of the NCM interface |
| `py_modules/sdcd/dhcp.py` | DHCP packet build/parse, single-lease server logic, socket service |
| `py_modules/sdcd/wired.py` | Gadget + network + DHCP as one unit, status, state file; shared by the daemon and the CLI |
| `py_modules/sdcd/options.py` | Options, defaults and which ones apply live / at restart / at next start |
| `bin/deckwire-gadget` | Standalone CLI |
| `src/` | Panel (TypeScript/React) |
| `tests/` | pytest suite (fake configfs, HID descriptor parser) |

## The USB gadget

One gadget (`/sys/kernel/config/usb_gadget/deckwire`), one configuration `c.1`, built when wired mode
starts and kept until it stops. Rebuilding it re-enumerates the device and drops the network, so
nothing that changes while connected touches it: the trackpad mode and mouse settings are handled
in userspace. Function set, speed and identity are saved when changed and apply at the next start.

| Function | configfs | What |
|---|---|---|
| `dualsense` | `functions/hid.dualsense` | Upstream's DualSense USB HID: report 0x01 in (64 bytes), 0x02 out, feature reports preloaded via `GADGET_HID_WRITE_GET_REPORT`; `report_length` 64, 1 ms interval. Interface 0, as upstream. |
| `mousekbd` | `functions/hid.mousekbd` | Report 0x10 mouse (10 bytes: 5 buttons, 16-bit X/Y, 16-bit wheel, 16-bit AC Pan), report 0x11 keyboard (9 bytes: modifiers, reserved, 6 keys), output report 0x11 LEDs (2 bytes). The IDs avoid every DualSense report ID (0x01 in, 0x02 out, ...): under the Sony identity this interface has the DualSense's VID/PID too, so a driver that opens all of its interfaces can't mistake mouse reports for controller input, and its rumble reports are never read as LEDs. `report_length` 10, 1 ms. `no_out_endpoint` 1 where the kernel has it, so LEDs arrive as SET_REPORT on endpoint 0 (one endpoint saved); without it the interface simply gets an OUT endpoint. Both paths reach `read()`. |
| `ncm` | `functions/ncm.usb0` | CDC-NCM. `host_addr` (the Mac's end) and `dev_addr` (the Deck's) derived from the Deck's DMI serial number: SHA-256 of `deckwire:ncm:<role>:<serial>`, first 6 bytes, locally administered unicast. Stable across boots, so the Mac keeps one network service. |

- **Identity** (`usb_identity`): `sony` uses the profile's DualSense / DualSense Edge VID:PID and strings
  (as upstream); `neutral` uses `1d6b:0104` (Linux Foundation, Multifunction Composite Gadget). Neutral
  exists to test whether macOS rejects "DualSense + network + extra HID"; with it, games and Steam
  will probably not treat the controller as a DualSense.
- **Function set** (`usb_functions`): any subset of `ncm,dualsense,mousekbd`; `dualsense` alone builds
  what upstream builds (plus `bcdUSB`/`max_speed` from the speed option; choose `high-speed` for an
  exact match).
- **Speed** (`usb_speed`): `super-speed-plus` (default, `bcdUSB` 0x0320), `super-speed` (0x0300),
  `high-speed` (0x0200). The kernel rewrites `bcdUSB` to match the speed it really connects at.
  **Whether the Deck's dwc3 trains at SuperSpeed in device mode at all is unverified**, and it is one
  of the project's key open questions. The status shows `current_speed` (what was negotiated) and
  `maximum_speed` (what the controller claims) from `/sys/class/udc/<udc>/`.
- With `ncm` in the set the device descriptor says Miscellaneous / Common Class / IAD (0xEF/0x02/0x01),
  since NCM uses an interface association. Without it, class stays 0 as upstream.
- `/dev/hidgN` for each HID function comes from the function's `dev` attribute (major:minor) via
  `/sys/dev/char/<major:minor>/uevent`, falling back to `hidg<minor>`. Nothing assumes `hidg0`.
- Teardown walks the gadget: unbind, unlink every link in every configuration, remove configuration
  strings and configurations, every function, gadget strings, `os_desc` links, then the gadget.
- If another gadget holds the UDC (for example upstream's), binding fails with a clear message.

## Trackpads as a mouse

Two modes, switchable while connected without touching the gadget:

- **touchpad** (default, upstream behaviour): the pads are the DualSense touchpad.
- **mouse**: the pads drive the mouse function; the DualSense reports no touches, no pad positions
  and no touchpad click.

| Mouse mode | Does |
|---|---|
| Right pad | Moves the pointer |
| Right pad click | Left button (hold and move = drag) |
| Left pad | Scrolls (up/down and left/right) |
| Left pad click | Right button (hold it and move on the right pad = right-drag, e.g. a game camera); scrolling pauses while it's held |
| Everything else, including L4 / R4 / L5 / R5 | Still the DualSense |

With the option `mouse_back_buttons` (off by default, so the paddles stay controller buttons):
L4 / R4 are back / forward (buttons 4 / 5) and L5 / R5 the middle button, and the DualSense no
longer sees those four. Without it there is no middle button.

**Switching:** hold **⋯** and press **R1** (option `toggle_chord`: R1, L1, R3, L3, View, Menu or off),
or use the panel. The chord button is hidden from the Mac until released, the ⋯ press that made the
chord does not toggle the screen, and **holding ⋯ for 2 s still stops** controller mode. Feedback: two
haptic ticks for mouse, one for touchpad. Wired only; Bluetooth keeps upstream's ⋯ behaviour exactly.

Motion (all in `pointer.py`, defaults in `PadSettings`):

- relative motion from the change in absolute position; every touch-down re-anchors and the first
  2 reports only settle, so landing a finger never moves the pointer;
- jitter deadzone of 40 pad units (of 65536) around the anchor; slow motion still passes in steps;
- a jump over 12000 units in one report (a missed lift) re-anchors instead of flinging;
- motion is ignored for 60 ms around a pad click press or release (pressing moves the finger);
- sub-count remainders accumulate, and are dropped on lift; at the pad edge the position saturates,
  so motion just stops;
- `pointer_speed` 1.0 = the pad's width is 1024 counts (roughly an 800 CPI mouse moved 32 mm);
- `pointer_accel` 0.5 = up to +50 % gain, ramping linearly from 0.5 to 4 pad widths per second.
  Kept mild because macOS adds its own pointer acceleration;
- `scroll_speed` 1.0 = the pad's height is 16 wheel detents; each step keeps to its main axis
  (|dy| ≥ 2|dx| scrolls only vertically, and the reverse) so vertical scrolling doesn't pan;
- finger up = wheel up, finger right = pan right. macOS's default "natural scrolling" flips both,
  which feels like its own trackpad. `scroll_invert` flips them here as well.

Haptics: the click tick from upstream (`pad_haptics`) also plays for mouse clicks.

Not implemented (later): tap-to-click, momentum scrolling, a Resolution Multiplier for smooth
high-resolution scrolling (the 16-bit wheel and pan fields leave room for it), haptic ticks while
scrolling, keys mapped to controller buttons.

## USB network

- Subnet `10.77.90.0/30`: the Deck is `10.77.90.1`, the Mac `10.77.90.2`. Chosen to stay out of
  192.168/16 and 172.16/12 (home routers, hotspots, Docker's default pools) and the common 10.0.x,
  10.1.x and 10.10.x; a /30 overlaps as little as possible, and a Mac VPN that routes all of 10/8
  still loses to this directly connected, more specific route.
- NetworkManager is kept off the interface before it exists: a runtime-only file
  `/run/NetworkManager/conf.d/90-deckwire-usb.conf` with `unmanaged-devices+=mac:<dev_addr>`, then
  `nmcli general reload conf`; once the interface exists, `nmcli device set <if> managed no`. Both are
  best effort. Then `ip addr flush`, `ip addr add 10.77.90.1/30`, `ip link set up`.
- DHCP server (`dhcp.py`): UDP 67 on the NCM interface only (`SO_BINDTODEVICE`, plus an `IP_PKTINFO`
  check per packet). One lease, 24 h, renewal at 12 h. It sends only the subnet mask and lease times:
  **no router and no DNS server**, so the Mac keeps its own internet connection. The first client gets
  the lease; another is ignored or NAKed while it is held; a new cable connection (carrier up) starts
  over. Requests for other addresses are NAKed so a Mac remembering an old address starts over
  immediately; requests naming another server are left alone.
- Clean-up: on stop the DHCP server ends, then the gadget (and with it the interface and its
  address) is removed, and only then is the NetworkManager file removed and NM reloaded, so NM never
  sees a usb0 it may manage. Each process undoes only what it set up itself. Unplugging the cable keeps
  everything in place; the interface just loses carrier, and the next connect starts a new lease.

## Status

The daemon's state event carries `wired`:

```json
{"gadget": {"functions": ["ncm", "dualsense", "mousekbd"], "speed": "super-speed-plus",
            "identity": "sony", "vendor_id": "054c", "product_id": "0df2",
            "host_mac": "…", "dev_mac": "…"},
 "udc": "dwc3.1.auto", "udc_state": "configured",
 "speed": "high-speed", "udc_max_speed": "super-speed",
 "net": {"ifname": "usb0", "up": true, "deck_ip": "10.77.90.1", "mac_ip": "10.77.90.2",
         "prefix": 30, "carrier": true, "operstate": "up", "leased": true, "client_mac": "…"}}
```

plus `mouse_available` and `keyboard_leds`. The same status (with the owner's pid) is written to
`/run/deckwire/link.json` by the process that owns the cable (`/run/deckwire/owner.json`), so another component can find the
Mac's address (`net.mac_ip` once `net.leased`) to launch the stream client against.

## CLI: `bin/deckwire-gadget`

Runs as root in Desktop Mode without Decky (system Python). The hardware test kit calls exactly these
names.

```sh
sudo bin/deckwire-gadget up [--functions ncm,dualsense,mousekbd] \
     [--speed high-speed|super-speed|super-speed-plus] [--identity sony|neutral] \
     [--net | --no-net] [--grab] [--pad-mode touchpad|mouse] [--profile dualsense|dualsense_edge]
sudo bin/deckwire-gadget status [--json]
sudo bin/deckwire-gadget down
```

- `up` builds and binds the gadget; with `--net` (default) it configures the interface and serves
  DHCP. It prints the status as JSON, stays in the foreground until Ctrl-C, SIGTERM, SIGHUP
  (Konsole closed, ssh dropped) or `down`, and removes everything when it ends, including after a
  failed start. It refuses to start while the plugin (or another `up`) owns the cable.
  Exit codes: 0 ok, 1 failed, 2 bad arguments.
- Without `--grab` the Deck's controller is never touched, so `up --functions ncm --no-net` is a pure
  enumeration / link-speed test. With `--grab` it runs the full daemon (needs the system Python's
  `dbus` and `gi`, as the plugin does); hold ⋯ for 2 s to stop.
- `down` stops the cable's owner (a running `up`, or the plugin's daemon, via `owner.json`), waits
  for it to clean up, then gives the controller back to usbhid and removes anything a crashed owner
  left behind. If the owner doesn't stop within 10 s it leaves its gadget alone and exits 1.
- `status` reads sysfs live, the owner from `owner.json` and the lease from `link.json`.

## Installing on a Deck (UNTESTED)

These steps follow upstream's and have not been tried with this fork.

1. Build the zip on any machine with Node and pnpm: `pnpm install && scripts/package.sh`
   (needs `rsync` and `zip`) → `out/deckwire.zip`.
2. On the Deck, in Game Mode: **⋯ → Decky → ⚙ → General → Developer mode** on, then
   **Developer → Install Plugin from ZIP File** and pick `deckwire.zip`. Turn off Deck as Controller
   if it is installed.
3. Turn on USB mode from the plugin (same switch as upstream: Deck OLED BIOS F7G0114 only; other BIOS
   versions show the manual BIOS steps). The Deck restarts.
4. Open deckwire, check the "Cable" options, turn on **Use as controller**, plug in the Mac.

Or, for testing in Desktop Mode: copy this folder to the Deck and run `sudo bin/deckwire-gadget …`.
To debug, `sudo touch /run/deckwire-debug` before starting; logs are in Decky's plugin log.

## Development

```sh
pytest                      # in this folder; Python 3.11+, no device needed
pnpm install && pnpm typecheck && pnpm build
```

The tests run the gadget builder against a fake configfs that enforces configfs rules (attributes
only where the kernel makes them, no rmdir while linked or bound), parse both HID report descriptors
and decode the reports the code writes, cover the trackpad logic, the DHCP exchange, the network
commands, the CLI interface, and the daemon's report loop (with D-Bus and GLib stubbed out).

## Device test checklist

For the owner, on the real Deck and Mac. Nothing below has been observed yet.

**Gadget and enumeration** (`sudo bin/deckwire-gadget up --no-net …`, then `status`)

- [ ] `--functions dualsense --speed high-speed`: behaves exactly like Deck as Controller (Mac sees a
      DualSense Edge in System Information; games and Steam work; rumble works).
- [ ] Default (all three, `super-speed-plus`, sony): System Information shows the DualSense **and** the
      Mac still treats it as a game controller (GameController-based game, Steam).
- [ ] Same with `--identity neutral`: is the controller still usable? Note which.
- [ ] macOS "Allow accessory to connect?" prompt appears and accepting it is remembered.
- [ ] Keyboard Setup Assistant: macOS will most likely open it on first connect, since the
      gadget has a keyboard it doesn't know (either identity). Close it or finish it once; note
      whether it comes back on every connect.
- [ ] With the Sony identity: Steam / SDL / games don't treat the mouse/keyboard interface as a
      second controller, and rumble still works.
- [ ] `status`: `speed` (negotiated) and `udc_max_speed` with a USB 3 C-to-C cable, and with a USB 2
      cable. **SuperSpeed in device mode is the key open question.** Also System Information's speed.
- [ ] `ls /dev/hidg*` matches what `status` and the log say for each function.
- [ ] `down` removes everything (`ls /sys/kernel/config/usb_gadget` empty) and the Deck's controls
      work again in Steam.

**Network** (`sudo bin/deckwire-gadget up`)

- [ ] A new network service appears on the Mac and gets 10.77.90.2 by DHCP with no configuration.
- [ ] The Mac's default route and DNS stay on Wi-Fi/Ethernet (`route get default`, `scutil --dns`).
- [ ] `ping 10.77.90.1` from the Mac; `ping 10.77.90.2` from the Deck.
- [ ] NetworkManager leaves `usb0` alone (`nmcli device` shows it unmanaged; no "Wired connection").
- [ ] Unplug and replug: the Mac gets the same address again; `status` shows link down then up.
- [ ] `iperf3` both directions; record numbers with the negotiated speed.
- [ ] The MAC addresses (and the Mac's network service) stay the same after a Deck reboot.

**Trackpads and keyboard** (plugin, or `up --grab --pad-mode mouse`)

- [ ] Mouse mode: pointer moves smoothly, no drift with a resting finger, no jump when landing.
- [ ] Right click on the left pad, drag with the right pad click held, right-drag (WoW camera).
- [ ] Scrolling direction and speed feel right with macOS natural scrolling on and off; horizontal
      scrolling works.
- [ ] With "Back buttons as mouse buttons" on: back/forward/middle on L4/R4/L5/R5; off (default): the paddles stay DualSense Edge paddles in mouse mode.
- [ ] Close Konsole (or drop ssh) during `up --grab`: the Deck's controls come back to Steam and
      `status` shows no gadget.
- [ ] Start the plugin while `deckwire-gadget up` runs (and the other way round): the second one
      refuses with a message and the first keeps working.
- [ ] ⋯ + R1 switches modes (double/single tick); the DualSense touchpad stops reporting touches in
      mouse mode; R1 doesn't reach the game.
- [ ] Hold ⋯ 2 s still stops and returns the controls to Steam, in both modes.
- [ ] Caps Lock on the Mac: `keyboard_leds` in the plugin log/state follows it.
- [ ] "Type on the computer" types text (US layout) into a Mac text field.
- [ ] Haptic tick on pad clicks in mouse mode.

**Safety**

- [ ] Unplug mid-session, stop from the panel, kill the daemon: the controller always returns to Steam.
- [ ] Plugin reload after a crash (`--restore`) removes a leftover gadget and NM file.
- [ ] Turning USB mode off and on from the plugin still works exactly as upstream.

## Licence

MIT, see `LICENSE` (Copyright (c) 2026 jmedina21). deckwire's changes are under the same licence.
Steam and Steam Deck are trademarks of Valve Corporation; PlayStation and DualSense of Sony
Interactive Entertainment; Mac of Apple. Not affiliated with or endorsed by any of them.

# USB-C link-layer options: Apple Silicon MacBook Pro (M5, macOS 26) <-> Steam Deck (LCD/OLED, SteamOS 3.x)

Research date: 2026-11-26. Scope: only how the two machines exchange data over a cable (plus a short wireless comparison). "Verified" = stated by the linked source; "Inference" = my reasoning; nothing here was tested on hardware by me.

Reading guide: there are two distinct single-cable USB topologies, and they are easy to confuse:

- **Topology A - Deck is USB host, Mac is USB device.** Apple Silicon Macs enumerate as an Apple-private CDC-NCM network device (`05ac:1901..1905`, product string "Mac") when plugged into a host. Needs a Linux `cdc_ncm` with the Apple-Mac quirk on the Deck. No BIOS change on the Deck in principle.
- **Topology B - Mac is USB host, Deck is USB device (gadget).** Needs the Deck BIOS set to DRD, dwc3 in peripheral role, and a configfs gadget (NCM for networking, optionally HID etc.). macOS binds its built-in class driver.

---

## 1. What exactly is the Steam Deck's USB-C port (LCD vs OLED)? Any video input?

### Takeaway
Both models have a single USB 3.2 Gen 2 (10 Gbps) USB-C port with DisplayPort 1.4 Alt-mode **output** and 45 W PD 3.0 charging; Valve lists no USB4, no Thunderbolt and no video input on either. The models differ in panel (60 Hz LCD vs up-to-90 Hz HDR OLED), battery (40 vs 50 Wh) and radio (Wi-Fi 5 vs Wi-Fi 6E), not in the port.

### Cited Findings
- LCD spec page: "USB-C with DisplayPort 1.4 Alt-mode support; up to 8K @60Hz or 4K @120Hz, USB 3.2 Gen 2"; 1280x800 IPS LCD, 60 Hz; "PD3.0 Type C power supply, 45W"; "40Whr battery. 2 - 8 hours of gameplay"; Wi-Fi "Dual-band ... 2.4GHz and 5GHz, 2 x 2 MIMO, IEEE 802.11a/b/g/n/ac"; Bluetooth 5.0. No mention of Thunderbolt, USB4 or video input — [Valve, Steam Deck tech specs (LCD)](https://www.steamdeck.com/en/tech/deck)
- OLED spec page: "Display port over Type C; up to 8K @60Hz or 4K @120Hz, USB3 gen 2"; "1280 x 800 x RGB", "up to 90Hz", HDR OLED 1,000 nits peak; "PD3.0 Type C power supply, 45W" (2.5 m cable); "50Whr battery. 3-12 hours of gameplay"; "Tri-band Wi-Fi 6E radio, 2.4GHz, 5GHz, and 6GHz 2 x 2 MIMO, IEEE 802.11a/b/g/n/ac/ax"; Bluetooth 5.3. No mention of Thunderbolt/USB4 — [Valve, Steam Deck tech specs (OLED)](https://www.steamdeck.com/en/tech/oled)
- Same port description appears in Valve's press tech-spec PDF — [Valve techspecs PDF](https://cdn.steamstatic.com/steamdeck/images/press/techspecs/steamdeck_techspecs.pdf)
- A secondary site, citing Valve's spec page, states the Deck's port is USB 3.2 Gen 2 rather than USB4 on both LCD and OLED — [tech-insider.org](https://tech-insider.org/usb4-vs-thunderbolt-4-vs-thunderbolt-5-2026/)

### Inferences
- DisplayPort Alt-mode on the Deck is source-only (the spec pages describe it only as output to external displays); there is no DP-in, HDMI-in or capture path. A Mac's DP Alt-mode/Thunderbolt video output plugged into the Deck does nothing useful. Any "Deck as display" design must carry the image as *data* (USB networking / bulk transfer) and decode or blit it on the Deck.
- Because the port tops out at USB 3.2 Gen 2x1, the physical ceiling for any single-cable scheme is 10 Gbps line rate, and only if the cable is a full-featured USB 3.x Type-C cable (see Section 9).

### Gaps
- I did not find a Valve statement that literally says "no video input"; the conclusion rests on its absence from both spec pages and on DP Alt-mode being described only as output.
- No teardown source was fetched for the Type-C/PD controller part numbers.

---

## 2. Can the Steam Deck act as a USB device/gadget (Topology B)?

### Takeaway
Yes on the LCD model, with caveats: a BIOS option ("USB Dual-Role Device": DRD vs XHCI) exposes the Synopsys dwc3 dual-role controller, and community projects use the stock SteamOS kernel's gadget stack (configfs/libcomposite + NCM/ECM/EEM/RNDIS/HID/MTP functions) to make the Deck a USB Ethernet device, an MTP device, or a HID gamepad/keyboard/mouse. It is an unsupported, firmware-version-sensitive feature that has repeatedly broken across BIOS/SteamOS updates; OLED-specific confirmation of working gadget mode was not found.

### Cited Findings
BIOS / controller
- BIOS path: power off, hold Volume Up + Power, then Setup Utility > Advanced > USB Configuration > USB Dual-Role Device > select DRD instead of XHCI. "Without it, it's impossible to create USB gadgets, since the USB controller can only act as a host" — [dafta/DeckMTP README](https://github.com/dafta/deckmtp)
- Same path given by the deckjoy project ("USB Dual Role Device" -> DRD) — [Lucaber/deckjoy](https://github.com/Lucaber/deckjoy)
- Steam Community thread (2022-2023): a user reports that after selecting DRD the Deck "works like an Android device" over USB (MTP via DeckMTP); another user says firmware 113 "actually defaults to DRD"; another says DRD has "no drawbacks", the port still runs at up to 10 Gbit/s and DP Alt-mode output still works — [Steam Community, "Transferring data via USB cable?"](https://steamcommunity.com/app/1675200/discussions/0/3273565933119355610)
- The option exists on the OLED BIOS too: an OLED owner advises changing "Advanced > USB Configuration > Dual Role Device from 'DRD' to 'XHCI'" when the OLED Deck does not power external USB devices (implies DRD was the active setting on that OLED unit) — [X post by @TDeckverse, Nov 2023](https://x.com/TDeckverse/status/1728444845918765190)
- Side effects of DRD reported by the DeckMTP author: Windows has no DRD drivers for the Deck (USB ports unusable under Windows in DRD); some users cannot boot from USB with DRD enabled; both revert by switching back to XHCI — [dafta/DeckMTP README](https://github.com/dafta/deckmtp)
- Regression report (Bazzite, BIOS F7A0118/0119 + kernel 6.5.11): leaving USB DRD on resulted in no USB communication at all on the USB-C port — [freedesktop drm/amd issue #2984 (title/summary via search; page itself is bot-blocked)](https://gitlab.freedesktop.org/drm/amd/-/issues/2984)
- Several Steam Community threads report that switching DRD -> XHCI fixed external drives / USB-C devices not being detected — [Steam Community thread](https://steamcommunity.com/app/1675200/discussions/0/4038102480393384316)

Kernel / gadget framework on SteamOS
- dafta's `usb-ether.sh` (the reference "Deck as USB Ethernet gadget" script): runs as root; on start it unbinds PCI device `0000:04:00.3` from `xhci_hcd` and binds it to `dwc3-pci`, loads `libcomposite`, `usb_f_ncm`, `usb_f_ecm`, `usb_f_eem`, `usb_f_rndis`, builds a configfs gadget at `/sys/kernel/config/usb_gadget/g.1`, and writes the UDC name from `/sys/class/udc`. Options: `-n` = CDC-NCM ("for OSX and iOS" per the usage text), `-c` = CDC-ECM (default), `-e` = CDC-EEM, `-r/-R` = RNDIS on/off. It configures two configurations (CDC and RNDIS, with Microsoft OS descriptors), assigns 192.168.100.1/24 (usb0) and 192.168.101.1/24 (usb1), runs DHCP servers and NATs through wlan0 — [dafta gist: Steam Deck USB Ethernet](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed)
- The script declares `bcdUSB 0x0200` (USB 2.0 descriptors), idVendor 0x3000 / idProduct 0x28DE, MaxPower 250 — [same gist](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed)
- A user's `lsmod` on SteamOS beta (BIOS F7A0131) showed `dwc3`, `roles`, `ulpi`, `udc_core`, `dwc3_pci` loaded - i.e. these modules ship in Valve's kernel — [gist comments, Aug 2024](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed)
- The manual xhci-unbind/dwc3-pci-bind step was introduced because BIOS F7A0120 stopped switching roles on its own ("the following commands were needed to make gadget mode work on BIOS F7A0120") — [gist (via search summary)](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed)
- Stability timeline in the gist comments: BIOS 120 "finicky"; Sep 2024 a user reports the script stopped working after a SteamOS update and that a reboot removes the gadget; the author says "Valve isn't focused on DRD"; Jan 2025 works with latest BIOS+SteamOS toward Windows after a DHCP fix (Windows uses the RNDIS subnet 192.168.101.x); May 2025 a Windows 11 user gets errors and nothing enumerates; Dec 2025 a user confirms it works toward a Nobara Linux PC with `start -c` — [gist comments](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed)
- One commenter's stated goal was lower Steam Link latency over the USB link; the author replied the script/plugin "should help" (no measurements given) — [gist comments, Sep 2024](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed)

Real-world gadget projects
- deckjoy: "connects the Steam Deck to a PC as a USB game controller, keyboard, and mouse", no drivers on the PC; requires DRD in BIOS and a password for the `deck` user (needs root); installed as a non-Steam game — [Lucaber/deckjoy](https://github.com/Lucaber/deckjoy)
- DeckMTP: Decky Loader plugin exposing the Deck as an MTP device over USB; requires DRD — [dafta/DeckMTP](https://github.com/dafta/deckmtp)
- Hackaday covered a Steam Deck emulating a USB printer via gadget mode (Jan 2023) — [Hackaday](https://hackaday.com/2023/01/31/steamdeck-become-printer)
- Generic kernel reference for the gadget API (device-side controller driver under function drivers; network gadgets use the net subsystem; user-mode access via gadgetfs/FunctionFS) — [kernel.org USB Gadget API](https://docs.kernel.org/driver-api/usb/gadget.html)
- Counter-view commonly given on the Steam forums: by default the Deck "does not support the correct USB mode ... to be identified to another computer as a 'usb device'" - i.e. it is host-only unless DRD is enabled — [Steam Community thread](https://steamcommunity.com/app/1675200/discussions/0/4312743731819966837)

### Inferences
- Persistence: the BIOS DRD setting persists; the gadget itself is runtime configfs state and vanishes on reboot (confirmed by the Sep 2024 comment), so it must be re-created each boot. Scripts and Decky plugins live under `/home` and so survive SteamOS A/B image updates, but a systemd unit placed in `/etc` or a kernel-version-specific out-of-tree module would need care after updates. Because the functions used are in-tree modules already shipped by Valve, no read-only-root modification is needed for NCM/ECM/RNDIS/HID.
- A composite gadget for this project would be: NCM (video + control over IP) and optionally a HID function (so the Deck's controls appear to macOS as a standard gamepad with no Mac-side software), or just NCM with input sent over the network. FunctionFS would allow a fully custom bulk protocol (lowest overhead) if a custom macOS user-space USB client is acceptable.
- The BIOS IDs in every gadget success report I found are `F7A01xx`, which is the LCD ("Jupiter") BIOS family; I found no report with an OLED ("Galileo") BIOS ID. OLED gadget mode is therefore plausible (option exists, same SoC family) but unverified.
- dafta's script declares USB 2.0 descriptors (bcdUSB 0x0200), so it was not written with SuperSpeed in mind; a gadget intended for 5/10 Gbps should declare bcdUSB 0x0300/0x0320 and be checked for the negotiated speed. Whether the Deck's dwc3 actually trains SuperSpeed/SuperSpeed+ in peripheral role is unverified.

### Gaps
- I could not fetch Valve's kernel config (linux-neptune / evlaV mirror) to list `CONFIG_USB_DWC3_*`, `CONFIG_USB_CONFIGFS_F_*`, `CONFIG_USB_F_FS`, `CONFIG_USB_F_UVC`, `CONFIG_USB_F_MASS_STORAGE` explicitly. Evidence that NCM/ECM/EEM/RNDIS/libcomposite/dwc3 are shipped is indirect (the script modprobes them on stock SteamOS). UVC-gadget and mass-storage-gadget availability on SteamOS: not confirmed.
- No report found of gadget mode on SteamOS 3.8 (kernel 6.16, June 2026) or SteamOS 3.9.5 (kernel 7.2, stable since 24 Oct 2026); latest dated success is Dec 2025 (Linux host).
- No measured throughput or negotiated link speed for a Deck gadget was found anywhere.
- No report found of a Deck NCM gadget plugged into a Mac specifically (only the script's "-n for OSX and iOS" usage note).
- The freedesktop issue on DRD breakage could not be read (bot wall); its resolution is unknown.

---

## 3. Does macOS (Apple Silicon) natively host CDC-NCM / CDC-ECM / RNDIS gadgets?

### Takeaway
macOS has built-in class drivers for CDC-NCM and CDC-ECM and none for RNDIS (HoRNDIS kext is dead on Apple Silicon; only user-space replacements exist). Use a single-function NCM gadget toward the Mac: a late-2026 bug report says the DriverKit ECM driver (AppleUserECM) stalls after ~161 transmitted frames, and composite RNDIS+other gadgets confuse macOS.

### Cited Findings
- "macOS has no RNDIS driver (HoRNDIS dead on Apple Silicon/Sequoia)"; fix was to remove the RNDIS function and keep only NCM - "macOS supports CDC NCM natively" (LicheeRV Nano gadget write-up) — [solvr.dev post](https://solvr.dev/posts/e87ccf83-fbdf-47c9-88a5-54e102c363fc)
- Raspberry Pi's official `rpi-usb-gadget` uses CDC-ECM for macOS/Linux hosts and RNDIS only for Windows — [raspberrypi/rpi-usb-gadget](https://github.com/raspberrypi/rpi-usb-gadget); [Raspberry Pi news](https://www.raspberrypi.com/news/usb-gadget-mode-in-raspberry-pi-os-ssh-over-usb/)
- User-space RNDIS replacements exist because "the macOS kernel has no RNDIS driver" (TetherKit; HoRNDIS-Userspace) — [XiaoMiku01/TetherKit](https://github.com/XiaoMiku01/TetherKit); [jlikeme/HoRNDIS-Userspace](https://github.com/jlikeme/HoRNDIS-Userspace)
- ECM bug (issue opened 22 Oct 2026): with an RNDIS+ECM gadget, macOS binds its DriverKit `AppleUserECM` driver to the ECM configuration and the driver "stops transmitting after about 161 frames per enumeration" (tracked as Apple FB24614121; also measured in raspberrypi/rpi-usb-gadget#27; reproduced on an M2). Link looks up but Mac->gadget traffic stops; re-enumeration only resets the budget. Proposed fix: single CDC-NCM function, which "macOS, Linux, and Windows 11 support natively" (fix built but not yet hardware-tested at time of writing; a possible NCM lockup on Pi 5's controller is listed as a risk) — [nymble/zpod issue #15](https://github.com/nymble/zpod/issues/15)
- An ECM device that works on Linux showed as "Not connected" on a Mac Studio M1 / macOS 15.1.1; the poster cites a Zephyr discussion claiming an ECM device "must support NetworkConnection notification in order to work with MacOS". No Apple reply in the thread — [Apple Developer Forums thread 769793](https://developer.apple.com/forums/thread/769793)
- Kernel doc caveat for composite RNDIS + CDC gadgets: needs a single configuration / proper INF on Windows - the usual advice is one Ethernet function per configuration — [kernel.org gadget_multi](https://www.kernel.org/doc/html/latest/usb/gadget_multi.html)
- Linux moved gadgets from ECM to NCM partly because NCM is supported in Windows 10+ while ECM/EEM are not (Librem 5) — [Purism merge request](https://source.puri.sm/Librem5/librem5-base/-/merge_requests/342)
- macOS shows an "Allow accessory to connect?" prompt for new USB/Thunderbolt accessories on Apple silicon laptops (since macOS 13; setting under Privacy & Security: "Ask for new accessories"/"Always") — [TechCrunch](https://techcrunch.com/2022/06/07/macos-usb-accessory-security); [Seagate KB](https://www.seagate.com/support/kb/macos-asking-to-allow-accessory-to-connect/)

### Inferences
- For Topology B the gadget should be NCM-only (plus HID if wanted), send the NetworkConnection/SpeedChange notifications (Linux `f_ncm` does), and the Mac must be unlocked the first time to approve the accessory. The NIC then appears in System Settings > Network like any USB Ethernet adapter; either run DHCP on the Deck (as dafta's script does) or rely on IPv4 link-local/IPv6 link-local.
- dafta's default two-configuration layout (CDC + RNDIS) is aimed at Windows; for macOS run with `-n -R`.

### Gaps
- No Apple documentation page was found that enumerates supported USB network classes; all evidence is community/vendor. Which exact driver macOS 26 binds for NCM (kernel `AppleUSBNCM*` vs a DriverKit dext) was not confirmed.
- No iperf measurement of a Linux NCM gadget against a macOS host was found (see Section 9 for Linux-host numbers).
- Whether the AppleUserECM 161-frame bug affects macOS 26.x specifically, and whether NCM is free of it, is unverified (single report, fix untested).

---

## 4. Can the Mac itself act as a USB device toward the Deck (Topology A)?

### Takeaway
Surprisingly, yes for networking: current Apple Silicon Macs enumerate to a USB host as "Apple Inc. / Mac" (`05ac:1905`, also 1902/1903 on other models) exposing two Apple-private CDC-NCM data interfaces, and plain IP networking over them works once the host's `cdc_ncm` has the Apple quirk (mainlined in 2026). This means the Deck may be able to stay a normal USB host and still get a multi-gigabit IP link to the Mac over one USB-C cable - but nobody has reported doing this with a Steam Deck, and role negotiation on a C-to-C link between two dual-role machines is unverified.

### Cited Findings
- Kernel patch "net: usb: cdc_ncm: add Apple Mac USB-C direct networking quirk" (Alex Cheema, 29 Apr 2026): "Apple Silicon Macs expose two CDC NCM 'private' data interfaces" at VID:PID 0x05ac:0x1905, product string "Mac", interfaces 0 and 2, no interrupt status endpoint; same protocol family Apple uses on iPhone (0x12a8) / iPad (0x12ab) for RemoteXPC since iOS 17. Without the quirk `cdc_ncm` bind fails on the missing status endpoint and no netdev appears; with it, "plugging a Mac into a Linux host running the patched kernel produces two enx... interfaces", DHCP and NetworkManager shared mode work with no out-of-tree modules. "Verified empirically on a Mac Studio M3 Ultra running macOS 26.5"; author claims all current M-series Macs present the same PID — [LKML patch](https://lkml.iu.edu/hypermail/linux/kernel/2604.3/10470.html)
- Patch received Reviewed-by from Simon Horman — [LKML reply](https://lkml.iu.edu/2605.0/00508.html)
- Upstream commit `a5148bc2fa27092862ac4b9e7b5c8340d60cff34`; selected by AUTOSEL for stable trees "7.0-6.12" (May 2026). A reply notes "My M1 MacBook Air uses PID 0x1903, not 0x1905" and that Apple defines a PID range 0x1901-0x1905 for these devices — [linux-usb thread mirror](https://ratatoskr.run/linux-usb/2026/05/17005042/t); [LKML AUTOSEL](https://lkml.iu.edu/2605.2/08132.html)
- Independent blog: Mac plugged into a PC with a "USB4 cable" on a Gen 2x2-class port shows up as `05ac:1905 Apple, Inc. Mac`; the Mac's NCM control interface has 0 endpoints, so stock Linux logs `cdc_ncm ... bind() failure` and Windows' `UsbNcm.sys` fails with Code 10; with a quirked out-of-tree `cdc_ncm.ko` (repo `kanalo-shrek/apple-ncm`) the link works and `iperf3` shows "~5 Gbps" (author's target was 10 Gbps SuperSpeed Plus); link status is polled every 500 ms — [arewecooked.dev](https://arewecooked.dev/blog/mac-to-pc-usb-c-networking)
- Field report: MacBook Air 13" M3 (2024) on macOS Tahoe 26.5.2 connected USB-C-to-USB-A to a Fedora PC (kernel 7.2.0-rc3) enumerates as `05ac:1905`, "Product: Mac", and `cdc_ncm` binds interfaces 1.0 and 1.2 creating `usb0`/`usb1`. A usbmuxd udev rule that forced configuration 0 broke it / caused a re-enumeration loop until fixed — [libimobiledevice/usbmuxd issue #283](https://github.com/libimobiledevice/usbmuxd/issues/283)
- `usb-direct-transfer` (file-transfer app built on this link): targets "an Apple silicon Mac and a Linux PC, connected with an ordinary Apple USB-C charging cable"; Mac PIDs needing driver support: 1902, 1903, 1905; "Upstream Linux 7.3 includes 1902 and 1905", 1903 added separately; Ubuntu 26.04's 7.0 kernel needs a DKMS backport of `cdc_ncm`; the Mac must be awake and unlocked for the USB accessory prompt and may need Local Network permission; addressing via IPv4 link-local or manual statics (e.g. 192.168.77.1/.2); `lsusb -t` showing `480M` means the link is only USB 2.0 High-Speed — [harshakrishna15/usb-direct-transfer](https://github.com/harshakrishna15/usb-direct-transfer)
- Another community repo documents the same on Ubuntu 24.04 / kernel 6.8 with a patched driver and a /30 static subnet — [indramahkota/apple-ncm-linux](https://github.com/indramahkota/apple-ncm-linux)
- SteamOS kernel currency: SteamOS 3.8 stable (June 2026) ships Linux 6.16; SteamOS 3.9.5 stable (since 24 Oct 2026) ships Linux 7.2 — [GamingOnLinux, SteamOS 3.8](https://www.gamingonlinux.com/2026/06/steamos-3-8-is-out-with-initial-steam-machine-support-desktop-mode-upgrades-new-graphics-drivers/); [PCGH, SteamOS 3.9.5](https://www.pcgameshardware.de/SteamOS-Software-258049/News/Version-3-9-5-Stable-Linux-7-2-Gaming-PC-Steam-Deck-1557725/)

### Inferences
- Sources conflict on which mainline release first contains the Mac IDs: the app README says "Linux 7.3", while a Fedora 7.2.0-rc3 kernel already bound `cdc_ncm` to `05ac:1905`, and the commit was picked for 6.12-7.0 stable backports. Best reading: 1905 landed by 7.2 (and possibly in stable point releases), 1902/1903 slightly later. On a Deck running SteamOS 3.9.5 (Linux 7.2) a Mac with PID 1905 probably binds out of the box; this must be checked on the device (`modinfo cdc_ncm | grep -i v05ACp19`, then `lsusb -d 05ac:` and `ip -br link` with the Mac attached). Which PID an M5 MacBook Pro presents is unknown (could be any of 1901-1905).
- If the Deck's kernel lacks the ID, options are a DKMS/out-of-tree `cdc_ncm.ko` built against Valve's kernel headers (fragile across SteamOS updates and awkward on the read-only root) or a `new_id`-style bind - the latter does not work here because the quirk is in driver_info, not just the ID match. A user-space libusb NCM implementation on the Deck would avoid kernel changes.
- Every published success used a host-only port or a C-to-A cable on the Linux side, which forces the Mac into the device (UFP) role. With a C-to-C cable between a Mac (DRP) and a Deck (DRP), Type-C role resolution could make the Mac the host instead; then the Mac would see either nothing (Deck BIOS in XHCI = host-only data) or a Deck gadget (DRD + gadget configured). Forcing the wanted roles may need a PD DR_Swap from one side or a C-to-A-style trick; untested.
- The Mac-side interface for this link is not named in any source; the file-transfer app configuring manual IPv4 on "both sides" implies it is a normal, configurable network interface on macOS.
- Other long-standing Mac device-role modes (DFU/restore for Apple Configurator; Apple-silicon "Share Disk" in recoveryOS, which is SMB over the cable rather than USB mass storage) are not usable for streaming. (Unsourced background, not verified in this pass.)

### Gaps
- No Apple documentation of this "Mac as NCM device" behaviour was found; its intended purpose, supported macOS versions (only 26.5.x reports found) and stability guarantees are unknown. It is Apple-private and could change.
- No report of Mac<->Steam Deck over this path; no latency figures; only one throughput figure (~5 Gbps, single blog, image-only detail).
- Whether the Mac sources power while acting as data device toward the Deck is unknown (see Section 7).

---

## 5. Thunderbolt / USB4 networking (Thunderbolt Bridge, USB4NET)

### Takeaway
Not available with a Steam Deck: both ends must be USB4/Thunderbolt and the Deck (LCD and OLED) is USB 3.2 Gen 2 only. Some other handhelds do have USB4 and could use host-to-host USB4 networking with a Mac in principle.

### Cited Findings
- Deck port is "USB 3.2 Gen 2" / "USB3 gen 2" with DP 1.4 Alt-mode; neither spec page lists USB4 or Thunderbolt — [Valve LCD specs](https://www.steamdeck.com/en/tech/deck); [Valve OLED specs](https://www.steamdeck.com/en/tech/oled)
- ROG Ally X: 40 Gbps USB4 port (Thunderbolt-4-class docks/eGPUs) plus a 10 Gbps USB 3.2 Gen 2 Type-C port — [PCWorld hands-on](https://www.pcworld.com/article/2351490/hands-on-asus-rog-ally-x-gaming-handhelds-a-big-upgrade.html); 2025 ROG Xbox Ally X spec page — [ASUS](https://rog.asus.com/gaming-handhelds/rog-ally/rog-xbox-ally-x-2025/spec/)
- Lenovo community post states the Legion Go S has 2x USB4 ports — [Lenovo Gaming community](https://gaming.lenovo.com/legion-go/post/usb4-ports-and-why-are-they-needed-bA3ZApY1sGDZNZV)
- Conflict: one 2026 aggregator says no mainstream Windows handheld carries a *certified Thunderbolt* port (USB4 is not the same as certified TB) — [tech-insider.org](https://tech-insider.org/usb4-vs-thunderbolt-4-vs-thunderbolt-5-2026/)

### Inferences
- macOS "Thunderbolt Bridge" and Linux `thunderbolt-net` require a USB4/TB host-to-host tunnel; a USB 3.2-only peer simply falls back to USB 3 signalling, where the only networking path is the NCM mechanisms in Sections 2-4.

### Gaps
- No Apple or kernel.org source was fetched for the Thunderbolt Bridge/USB4NET requirement itself; no test of a Mac <-> USB4 handheld (Ally X / Legion Go) IP link was found.
- Original Legion Go / Legion Go 2 USB4 status: sources conflict; check Lenovo's spec sheets.

---

## 6. Alternatives over cable that need extra hardware

### Takeaway
Two USB Ethernet adapters back-to-back (or a Deck dock with Ethernet + a Mac adapter) is the boring, fully supported path: ~2.4 Gbit/s measured on a Deck with 2.5GbE RTL8156 adapters and link-local addressing, with power passthrough available via a dock. USB host-to-host "transfer" cables are a dead end for Mac<->Linux.

### Cited Findings
- Deck + two RTL8156 2.5GbE USB-C adapters, direct Cat6 link, link-local addressing set in Plasma: iperf3 "283 MiB/s" sustained over 60 s (about 2.37 Gbit/s); SMB copy to internal SSD > 220 MiB/s — [Steam Community test (May 2022, edited Mar 2023)](https://steamcommunity.com/app/1675200/discussions/0/3273566073552341795)
- USB 2.5GbE adapters showed round-trip latency "significantly higher (~5x)" than PCIe NICs in ServeTheHome testing — [ServeTheHome, Plugable 2.5GbE review](https://www.servethehome.com/plugable-2-5gbe-usb-c-and-usb-to-ethernet-adapter-review/)
- RTL8156 has three revisions (8156, 8156B, 8156BG); early 8156B adapters had performance/reliability problems on Linux that needed driver fixes — [CNX Software](https://www.cnx-software.com/2022/02/20/fixing-performance-issues-with-realtek-rtl8156b-2-5gbe-usb-dongle-in-ubuntu/)
- Most 1 GbE USB adapters use the RTL8153, which (in class mode) supports only CDC-ECM; relevant to which macOS class driver binds — [Audinate FAQ](https://www.audinate.com/learning/faqs/dvs-usb-ethernet-adaptor-choice-for-macos-systems)
- A Mac user reports Moonlight over Ethernet on both machines at about "1ms latency" (network component), much worse and less stable over Wi-Fi on an M3 Pro — [MacRumors forum](https://forums.macrumors.com/threads/16-m3-pro-poor-wi-fi-latency.2414743/)
- 5GbE USB adapters exist (e.g. WisdPi WP-UT5, RTL8157) — [ServeTheHome](https://www.servethehome.com/wisdpi-wp-ut5-5gbps-usb-c-to-5gbe-adapter-review/2/)
- Host-to-host cables: Plugable states its transfer cables are "not compatible with any macOS version, Linux, Chrome OS..."; Windows only — [Plugable KB](https://kb.plugable.com/en_US/113719-software/is-the-plugable-transfer-cable-compatible-with-mac)
- Prolific PL27A1 (USB 3.0 host-to-host bridge, "up to 5Gbps"): Linux support was added to the `plusb` driver in 2016; ThinkPenguin sells a PL27A1 cable for GNU/Linux with "no official support for any proprietary operating systems"; Prolific's brochure claims Windows and Mac OS X (PCLinq) support — [LKML plusb patch](https://lists.openwall.net/linux-kernel/2016/02/21/38); [ThinkPenguin](https://www.thinkpenguin.com/gnu-linux/usb-30-data-transfer-cable-gnulinux-tpe-3trancbl); [Prolific PL27A1](https://prolificusa.com/product/pl27a1-super-speed-usb-host-host-bridge-controller)

### Inferences
- Ethernet-adapter path summary: 1 GbE adapters give ~940 Mbit/s (enough for any compressed stream, not for raw 1280x800@60 RGB); 2.5GbE gives ~2.3-2.4 Gbit/s (enough for raw 8-bit RGB at 60 Hz and borderline at 90 Hz); 5GbE adapters on the Deck's 10 Gbps port could in principle carry raw 90 Hz. Added latency of a USB NIC pair is sub-millisecond-class and negligible next to encode/decode/display latency. (Reasoned from the figures above; not measured for this pair.)
- A Deck dock (or any USB-C PD hub with Ethernet) solves the power problem cleanly: Deck stays host, charges at 45 W through the dock, and Ethernet goes to a Mac USB/Thunderbolt Ethernet adapter. It is two adapters + an Ethernet cable rather than "one USB-C cable", but needs zero unsupported configuration on either OS. An integrated "USB-C to USB-C Ethernet crossover" (two NICs back-to-back in one cable) would look like one cable; I found no such off-the-shelf product.
- PL27A1-type cables: Linux has a driver but no current macOS (Apple Silicon/DriverKit) driver was found, so they cannot form a Mac<->Deck IP link without writing a macOS user-space driver. Not worth pursuing given NCM options.

### Gaps
- No direct measurement of Moonlight/stream latency on a Deck over USB 2.5GbE vs Wi-Fi was found.
- No current macOS driver status for PL27A1 found (only Prolific's legacy "Mac OS X" claim).

---

## 7. USB Power Delivery interplay (data role vs power role)

### Takeaway
Power and data roles are separable in USB PD (PR_Swap/DR_Swap), but with one cable the Deck can only be fed by the Mac, and I found no official figure above the ~15 W (5 V/3 A) class for a MacBook port sourcing power; the Deck expects 45 W and will show a "slow charger" warning below that. 15 W is probably enough to hold a Deck that is only decoding video but not to charge it quickly; when the Deck is a USB device it cannot also sit behind a hub/dock for power.

### Cited Findings
- Deck power input: "PD3.0 Type C power supply, 45W" (both models); batteries 40 Wh (LCD, "2 - 8 hours") and 50 Wh (OLED, "3-12 hours") — [Valve LCD specs](https://www.steamdeck.com/en/tech/deck); [Valve OLED specs](https://www.steamdeck.com/en/tech/oled)
- Sources below 45 W produce a "Slow Charger" warning on the Deck; docks can reserve part of the PD contract and cause the same warning — [Beebom](https://beebom.com/how-fix-slow-charger-warning-steam-deck); [havitsmart guide](https://havitsmart.com/blogs/guide/steam-deck-charger-slow-charging-wattage-guide)
- A report exists of a Deck stuck charging "in 15W mode" behind a USB-C KVM with PD (i.e. the Deck does run/charge from a 15 W-class source) — [Level1Techs forum](https://forum.level1techs.com/t/usb-c-kvm-switch-v3-with-usb-power-delivery-135watts-does-not-fast-charge-steamdeck-stuck-in-15w-mode/253306)
- MacBook port output: Apple's current guides give no wattage, only advising to check whether a device "needs more power than the Thunderbolt port provides" and that only the directly connected device is powered — [Apple MacBook Pro guide: Thunderbolt (USB-C) ports](https://support.apple.com/guide/macbook-pro/aside/apd7099f7e20/mac)
- Historical Apple figure (2016 Thunderbolt 3 MacBook Pro): one device up to 15 W, further devices up to 7.5 W — [MacRumors, 2016](https://www.macrumors.com/2016/10/28/macbook-pro-tb3-reduced-pci-express-bandwidth)
- Community consensus for M-series MacBooks: about 15 W for the first connected device and 7.5 W for later ones, matching the Thunderbolt/USB4 minimum (first port >= 15 W); base is 5 V up to 3 A — [MacRumors thread (M1/M2)](https://forums.macrumors.com/threads/usb-power-output-of-m1-and-m2-macbook-usb-c-thunderbolt-ports.2356508/); [MacRumors thread](https://forums.macrumors.com/threads/how-much-power-does-the-usb-c-port-in-the-macbook-pros-deliver.2158071/); [Apple Community](https://discussions.apple.com/thread/250595853)
- dafta's gadget descriptor advertises MaxPower 250 (a USB descriptor field; actual Type-C/PD power is negotiated separately) — [dafta gist](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed)
- OLED anecdote showing role sensitivity: with the BIOS in DRD an OLED Deck failed to power an external NVMe enclosure until switched to XHCI — [X post](https://x.com/TDeckverse/status/1728444845918765190)

### Inferences
- Deck average draw can be bounded from Valve's own numbers: 40 Wh / 8 h = 5 W to 40 Wh / 2 h = 20 W (LCD); 50 Wh / 12 h = about 4.2 W to 50 Wh / 3 h = about 16.7 W (OLED). Video decode + Wi-Fi off + moderate brightness sits near the low end (roughly 6-10 W), so a 15 W feed from the Mac should keep the battery level or slowly rising, with a persistent slow-charger warning. If the Mac only offers 7.5 W on that port (second device) or plain USB default current, the Deck will drain slowly.
- Topology B (Mac host / Deck device) matches the natural Type-C default: Mac = source + DFP, Deck = sink + UFP. No swap needed and the Mac's battery/charger feeds the Deck. The Mac should be on its own MagSafe/USB-C charger.
- Topology A (Deck host / Mac device) inverts the natural pairing: Type-C would initially make the host (Deck) the source, i.e. the Deck's battery would try to feed the Mac, unless a PR_Swap puts the Mac in source role while it stays data device. Whether macOS/SteamOS firmware negotiates that automatically is unknown; if not, the Deck drains faster rather than charges. This is a significant practical risk for Topology A over a single cable.
- A USB device cannot be downstream-of-itself: in gadget mode the Deck's only port is its upstream-facing port, so a hub or dock cannot be attached to it for power. Power+data splitters that would help are (a) a PD "charge-through" / power-injection adapter that sits inline, lets a charger be the PD source for the Deck and passes USB 3 data straight through to the Mac, or (b) for Topology A, an ordinary PD dock on the Deck (Deck = host, charger feeds Deck through the dock, Mac plugged into a dock downstream USB port as the NCM device). Option (b) uses only standard parts, but costs a dock and is only as fast as the dock's downstream ports (often 5 Gbps shared). I found no test report of either with a Deck.
- The M5 MacBook Pro's higher-wattage PD source profiles (if any) toward non-Apple sinks are undocumented; plan on 15 W.

### Gaps
- No official Apple number for power sourced by M4/M5 MacBook Pro ports; no report of the actual PD contract between a MacBook and a Steam Deck (which side becomes source, at what voltage/current).
- No source measuring Deck wall power while only decoding a video stream.
- No verified inline PD-injection product that preserves USB 3.x 10 Gbps data and the UFP role for the Deck.

---

## 8. For comparison: direct wireless links without a router

### Takeaway
A router-less Wi-Fi link is possible (Mac Internet Sharing as an AP with a chosen channel; Deck OLED has 6 GHz Wi-Fi 6E, LCD is 5 GHz Wi-Fi 5), but Wi-Fi adds variable latency and macOS's AWDL is a known source of periodic spikes; wired Ethernet reports are about 1 ms and stable.

### Cited Findings
- Deck LCD: dual-band 802.11ac 2x2; Deck OLED: tri-band Wi-Fi 6E 2x2 (2.4/5/6 GHz) — [Valve LCD specs](https://www.steamdeck.com/en/tech/deck); [Valve OLED specs](https://www.steamdeck.com/en/tech/oled)
- macOS Internet Sharing can create a Wi-Fi network with user-set SSID, password and channel ("Wi-Fi Options"), used by Immersed as a "Wi-Fi Direct" low-latency link to a headset; on Ventura+ the Mac needs another interface (Ethernet/iPhone) as the sharing source — [Immersed guide, Ventura+](https://immersed.helpscoutdocs.com/article/20-minimize-latency-using-wi-fi-direct-macos-ventura-or-newer); [Immersed guide, Monterey-](https://immersed.helpscoutdocs.com/article/21-minimize-latency-using-wi-fi-direct-macos-monterey-and-older)
- Moonlight on a Mac: about 1 ms over Ethernet vs noticeably worse/unstable over Wi-Fi on a 16" M3 Pro — [MacRumors forum](https://forums.macrumors.com/threads/16-m3-pro-poor-wi-fi-latency.2414743/)
- AWDL (AirDrop/AirPlay peer-to-peer Wi-Fi) causes periodic latency spikes on macOS Wi-Fi; Apple DTS likewise names peer-to-peer networking as a common cause of Wi-Fi latency problems — [AWDL write-up](https://adamlovattdevops.github.io/awdl-latency-killer/); [Apple Developer Forums](https://developer.apple.com/forums/thread/45210)
- SteamOS 3.9.5 switched the Deck's Wi-Fi backend from iwd to wpa_supplicant (relevant to any Deck-as-hotspot recipe) — [PCGH](https://www.pcgameshardware.de/SteamOS-Software-258049/News/Version-3-9-5-Stable-Linux-7-2-Gaming-PC-Steam-Deck-1557725/)

### Inferences
- Wireless is a fallback, not a substitute: a compressed 20-80 Mbit/s stream fits easily on 5/6 GHz, but jitter and AWDL channel-hopping make worst-case latency much worse than the cable options; raw video does not fit reliably.

### Gaps
- Could not confirm whether macOS 26 Internet Sharing can host on 6 GHz, or measured latency for a Mac-hotspot <-> Deck OLED link. No source on the Deck acting as a hotspot (possible via NetworkManager in Desktop Mode in principle; unverified).

---

## 9. Bandwidth math: does raw 1280x800 fit in 5/10 Gbps USB?

### Takeaway
Raw 1280x800 is 1.47 Gbit/s at 60 Hz and 2.21 Gbit/s at 90 Hz for 24-bit RGB (1.84 / 2.76 Gbit/s for packed 30-bit), which fits inside measured Linux NCM-gadget throughput at SuperSpeed (>2 Gbit/s) only marginally and fits comfortably at SuperSpeed Plus (>4 Gbit/s measured) or over the Mac's NCM device link (~5 Gbit/s reported). It does not fit USB 2.0, which is what you get with a charge-only cable.

### Cited Findings
- Linux `f_ncm` SuperSpeed/SuperSpeed Plus work (Lorenzo Colitti, Google, 2020): before the fix the gadget advertised only 851 Mbps; single-stream iperf3 gadget->Linux laptop measured above 2 Gbps on SuperSpeed and above 4 Gbps on SuperSpeed Plus; theoretical ceilings estimated about 3.86 Gbps (Gen 1x1) and about 9.35 Gbps (Gen 2x1); NCM previously did not work at all on SuperSpeed Plus gadgets; fix tested on a dwc3 gadget with a 10 Gbps link — [linux-usb patch series](https://lore.kernel.org/all/20200909104054.GA615992@kroah.com/T/); [patchwork comment](https://patchwork.kernel.org/comment/23601977); [patch 2/3](https://patchwork.kernel.org/project/linux-usb/patch/20200825055505.765782-2-lorenzo@google.com/mbox) (figures via search summaries; the patchwork page itself was bot-blocked on fetch)
- A related commit reports about 2.3 Gbps gadget->host and 720 Mbps host->gadget on SuperSpeed — [kernel commit mirror](https://github.molgen.mpg.de/mariux64/linux/commit/a176b1a2a73c9598f77f2fa3df67184321092f55.patch)
- Raising the NCM queue multiplier took single-stream iperf3 on a SuperSpeed Plus link from 1.3 to 3.2 Gbps — [linux-usb thread](https://lore.kernel.org/all/CAKD1Yr2y6L1-4gzN9FuSZO02oDJn90PnNfhcj95HpB40Xg_Rsw@mail.gmail.com/T/)
- Mac-as-NCM-device to a Linux PC host: about 5 Gbps iperf3 on a 10 Gbps-capable port — [arewecooked.dev](https://arewecooked.dev/blog/mac-to-pc-usb-c-networking)
- An "ordinary Apple USB-C charging cable" works for the Mac NCM link, and `480M` in `lsusb -t` indicates a USB 2.0 High-Speed link — [usb-direct-transfer README](https://github.com/harshakrishna15/usb-direct-transfer)
- Deck 2.5GbE adapter path: about 2.37 Gbit/s (283 MiB/s) — [Steam Community test](https://steamcommunity.com/app/1675200/discussions/0/3273566073552341795)

### Inferences
Raw frame arithmetic (1280 x 800 = 1,024,000 pixels; my calculation):

| Format | bits/px | MB per frame | 60 Hz | 90 Hz |
|---|---|---|---|---|
| RGB 8-bit (24 bpp) | 24 | 3.07 | 1.47 Gbit/s (184 MB/s) | 2.21 Gbit/s (276 MB/s) |
| BGRA/XRGB 8-bit (32 bpp, typical capture format) | 32 | 4.10 | 1.97 Gbit/s (246 MB/s) | 2.95 Gbit/s (369 MB/s) |
| RGB 10-bit packed (30 bpp) | 30 | 3.84 | 1.84 Gbit/s (230 MB/s) | 2.76 Gbit/s (346 MB/s) |
| RGB 10-bit in 32-bit words | 32 | 4.10 | 1.97 Gbit/s | 2.95 Gbit/s |
| YUV 4:2:0 8-bit (NV12) | 12 | 1.54 | 0.74 Gbit/s (92 MB/s) | 1.11 Gbit/s (138 MB/s) |
| YUV 4:2:0 10-bit (P010, 16-bit samples) | 24 | 3.07 | 1.47 Gbit/s | 2.21 Gbit/s |

- Fit check: USB 2.0 (480 Mbit/s nominal) - no raw format fits, compressed only. USB 3.2 Gen 1 (5 Gbps line, 4 Gbit/s after 8b/10b; >2 Gbit/s measured NCM) - raw NV12 fits at 60 and 90 Hz, raw 24-bit RGB fits at 60 Hz with little headroom, 90 Hz RGB is marginal. USB 3.2 Gen 2 (10 Gbps; >4 Gbit/s measured NCM, about 5 Gbit/s Mac NCM) - all rows fit, including 10-bit RGB at 90 Hz, with about 1.4x-3x headroom. 2.5GbE adapters - 24-bit RGB at 60 Hz fits; 90 Hz RGB is right at the limit; NV12 fits at both.
- The asymmetric SuperSpeed result (2.3 Gbps out of the gadget vs 720 Mbps into it) matters for Topology B: video flows host(Mac)->gadget(Deck), the slower direction in that measurement. The NCM RX path and CPU cost on the Deck's Zen 2 cores could be the bottleneck for raw video; a custom FunctionFS bulk endpoint (no Ethernet/IP framing, large transfers) would likely beat NCM for raw frames. Unmeasured.
- Raw (or lightly compressed/lossless) transport removes encoder/decoder latency but costs memcpy/USB CPU time per frame; with hardware HEVC/AV1 at 30-150 Mbit/s every link option in this document, even USB 2.0 High-Speed, has ample capacity, so the link layer only becomes the constraint if the design insists on uncompressed frames.
- Cable requirement: a full-featured USB 3.2 Gen 2 (or USB4/Thunderbolt 3+ passive) C-to-C cable is needed for 10 Gbps; Apple's bundled charge cables and most phone cables are USB 2.0-only and will silently drop the link to 480 Mbit/s. Always verify negotiated speed (`lsusb -t` on the Deck; System Information > USB on the Mac).

### Gaps
- No throughput measurement exists for the Steam Deck's dwc3 in gadget mode, nor confirmation that it links at SuperSpeed Plus (or even SuperSpeed) as a device.
- No macOS-host NCM throughput figures found; no latency (per-packet delay/jitter) measurements for any USB NCM link found. USB bulk scheduling (125 us microframes) suggests sub-millisecond transport latency, but that is theory, not a cited measurement.
- The Lorenzo Colitti figures were taken from search-result summaries of the patch thread because the patchwork/lore pages blocked automated fetching; verify the exact wording before quoting.

### Inferences: cross-option summary matrix (synthesis of all sections above; cells marked * are inference/unverified for this exact pair)

| Option | Extra hardware | Deck config | Mac config | Realistic throughput | Power to Deck | Main blocker |
|---|---|---|---|---|---|---|
| A. Deck host, Mac = Apple NCM device (`05ac:190x`) | 1 USB 3.x C-C cable | Kernel `cdc_ncm` with Mac quirk (likely present on SteamOS 3.9.5 / Linux 7.2*) | Unlock + allow accessory; set IP | about 5 Gbit/s reported to a PC host; USB 2.0 cable = 480 Mbit/s | Unclear; Deck may become power source* | Never reported with a Deck; role/power negotiation on C-to-C unknown; Apple-private |
| B. Mac host, Deck = NCM gadget (DRD + dwc3) | 1 USB 3.x C-C cable | BIOS DRD; root script each boot (configfs NCM, optional HID) | None (built-in NCM); allow accessory | >2 Gbit/s (SS) / >4 Gbit/s (SS+) on other dwc3 hardware; Deck unmeasured* | Mac sources about 15 W* (slow-charger warning) | Unsupported by Valve, firmware-fragile, OLED unverified, speed unverified |
| C. Two USB Ethernet adapters (2.5GbE) or Deck dock + Mac adapter | 2 adapters (or dock) + Cat6 | None (link-local) | None | about 2.4 Gbit/s measured on Deck; about 0.94 Gbit/s with 1GbE | 45 W via dock/PD-passthrough adapter | Not a single cable; bulkier |
| D. Thunderbolt/USB4 bridge | - | Impossible (no USB4) | - | - | - | Deck hardware |
| E. Host-to-host bridge cable (PL27A1) | Special cable | Linux `plusb` | No current macOS driver found | <= 5 Gbps nominal | None | macOS driver |
| F. Direct Wi-Fi (Mac hotspot) | None | Join hotspot | Internet Sharing AP | Compressed streams only | Deck free to charge from wall | Jitter, AWDL spikes |

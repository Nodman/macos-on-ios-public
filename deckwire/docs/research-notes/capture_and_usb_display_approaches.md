# Steam Deck as a wired display sink for an Apple Silicon Mac: capture hardware, USB display protocols, and how second-screen products work

Research date: 2026-11-26. Conventions: **[measured]** = a number someone measured (method noted); **[claimed]** = vendor/marketing or untested statement; **[unverified]** = could not be confirmed from a source read in this session. "Background" items in Inferences are from researcher prior knowledge and were NOT confirmed against a source in this session.

---

## 1. HDMI/USB-C video capture dongle plugged into the Deck (Mac video out -> UVC capture -> viewer on Deck)

### Takeaway
It works with zero Mac-side software (the Mac just sees an HDMI monitor), but published measurements put capture-to-software latency of even good USB3 uncompressed cards at roughly 44-66 ms before the Deck's own compositor/panel delay, so it is not obviously faster than a well-tuned H.264/HEVC stream (OpenDisplay self-reports 12-33 ms over a cable). No rigorous glass-to-glass measurement of "Steam Deck as capture-card monitor" was found, and no dongle advertising an 800p90 mode was found.

### Cited Findings

Latency measurements (all are capture-device -> PC software unless stated; none were taken on a Steam Deck):
- Elgato HD60 X, NV12 over USB 3.0: **[measured]** 59.8-62.7 ms average at a 60 fps mode (listed as 1280x720@60 / "1080p60 display"; perfect minimum 16.67 ms) and 43.3-44.6 ms at 1920x1080@120 (perfect minimum 8.33 ms). Method not described in the review; tested on Windows 10 and Linux (Raspberry Pi 4). The HD60 X exposes only YUYV and NV12 via v4l2. Reviewer calls it "much faster" than an MS2109 dongle (no number). Dated July 2022 — [HyperHDR HD60 X review](https://www.hyperhdr.eu/2022/07/elgato-game-capture-hd60x-review.html)
- MacroSilicon MS2130 (USB3, uncompressed YUV): **[measured]** about 66 ms at 1080p60 and about 49 ms at "1080p120" per the HyperHDR author, who reports lower latency than MS2109 despite uncompressed YUV. On USB 2.0 the MS2130 offers only MJPEG (Windows also shows NV12, likely software-converted MJPEG); "USB3.0 is important". No full-HD 60 fps option on USB2 (Pi 3B+). Price under $10. Newer firmware changes behaviour. — [HyperHDR discussion #499](https://github.com/awawa-dev/HyperHDR/discussions/499)
- MS2130 nominal spec: up to 1080p@60 YUY2 output over USB 3; dongles sold for about $19 (Nov 2022), bare boards about $10 (Oct 2022) — [CNX Software, dongle](https://www.cnx-software.com/2022/11/07/ms2130-based-4k-hdmi-to-usb-3-0-video-capture-dongle-sells-for-19/); [CNX Software, board](https://www.cnx-software.com/2022/10/09/10-hdmi-to-usb-3-2-video-acquisition-board-ms2130/?amp=1)
- Genki ShadowCast (1st gen, USB2-class device), 240 fps camera, button press -> on-screen response averaged over 10 trials (includes console response time; author calls test non-rigorous): TV reference 12.8 frames (about 53 ms); generic UVC dongle in QuickTime 28.6 frames (about 119 ms); ShadowCast in QuickTime 15.8 frames (about 66 ms); ShadowCast + Genki Arcade "Favor Performance" 15.4 frames (about 64 ms); "Favor Resolution" 18.4 frames (about 77 ms). I.e. **[measured]** roughly +11 to +24 ms over a TV for ShadowCast, +66 ms for a generic UVC dongle. Genki's own claim is 0.02 s device delay **[claimed]**. Dated 2021-03-25 — [ITmedia NEWS](https://www.itmedia.co.jp/news/article/2103/25/1210325141/5)
- Contradicting impressions of the 1st-gen ShadowCast: Inverse/Input found latency "definitely noticeable" and reported major lag problems **[subjective]** — [Inverse review](https://www.inverse.com/input/reviews/genki-shadowcast-review-nintendo-switch-games-on-laptop-not-worth-crazy-lag/amp); Nintendo Life says lag/frame drops are "much improved" on ShadowCast 2 **[subjective]** — [Nintendo Life](https://nintendolife.com/reviews/genki-shadowcast-2-the-little-capture-card-that-could)
- OBS capture-card documentation (Leo Bodnar lag tester at 1080p60, software preview full-screened, monitor latency subtracted; Windows 10, OBS 23.0.2; published March 2019, chart update 2019-05-27): the fastest and slowest devices in OBS differ by only about 30-40 ms; Elgato 4K Capture Utility preview reaches about 200 ms (2-3x slower than OBS); Elgato Game Capture preview adds "63+ ms"; MJPEG adds CPU-decode latency vs YUY2; per-card numbers are only in images — [OBS forum resource](https://obsproject.com/forum/resources/capture-card-documentation-latency-decode-modes-formats-more.777/)
- Magewell's own stopwatch test (minimum of six runs) reported 47 ms at 1080p60 for its USB Capture dongle **[claimed/vendor-measured; from search snippet, page not read in full]** — [Magewell blog](https://www.magewell.com/blog/4/detail)
- Elgato HD60 X HDMI *passthrough* latency 7.4 ms on a Leo Bodnar tester (passthrough to a monitor, irrelevant for the Deck-as-viewer path); low-quality review site, treat as **[unverified]** — [thetestedhub](https://thetestedhub.com/reviews/elgato-hd60-x/)

High-frame-rate capability:
- Elgato HD60 X: 1080p120 capture mode exists and was the lowest-latency mode measured (about 44 ms) — [HyperHDR HD60 X review](https://www.hyperhdr.eu/2022/07/elgato-game-capture-hd60x-review.html)
- Genki ShadowCast 2 Pro: 4K60 input and passthrough, "2K/144fps", and 1080p at 240 fps; second full-size HDMI port for passthrough; USB-C to host (USB version not stated); $119 Kickstarter price, about $159 full price; Genki Arcade app was not yet updated for it at review time, works with OBS/other UVC apps. Dated 2023-10-25; no latency measured — [Push Square hands-on](https://pushsquare.com/features/hands-on-genki-shadowcast-2-pro-a-seriously-powerful-capture-card)
- MS2130: HyperHDR author tested 1080p120 and 1080p60 inputs; 720p120 not mentioned — [HyperHDR discussion #499](https://github.com/awawa-dev/HyperHDR/discussions/499)

Viewer software on Linux:
- mpv: recommended form is `mpv av://v4l2:/dev/video0 --profile=low-latency`, with `--untimed` as a further latency "hack"; format must be forced with `--demuxer-lavf-o=video_size=1280x720,input_format=mjpeg` (or `rawvideo`), also `framerate=`; unsupported combinations silently fall back; audio via `--audio-file=av://pulse:<source>` with manual A/V sync; uncompressed formats are limited by USB 2.0 bandwidth — [mpv wiki, Video4Linux2 Input](https://github-wiki-see.page/m/mpv-player/mpv/wiki/Video4Linux2-Input)
- llccpv ("Low Latency Capture Card Preview for Linux", MIT, SDL3 + OpenGL 4.3 + PipeWire audio passthrough; YUV 4:2:2 and 4:2:0; upscalers nearest/bilinear/sharp/FSR1; verified only on Elgato HD60 X; 19 commits, no releases, no latency numbers, no Steam Deck mention) — [tornadus/llccpv](https://github.com/tornadus/llccpv)
- A browser-based HDMI/UVC viewer exists (NerdZap View) **[not evaluated]** — [NerdZap View](https://nerdzap.com/view/)
- Known Linux problem report: a system showing a UVC capture input "only briefly" — [Manjaro forum](https://forum.manjaro.org/t/system-only-briefly-displays-external-video-input-when-connected-to-capture-card/161014)

Mac side (display detection / HDCP):
- The MS2130 presents an EDID to the source (it "does not report HDR in its EDID" but can process HDR signals; 10-bit capture not available) — [HyperHDR discussion #499](https://github.com/awawa-dev/HyperHDR/discussions/499)
- Macs are repeatedly reported to trigger HDCP blocks on HDMI capture devices (black screen / "HDCP" in OBS), even with nominally compliant recorders; a university AV team's workaround was VGA — [OBS forum thread](https://obsproject.com/forum/threads/2-computer-setup-hdcp-problem.33836); [University of Warwick AV FAQ](https://warwick.ac.uk/services/idg/services-support/av/faq/greenscreen); [SSW rule on hardware-capturing a Mac](https://www.ssw.com.au/rules/production-do-you-know-how-to-screen-capture-a-mac-using-hardware-capture)

### Inferences
- Bandwidth arithmetic (researcher calculation): 1280x800 YUY2 (2 bytes/px) is 2.05 MB/frame -> 123 MB/s at 60 fps, 184 MB/s at 90 fps; NV12 (1.5 bytes/px) at 800p90 is 138 MB/s; 1080p60 YUY2 is 249 MB/s; 1080p120 NV12 is 373 MB/s. All exceed USB 2.0 (the GUD wiki measured 21-29 MB/s real bulk throughput on USB2 hosts), so any uncompressed mode at or above 720p60 needs a USB3 capture device; USB2 dongles (MS2109, ShadowCast 1) are forced into MJPEG.
- Realistic glass-to-glass estimate: measured capture->software 44-66 ms (HD60 X / MS2130) plus viewer present + gamescope composition + panel scan-out (about 1-2 frames) suggests roughly 60-100 ms at 60 fps capture and roughly 55-75 ms with a 1080p120 capture mode. This is an estimate, not a measurement.
- Because the capture device is a real HDMI sink, macOS should treat it as an ordinary external monitor and WoW can render to it at whatever modes the dongle's EDID advertises (typically 1080p/720p/4K; 1280x800 or 1920x1200 may not be in the EDID). A 16:10 Deck panel showing a 16:9 capture mode will letterbox unless a custom/scaled mode is forced on the Mac (e.g. with a display utility) — untested.
- For the OLED Deck's 90 Hz panel there is no matching capture mode; the practical options are 60 fps capture (shown at 60 or 90 Hz with judder) or 120 fps capture decimated to 90 Hz. HDR capture into the Deck is impractical (MS2130: no HDR EDID, no 10-bit).
- Background (unverified here): cheap MS21xx dongles do not implement HDCP, so a Mac normally sends them unencrypted video and only DRM-protected video apps go black; games like WoW are not HDCP-protected. The HDCP reports above are mostly Intel-era Macs; behaviour of an M5 MacBook Pro with a given dongle needs a device test.
- Background (unverified here): the Deck's single USB-C port is USB 3.x host-capable, so a USB3 UVC dongle can run in uncompressed mode, but the capture dongle then occupies the only port unless a hub/dock is used.

### Gaps
- No published glass-to-glass latency measurement for a Steam Deck (LCD or OLED) viewing a capture card in mpv/ffplay/OBS/GStreamer/VLC was found; no head-to-head viewer comparison on Linux was found. The one Steam Deck capture-card guide surfaced by search (ps2bios.gitlab.io) returned HTTP 404.
- No measured latency found for Elgato Cam Link 4K, Elgato 4K X, Genki ShadowCast 2 / 2 Pro, AVerMedia, EVGA XR1, NZXT Signal, MS2131, or USB-C-to-USB-C "direct capture" cables. Genki's product page returned 404; whether Genki Arcade has a web/Linux version was not confirmed.
- No dongle confirmed to offer 1280x800@90 or 720p90; 720p120 on MS2130 not confirmed.
- Decky plugins / dedicated "Deck as monitor" projects: search surfaced `hostsrc/decky-prysm` and `dPacc/DeckCast` by name only; neither was read, so their function is unverified.
- Whether a custom 1280x800 or 1920x1200 mode can be forced on a capture dongle from macOS (custom EDID / BetterDisplay-style tools) was not researched to a source.
- HDCP behaviour of Apple Silicon HDMI and USB-C DP outputs toward non-HDCP capture devices was not confirmed by a primary source.

---

## 2. Input return path when the Deck is only a capture-card viewer

### Takeaway
A current Decky plugin ("Deck as Controller", beta, Oct 2026) makes the Deck appear to a Mac as a DualSense/Xbox/Switch Pro controller over Bluetooth with no Mac software, and has been tested on macOS 27; its USB mode is faster but turns the Deck's port into a USB *device*, which conflicts with hosting a capture dongle on the same port. So "capture dongle + Bluetooth gamepad emulation" is the only fully driverless combination, at the cost of Bluetooth update gaps of 80-140 ms worst case.

### Cited Findings
- Deck as Controller (jmedina21), installed via Decky Loader: a daemon restarts BlueZ with a runtime-only config, frees the HID channels, gives the Deck a gamepad identity and serves the Bluetooth (Classic) HID profile itself; it takes exclusive access to the Deck's built-in controller and translates reports. Emulates DualSense, DualSense Edge, Xbox Elite Series 2, Switch Pro, Steam Controller (2026). Tested hosts include Mac (macOS 27, Steam and native games), iPad, Switch, Linux, Windows 11, Android. No keyboard/mouse emulation mentioned. — [jmedina21/deck-as-controller](https://github.com/jmedina21/deck-as-controller)
- Same project, latency **[measured by author]**: on a Mac the longest gap between updates was 14 ms over USB and 80-140 ms over Bluetooth; games "felt lag-free over USB"; beta may show latency and connection issues — [jmedina21/deck-as-controller](https://github.com/jmedina21/deck-as-controller)
- Same project, USB mode: the Deck's USB-C port becomes a Linux USB gadget presenting a DualSense descriptor; enabling it flips one byte in the firmware `AmdSetup` UEFI variable and takes effect at next boot; automatic switching only on OLED BIOS F7G0114; in USB mode "USB drives, hubs and docks on the Deck may stop working" and the Deck charges slowly from the computer; wired mode supports only PS5/PS5 Edge types — [jmedina21/deck-as-controller](https://github.com/jmedina21/deck-as-controller)
- Same project, side effects: while connected, Steam on the Deck stops responding to the built-in controls (hold the "..." button 2 s to get them back); wireless mode makes the Deck's own Bluetooth devices unavailable; some native Mac games do not detect the Steam Controller or Xbox Elite types — [jmedina21/deck-as-controller](https://github.com/jmedina21/deck-as-controller)
- Press coverage dated 2026-10-01 confirms: free plugin, Bluetooth, no software needed on the connected device, early beta, mainly tested on Deck OLED with a Mac and an iPad — [Notebookcheck](https://www.notebookcheck.net/Steam-Deck-Free-plugin-transforms-handheld-into-DualSense-or-Xbox-controller.1413363.0.html)
- Older alternatives: `stickdeck` (Bluetooth link but not HID; needs a receiver program and a virtual-gamepad driver on the PC; deprecated in favour of stickdeck-rs) — [stickdeck](https://awesome.ecosyste.ms/projects/github.com%2Fdiscretetom%2Fstickdeck); `deckjoy` (Deck as a USB game controller, keyboard or mouse to a PC via USB gadget; needs the Deck user password) — [Lucaber/deckjoy](https://github.com/Lucaber/deckjoy)

### Inferences
- Practical option matrix (researcher synthesis):
  1. Capture dongle (Deck = USB host) + Deck as Controller over **Bluetooth**: driverless on the Mac; worst-case 80-140 ms input gaps; the plugin grabs the Deck's controls, so the capture viewer must be started and left running before the grab (whether a viewer app keeps running normally in Game Mode alongside the plugin is not documented).
  2. Capture dongle on a **USB-C hub/dock with Ethernet** + a network input channel to the Mac (custom gamepad forwarder, or keyboard/mouse sharing tools such as Deskflow/Input Leap/Lan Mouse): needs Mac-side software and a second cable; keyboard/mouse-sharing tools do not carry gamepad axes.
  3. Capture dongle + **Wi-Fi** input-only channel: same as 2 without the second cable, but no longer purely wired.
  4. Deck as USB **gadget** (controller or network) to the Mac: gives a low-latency wired input path (14 ms worst-case gap) but the same port cannot simultaneously host a capture dongle, so video must then travel over that same USB link as a stream (other researchers' topics) rather than via capture.
- The single-port role conflict is the core structural blocker of the capture approach: capture needs the Deck as USB host; the best wired input paths need the Deck as USB device.
- Background (unverified here): WoW's macOS client has native gamepad support, so an emulated DualSense should be usable without keyboard/mouse emulation; this was not checked against a Blizzard source.

### Gaps
- No source read on Barrier/Input Leap/Deskflow/Synergy/Lan Mouse; their macOS-server + Linux/gamescope-client behaviour and latency were not verified.
- No measurement of typical (median) Bluetooth latency for Deck as Controller, only worst-case gaps.
- Whether the Deck can be USB host on its port and USB device through a dock simultaneously: no evidence found; presumed impossible.

---

## 3. Generic USB Display (GUD)

### Takeaway
GUD's Linux *host* driver is mainline (since 5.13), but the *gadget* side that would let a Deck be the display is an out-of-tree patch set from 2020-22 in a repository archived in January 2025, there is no known macOS host driver, and measured throughput (uncompressed or LZ4, full-frame fps in the teens to 40s at 1080p even on USB3) makes it unsuitable for a 60-90 fps game.

### Cited Findings
- GUD is "three things: a Linux DRM driver, a Linux gadget driver and a USB protocol", started to turn a Raspberry Pi Zero into a $5 USB display adapter; LZ4 compression is optional — [LWN patch cover letter](https://lwn.net/Articles/849430/); host driver merged for Linux 5.13 — [Phoronix](https://www.phoronix.com/news/Generic-USB-Display-GUD-5.13)
- As of 27 Jan 2025 the project has no maintainer and the GitHub repository is archived/read-only — [notro/gud wiki](https://github.com/notro/gud/wiki)
- The Linux gadget driver is out-of-tree: two modules, `drivers/gpu/drm/gud/gud_gadget.c` and `drivers/usb/gadget/function/f_gud.c`, shipped as patches under `buildroot/external/linux-patches/gud_gadget/`; configfs function `gud.<name>` with `drm_dev`, `backlight_dev`, `compression`, `formats`, `connectors`; ABI dated Dec 2020 for kernel 5.10; author says he is no longer sure he will have time to upstream it; page last edited April 2022. The gadget decompresses and copies directly into a DRM device's scan-out framebuffer (it needs exclusive use of a DRM device on the gadget) — [GUD wiki, Linux Gadget Driver](https://github.com/notro/gud/wiki/Linux-Gadget-Driver); original gadget patch — [dri-devel, June 2020](https://lists.freedesktop.org/archives/dri-devel/2020-June/268077.html)
- **[measured by author]** full-frame fps, RGB565, at none / 2x / 4x compression: 1920x1080 on Rock Pi 4 (USB 3.0) 19 / 25 / 41; on Raspberry Pi 4 (USB 2.0) 7 / 11 / 22; Pi Zero 6 / 9 / 12. 1024x768: Rock Pi 4 49 / 61 / 60; Pi 4 18 / 29 / 63. 800x600: Rock Pi 4 60 / 61 / 61. Measured bulk throughput: Rock Pi 4 USB3 74.6 MB/s, Pi 4 USB2 29.0 MB/s, Pi Zero 20.9 MB/s. LZ4 ratio 2.5 for HD video; LZ4 "works very well for desktop application use, not so good for showing fullscreen movies"; partial (damage) updates are what make it usable — [GUD wiki, Performance](https://github.com/notro/gud/wiki/Performance)
- The wiki's list of other Linux-supported USB display adapters: DisplayLink, Fresco Logic FL2000, MacroSilicon MS912X, SM768; nothing about macOS or Windows host support for GUD — [GUD wiki, Other USB Display Adapters](https://github.com/notro/gud/wiki/Other-USB-Display-Adapters)

### Inferences
- Researcher calculation: 1280x800 RGB565 is 2.05 MB/frame, i.e. 123 MB/s at 60 fps (184 MB/s at 90 fps); XRGB8888 doubles that. The best measured GUD gadget throughput (74.6 MB/s on USB3 Rock Pi 4) would give about 36 fps uncompressed at 800p; a game frame compresses poorly with LZ4 (ratio about 2.5 on video), so 60 fps would be marginal even at USB3 speeds and 90 fps out of reach without a much faster UDC path. The Deck's own gadget throughput is unmeasured.
- A GUD route would require all of: (a) porting the 5.10-era out-of-tree gadget patches to the Deck's SteamOS kernel, (b) switching the Deck's port to device mode (see section 2 for evidence that this needs a firmware variable change), (c) handing a DRM plane/device to the gadget (conflicts with gamescope owning the display), and (d) writing a macOS host from scratch. Because the protocol is vendor-class control + bulk transfers, a userspace macOS host (virtual display via CGVirtualDisplay + screen capture + libusb/IOUSBHost bulk writes) is conceivable, but at that point it is strictly worse than sending H.264/HEVC over the same USB link.
- GUD has no input back-channel; controls would still need a separate path.

### Gaps
- No GUD host driver for macOS (kernel, DriverKit or userspace) was found; absence is from search, not from an authoritative statement.
- The "Gadget Implementations" wiki page (non-Linux/MCU gadgets, e.g. Pi Pico) was not read.
- No evidence anyone has run the GUD gadget on x86/AMD (Steam Deck dwc3) hardware.

---

## 4. DisplayLink device emulation

### Takeaway
Impractical: DisplayLink is proprietary, only the obsolete USB2-era protocol was ever openly reverse-engineered (host side), a 2026 open DL-3 host driver was withdrawn after legal threats from Synaptics, and no open device-side (gadget) implementation was found.

### Cited Findings
- The USB2-era DisplayLink protocol (encryption, basic protocol, compression) was reverse-engineered and presented at 26C3 in 2009, which prompted DisplayLink to release a Linux driver — [26C3 talk](https://app.media.ccc.de/v/26c3-3353-de-reverse-engineering_displaylink_devices); the kernel's udlfb covers "DisplayLink USB 2.0 era graphics chips" — [kernel docs, udlfb](https://docs.kernel.org/next/fb/udlfb.html)
- An experimental clean-room, AI-assisted Rust DRM driver ("Vino") for modern DL-3 DisplayLink hardware appeared in 2026 — [Phoronix](https://phoronix.com/news/experimental-vino-drm-driver); it was taken down after Synaptics legal threats, with Synaptics stating DisplayLink is not an open standard — [Phoronix](https://phoronix.com/news/Synaptics-Blocks-Vino-Driver); [LWN](https://lwn.net/Articles/1078474/)
- EVDI is a Linux kernel module providing virtual DRM screens for the host; it "requires the full DisplayLink driver" (proprietary userspace) and is not itself a DisplayLink implementation; GPLv2 module, LGPL library — [DisplayLink/evdi](https://github.com/DisplayLink/evdi)
- macOS's DisplayLink support depends on a vendor driver that has broken with OS updates before (10.13.4 in 2018 broke DisplayLink, Duet and Air Display together) — [AppleInsider](https://appleinsider.com/articles/18/04/04/macos-10134-update-breaks-duet-display-air-display-usb-displaylink-drivers)

### Inferences
- Emulating a modern DisplayLink dock from the Deck would need the DL-3 protocol including its content encryption/compression, which is undocumented and legally contested; emulating a USB2-era DL-1xx device is theoretically possible from the 2009 work but whether current macOS DisplayLink Manager still drives those chips was not checked, and USB2-era performance would be poor.

### Gaps
- No open-source DisplayLink *device-side* emulator was found (negative search result only).

---

## 5. Standard USB classes or projection protocols where a host pushes video to a device

### Takeaway
No source was found describing any driverless USB class by which macOS (as host) sends its display to a USB device; every working "USB second screen" seen in this research uses either vendor drivers (DisplayLink), a vendor/open protocol with custom host software (GUD, Duet, OpenDisplay), or a network tunnel over USB.

### Cited Findings
- GUD exists precisely because there was no generic open USB display protocol; it requires a specific host driver (mainline only in Linux) — [LWN](https://lwn.net/Articles/849430/); [GUD wiki](https://github.com/notro/gud/wiki)
- Other USB display adapter families all need chip-specific host drivers (DisplayLink, FL2000, MS912X, SM768) — [GUD wiki, Other USB Display Adapters](https://github.com/notro/gud/wiki/Other-USB-Display-Adapters)
- iOS-device second-screen apps tunnel a TCP stream through usbmuxd over the cable rather than using a display class (OpenDisplay: Mac connects via the built-in usbmuxd to port 9000 on the phone; one TCP connection, 4-byte length prefix + Annex-B frame) — [peetzweg/opendisplay](https://github.com/peetzweg/opendisplay)
- AirPlay-to-Mac can run over a USB cable between two Macs (Monterey and later), reducing latency and removing the need for a wireless network; this is Apple-to-Apple — [Cult of Mac](https://www.cultofmac.com/news/macos-monterey-second-mac-external-display); [MacRumors](https://www.macrumors.com/2021/06/09/airplay-mac-to-mac-external-display/)

### Inferences
- Background (unverified in this session, no sources retrieved): UVC is implemented by host OSes only in the device-to-host (camera/capture) direction; the UVC spec's output terminals are not used by macOS to drive displays. Android Auto wired mode has the phone as the USB device (accessory mode) sending H.264 to the head unit; wired CarPlay runs its session over a USB network interface; MA-USB is a USB-over-IP transport, not a display protocol; QuickTime/iOS screen capture is device-to-host. None gives macOS a built-in way to push its desktop to a non-Apple USB device.
- The only "wired, no third-party Mac driver" mechanism that exists in macOS for sending a display to another machine is AirPlay over a network-capable link; whether a non-Apple receiver can be reached over a USB network interface is the open question (see section 7).

### Gaps
- Searches for UVC output terminals, MA-USB display use, and CarPlay/Android Auto USB role details returned only consumer-adapter pages; none of these protocol claims could be sourced.

---

## 6. How existing second-screen products work (Duet, Luna, OpenDisplay, Sidecar, spacedesk, Deskreen, Weylus, etc.)

### Takeaway
The common architecture is: create a virtual (or dongle-backed real) display on the Mac -> capture it -> hardware H.264/HEVC encode -> length-prefixed stream over TCP -> hardware decode on the client, with USB "wired" mode being a TCP tunnel through usbmuxd to an iOS device. The one product in this family with a Linux receiver is the open-source OpenDisplay (GPL-3.0, 2026), which self-reports 24 ms end to end on Linux; Duet and Luna have no Linux client.

### Cited Findings
OpenDisplay (open source, closest prior art):
- Mac sender creates a virtual display with the private CoreGraphics API `CGVirtualDisplay` (reason it is not in the Mac App Store; may break with macOS updates), captures it with ScreenCaptureKit, encodes with VideoToolbox hardware H.264 or HEVC in real-time mode with no B-frames, 4:2:0, at most 18 Mb/s; single TCP connection, 4-byte length prefix + Annex-B frame; JSON control channel (hello, touch, scroll) injected on the Mac via CGEvent; USB via macOS's built-in usbmuxd, Wi-Fi via Bonjour; sender needs macOS 14 — [peetzweg/opendisplay](https://github.com/peetzweg/opendisplay)
- Receivers: iOS/iPadOS 15+, Android 7+, macOS 12+, and a **Linux receiver `od-receiver` (beta, Flatpak or Arch package)**, "tested windowed on Asahi Linux / Hyprland (aarch64), at 24 ms end to end" **[measured by project]**; other desktops "expected to work" but untested — [peetzweg/opendisplay](https://github.com/peetzweg/opendisplay); [README](https://raw.githubusercontent.com/peetzweg/opendisplay/main/README.md)
- **[measured by project]** M5 Pro MacBook Pro -> 2017 5K iMac over cable with HEVC: latency about 12-33 ms depending on resolution/quality preset; motion about 29-58 fps; the default resolution at the "Best" preset is limited to about 30 fps by the encoder; an M1 Pro reaches about 23 fps at 5K — [peetzweg/opendisplay](https://github.com/peetzweg/opendisplay)
- Limitations: no audio; no keyboard/mouse input from a receiving computer yet; stream unencrypted; macOS shows the screen-recording indicator and hides notifications during capture; GPL-3.0 (releases up to v0.4.x were MIT); comparison data "as of October 2026" — [peetzweg/opendisplay](https://github.com/peetzweg/opendisplay)
- H.264 was chosen because hardware encode/decode is universally fast; TCP_NODELAY is enabled — [PyShine write-up](https://pyshine.com/OpenDisplay-iPhone-iPad-Spare-Mac-Free-Second-Monitor/)

Duet Display:
- Supported platforms: Mac, iOS, Windows, Android (macOS 10.13+, Windows 10+, Android 7+, iOS 10+); Linux is not listed — [Duet help center](https://www.duetdisplay.com/help-center/what-hardware-and-software-does-duet-support). Latest Windows release noted: v3.0.9.0 (2025-02-10) — [Duet Windows release notes](https://www.duetdisplay.com/windows-release-notes)
- macOS 10.13.4 (March/April 2018) broke Duet Display, Air Display and DisplayLink simultaneously, i.e. all relied on the same class of third-party virtual-graphics driver mechanism; Duet told users to stay on 10.13.3 — [AppleInsider](https://appleinsider.com/articles/18/04/04/macos-10134-update-breaks-duet-display-air-display-usb-displaylink-drivers); [Duet help center](https://www.duetdisplay.com/help-center/macos-10-13-4-support)
- Independent-ish latency **[measured by competitor Astropad]** (AnyDesk latency page mirrored, both screens photographed, 50 samples each, 2017 MacBook Pro 13" + 2018 iPad Pro 11", Jan 2019): Duet at 60 fps over USB average 95 ms (median 85, range 64-184), Wi-Fi 108 ms; Duet 30 fps USB 98.5 ms; Air Display 3.2 USB 52.9 ms, Wi-Fi 131 ms; Luna Display 3.0 USB 11.3 ms average (median 16, range 0-37), Wi-Fi 22.4 ms. Duet ran slightly below 60 fps on USB — [Astropad latency comparison](https://astropad.com/latency-comparison)
- Conflicting number from the same vendor: another Astropad page lists 16 ms for Luna and 32 ms for Duet **[claimed, competitor]** — [Astropad, Luna vs Duet](https://astropad.com/luna-display-versus-duet-display/)

Luna Display (Astropad):
- A hardware dongle (USB-C on Macs; HDMI/USB-C on Windows since 5.0, Oct 2021) that the computer treats as a real monitor "without a glass panel", so the virtual screen is GPU-accelerated; a companion app streams it to an iPad or second Mac over Wi-Fi or USB cable; best over USB — [TidBITS](https://tidbits.com/2018/12/07/luna-display-turns-an-ipad-into-a-responsive-mac-screen/); [AppleInsider hands-on](https://appleinsider.com/articles/17/08/23/hands-on-astropads-luna-display-dongle-fakes-a-mac-display-transmits-to-ipad-via-wi-fi); [MacRumors on 5.0](https://www.macrumors.com/2021/10/13/luna-display-usb-c-pc-update)
- Uses Astropad's proprietary "LIQUID" video engine; no internals published — [Astropad latency comparison](https://astropad.com/latency-comparison); [TechCrunch, Jan 2019](https://techcrunch.com/2019/01/24/luna-display-updates-its-video-engine-for-faster-performances/amp/)
- Works only with macOS, iPadOS and Windows 10+; does not support Android, Linux or ARM-based (Windows) devices — [Astropad system requirements](https://intercom.help/astropad/en/articles/11835375-what-are-the-system-requirements-for-luna-display)

Apple Sidecar (wired):
- Wired Sidecar uses a Lightning or USB-C cable; switching wired/wireless requires reconnecting (Apple Sidecar tech brief, quoted in search result; PDF itself returned 404) — [Apple Sidecar Tech Brief](https://www.apple.com/macos/big-sur/docs/Sidecar_Tech_Brief_Oct_2019.pdf)
- A Japanese test reported by Macitynet measured 15 ms over USB and 18 ms over Wi-Fi on a 2018 Mac mini + iPad Pro (article unclear on method/product) **[measured, low confidence]** — [Macitynet](https://www.macitynet.it/?p=885483); Sidecar using HEVC is asserted in an Apple Community post **[unverified]** — [Apple Community](https://discussions.apple.com/thread/256040919)

Others:
- Weylus (open source, browser client): README says it works best on Linux, with VAAPI/NVENC hardware encoding there; virtual outputs are an Xorg/Intel feature — [H-M-H/Weylus](https://github.com/H-M-H/Weylus); a Deskreen issue describes Weylus as "mostly dead" — [Deskreen issue #233](https://www.github.com/pavlobu/deskreen/issues/233)
- spacedesk is not available for Linux — [AlternativeTo](https://alternativeto.net/software/spacedesk/?platform=linux)
- Reference point for a WebRTC H.264 pipeline: PiKVM reports about 35-50 ms total latency under specific conditions — [PiKVM docs](https://docs.pikvm.org/latency/)

### Inferences
- OpenDisplay is direct prior art for the user's goal: macOS virtual display at an arbitrary resolution + hardware HEVC + TCP, with an existing (beta) Linux receiver. Its USB mode is usbmuxd-only (iOS devices), so on a Deck it would run over whatever IP link exists (USB network gadget, USB-C Ethernet, Wi-Fi). It lacks audio and a gamepad back-channel, and it is tuned for desktop use (about 30-58 fps), so it is a starting point rather than a finished game-streaming path. Sunshine/Moonlight (covered by another researcher) targets game frame rates directly.
- Duet's wired mode to iPad is, by the same constraint as every iOS accessory app, a TCP tunnel over usbmuxd where the iPad is the USB device; this is inferred from the platform, not from a Duet source.
- macOS has no public API for creating a virtual display; current tools use the private `CGVirtualDisplay` (as OpenDisplay states) — the alternative is a real dongle (Luna's approach, or an HDMI dummy plug), which gives a GPU-backed display without private API.
- Vendor "zero lag"/60 fps claims are not supported by the only comparative measurement found (Duet about 95 ms over USB in 2019, measured by a competitor); those numbers are 7+ years old and predate Apple Silicon.

### Gaps
- No primary source (engineering blog, teardown) describing Duet's current virtual-display mechanism, codec, or USB transport was found; "kernel driver -> CGVirtualDisplay" history is unconfirmed beyond the 10.13.4 breakage.
- Splashtop Wired XDisplay, Deskreen internals/platforms, spacedesk's Windows-only host, BetterDisplay streaming, and VirtScreen were not confirmed from primary sources.
- OpenDisplay Linux receiver details (decoder used, hardware decode, port/discovery, refresh-rate handling, x86/SteamOS/gamescope behaviour) are in `linux/README.md` and issue #284, which were not read.
- No independent latency measurement of Sidecar, Duet or Luna on Apple Silicon was found.

---

## 7. AirPlay receiver on the Deck (UxPlay)

### Takeaway
UxPlay (v1.74, June 2026) can make a Linux box appear as an AirPlay second display for a Mac with no Mac-side software, over any LAN-like link with mDNS, but it is capped by what the Mac's AirPlay sender delivers (1080p H.264 by default, frame rate only "advisory", default 30) and no latency measurement for it exists; AirPlay is generally not regarded as game-grade.

### Cited Findings
- UxPlay 1.74 (experimental, June 2026; previous 1.73.x March 2026). Default H.264 at a requested 1920x1080; `-h265` enables HEVC and a 3840x2160 request, which only recent Apple devices (M1/M2-class Macs etc.) can send; `-fps n` sets the maximum (default 30, 60 allowed) but "is only an advisory to the client device"; `-FPSdata` prints client performance reports — [UxPlay README](https://raw.githubusercontent.com/FDH2/UxPlay/master/README.md)
- "Using AirPlay, UxPlay can emulate a second display for macOS clients"; for that use `-vsync no` (no timestamp sync, no dropped frames) is recommended; the `-al` audio-latency setting "appears to be non-functional"; no mirroring latency figures are given — [UxPlay README](https://raw.githubusercontent.com/FDH2/UxPlay/master/README.md)
- Network: client and server must be on the same LAN; DNS-SD/mDNS (UDP 5353) is needed for discovery, with a built-in mDNS responder since 1.74; a Bluetooth LE beacon is an alternative discovery path; "a wired client-server ethernet connection is preferred over Wifi" for 4K and "might be required by the client" — [UxPlay README](https://raw.githubusercontent.com/FDH2/UxPlay/master/README.md)
- Hardware decoding matters: software H.264 decoding on weak devices has "unacceptable latency"; Apple DRM video cannot be decrypted — [UxPlay README](https://raw.githubusercontent.com/FDH2/UxPlay/master/README.md); [FDH2/UxPlay](https://github.com/fdh2/uxplay)
- AirPlay display limits per a competitor: AirPlay "only works with 720p and 1080p resolution" **[claimed, Astropad]** — [Astropad on AirPlay to Mac](https://astropad.com/blog/airplay-to-mac/); AirPlay compresses video and "at least some latency might still be possible" even wired — [MacRumors](https://www.macrumors.com/2021/06/09/airplay-mac-to-mac-external-display/); performance to older Macs "isn't very good" — [TidBITS](https://tidbits.com/2022/08/15/how-to-airplay-to-your-mac/)

### Inferences
- Since UxPlay only needs IP reachability plus mDNS, it should work over a USB network link or USB-C Ethernet between Mac and Deck, making it the lowest-effort "wired, no Mac software" test; whether macOS will offer an AirPlay receiver discovered on a USB-NCM/ECM interface was not confirmed.
- With frame rate chosen by the Mac (commonly 30, at best 60), fixed 16:9 modes, and AirPlay's buffering, expect clearly worse latency and smoothness than Sunshine/Moonlight or OpenDisplay-style streams; 800p90 and HDR are not available. Treat as fallback/demo only.
- Controls still need a separate return path (AirPlay has no gamepad channel).

### Gaps
- No measured UxPlay or AirPlay-mirroring latency (ms) was found anywhere; no report of UxPlay on a Steam Deck was found.
- Whether macOS's "use as separate display" extended mode lets the user choose a custom resolution toward a third-party receiver is unconfirmed.
- An r/software thread on extending macOS to Windows/Linux "over Sidecar" surfaced in search but was not read.

---

## 8. Sidecar / Universal Control / iPhone Mirroring are Apple-device-only

### Takeaway
All three are Continuity features tied to Apple hardware and a shared Apple Account, so none can target a Steam Deck.

### Cited Findings
- Sidecar: uses an iPad as the Mac's second display; both devices must be signed in to the same Apple Account with two-factor authentication; wireless range about 10 m, or a USB cable — [Apple Support 102597](https://support.apple.com/102597)
- Universal Control: shares one keyboard/mouse between Mac and iPad (macOS 12.3+/iPadOS 15.4+), requires Bluetooth, Wi-Fi and Handoff on Apple devices; it carries input, not video — [Apple Support, Continuity requirements](https://support.apple.com/en-ca/102418)
- iPhone Mirroring: shows and controls an iPhone *from* a Mac (one Mac and one iPhone, same Apple Account); it does not work while the Mac is using AirPlay or Sidecar — [Apple Support 120421](https://support.apple.com/120421)

### Inferences
- iPhone Mirroring runs in the wrong direction (device -> Mac) and Universal Control carries no pixels, so neither is relevant even in principle; Sidecar's protocol is undocumented and bound to Apple Account pairing.

### Gaps
- Minimum OS/hardware lists differ across Apple page versions; exact current requirements were not pinned down (not needed for the conclusion).

---

## 9. Commercial hardware that turns a handheld/tablet into a low-latency monitor

### Takeaway
The only commercial hardware pattern found is Luna Display's "fake monitor" dongle on the source computer plus a software stream, which does not support Linux clients; the only hardware that makes a Deck show external video is a UVC capture device (section 1). No product giving the Deck a true DisplayPort/HDMI input was found.

### Cited Findings
- Luna Display: dongle makes the Mac believe a monitor is attached (GPU-accelerated), then streams to iPad/Mac over USB or Wi-Fi; competitor-measured 11.3 ms average over USB in 2019 — [TidBITS](https://tidbits.com/2018/12/07/luna-display-turns-an-ipad-into-a-responsive-mac-screen/); [Astropad latency comparison](https://astropad.com/latency-comparison); no Linux/Android client — [Astropad system requirements](https://intercom.help/astropad/en/articles/11835375-what-are-the-system-requirements-for-luna-display)
- Capture devices with passthrough (Genki ShadowCast 2 Pro, about $159, 4K60 passthrough, 1080p240 capture; Elgato HD60 X, 1080p120 capture) are sold for handheld/laptop-as-screen use, but the laptop/handheld still views via UVC with the latencies in section 1 — [Push Square](https://pushsquare.com/features/hands-on-genki-shadowcast-2-pro-a-seriously-powerful-capture-card); [HyperHDR HD60 X review](https://www.hyperhdr.eu/2022/07/elgato-game-capture-hd60x-review.html)
- Duet markets itself as a software replacement for USB portable monitors, not hardware — [Duet Display](https://www.duetdisplay.com/duet-replace-your-portable-monitor-with-software)

### Inferences
- Summary ranking for the user's goal, combining sections 1-7 (researcher synthesis, all latency figures from different testers and setups, so only indicative):
  - Lowest software effort, driverless on Mac: USB3 capture dongle (about $10-20 MS2130, about $140-160 HD60 X / ShadowCast 2 Pro) + mpv/llccpv on the Deck + Deck as Controller over Bluetooth. Expect roughly 60-100 ms video delay (estimated) and Bluetooth input gaps up to 80-140 ms; 16:9 modes only; no 90 Hz or HDR.
  - Lowest measured latency in this family: Mac virtual display + hardware HEVC/H.264 stream to a Linux receiver over an IP link on the USB cable (OpenDisplay self-reports 12-33 ms Mac-to-Mac and 24 ms to Linux; Sunshine/Moonlight covered elsewhere). This also frees the Deck's port to be a USB device, enabling a wired controller path (14 ms worst-case gap measured for Deck as Controller USB mode).
  - Not viable: GUD (dead gadget side, no macOS host, too slow), DisplayLink emulation (proprietary, legally contested), Sidecar/Universal Control/iPhone Mirroring (Apple-only), Duet/Luna (no Linux client).
  - Fallback/demo: UxPlay AirPlay receiver (no Mac software, but 30-60 fps 1080p and unmeasured latency).
- A dummy HDMI plug or capture dongle on the Mac can serve the same role as Luna's dongle (a GPU-backed real display at a chosen mode) for any streaming host, avoiding the private CGVirtualDisplay API.

### Gaps
- Prices for Luna Display, Duet subscriptions, Elgato Cam Link 4K / 4K X were not verified in this session.
- No commercial product with a Linux/SteamOS client for wired second-screen use was found (negative result from search, not exhaustive).

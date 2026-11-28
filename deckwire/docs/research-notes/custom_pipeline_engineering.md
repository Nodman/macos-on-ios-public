# Custom pipeline engineering: Steam Deck as a low-latency wired display + controller for an Apple Silicon Mac (capture -> encode -> transport -> decode -> present, plus input/audio return)

Research date: 2026-11-26. Conventions used below:
- "Cited Findings" = stated by the linked source. Where I only saw a search-result summary of the page (the page itself did not load), the item is tagged **[snippet-only]**.
- "Inferences" = my own engineering reasoning/estimates, tagged **[estimate]** where numeric. Items tagged **[background, unverified this session]** come from my prior knowledge and were not re-checked against a source today.
- Raw-video arithmetic used throughout (my calculation): 1280x800 = 1.024 Mpx. RGB 24 bpp: 3.07 MB/frame = 1.47 Gbps @60, 2.21 Gbps @90. NV12 12 bpp: 1.54 MB/frame = 0.74 Gbps @60, 1.11 Gbps @90. P010 (10-bit 4:2:0 in 16-bit containers, 24 bpp): 2.21 Gbps @90. Frame periods: 16.7 ms @60, 11.1 ms @90, 8.3 ms @120.

---

## 1. macOS capture: ScreenCaptureKit (SCStream) capabilities, overhead, alternatives

### Takeaway
ScreenCaptureKit is the only sensible capture API: GPU-backed IOSurface frames, hardware scaling/colour conversion, BGRA or 4:2:0 YUV (and 10-bit/HDR) output, and Apple states up to 120 fps on a 120 Hz source. Nobody has published a per-frame capture latency number, and one Sunshine field report shows a macOS host stuck at 90 fps where 120 was requested, so capture cadence above 60 fps must be measured on the target Mac before committing.

### Cited Findings
- Apple (WWDC22 session 10155): stream output follows the source's update cadence up to the display's native rate; "when the source window is constantly updating on a 120Hz display, the stream output can also achieve up to 120 fps". `minimumFrameInterval` caps the rate. — [Apple WWDC22 10155](https://developer.apple.com/videos/play/wwdc2022/10155/)
- `queueDepth` valid range is 3 to 8 surfaces, default 3; a larger pool can add latency and memory; the app must release surfaces within `minimumFrameInterval x (queueDepth - 1)` or SCK stalls and drops frames; the app must process each frame within `minimumFrameInterval` to avoid delayed frames. — [Apple WWDC22 10155](https://developer.apple.com/videos/play/wwdc2022/10155/)
- Capture buffers are GPU-memory backed "to reduce memory copies", each frame carries an IOSurface, and capture, scaling, pixel-format and colour conversion are hardware accelerated. BGRA (`32BGRA`) and 4:2:0 `420v` are the formats Apple names for display vs encode. — [Apple WWDC22 10155](https://developer.apple.com/videos/play/wwdc2022/10155/)
- SCK exposes per-frame dirty rects (`attachments[.dirtyRects]`), content filters for a whole display or a single window (`desktopIndependentWindow`, which captures even when occluded), and live reconfiguration (`updateConfiguration`). — [Apple WWDC22 10155](https://developer.apple.com/videos/play/wwdc2022/10155/)
- Apple's OBS demo: OBS with SCK used up to 15% less RAM and up to half the CPU of the old `CGWindowListCreateImage` window capture, which dipped to 7 fps in the worst case. — [Apple WWDC22 10155](https://developer.apple.com/videos/play/wwdc2022/10155/)
- Apple's sample code sets a 60 fps interval and raises queue depth "to ensure high fps at the expense of increasing the memory footprint of WindowServer". — [Apple sample: Capturing screen content in macOS](https://developer.apple.com/documentation/screencapturekit/capturing-screen-content-in-macos.md)
- `AVCaptureScreenInput` is superseded: "Starting in macOS 12.3, use the ScreenCaptureKit framework". — [Apple AVCaptureScreenInput docs](https://developer.apple.com/documentation/avfoundation/avcapturescreeninput.md)
- Sunshine: PR #5201 (opened 2026-05-27, closed unmerged 2026-06-22 because "another contributor is working on this") adds an SCK backend with 32BGRA plus 10-bit 4:2:0/4:2:2/4:4:4 bi-planar, ARGB2101010 and 64-bit RGBA formats, HDR/EDR via `SCCaptureDynamicRangeHDRLocalDisplay`, and removes the legacy AVCaptureScreenInput path (which is limited to 8-bit BGRA). Tested on an M4 Max; build verified on macOS 26.5. No latency or fps measurements were posted. — [Sunshine PR #5201](https://github.com/LizardByte/Sunshine/pull/5201)
- Upstream Sunshine's README tables (as mirrored in a fork) list ScreenCaptureKit for macOS capture, VideoToolbox for macOS encode, macOS 14.2+ as minimum, and mark every gamepad-emulation type as unsupported on macOS. — [saxlamen/Lumen (fork of Sunshine) README](https://github.com/saxlamen/Lumen)
- Field report: a Sunshine macOS host (M1 MacBook Pro, mid-2024 build) streaming to a 120 Hz tablet "stays at a steady 90 fps" instead of 120, while the same client reached 120 from a Windows host. — [Sunshine issue #2745](https://github.com/LizardByte/Sunshine/issues/2745)
- Counter-examples of throttling: SCK reported at ~7 fps instead of 30 for a small capture region on an Intel Mac mini; and a 60 fps ceiling with `minimumFrameInterval` 1/120 in another Apple forum thread (the search summary attributes it to iPadOS, so it may not apply to macOS). — [Apple forum 811300](https://developer.apple.com/forums/thread/811300); [Apple forum 848296](https://developer.apple.com/forums/thread/848296)

### Inferences
- **[estimate]** SCK delivers a frame after WindowServer has composited it, so capture adds between ~0 and 1 display refresh of the *captured* display (0-8.3 ms at 120 Hz, 0-11.1 ms at 90 Hz) plus callback dispatch (~1 ms). I use 3-8 ms in the budget table. No source measures this.
- Use `queueDepth = 3`, `420v`/`420f` (or 10-bit `x420` for HDR) output sized to exactly 1280x800 so SCK's hardware scaler does the downscale and CSC, and hand the IOSurface-backed CVPixelBuffer straight to VideoToolbox (zero CPU copies). For a raw/NV12 transport the IOSurface must be locked and read by the CPU (one 1.5 MB read per frame, cheap).
- Capturing a single display (the virtual one) is preferable to window capture: display capture of a fullscreen game is the path Sunshine/OBS exercise.
- The interesting "90 fps steady" Sunshine report at least shows that >60 fps capture on a Mac is achievable in practice; 90 is exactly the Deck OLED's rate.

### Gaps
- No published measurement of SCK capture-to-callback latency at 90/120 fps; must be instrumented (compare `SCStreamFrameInfo.displayTime` / presentation timestamp with `mach_absolute_time()` in the callback).
- Screen Recording (TCC) permission is required and recent macOS versions periodically re-prompt for it. **[background, unverified this session]**; exact macOS 26 behaviour not checked.
- Whether SCK delivers frames from a fullscreen Metal game with "direct to display" presentation at uncapped rates, or only at the display refresh, was not found.

---

## 2. macOS virtual display: CGVirtualDisplay (private API)

### Takeaway
CGVirtualDisplay works and is widely used, but it is private, and the best-informed public statement (BetterDisplay's maintainer) is that virtual screens are effectively capped at 60 Hz even though higher modes can be declared. This is the single biggest technical risk for a 90 Hz Deck OLED target; the fallbacks are capturing the built-in 120 Hz panel or using a real/dummy external display.

### Cited Findings
- "There is no public macOS API that creates a virtual display"; the wrappers drive four undocumented Objective-C classes in CoreGraphics. — [go-macos/virtualdisplay](https://pkg.go.dev/github.com/go-macos/virtualdisplay)
- BetterDisplay maintainer: "Due to the method used, the refresh rate is currently maxed at 60Hz. We are using some of the functionality Apple intended to be used for Sidecar, AirPlay and likes, so even though higher than 60Hz modes can be specified during creating virtual screens, it does not seem to work." A second reply says 120 Hz can be configured via a custom refresh-rate list "but it might not work properly in practice, so I recommend keeping the refresh rate at 60Hz". — [BetterDisplay discussion #449](https://github.com/waydabber/BetterDisplay/discussions/449); [BetterDisplay discussion #3625](https://github.com/waydabber/BetterDisplay/discussions/3625)
- BetterDummy (predecessor): "Dummies work at 60Hz (or lower), high refresh rates (120Hz, 144Hz etc.) are not supported." — [BetterDummy README (mirror)](https://github.com/Brezel31/BetterDummy)
- "Lumen", a 2026 Sunshine fork for Apple Silicon, advertises creating a virtual display matching the client's requested resolution and refresh rate (its example is 4K@60) and requires macOS 14+ "for CGVirtualDisplay API". No evidence of verified >60 Hz operation. **[snippet-only]** — [trollzem/Lumen](https://github.com/trollzem/Lumen); fork landing page with one-line description at [saxlamen/Lumen](https://github.com/saxlamen/Lumen)
- When a virtual screen is mirrored to a physical display macOS may switch to the display's native mode, overriding the chosen refresh rate. — [BetterDisplay discussion #449](https://github.com/waydabber/BetterDisplay/discussions/449)

### Inferences
- If the 60 Hz cap still holds on macOS 26, three workarounds exist: (a) run the game on the MacBook Pro's built-in 120 Hz ProMotion panel at a scaled 16:10 mode and capture that (SCK is documented up to 120 fps there) and decimate 120 -> 90 (judder) or run the Deck at 60; (b) plug a real display or an HDMI/DP "dummy plug" whose EDID advertises 1280x800@90 so WindowServer runs a genuine 90 Hz CVDisplayLink; (c) accept 60 Hz, which is the LCD Deck's maximum anyway. **[estimate/engineering judgement]**
- The MacBook Pro's native panel is 16:10, the same aspect ratio as the Deck, so a mirrored or scaled capture needs no letterboxing.
- A 2560x1600 HiDPI virtual mode downscaled to 1280x800 gives supersampling but quadruples GPU cost; for WoW it is better to render at 1280x800 (or use the game's own render scale).
- A virtual display has no physical vblank; a game with vsync on is paced by WindowServer's virtual refresh; with vsync off the game renders unthrottled but only composited frames are capturable.
- Private API risk: used by shipping products for years (BetterDisplay, Sunshine forks), so breakage risk per macOS release is real but historically low; the tool cannot be App Store distributed.

### Gaps
- No authoritative, dated test of CGVirtualDisplay at 90/120 Hz on macOS 26 "Tahoe" (or 27). Both BetterDisplay statements are undated in my results. **This must be prototyped first.**
- Whether Metal fullscreen games get "direct" (uncomposited) presentation on a virtual display, and their achievable frame rate there, was not found.
- Chromium's and DeskPad's use of CGVirtualDisplay were named in the brief but I did not retrieve sources for them.

---

## 3. Hooking / injecting into the game (excluded)

### Takeaway
Excluded by constraint: injecting into or hooking the WoW process to grab frames is not acceptable (anti-cheat / ToS), and this repo's own rules reject anything that bypasses anti-tamper checks. All designs below use OS-level display capture only.

### Cited Findings
- None sought; this is a constraint from the assignment and from the repository's AGENTS.md, not a researched finding.

### Inferences
- OS-level capture (SCK) plus a USB HID device is indistinguishable, from the game's point of view, from a user with a capture card and a physical controller; nothing touches the game process.

### Gaps
- None.

---

## 4. macOS encode: VideoToolbox low-latency, codecs, AV1, 4:4:4, ProRes

### Takeaway
Apple Silicon through M5 has hardware H.264/HEVC/ProRes encode and AV1 *decode only*. VideoToolbox has an explicit low-latency (one-in/one-out, hardware-only) mode. Published per-frame encode times are scarce and inconsistent (a fork claims ~1 ms for H.264 but ~18 ms for HEVC on an M4), so HEVC low-latency behaviour must be benchmarked; H.264 is the safe low-latency default.

### Cited Findings
- Low-latency mode is enabled with `kVTVideoEncoderSpecification_EnableLowLatencyRateControl` at session creation; it removes frame reordering ("one in, one out"), adapts rate control faster, and always uses the hardware encoder. The session presents it for H.264 (new Constrained Baseline/Constrained High profiles), with temporal SVC (`BaseLayerFrameRateFraction`), `MaxAllowedFrameQP`, and long-term reference frames (`EnableLTR`, `ForceLTRRefresh`) for loss recovery without key frames. Apple's stated benefit: up to 100 ms less delay for 720p30. — [Apple WWDC21 10158](https://developer.apple.com/videos/play/wwdc2021/10158/)
- Apple's M5 Pro / M5 Max announcement (March 2026) lists hardware-accelerated H.264 and HEVC, ProRes encode and decode engines, and **AV1 decode** (no AV1 encode). M5 Max has two video encode engines. — [Apple Newsroom, March 2026](https://apple.com/newsroom/2026/03/apple-debuts-m5-pro-and-m5-max-to-supercharge-the-most-demanding-pro-workflows/)
- A third-party vendor page claims M5 Pro/Max added hardware AV1 encode; this contradicts Apple's own spec language and should be treated as unreliable. — [videoconverterfactory.com](https://www.videoconverterfactory.com/multimedia-solution/apple-av1.html) contradicted by [Apple Newsroom](https://apple.com/newsroom/2026/03/apple-debuts-m5-pro-and-m5-max-to-supercharge-the-most-demanding-pro-workflows/)
- A French Mac site ran a June 2025 story titled "macOS Tahoe se prepare pour l'encodage AV1" (page not retrievable; title only). **[snippet-only]** — [MacG](https://www.macg.co/macos/2025/06/macos-tahoe-se-prepare-pour-lencodage-av1-301955)
- Apple Silicon hardware HEVC supports 10-bit and 4:2:2 (Apple forum reply). — [Apple forum 739613](https://developers.apple.com/forums/thread/739613)
- HEVC/H.264 4:4:4: `VTSessionCopySupportedPropertyDictionary` returns undocumented profile constants `kVTProfileLevel_HEVC_Main444_AutoLevel`, `kVTProfileLevel_HEVC_Main44410_AutoLevel`, `kVTProfileLevel_H264_High444Predictive_AutoLevel` (present in `VideoToolbox.tbd`, absent from headers); a developer reports they "do seem to work OK" with Xcode 26.4 (July 2026); no Apple reply, hardware vs software path not stated. — [Apple forum 837412](https://developer.apple.com/forums/thread/837412)
- Encode latency claims from the Lumen fork README: "1ms encode-to-network latency on local network with H.264 VideoToolbox on M4 Mac Mini"; HEVC "at the cost of slightly higher latency (~18ms on M4)". Self-reported, unverified. **[snippet-only]** — [trollzem/Lumen](https://github.com/trollzem/Lumen)
- Sunshine PR #5201's encoder probe matrix on an M4 Max included 10-bit HEVC and 10-bit ProRes entries. — [Sunshine PR #5201](https://github.com/LizardByte/Sunshine/pull/5201)
- WWDC22: Apple silicon hardware encoder gained a constant-bitrate option. — [Apple WWDC22 10155](https://developer.apple.com/videos/play/wwdc2022/10155/)

### Inferences
- **[estimate]** A hardware H.264/HEVC encoder that can do 4K60+ should encode 1280x800 in roughly 1-4 ms per frame in low-latency mode; the Lumen "18 ms HEVC" figure looks like a configuration artefact (e.g. frame delay or non-low-latency rate control) rather than a silicon limit, but that is unproven. Budget table uses 2-6 ms.
- Recommended VT settings for a custom pipeline: low-latency rate control on, `RealTime` true, `AllowFrameReordering` false, `MaximizePowerEfficiency` false, `PrioritizeEncodingSpeedOverQuality` true, infinite GOP with LTR/intra-refresh-style recovery, CBR ~30-80 Mbps (a wired link has no loss, so bitrate is limited only by encoder/decoder throughput). **[background + estimate]**
- ProRes as an intra-only option: **[background, unverified this session]** Apple's ProRes white-paper targets at 1920x1080@60 are roughly 91 (Proxy), 204 (LT), 293 (422), 440 (HQ) Mbps. Scaling by pixel rate (1280x800@90 is 0.74x of 1080p60) gives **[estimate]** ~67 / 151 / 217 / 326 Mbps. Hardware ProRes encode on the Mac is free, but the Deck has no ProRes hardware decode; FFmpeg software ProRes decode of 92 Mpx/s on 4 Zen 2 cores is plausible but would consume most of the CPU. PyroWave (section 5) dominates ProRes for this use.
- AV1 is not an option: no Mac hardware encoder, and Deck AV1 decode is doubtful (section 6).

### Gaps
- No trustworthy measured VideoToolbox per-frame encode time at 800p-1080p, 90-120 fps, for either codec on M4/M5.
- Whether `EnableLowLatencyRateControl` is honoured for HEVC on current macOS (the 2021 session documents it for H.264 only) was not confirmed.
- Whether HEVC 4:4:4 encode is hardware-accelerated, and the Deck's VCN cannot be assumed to decode HEVC 4:4:4 (a GamingOnLinux reader raised exactly this; unanswered).

---

## 5. "Uncompressed / lightly compressed" transport: raw frames, intra codecs, and real USB throughput

### Takeaway
The numbers support the idea: a Linux NCM gadget has been measured above 2 Gbps on a 5 Gbps link and above 4 Gbps on a 10 Gbps link, so NV12 800p90 (1.1 Gbps) fits even on Gen 1 and RGB (2.2 Gbps) fits on Gen 2. But raw is not automatically the lowest-latency choice: at ~300-450 MB/s a 1.5 MB NV12 frame takes ~3-5 ms just to serialise. The standout building block is **PyroWave**, an MIT-licensed intra-only GPU (Vulkan compute) wavelet codec built for exactly this niche (100-500 Mbps, ~0.1 ms encode/decode on desktop GPUs), which Valve put into Steam Remote Play (beta, Sept 2026) for Windows, macOS, Linux and SteamOS.

### Cited Findings
**USB / link throughput**
- Linux `f_ncm` SuperSpeed(+) patch (Google, 2020): theoretical maximum is ~3.86 Gbps for gen1x1 and ~9.36 Gbps for gen2x1; iperf throughput ">2 Gbps" on gen1x1 and ">4 Gbps" on gen2x1 was observed. **[snippet-only; the lore page returned 403]** — [linux-usb patch (patchwork)](https://patchwork.kernel.org/project/linux-usb/patch/20200825055505.765782-2-lorenzo@google.com/mbox); [lore thread](https://lore.kernel.org/all/20200909104054.GA615992@kroah.com/T/)
- A dwc3 peripheral (Xilinx, mass-storage gadget, not FunctionFS) measured 237 MB/s at SuperSpeed with link power management disabled versus 127 MB/s with LPM enabled. — [Xilinx DWC3 wiki](https://xilinx-wiki.atlassian.net/wiki/spaces/A/pages/18841729/DWC3+Xilinx+Linux+USB+driver)
- Quest 2 as a USB-NCM device on a USB 3 cable: 0.7 ms round trip and ~756 Mbit/s (limited by headset storage in that test, not the link). — [vr.org, 2026-09-03](https://vr.org/articles/steam-link-wired-usb-ncm-quest-public-beta-2026)
- FunctionFS gained a DMABUF import interface (three ioctls: attach, detach, transfer) so data can move between another subsystem's DMABUF and the USB stack without copies; written for Analog Devices' high-speed transceivers/libiio; merged upstream (commit 7b07a2a7). — [dri-devel v4 patch](https://lists.freedesktop.org/archives/dri-devel/2024-January/437992.html); [v3 cover letter](https://patchwork.kernel.org/project/dri-devel/cover/20240108120056.22165-1-paul@crapouillou.net/mbox); [FunctionFS docs](https://docs.kernel.org/next/usb/functionfs.html)
- libusb mailing list: ">3Gbps with CyUSB FX3 SuperSpeed device" for bulk transfers (host platform not stated). **[snippet-only]** — [libusb mailing list](https://sourceforge.net/p/libusb/mailman/message/37318358/)
- macOS-specific libusb performance complaints exist (M2 threads) but contain no usable throughput figure. — [Apple forum 729667](https://developer.apple.com/forums/thread/729667)

**PyroWave**
- Design: intra-only, discrete wavelet transform (CDF 9/7), no entropy coding (it parallelises poorly on GPUs), hard-capped CBR per frame with no buffering, every 32x32 coefficient block independently decodable (lost data becomes a slight local blur), implemented entirely in Vulkan compute shaders. — [Themaister blog, 2025-06-16](https://themaister.net/blog/2025/06/16/i-designed-my-own-ridiculously-fast-game-streaming-video-codec-pyrowave/); [PyroWave README](https://raw.githubusercontent.com/Themaister/pyrowave/master/README.md)
- Speed: 1080p 4:2:0 encodes in 0.13 ms and decodes in under 100 µs on an RX 9070 XT (RADV); 4K encodes in 0.25 ms; README claims "< ~0.1 ms" at 1080p and "< ~0.2 ms" at 4K. Decode power draw on a Steam Deck is "barely measurable" (no Deck timing given). — [Themaister blog](https://themaister.net/blog/2025/06/16/i-designed-my-own-ridiculously-fast-game-streaming-video-codec-pyrowave/); [PyroWave README](https://raw.githubusercontent.com/Themaister/pyrowave/master/README.md)
- Bitrate: intended for "100+ Mbit/s"; quality comparisons run at ~200 Mbit/s at 60 fps (~1.5 bpp) where the author sees few visible artifacts; raw 1080p60 4:2:0 is ~1.5 Gbit/s; whole-pipeline target is ~20 ms. — [Themaister blog](https://themaister.net/blog/2025/06/16/i-designed-my-own-ridiculously-fast-game-streaming-video-codec-pyrowave/)
- Valve added an experimental Pyrowave codec to Steam Remote Play in the Steam client beta of 2026-09-21: available on Windows and macOS in the beta, on Linux via the experimental SteamRT3 client, on SteamOS via a system-settings toggle; uses the GPU for encode and decode; "5-10 times the amount of bandwidth of other streaming codecs"; fixed bitrate selectable 100-500 Mbit/s; Valve recommends at least Gigabit Ethernet; HDR automatic when both ends support it; optional YUV 4:4:4. Valve gives no latency numbers. — [GamingOnLinux, 2026-09-22](https://www.gamingonlinux.com/2026/09/steam-beta-adds-experimental-new-pyrowave-video-codec-for-remote-play/)
- A Moonlight-qt fork (Nonary, v6.1.0-vrr18) implements PyroWave decode on Windows (D3D11) and Linux (libplacebo Vulkan surfaces, async compute, no copy back to system memory), paired with the "Vibeshine" host; includes link-throughput calibration. — [Nonary moonlight-qt v6.1.0-vrr18 notes](https://newreleases.io/project/github/Nonary/moonlight-qt/release/v6.1.0-vrr18)

**Other intra codecs**
- JPEG XS: standard targets "end-to-end latency of a few lines" at low complexity; Fraunhofer says fewer than four CPU cores are needed to encode or decode UHD at 60 fps with its SDK 5.0 (x86, ARM, NVIDIA GPU builds). — [jpeg.org JPEG XS](https://jpeg.org/jpegxs/); [TV Technology on Fraunhofer SDK 5.0](https://www.tvtechnology.com/news/fraunhofer-shows-new-jpeg-xs-sdk-50-at-ibc-2022)
- HTJ2K: a research presentation reports 12-bit 4K 4:4:4 at 2 bpp encoding at 123 fps and decoding at 126 fps on an i7-6700; a GPU decoder reaches up to 770 fps for 4K on a GTX 1080; OpenJPH 0.28 added AVX2 work that is up to 1.9x faster. — [HTJ2K paper/slides (sigport)](https://sigport.org/sites/default/files/docs/2498.pdf); [Phoronix on OpenJPH 0.28](https://phoronix.com/news/openjph-0.28-released); [ASWF HTJ2K guidelines](https://academysoftwarefoundation.github.io/EncodingGuidelines/EncodeHTJ2K.html)
- NDI high-bandwidth (SpeedHQ, 8-bit 4:2:2): about 125-130 Mbps at 1080p60; NDI markets it as sub-frame glass-to-glass latency. — [ndi.video formats](https://ndi.video/tech/formats); [NDI bandwidth white paper](https://docs.ndi.video/all/getting-started/white-paper/bandwidth/ndi-high-bandwidth-based-on-speedhq2-8bit-4-2-2)
- I found no evidence of a JPEG XS codec type in Apple's VideoToolbox (AVFoundation does list JPEG XL from macOS 15, a different format). — [Apple AVVideoCodecType.jpegXL docs](https://developer.apple.com/documentation/avfoundation/avvideocodectype/jpegxl.md)

### Inferences
- **[estimate]** Serialisation delay = frame bytes / link throughput. On a 5 Gbps link at a realistic 300-450 MB/s: NV12 800p frame (1.54 MB) = 3.4-5.1 ms; RGB frame (3.07 MB) = 6.8-10 ms (does not fit a 90 Hz budget comfortably). On a 10 Gbps link at 600-1000 MB/s: NV12 = 1.5-2.6 ms. Compare a PyroWave frame at 200 Mbps/90 fps (278 KB) = 0.6-0.9 ms, and an HEVC frame at 50 Mbps (69 KB) = ~0.2 ms. So "raw" saves the encode/decode step (~0.2 ms with PyroWave, a few ms with HEVC) but costs more wire time than it saves unless the link runs at 10 Gbps. Raw NV12 is still attractive as the *simplest possible* first prototype (no codec at all).
- **[estimate]** A PyroWave decode on the Deck's integrated GPU should take well under 1 ms at 800p given <0.1 ms at 1080p on a desktop card and "barely measurable" power on Deck; this is an extrapolation, not a measurement.
- A custom Mac encoder for PyroWave needs Vulkan compute on macOS (MoltenVK/KosmicKrisp) or a port of the compute shaders to Metal; Valve evidently solved this for Steam on macOS, but the article does not say whether macOS can *host* (encode) with PyroWave or only decode. **[inference; verify]**
- JPEG XS / HTJ2K / NDI are all CPU codecs here: at 92 Mpx/s (800p90) the Deck's 4-core Zen 2 could very likely decode any of them in real time (HTJ2K's ~1000 Mpx/s on an older 4-core desktop i7 gives a large margin), but each costs CPU time and power that PyroWave avoids, and each needs a CPU encoder on the Mac. **[estimate]**
- "Could NDI Tools Screen Capture on the Mac plus an NDI viewer on the Deck work today?" Probably, as a zero-code experiment over USB-NCM, since NDI is plain IP; NDI's macOS tools and Linux SDK exist **[background, unverified this session]**; expect roughly 95 Mbps at 800p90 by pixel-rate scaling **[estimate]** and NDI screen capture is normally 60 fps.
- LZ4/Zstd/QOI-style lossless frame compression and DSC-like schemes: no sources retrieved; on game content they give roughly 1.5-3x, which only matters if the link is stuck at 5 Gbps and RGB/4:4:4 is wanted. **[estimate]**
- Dirty-rect transmission (SCK provides the rects) is useless for a full-motion game.

### Gaps
- **No direct benchmark found of FunctionFS bulk throughput on dwc3 at SuperSpeed**, nor of the Steam Deck's dwc3 in gadget mode specifically, nor of libusb/IOUSBHost bulk throughput on Apple Silicon. All three must be measured (a one-day loopback test).
- The Deck's USB-C port speed (I believe USB 3.2 Gen 2, 10 Gbps) and whether gadget mode negotiates SuperSpeedPlus were not verified here (another researcher's scope).
- SVT-JPEG-XS on ARM/NEON: no performance data found; SVT-JPEG-XS is x86-oriented as far as I know. **[background, unverified]**
- No measured PyroWave timings on Van Gogh/Sephiroth or on Apple GPUs.
- Hardware JPEG (MJPEG) encode on Apple Silicon and libjpeg-turbo speeds were not researched.

---

## 6. Deck-side decode and presentation (VA-API / Vulkan, gamescope, refresh, tearing, HDR)

### Takeaway
Hardware H.264/HEVC decode on the Deck via VA-API is routine and reported at around 0.5 ms in Moonlight's stats when things are healthy; the internal panels have no VRR, so the remaining presentation latency is governed by vsync phase (or by enabling "Allow Tearing"). AV1 on the Deck is unreliable and should be avoided.

### Cited Findings
- Moonlight on Linux uses VAAPI, VDPAU and NVDEC for hardware decode; behaviour can differ between Flatpak/Snap/AppImage builds. — [Moonlight docs: Fixing Hardware Decoding Problems](https://github.com/moonlight-stream/moonlight-docs/wiki/Fixing-Hardware-Decoding-Problems)
- A Steam Deck user reports a Moonlight decode time of 0.51 ms when launched from the desktop session, but >= 200 ms "Decoding Latency" when the same build ran inside the Steam Big Picture/gamescope session on CachyOS (not seen on Nobara). Anecdotal, single report. — [CachyOS forum](https://discuss.cachyos.org/t/handheld-steam-deck-moonlight-qt-decoding-latency-very-high/3108)
- A 2023 community comparison lists the Steam Deck's Moonlight decoder latency as ~0.5 ms (stable). **[snippet-only]** — [r/cloudygamer comparison (mirror)](https://lr.eu.psf.lt/r/cloudygamer/comments/104wu95/quick_latency_comparison_for_inhouse_moonlight)
- Nonary's moonlight-qt fork (v6.1.0-vrr18): on Steam Deck (4K 4:4:4 stream) median present-to-flip time fell from 3.9 ms to 2.0 ms by acquiring the Vulkan swapchain image only at present time; presentation is anchored to decode completion; "Low Latency" pacing preset buffers up to half a frame time. — [Nonary moonlight-qt v6.1.0-vrr18 notes](https://newreleases.io/project/github/Nonary/moonlight-qt/release/v6.1.0-vrr18)
- gamescope in Gaming Mode historically always forced vsync; SteamOS added an "Allow Tearing" option to trade tearing for lower latency (2022), with later fixes for stutter when overlays appear. — [GamingOnLinux, Oct 2022](https://www.gamingonlinux.com/2022/10/vrr-external-screens-and-allow-tearing-options-coming-to-steam-deck)
- The Deck's internal screen does not support VRR (confirmed by Valve's Pierre-Loup Griffais); VRR is for external displays; gamescope itself supports internal-panel VRR on other handhelds (ROG Ally), so the limit is the Deck panel. — [GamingOnLinux, Oct 2022](https://www.gamingonlinux.com/2022/10/vrr-external-screens-and-allow-tearing-options-coming-to-steam-deck); [Tom's Hardware on SteamOS VRR for ROG Ally](https://www.tomshardware.com/video-games/handheld-gaming/steamos-gets-display-configuration-and-vrr-support-for-asus-rog-ally-and-rog-ally-x)
- Deck OLED: up to 90 Hz, HDR with 1000 nits peak (600 nits SDR); LCD: 60 Hz. — [Tom's Hardware Steam Deck OLED review](https://www.tomshardware.com/video-games/handheld-gaming/steam-deck-oled)
- AV1: older reports say the AV1 decode option is greyed out on the Deck; a July 2026 Steam beta adds AV1 streaming on Steam Deck only with the experimental SteamRT3 client, alongside HDR streaming on the Deck OLED. Whether that AV1 path is hardware decode is not stated. — [Phoronix, Steam beta video streaming](https://phoronix.com/news/Steam-Beta-Video-Streaming); [Steam community thread](https://steamcommunity.com/app/1675200/discussions/0/3541546590709961979)
- Some users report inconsistent frame times with hardware decoding enabled on the Deck when streaming. Anecdotal. — [Steam community thread](https://steamcommunity.com/app/1675200/discussions/1/4357872852117847983)

### Inferences
- **[estimate]** With vsync on and unsynchronised clocks, a decoded frame waits on average half a refresh (5.6 ms at 90 Hz, 8.3 ms at 60 Hz) and up to a full one; with tearing allowed that wait is ~0 at the cost of a tear line. Add ~2 ms present-to-flip (measured above) and panel response (OLED well under 1 ms; LCD several ms).
- Without VRR, a 120 or 60 fps Mac stream on a 90 Hz panel judders; the source should produce exactly the Deck's refresh rate (90, or 60 on LCD), which loops back to the virtual-display refresh-rate risk in section 2.
- Unconventional idea (building blocks exist): have the Deck send its vblank timestamps to the Mac and phase-lock the Mac-side frame pick ("late latch": take the newest composited frame so that, after the known pipeline delay, it lands just before the Deck's vblank). Oculus Link does the analogous thing by returning headset VSync timings to the PC runtime (section 11). This removes the average half-frame phase wait without tearing.
- Lowest-overhead presentation options, in order of effort: (1) a fullscreen Vulkan/Wayland client under gamescope (expected to be eligible for direct scanout when it is the only fullscreen surface **[background, unverified]**), with "Allow Tearing" enabled; (2) a dedicated DRM/KMS session that bypasses gamescope entirely (atomic page flips, async flips for tearing) at the cost of losing the Steam overlay/Steam Input; **[estimate/engineering judgement]**.
- For HDR, staying inside gamescope is far easier (HDR is a Game Mode feature **[background]**), and the PyroWave/HEVC Main10 paths both exist in shipping clients.
- The CachyOS 200 ms anomaly shows that decode inside the gamescope session can go badly wrong; the client must display its own decode/queue timings.

### Gaps
- No rigorous decode-latency measurement for HEVC at 1280x800@90 on the Deck (only ~0.5 ms anecdotes).
- No vainfo evidence retrieved for AV1 on Van Gogh/Sephiroth; treat hardware AV1 decode as **unverified/likely unavailable**.
- Vulkan Video decode support on the Deck (RADV) and gamescope's exact direct-scanout conditions were not sourced.
- The commonly quoted panel refresh ranges (LCD 40-60 Hz, OLED 45-90 Hz selectable, no true VRR) were only partly confirmed (no-VRR and maximum rates are cited above; the lower bounds are **[background, unverified]**).

---

## 7. Transport design: IP over USB-NCM vs vendor bulk endpoints vs standard classes

### Takeaway
IP over CDC-NCM is the pragmatic choice: macOS has a native NCM host driver, Linux has the gadget function, measured throughput is multi-gigabit, RTT is sub-millisecond, and every existing streaming stack (Sunshine/Moonlight, Steam Remote Play, NDI) runs on it unchanged. Quest headsets moved to exactly this in 2026. Vendor bulk endpoints (FunctionFS + IOUSBHost/libusb) are only worth it for a raw/near-raw custom protocol where zero-copy DMABUF matters. There is no standard USB class for host-to-device video; UVC is the wrong direction.

### Cited Findings
- macOS has a dedicated NCM driver (`com.apple.driver.usb.cdc.ncm`); NCM is the preferred model on macOS and needs no host driver on Linux, macOS or Windows 10+. — [Audinate FAQ](https://www.audinate.com/learning/faqs/dvs-usb-ethernet-adaptor-choice-for-macos-systems); [SEGGER CDC-NCM](https://segger.com/products/connectivity/emusb-device/add-ons/cdc-ncm-class); see also [Apple forum 769793 "USB CDC ECM or NCM device requirements"](https://developer.apple.com/forums/thread/769793)
- NCM gadget throughput: >2 Gbps (gen1x1) and >4 Gbps (gen2x1) observed with iperf. **[snippet-only]** — [linux-usb f_ncm patch](https://patchwork.kernel.org/project/linux-usb/patch/20200825055505.765782-2-lorenzo@google.com/mbox)
- Precedent, 2026: Meta enabled USB networking (NCM) in Horizon OS 2.5; Virtual Desktop (v1.34.19, Aug 2026) and then Valve's Steam Link beta (2026-09-02) added wired USB PC streaming on Quest by treating the headset's USB port as a network adapter. — [UploadVR, Steam Link wired](https://www.uploadvr.com/steam-links-latest-public-beta-adds-wired-usb-support-on-quest-headsets/); [UploadVR, Virtual Desktop wired](https://www.uploadvr.com/virtual-desktop-beta-adds-wired-usb-support-on-quest-headsets/); [vr.org](https://vr.org/articles/steam-link-wired-usb-ncm-quest-public-beta-2026)
- Measured on that kind of link (Quest 2, USB 3): 0.7 ms round trip. — [vr.org](https://vr.org/articles/steam-link-wired-usb-ncm-quest-public-beta-2026)
- Gotcha seen there: Steam Link still needed Wi-Fi for host discovery before moving the stream to USB; a community script had to run its own DHCP server and NAT for the USB interface. — [UploadVR](https://www.uploadvr.com/steam-links-latest-public-beta-adds-wired-usb-support-on-quest-headsets/); [vr.org](https://vr.org/articles/steam-link-wired-usb-ncm-quest-public-beta-2026)
- A Steam Deck configfs gadget for USB networking exists as a community script; on one BIOS it needed the `dwc3-pci` driver bound and `xhci_hcd` unbound, so PCI address and BIOS version matter. — [dafta gist](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed)
- Role-reversed alternative: a Linux `cdc_ncm` patch (April 2026, reviewed, merge status unconfirmed) notes that Apple Silicon Macs themselves enumerate as a USB device (VID:PID 05ac:1905, product "Mac") exposing two Apple-private CDC-NCM interfaces when plugged into a Linux host, verified on a Mac Studio M3 Ultra with macOS 26.5; with the quirk, two `enx...` interfaces come up and DHCP works. No throughput given. — [patchew: cdc_ncm Apple Mac USB-C direct networking quirk](https://patchew.org/linux/20260429175739.34426-1-alex@exolabs.net/); [LKML post](https://lkml.iu.edu/hypermail/linux/kernel/2604.3/10470.html)
- FunctionFS exposes arbitrary endpoints to userspace, with AIO and (since 2024) DMABUF zero-copy transfers. — [FunctionFS docs](https://docs.kernel.org/next/usb/functionfs.html); [DMABUF series](https://patchwork.kernel.org/project/dri-devel/cover/20240108120056.22165-1-paul@crapouillou.net/mbox)
- A host-to-device USB display protocol exists: GUD ("Generic USB Display"), a Linux DRM host driver (mainline since 5.13), a Linux gadget reference device (Raspberry Pi Zero as a USB display adapter) and an MIT-licensed, OS-agnostic protocol. — [Phoronix on GUD](https://www.phoronix.com/news/Generic-USB-Display-GUD-5.13); [LWN](https://lwn.net/Articles/846027); [notro/gud wiki](https://github.com/notro/gud/wiki)
- Wired CarPlay is another "IP over USB" precedent: "For wired CarPlay, data goes over USB. All data is wrapped in IP" (except iAP2). — [Apple WWDC16 722](https://developer.apple.com/videos/play/wwdc2016/722/?time=230)

### Inferences
- (a) UDP/RTP over NCM: zero drivers, reuses everything; costs one extra copy through the network stacks and the NCM aggregation timer (tune or disable datagram batching; use jumbo-sized NTBs). With no packet loss, FEC can be turned off and a custom protocol could even use a single TCP/QUIC stream without head-of-line worries. **[engineering judgement]**
- (b) Vendor bulk: on the Deck, FunctionFS + AIO/io_uring (+ DMABUF if frames live in GPU buffers); on the Mac, IOUSBHost (`IOUSBHostPipe` async IO) or libusb from an ordinary user-space app, no kext/dext needed for a vendor-class interface **[background, unverified]**. Gains: deterministic framing (one bulk transfer = one frame), no IP stack, zero-copy. Cost: you write and debug both ends, and nothing existing interoperates. Worth it only for the raw/PyroWave-class path. **[engineering judgement]**
- (c) UVC gadget makes the Deck a *camera* (device-to-host video): wrong direction, as the brief notes. There is no standardised host-to-device video class in common use; GUD is the closest open protocol but has no macOS host driver (one would have to be written, and it carries desktop-style damage updates, not a game stream). **[inference]**
- USB 3.x bulk is not polled per 125 µs microframe the way USB 2.0 periodic transfers are; SuperSpeed bulk endpoints transfer as soon as both sides are ready (with bursts), so scheduling latency is tens of microseconds, versus Wi-Fi's contention and retransmission jitter of several ms. The 0.7 ms RTT above is consistent with this. **[background, unverified this session]**
- The Mac-as-NCM-device finding means a network-only link may work with the Deck in its *normal host role* (no gadget mode), which is a useful fallback for video; but then the Deck cannot present a HID controller to the Mac, so the input "neat trick" (section 8) still needs the Deck in device role. Role negotiation between two dual-role ports is unverified.
- SRT/RIST/WebRTC add congestion control and jitter buffers designed for lossy WANs; on a lossless sub-millisecond link they only add latency. Prefer the Moonlight protocol or a minimal custom framing. **[engineering judgement]**

### Gaps
- No measurement of NCM or bulk throughput/latency specifically between an Apple Silicon Mac host and a Steam Deck gadget.
- Whether macOS's NCM driver handles SuperSpeedPlus NTB sizes efficiently at >2 Gbps is unknown.
- Android Auto (video over AOA bulk endpoints) and CarPlay video details were not sourced beyond the WWDC quote.

---

## 8. Input return path: the Deck as a real USB HID device to the Mac

### Takeaway
Exposing the Deck's controls as a USB HID function alongside the video link is feasible and already demonstrated in spirit by the open-source "deckjoy" (Deck as USB gamepad + keyboard + mouse via DRD mode). The catch is on the Mac: Apple's GameController framework only adopts specific controller families, so a *generic* HID gamepad is visible to IOKit/SDL-style apps but often not to GameController-based games. Keyboard + mouse HID always works; for a gamepad, impersonating a supported Sony/Nintendo HID controller is the likely route and must be tested.

### Cited Findings
- Linux HID gadget (`f_hid`): report descriptors are supplied through configfs and reports are exchanged via `/dev/hidgX` character devices. — [Linux kernel docs: HID gadget](https://docs.kernel.org/6.11/usb/gadget_hid.html)
- deckjoy (Go, 31 stars): "connects a Steam Deck to a PC as a USB game controller, keyboard, and mouse", no software or drivers on the PC; requires setting the Deck BIOS option *Setup Utilities > Advanced > USB Configuration > USB Dual Role Device* to **DRD**, a password for the `deck` user, and is launched as a non-Steam game from Gaming Mode (so it reads Steam Input's output; it recommends mapping the right trackpad "As Mouse"). Host OS compatibility and latency are not documented. — [Lucaber/deckjoy](https://github.com/Lucaber/deckjoy)
- The Deck's built-in controller is USB device 28DE:1205 with three HID interfaces (gamepad plus emulated mouse and keyboard); without Steam running it is a raw vendor HID device driven by Steam's closed userspace driver (the kernel `hid-steam` driver also exists). — [GNOME blog, Oct 2024](https://blogs.gnome.org/alicem/2024/10/); [hid-steam.c](https://android.googlesource.com/kernel/common/+/3ec022196c4e/drivers/hid/hid-steam.c)
- macOS GameController history: Xbox Wireless and DualShock 4 support arrived with macOS Catalina (10.15); before that only MFi. — [Apple WWDC19 616](https://developer.apple.com/videos/play/wwdc2019/616/)
- Wired (USB) Xbox controllers only became supported in macOS Sequoia 15 / iOS 18, because Xbox pads use Microsoft's custom USB protocol rather than HID. — [MacRumors, 2024-10-07](https://www.macrumors.com/2024/10/07/ios-18-wired-xbox-controllers/)
- Developers report that GameController "adopts only a fixed set of controller families, so a generic pad ... never shows up in GCController.controllers"; the kernel marks such devices `GameControllerSupportedHIDDevice = No`. — [MacNativeGames PR #190](https://github.com/ly05010419/MacNativeGames/pull/190)
- Inconsistent variant: some HID gamepads get a fallback "Standard MFi Controller" personality so `+[GCController supportsHIDDevice:]` returns yes, yet gamecontrollerd never lists them; apps work around it by reading raw HID through IOHIDManager. — [nxnative PR #989](https://github.com/seedds/nxnative/pull/989)
- A generic HID game pad (usage page 0x01, usage 0x05) is visible to a raw IOKit program on macOS 27.2 but was dropped by SDL 2.32.10's Darwin driver because an iOS-oriented MFi check vetoes it (reported 2026-10-09; fix PRs 2026-11-03). — [SDL issue #16473](https://github.com/libsdl-org/SDL/issues/16473); [SDL PR #16647](https://github.com/libsdl-org/SDL/pull/16647)
- Many third-party Xbox controllers are not supported by macOS natively and only work through libusb + SDL's HIDAPI driver. — [SDL commit discussion](https://discourse.libsdl.org/t/sdl-added-support-for-xbox-controllers-via-libusb-on-macos/68459)
- Impersonation attempt: a Raspberry Pi Zero 2 gadget that copied a PS4/PS5 controller's HID descriptor was detected by the host as a Sony controller, but writes to `/dev/hidg0` failed; the real device also exposes audio functions the copy omitted. Anecdotal forum post, host OS not macOS. — [linux.org forum post](https://linux.org/goto/post?id=205192)
- Sunshine on macOS cannot inject gamepads at all (every gamepad type unsupported in the upstream table), which is why a hardware HID path matters for a Mac host. — [saxlamen/Lumen README (upstream tables)](https://github.com/saxlamen/Lumen)
- Apple forum threads exist asking for a supported way to create virtual game controllers on macOS "without restricted entitlements" (titles only; contents not retrieved). — [Apple forum 820708](https://developer.apple.com/forums/thread/820708); [Apple forum 812774](https://developer.apple.com/forums/thread/812774)
- VirtualHere: forum users note the Deck is a Linux PC that can run the VirtualHere Linux server and that its internal "Steam controller" could be redirected; VirtualHere users/support say macOS clients are "more sensitive to latency" and need Ethernet rather than Wi-Fi. No confirmed Deck-to-Mac test or latency figure. — [VirtualHere forum node/4079](https://virtualhere.com/node/4079); [VirtualHere forum node/1056](https://virtualhere.com/node/1056)

### Inferences
- WoW is a keyboard-and-mouse game first. A composite HID gadget with **boot keyboard + mouse + gamepad** (what deckjoy already does) guarantees a working path: Deck buttons mapped to keys, trackpad/right stick to mouse, exactly like Steam Input desktop layouts. Keyboard/mouse HID needs no macOS framework support at all. **[engineering judgement]**
- For true gamepad semantics on the Mac, the options ranked by likelihood of working driverlessly: (1) present the exact VID/PID and report descriptor of a DualSense or DualShock 4 (plain HID over USB; must also answer the feature-report queries the host driver sends, e.g. calibration/pairing info, which newer kernels' `f_hid` GET_REPORT handling or a FunctionFS HID implementation can do **[background, unverified]**); (2) Nintendo Switch Pro Controller over USB (needs its vendor handshake emulated); (3) Xbox wired (non-HID GIP protocol, possible via FunctionFS but more work, and only on macOS 15+); (4) generic HID gamepad (works for IOKit/SDL/Steam-style consumers, unreliable for GameController). All four are **untested on macOS in any source I found**.
- Whether WoW's macOS client reads controllers via GameController or raw HID was not researched; if it uses GameController, option (1) or keyboard/mouse mapping is needed.
- Reading Deck inputs: simplest is to run the client as a non-Steam game and read the Steam Input virtual pad through SDL/evdev (gets gyro/trackpads/back buttons via Steam's configurator); the alternative is hidraw on 28DE:1205 with Steam's grab disabled.
- **[estimate]** Latency: HID interrupt endpoint polled every 1 ms (or 125 µs at high speed) + evdev read + report write, i.e. ~1-2 ms on top of the Deck controller's own scan rate; this is better than Bluetooth pads and far better than any network-injected virtual controller. No measurement found.
- VirtualHere/usbip would forward the raw 28DE:1205 device, which macOS has no driver for (Steam on the Mac would have to claim it); it adds a network hop and licensing. The HID gadget approach is cleaner.
- DeckPad and GP2040-CE were named in the brief; I found only an index entry for a "deckpad" repo and no macOS compatibility data for GP2040-CE.

### Gaps
- No source confirms any Linux gadget-emulated controller being accepted by macOS GameController. **Must be prototyped** (a Raspberry Pi Zero or the Deck itself, a few hours).
- Exact list of controller families macOS 26 GameController accepts over USB (DualSense/DualShock 4/Switch Pro/Xbox wired) was only partly sourced (Xbox wired and DS4/Xbox Bluetooth are cited; DualSense and Switch Pro USB support are **[background, unverified]**).
- deckjoy's actual gadget implementation (f_hid vs FunctionFS, descriptors) and macOS behaviour are undocumented on its page.
- No latency measurements for deckjoy, VirtualHere or usbip in this role.

---

## 9. Audio return: USB Audio Class gadget vs in-band

### Takeaway
A UAC2 gadget function (`f_uac2`) can make the Deck appear to the Mac as a class-compliant USB sound card with no driver, provided the kernel is new enough to include the feedback-endpoint work that macOS and Windows require. No latency figures for this configuration exist; in-band audio (SCK audio capture + Opus, as Sunshine does) is the proven alternative.

### Cited Findings
- The Linux UAC2 gadget originally was "not enumerated by Windows or macOS" because it lacked a feedback endpoint; patch series added feedback-endpoint support and an adaptive mode. — [linux-usb patch discussion](https://patchwork.kernel.org/comment/23802081); [follow-up series (lore)](https://lore.kernel.org/r/20210430142625.357152-1-jbrunet@baylibre.com)
- A Raspberry Pi Zero 2 W UAC2 gadget "streams audio to a host without having to install any special drivers"; the stock 5.10 kernel did not enumerate correctly on Windows, 5.16-5.18 did (macOS not tested). — [Hackster guide](https://hackster.io/masonrf/rpi-zero-2-w-audio-gadget-448a6a)
- Apple publishes USB audio device design guidance (TN3190). — [Apple TN3190](https://developer.apple.com/tutorials/data/documentation/technotes/tn3190-usb-audio-device-design-considerations.md)
- Reference point for wired USB audio paths on Apple platforms: a developer measured ~60 ms output latency on wired CarPlay (LPCM over USB) versus ~1100 ms on wireless. Anecdotal. — [Apple forum 845736](https://developer.apple.com/forums/thread/845736)
- ScreenCaptureKit captures audio at app level along with video. — [Apple WWDC22 10155](https://developer.apple.com/videos/play/wwdc2022/10155/)

### Inferences
- With UAC2 the user selects "Steam Deck" as the Mac's output device; macOS mixes and clocks the audio, no capture permission or virtual audio driver (BlackHole-style) is required, and the Deck just plays an ALSA capture stream to its speakers via PipeWire. SteamOS's kernel (6.x) is far newer than the 5.18 threshold. **[inference]**
- **[estimate]** Achievable audio latency ~10-30 ms (1 ms isochronous service interval, small ALSA period, PipeWire quantum of 256-512 frames at 48 kHz). In-band Opus adds a 5-10 ms codec frame plus jitter buffer. Either is fine relative to video.
- Isochronous audio shares the bus with multi-gigabit bulk video; USB reserves periodic bandwidth first, so audio should not glitch, but this is untested on dwc3 gadget under load. **[inference]**

### Gaps
- No report of `f_uac2` enumerating on macOS 26 specifically, and no latency measurement for the Mac-to-gadget path.
- Deck microphone back to the Mac (voice chat) would need the UAC2 capture direction as well; not researched.

---

## 10. End-to-end latency budget

### Takeaway
On a wired link the transport term nearly disappears (<1 ms), so total added latency is dominated by capture phase, display-sync phase and (for HEVC) encode time. My estimate is ~15-25 ms added for off-the-shelf Sunshine+Moonlight over USB-NCM, ~10-18 ms for a tuned custom HEVC or PyroWave pipeline, and ~9-18 ms for raw NV12, i.e. roughly one to two 90 Hz frames. All totals below are **estimates** built from the few measured components that exist.

### Cited Findings
- Measured/claimed components used in the table: USB-NCM round trip 0.7 ms ([vr.org](https://vr.org/articles/steam-link-wired-usb-ncm-quest-public-beta-2026)); Oculus Link USB transmit ~0.5 ms on Quest 2, often >1 ms on Quest Pro ([Meta community forum](https://communityforums.atmeta.com/discussions/dev-pcvr/quest-link-usb3-transmit-latency-significantly-higher-on-quest-pro/1007317)); Moonlight decode on Deck ~0.5 ms ([CachyOS forum](https://discuss.cachyos.org/t/handheld-steam-deck-moonlight-qt-decoding-latency-very-high/3108)); Deck present-to-flip median 2.0 ms ([Nonary notes](https://newreleases.io/project/github/Nonary/moonlight-qt/release/v6.1.0-vrr18)); PyroWave encode 0.13 ms / decode <0.1 ms at 1080p on a desktop GPU and a ~20 ms whole-pipeline target ([Themaister blog](https://themaister.net/blog/2025/06/16/i-designed-my-own-ridiculously-fast-game-streaming-video-codec-pyrowave/)); VideoToolbox H.264 "1 ms" and HEVC "~18 ms" on M4 (unverified fork claim, [trollzem/Lumen](https://github.com/trollzem/Lumen)).
- Baselines: scrcpy advertises 35~70 ms ([scrcpy docs](https://www.GitHub.com/Genymobile/scrcpy/blob/master/doc/video.md)); Sidecar was measured in 2019 at ~15 ms over USB and ~18 ms over Wi-Fi by a Japanese site, with Luna Display at 11.3 ms USB / 22.4 ms Wi-Fi ([MacG, Oct 2019](https://www.macg.co/macos/2019/10/macos-catalina-la-latence-de-sidecar-comparee-aux-solutions-tierces-108961)); Astropad (a competitor) reports Duet Display at ~95 ms average over USB at 60 fps ([Astropad comparison](https://astropad.com/latency-comparison)); a vendor table (Pimax, competing product, methodology unknown) lists Quest USB Link at 60-70 ms end-to-end and ~700 Mbps ([Pimax blog](https://pimax.com/blogs/highlights/technical-comparison-displayport-direct-connection-vs-quest-3-streaming-solutions-for-pcvr)); an independent Air Link test on Quest 2 measured ~55-59 ms "frame latency" with only ~3-6 ms of that in encode+transfer+decode ([Mixed-news](https://mixed-news.com/en/meta-quest-2-pc-vr-streaming-with-air-link-latency-review/)).

### Inferences
Added display latency = Mac frame composited -> photons on the Deck panel, at 1280x800, 90 Hz OLED. **Every number in this table is my estimate** unless marked (m) = taken from a measured/claimed source above.

| Stage | (1) Sunshine + Moonlight, HEVC/H.264 over USB-NCM | (2) Custom low-latency HEVC over bulk/UDP | (2b) Custom PyroWave ~200 Mbps | (3) Raw NV12 over bulk | (4) HDMI/DP out -> UVC capture dongle on Deck |
|---|---|---|---|---|---|
| Capture (SCK, phase vs compositor) | 3-8 ms | 3-8 ms | 3-8 ms | 3-8 ms | 0 (real video output) |
| Colour convert / copy | ~0 (GPU) | ~0 | ~0 | 0.5-1 ms (CPU readback) | n/a |
| Encode | 2-6 ms (claims range 1 (m) to 18 (m)) | 2-5 ms | ~0.2 ms (0.13 (m) desktop GPU) | 0 | capture-dongle internal 1-3 frames (unsourced) |
| Wire serialisation + link | <1 ms (RTT 0.7 (m)) | <0.5 ms | ~0.6-0.9 ms | 3.4-5.1 ms @5 Gbps; 1.5-2.6 ms @10 Gbps | USB UVC, often MJPEG; several ms |
| Decode | 0.5-3 ms (0.5 (m)) | 0.5-2 ms | <1 ms | 0 (texture upload ~0.5 ms) | 2-5 ms (MJPEG) |
| Pacing queue | 0-5 ms (client pacing) | 0 | 0 | 0 | 0-1 frame |
| Vsync wait + flip | 2 (m) + 0-11 ms (avg 5.6); ~2 ms with tearing or phase lock | same | same | same | same |
| Panel response | <1 ms OLED (several ms LCD) | same | same | same | same |
| **Total (typical)** | **~15-25 ms** | **~10-18 ms** | **~9-16 ms** | **~9-18 ms** | **~30-70 ms (weakest estimate)** |

- Baselines for comparison (all approximate): native Deck play 0 added; the same Sunshine/Moonlight stack over good 5/6 GHz Wi-Fi typically adds a jitter buffer and several ms of variable airtime, so ~25-50 ms **[estimate]**; Sidecar ~15-18 ms by one 2019 measurement (method unclear, 60 Hz); Duet ~95 ms (competitor's test); scrcpy 35-70 ms (project's own figure).
- Input latency adds ~1-2 ms (HID gadget) plus one game frame (8-11 ms at 90-120 fps) before the result is rendered; click-to-photon is therefore roughly "added display latency + 10-15 ms". **[estimate]**
- Practical reading: the difference between architectures (2), (2b) and (3) is only a few ms; the big wins are (i) eliminating the vsync phase wait (tearing or vblank phase-locking), (ii) keeping capture at the Deck's exact refresh rate, (iii) avoiding any pacing/jitter buffer. Compression choice is secondary on a wired link.

### Gaps
- No end-to-end (camera or photodiode) measurement exists for any Mac -> Steam Deck wired pipeline; all totals are constructed.
- The HDMI-capture-card column is not backed by a source in my research (another researcher may cover it).
- No trustworthy modern Sidecar measurement (only the 2019 figure).

---

## 11. Close precedent projects

### Takeaway
The architecture has strong precedents: Oculus/Quest Link (PC renders, headset is the USB device, H.264 slices over USB, vsync timings fed back), the 2026 move of Steam Link and Virtual Desktop to USB-NCM on Quest, Steam Remote Play's new PyroWave mode, deckjoy for the HID half, and Looking Glass as proof that raw-frame relay gives near-zero added latency. I found no project that combines them for Mac -> Deck.

### Cited Findings
- Oculus Link (Meta's own description): the PC compositor encodes eye textures with H.264 and sends them "as slices to the remote client over USB"; the headset decodes, and returns pose, input state and VSync timings to the PC runtime, which uses streaming-pipeline timestamps to predict display time; fixed-foveated "AADT" cuts ~70% of codec budget. No ms figures. — [Meta developer blog: How does Oculus Link work](https://developers.meta.com/horizon/blog/how-does-oculus-link-work-the-architecture-pipeline-and-aadt-explained/)
- Link bitrate: Meta's Oculus Debug Tool exposes "Encode Bitrate (Mbps)" from 1 to 2000 (older builds: up to 500); users commonly run ~400-960 Mbps over USB. — [Meta debug tool docs](https://developers.meta.com/horizon/documentation/native/pc/dg-debug-tool/); [UploadVR on Link bitrate](https://uploadvr.com/oculus-link-set-bitrate-update/)
- Link USB transmit latency ~0.5 ms on Quest 2 (forum measurement). — [Meta community forum](https://communityforums.atmeta.com/discussions/dev-pcvr/quest-link-usb3-transmit-latency-significantly-higher-on-quest-pro/1007317)
- A hobbyist protocol document describes XRSP as an 8-byte-header packet framing (described there as running over TCP for "Cast 2.0" headset-to-desktop H.264 casting). — [quest-dev cast2-protocol doc](https://cdn.jsdelivr.net/npm/@myerscarpenter/quest-dev@2.5.0/packages/cast2-protocol/docs/protocol.md)
- March 2026 reporting (strings in a test build, not an announcement) suggests Meta is rebuilding the Link protocol ("Highwind"), calling the existing one "Link 1.0". — [PiunikaWeb](https://piunikaweb.com/2026/03/02/meta-horizon-link-ptc-highwind-quest-link-air-link/)
- Steam Link (2026-09-02) and Virtual Desktop (v1.34.19) wired USB on Quest via NCM networking. — [UploadVR](https://www.uploadvr.com/steam-links-latest-public-beta-adds-wired-usb-support-on-quest-headsets/); [UploadVR](https://www.uploadvr.com/virtual-desktop-beta-adds-wired-usb-support-on-quest-headsets/)
- ALVR has a native wired mode in its dashboard (since v20.12); the older manual route forwards TCP ports 9943/9944 over ADB; "USB 2.0 will work fine but 3.0 and higher is best". — [ALVR wiki: wired setup](https://github.onedrive11.workers.dev/alvr-org/ALVR/wiki/ALVR-wired-setup-(ALVR-over-USB)); [ADBForwarder](https://www.github.com/alvr-org/ADBForwarder)
- scrcpy (device -> host H.264/H.265 over ADB/USB): 35~70 ms, no video buffering by default; "H264 should provide lower latency than H265". — [scrcpy video docs](https://www.GitHub.com/Genymobile/scrcpy/blob/master/doc/video.md)
- Looking Glass: frames captured in the guest are passed to the client through shared memory (IVSHMEM) uncompressed; the project claims the client can show a frame before the physical output does; developers say the bottleneck is memory-copy speed, with frames above ~4 MB (about 1200p) getting slow to copy in older versions. — [Looking Glass install docs](https://looking-glass.io/docs/B6/install); [Looking Glass releases](https://github.com/gnif/LookingGlass/releases); [Level1Techs triage thread](https://forum.level1techs.com/t/looking-glass-triage/130952?page=47)
- Steam Remote Play PyroWave (Sept 2026 beta) on Windows/macOS/Linux/SteamOS. — [GamingOnLinux](https://www.gamingonlinux.com/2026/09/steam-beta-adds-experimental-new-pyrowave-video-codec-for-remote-play/)
- deckjoy: Deck as USB controller/keyboard/mouse. — [Lucaber/deckjoy](https://github.com/Lucaber/deckjoy)
- GUD: generic USB display protocol with Linux gadget reference device. — [Phoronix](https://www.phoronix.com/news/Generic-USB-Display-GUD-5.13)

### Inferences
- Quest Link validates the whole shape: the *display device is the USB device*, the renderer is the host, video is hardware-encoded at hundreds of Mbps because the wire allows it, and display timing is fed back for phase alignment. The Mac/Deck design is the same shape with a flat panel and no reprojection.
- Looking Glass's 1200p copy bottleneck (4 MB frames) is a reminder that at 800p a raw frame is only 1.5-3 MB and trivially copyable; the wire, not memcpy, is the limit here.
- The cheapest experiment with real informational value: enable gadget NCM on the Deck, then try (a) Steam Remote Play with PyroWave Mac -> Deck and (b) Sunshine (SCK build or Lumen fork) -> Moonlight, both over the USB interface, and read each client's latency overlay. **[recommendation]**

### Gaps
- I recall open reverse-engineering of Quest Link's XRSP running over USB bulk endpoints via libusb (a Linux "XRSP host" project), but could not retrieve a source this session; the only XRSP document found describes it over TCP. **[background, unverified; sources conflict]**
- No measured Quest Link/Steam Link wired bitrate-vs-latency data from a neutral party.
- No "Sunshine over USB tethering" write-up with numbers was found, and no Looking Glass network/USB variant.
- Whether Steam Remote Play can host from macOS with PyroWave *encoding* (and stream a non-Steam game such as WoW) is unconfirmed.

---

## 12. Effort-estimate inputs: what exists vs what must be written

### Takeaway
A working first version can be composed almost entirely from existing parts (gadget NCM + Sunshine/Steam host on the Mac + Moonlight/Steam client on the Deck + a deckjoy-style HID gadget). Custom code is justified only for the last ~5-10 ms: a purpose-built capture/encode/present pipeline with vblank phase-locking, optionally PyroWave or raw frames over FunctionFS bulk.

### Cited Findings
- Exists, open source: Sunshine macOS host with VideoToolbox (SCK backend in progress; forks such as Lumen add SCK, virtual display and system audio) — [Sunshine PR #5201](https://github.com/LizardByte/Sunshine/pull/5201); [saxlamen/Lumen](https://github.com/saxlamen/Lumen). Moonlight-qt on Deck with VA-API and low-latency Vulkan presentation, plus a fork with PyroWave decode — [Moonlight docs](https://github.com/moonlight-stream/moonlight-docs/wiki/Fixing-Hardware-Decoding-Problems); [Nonary fork notes](https://newreleases.io/project/github/Nonary/moonlight-qt/release/v6.1.0-vrr18). PyroWave codec itself — [PyroWave README](https://raw.githubusercontent.com/Themaister/pyrowave/master/README.md). Deck gadget networking script — [dafta gist](https://gist.github.com/dafta/0aadeba3aa8bcbbc8b92a233977571ed). Deck HID gadget app — [deckjoy](https://github.com/Lucaber/deckjoy). Kernel functions: NCM, HID, UAC2, FunctionFS (+DMABUF) — [gadget HID docs](https://docs.kernel.org/6.11/usb/gadget_hid.html); [FunctionFS docs](https://docs.kernel.org/next/usb/functionfs.html).
- Exists, closed: Steam Remote Play with PyroWave on macOS and SteamOS — [GamingOnLinux](https://www.gamingonlinux.com/2026/09/steam-beta-adds-experimental-new-pyrowave-video-codec-for-remote-play/).
- Does not exist / unsupported: Sunshine gamepad injection on macOS — [saxlamen/Lumen README (upstream tables)](https://github.com/saxlamen/Lumen); reliable >60 Hz CGVirtualDisplay — [BetterDisplay discussion #449](https://github.com/waydabber/BetterDisplay/discussions/449); hardware AV1 encode on any M-series — [Apple Newsroom](https://apple.com/newsroom/2026/03/apple-debuts-m5-pro-and-m5-max-to-supercharge-the-most-demanding-pro-workflows/).

### Inferences
All durations are **[estimates]** for one experienced engineer.
- **Tier 0, composition only (days):** one configfs script on the Deck creating a composite gadget (NCM + HID keyboard/mouse/gamepad + UAC2), static IPs or a tiny DHCP server, then Sunshine/Lumen -> Moonlight, or Steam Remote Play, over the USB interface. Answers the three big unknowns cheaply: gadget link speed, >60 Hz capture/virtual display, and whether macOS accepts the HID gamepad.
- **Tier 1, input/audio polish (1-2 weeks):** a Deck daemon mapping Steam Input/evdev to HID reports (fork deckjoy), DualSense/DS4 descriptor emulation with feature-report replies, UAC2 routing through PipeWire, hot-plug and role-switch handling.
- **Tier 2, custom pipeline (4-8 weeks):** Mac app = SCK stream (queueDepth 3, 420v/x420) + CGVirtualDisplay (or dummy-plug fallback) + VideoToolbox low-latency H.264/HEVC + minimal UDP framing; Deck app = VA-API or Vulkan Video decode + Vulkan present under gamescope with tearing, timing overlay, and vblank-timestamp feedback for phase lock.
- **Tier 3, exotic (add 2-6 weeks):** FunctionFS bulk + IOUSBHost transport with zero-copy; raw NV12 mode; PyroWave encoder on Metal (or via MoltenVK) and reuse of the Vulkan decoder on the Deck; HDR (10-bit, PQ metadata) end to end.
- Must be written from scratch in any custom design: the Mac capture/encode app (small), the Deck presenter with phase-locked pacing (the genuinely novel part), and controller descriptor emulation that satisfies macOS GameController.
- Biggest schedule risks, in order: CGVirtualDisplay refresh cap (section 2), macOS acceptance of an emulated gamepad (section 8), Deck gadget-mode link speed/stability (other researcher), VideoToolbox HEVC low-latency behaviour (section 4).

### Gaps
- No public project combining these parts for Mac -> Deck was found, so there is no reference implementation or bug list to learn from.
- Licensing note not researched: Sunshine is GPL-3.0 and Moonlight-qt GPL-3.0 **[background, unverified]**; reusing their code constrains a custom tool's licence, whereas PyroWave is reported as MIT (reader comment in the GamingOnLinux article).

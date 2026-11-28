# macOS-host game-streaming software for a Steam Deck client (state as of 26 Nov 2026)

Scope: off-the-shelf host/client stacks where an Apple Silicon Mac (macOS 26 era) hosts and a Steam Deck (SteamOS) is the client. The physical link (USB-C/IP) is out of scope. Every claim carries a version/date where the source gave one. "Confirmed" = read on a primary page (GitHub PR/issue/release, vendor doc) during this research; "secondary" = forum/blog/README self-claim; "unverified" = could not be confirmed.

Note on naming: GitHub URLs under `LizardByte/Sunshine` now render as the repository `SunshineStream/Sunshine` (docs, Homebrew tap and libvirtualhid still live under LizardByte). I found no announcement explaining the move; treat them as the same upstream project.

---

## 1. Sunshine on macOS (upstream): release status, capture, encoder, fps, HDR, audio, latency, gamepad

### Takeaway
Upstream Sunshine on macOS changed more in May-Nov 2026 than in the previous four years: signed DMG, native system-audio capture, ScreenCaptureKit capture, a native low-latency VideoToolbox encoder (H.264/HEVC, no AV1), and - for the first time - virtual gamepads on a macOS host. But the three pieces that matter most for this use case (ScreenCaptureKit, native VideoToolbox, gamepad) were merged between late Sep and mid Nov 2026 and exist only in pre-release builds (v2026.1123 / v2026.1126); the "Latest" stable (v2026.914.233613) still has the old slow path and no gamepad. Gamepad support needs a separately installed, licensed "Virtual HID Broker", not a free built-in.

### Cited Findings

Release status / packaging
- Release list (read 26 Nov 2026): v2026.1126.5025 (26 Nov 2026, pre-release), v2026.1123.40502 (23 Nov 2026, pre-release), v2026.914.233613 (15 Sep 2026, marked **Latest**), v2026.906.222525 (6 Sep 2026), v2026.516.143833 (16 May 2026), v2025.924.154138, v2025.923.33222, v2025.628.4510, v2025.122.141614. — [Sunshine releases](https://github.com/LizardByte/Sunshine/releases)
- v2026.516.143833 (16 May 2026) highlights include "Added signed dmg package for macOS" and "Capture audio on macOS using Tap API" (PR #4209), plus a signed .app bundle in a .dmg (#4759). — [Release v2026.516.143833](https://github.com/LizardByte/Sunshine/releases/tag/v2026.516.143833)
- Before that (mid-2025 to Jan 2026) macOS installs were badly broken: no usable macOS asset in v2025.x releases, Homebrew compile failures, Screen Recording permission could not be granted to a bare binary; maintainer pointed users to `sunshine-beta` Homebrew; prebuilt Homebrew bottles arrived 12 Jan 2026. A user reported success on M4 Mac mini / macOS Tahoe 26.1 only via a third-party .app wrapper. — [LizardByte discussion #777](https://github.com/orgs/LizardByte/discussions/777)
- Current docs: prebuilt DMGs for arm64 and x86_64; "Prebuilt DMG packages require macOS 15.0 (Sequoia) or newer"; Homebrew `brew tap LizardByte/homebrew && brew install sunshine` (or `sunshine-beta`). Permissions: Screen Recording, synthetic keyboard/mouse control, Local Network (macOS 15+), System Audio Recording, optional Microphone/Notifications. — [Sunshine docs: Getting Started (master)](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2getting__started.html)
- README lists macOS minimum as 15.0+, ScreenCaptureKit as the macOS capture method, VideoToolbox + software encoding as available encoders; maintainer stated the supported minimum as macOS 14.2 in a PR review (the two statements conflict). — [Sunshine README](https://github.com/LizardByte/Sunshine); [PR #5201](https://github.com/LizardByte/Sunshine/pull/5201)
- Moonlight does not forward Command; Sunshine maps Right Option to Command on macOS hosts. — [Sunshine docs: Getting Started](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2getting__started.html)

Capture
- Old capture path was AVFoundation `AVCaptureScreenInput` (deprecated in macOS 13, 8-bit BGRA per the PR author). — [PR #5201](https://github.com/LizardByte/Sunshine/pull/5201)
- A Sunshine 2026.715.205118 DMG build (July 2026) on Mac mini M4 / macOS 26.5.2 still logged "AVCaptureScreen" as capture method. — [Issue #5441](https://github.com/LizardByte/Sunshine/issues/5441)
- PR #5511 "feat(macos): implement SCKit-based capture and prefer it to AVFoundation where available" (martona, opened 16 Aug 2026) shows as **Merged** (last review comments 11 Nov 2026). ScreenCaptureKit (SCStream) becomes default on macOS 14+, AVFoundation kept as fallback; capture timestamps from sample-buffer PTS so Moonlight's "host latency" stat works on macOS; author reports ~10 ms host processing latency at 60 fps (his displays were 60 Hz; no 120 fps test). — [PR #5511](https://github.com/SunshineStream/Sunshine/pull/5511)
- Competing/follow-up SCK PRs: #5201 (closed unmerged 22 Jun 2026, "another contributor is working on this"), #5817 "ScreenCaptureKit capture, native VideoToolbox encoding" by andygrundman (open as of 22 Oct 2026; ported from OBS's SCK plugin; SDR+HDR, 4:2:0 and HEVC-only 4:4:4, disables macOS vsync during capture, SCK picker for display/window capture), #5957 "ScreenCaptureKit capture with HDR support" (macOS 15+, x420 PQ/BT.2020 into hevc_videotoolbox; merge status not confirmed). — [PR #5201](https://github.com/LizardByte/Sunshine/pull/5201); [PR #5817](https://github.com/LizardByte/Sunshine/pull/5817); [PR #5957](https://github.com/LizardByte/Sunshine/pull/5957)
- v2026.906.222525 added "Improved macOS display management ... uses libdisplaydevice to enumerate displays and apply or restore display changes" (#5338) and "wake sleeping display at the beginning of capture session" (#5291). — [Release v2026.906.222525](https://github.com/LizardByte/Sunshine/releases/tag/v2026.906.222525)

Encoder / codecs
- Config docs: `encoder = videotoolbox` (macOS only), `vt_coder` (H.264 entropy coder), `vt_realtime`. No macOS-specific HEVC/AV1 notes. — [Sunshine docs: Configuration (master)](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2configuration.html)
- On Apple Silicon hosts Sunshine finds H.264 and HEVC VideoToolbox encoders; `av1_videotoolbox` fails to open (M1 on macOS 14.5 in 2024; Mac mini M4 on macOS 26.5.2 in Jul 2026). — [Issue #2745](https://github.com/LizardByte/Sunshine/issues/2745); [Issue #5441](https://github.com/LizardByte/Sunshine/issues/5441)
- PR #6086 "feat(macos): native vt v2" (martona; merged to master 13 Nov 2026): replaces FFmpeg's VideoToolbox wrapper with a native `VTCompressionSession` encoder - capture buffers passed straight to the encoder, one frame in flight, low-latency rate control, no frame reordering, infinite GOP. Codecs: H.264 and HEVC including 10-bit Main10; "No AV1, because Apple hardware has no AV1 encoder." `encoder = videotoolbox` remains default and now means this native path. — [PR #6086](https://github.com/LizardByte/Sunshine/pull/6086)
- v2026.906 contained an interim fix "drop max_ref_frames=1 for h264_videotoolbox and enable PARALLEL_ENCODING" (#5200). — [Release v2026.906.222525](https://github.com/LizardByte/Sunshine/releases/tag/v2026.906.222525)

Latency figures (host side)
- PR #6086 benchmark on an **M5 Mac Studio**, host latency from Moonlight's overlay, HEVC 60 Hz 100 Mbps: 1080p - software x264 5 ms (80%+ CPU), FFmpeg VideoToolbox 33 ms (25% CPU), native VideoToolbox **7 ms** (20% CPU); 4K - software 11 ms (102% CPU), FFmpeg VT 100 ms, native VT **24 ms**. Manual tests covered 1080p60 and 4K120 in H.264 and HEVC at 50 Mbps. — [PR #6086](https://github.com/LizardByte/Sunshine/pull/6086)
- Before the native encoder, martona measured the (FFmpeg) VideoToolbox path as adding "roughly 120 ms" on his systems vs ~10-15 ms for software encoding. — [PR #5511](https://github.com/SunshineStream/Sunshine/pull/5511); [Issue #5441](https://github.com/LizardByte/Sunshine/issues/5441)
- Issue #5441 "MacOS hosting latency" (Mac mini M4, macOS 26.5.2, Sunshine 2026.715, wired, 1080p120 display, hevc_videotoolbox ~15 Mbps): streamed cursor visibly lags; reporter: "On a wired network, both Parsec and even TeamViewer perform way better than sunshine in terms of latency"; repeated "Encoder did not produce IDR frame when requested!" errors. Closed as completed 13 Nov 2026 via #6086. — [Issue #5441](https://github.com/LizardByte/Sunshine/issues/5441)
- Issue #5697 "MacOS: Very large slowdown between 2026.516.143833 and 2026.906.222525" (macOS 26 host, Moonlight on Linux): frame rate "dropped by half or more" with IDR-frame encoder errors; #6086 disables H.264 long-term reference frames, which its author linked to #5469/#5697. — [Issue #5697](https://github.com/LizardByte/Sunshine/issues/5697); [PR #6086](https://github.com/LizardByte/Sunshine/pull/6086)
- Mouse input from a macOS host feels delayed even when video/keyboard latency is acceptable; Moonlight maintainer classed it as host-specific. — [moonlight-qt issue #1895](https://github.com/moonlight-stream/moonlight-qt/issues/1895)

Max fps (60/90/120)
- Issue #2745 "[macOS] Stream artificially limited to 90fps when set to 120fps in Moonlight" (opened 23 Jun 2024, **still open**; reopened by maintainer 14 Jul 2026; users confirmed still present 10 Mar, 14 Jul and 11 Oct 2026). M1 MacBook Pro host with VideoToolbox: 40/60 fps requests delivered exactly, 120 fps request yields a steady 90 fps. **A Steam Deck client requesting 120 fps also got 90 fps.** No root cause identified; one user found software encoding reached 120 fps at 1080p while VideoToolbox capped at 90. — [Issue #2745](https://github.com/LizardByte/Sunshine/issues/2745)
- PR #6086 (native VT) caps the H.264 frame-rate hint at the level 5.2 limit "since higher rates made low-latency H.264 sessions drop every frame", and lists 4K120 among manual tests. — [PR #6086](https://github.com/LizardByte/Sunshine/pull/6086)

HDR
- Docs have no macOS HDR options (HDR options are Windows-only); README HDR table has no macOS entry. — [Sunshine docs: Configuration](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2configuration.html); [Sunshine README](https://github.com/LizardByte/Sunshine)
- Author of the merged SCK PR: macOS HDR capture "isn't a thing here yet"; HDR/EDR capture exists only in unmerged/unconfirmed PRs (#5201 closed, #5817 open, #5957 unknown). — [PR #5511](https://github.com/SunshineStream/Sunshine/pull/5511); [PR #5817](https://github.com/LizardByte/Sunshine/pull/5817)

Audio
- macOS 14.0+: leave Audio Sink blank to use native capture via Apple's Audio Tap API (since v2026.516, PR #4209). BlackHole/Soundflower remain an optional alternative (`audio_sink = BlackHole 2ch`). — [Sunshine docs: Getting Started](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2getting__started.html); [Release v2026.516.143833](https://github.com/LizardByte/Sunshine/releases/tag/v2026.516.143833)
- The Configuration page still carries the older wording ("Sunshine can only access microphones on macOS due to system limitations... To stream system audio use Soundflower or BlackHole") - docs are internally inconsistent. — [Sunshine docs: Configuration](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2configuration.html)

Gamepad on macOS host (the historically missing piece)
- Historically none: as of Jun 2025-Jan 2026 "Sunshine on macOS lacked virtual gamepad support". — [Discussion #777](https://github.com/orgs/LizardByte/discussions/777)
- 16 Aug 2026 LizardByte blog (Sunshine v2026.816 beta): introduced libvirtualhid (MIT) + paid Windows "Virtual HID Driver" ($14.99/year or $49.99 lifetime, up to 5 machines, internet needed when a gamepad is created); "Virtual gamepads are not supported on macOS yet, but adding them is planned future work." — [LizardByte blog, 2026-08-16](https://app.lizardbyte.dev/2026-08-16-introducing-libvirtualhid-and-virtual-hid-driver/?lng=en-US)
- PR #5171 "feat(macos): virtual HID gamepad emulating Razer Serval" (opened ~22 May 2026; closed 27 Sep 2026 in favour of #5807): used `IOHIDUserDeviceCreate`, needs Apple-restricted `com.apple.developer.hid.virtual.device` entitlement (maintainer said he submitted the Apple entitlement request); without an authorised signing identity it needed ad-hoc signing + AMFI disabled. Xbox emulation "did not work because Xbox controllers use the GIP protocol rather than HID"; input-only (no rumble/gyro/touchpad). In review: mapping worked for SDL/XInput consumers but **Apple's GameController.framework did not detect the device at all**. **Author tested on a MacBook Pro M4, macOS 26.5, with a Steam Deck as the Moonlight client.** A reviewer saw input lag in Steam and high Sunshine CPU. — [PR #5171](https://github.com/LizardByte/Sunshine/pull/5171)
- PR #5807 "feat(macos): add gamepad support using libvirtualhid" - opened 26 Sep 2026 by maintainer ReenigneArcher, **merged 27 Sep 2026**; its own TODO list still had unchecked "test gamepads on macOS/Windows/Linux" boxes. Appears in pre-releases v2026.1123.40502 and v2026.1126.5025, not in stable v2026.914. — [PR #5807](https://github.com/LizardByte/Sunshine/pull/5807); [Sunshine releases](https://github.com/LizardByte/Sunshine/releases)
- Current README: Generic, DualShock 4, DualSense, Switch Pro and three Xbox profiles are marked supported on macOS with the footnote "Requires the separately installed and licensed Virtual HID Broker." — [Sunshine README](https://github.com/LizardByte/Sunshine)
- Current docs: on macOS an unset `gamepad_driver` uses Virtual HID Broker; broker is not bundled in Sunshine's DMG - install its own DMG, approve it under Privacy & Security, activate a machine license from Sunshine's Troubleshooting page. The same page's macOS "Initial Setup" section still says "Gamepads are not currently supported" (stale text). — [Sunshine docs: Getting Started](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2getting__started.html); [Sunshine docs: Configuration](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2configuration.html)
- libvirtualhid platform doc for macOS: "Built-in profiles through the virtual HID broker"; requires "Signed broker, Apple entitlement, system permission, and machine license"; keyboard/mouse via CoreGraphics; touchscreen/trackpad/pen creation unavailable; "A game recognizing a profile still depends on that game's input stack." — [libvirtualhid platform-support.md](https://github.com/LizardByte/libvirtualhid/blob/master/docs/platform-support.md)
- libvirtualhid pre-releases v2026.1121.1857.31 / v2026.1123.1426.0 (21/23 Nov 2026): "feat(macOS): add gamepad broker" (#161), "fix(macos): enable GUI license activation" (#188), "fix(macos): let GameController decode virtual Xbox controllers" (#208), "perf(macos): request interactive QoS" (#167), "strip quarantine before bootstrapping the broker service" (#207). Latest stable libvirtualhid is v2026.914.1218.10 (no macOS broker). — [libvirtualhid releases](https://github.com/LizardByte/libvirtualhid/releases)
- Licensing: library MIT; Windows driver and Windows/macOS brokers under "LizardByte Source-Available License 1.0"; "A license is required for Windows driver-backed devices and macOS virtual gamepads." — [libvirtualhid repo](https://github.com/LizardByte/libvirtualhid)

### Inferences
- For this user (M5 MacBook Pro, macOS 26), the stable Sunshine release as of 26 Nov 2026 (v2026.914) is the wrong build: it most likely still uses AVFoundation capture + FFmpeg VideoToolbox (tens to >100 ms host latency, IDR errors) and has no gamepad. The Nov 2026 pre-releases (or `sunshine-beta`) are the first builds where a Mac host is plausibly "Windows-like" in latency (7 ms host latency at 1080p on M5 Mac Studio per the PR author). I did not see a release note explicitly listing #5511/#6086 in the pre-release (page truncated), so "pre-release contains SCK + native VT" is inferred from merge dates (11-13 Nov) preceding the 23 Nov tag.
- Whether the 90 fps cap (#2745) is gone with SCK + native VT is unverified: the issue is still open, last "still present" report (11 Oct 2026) predates the 13 Nov native-encoder merge, and #6086's "4K120" manual test hints it may now work. At the Deck's 1280x800 a 90 fps stream on the OLED's 90 Hz panel would be a perfect match anyway; the LCD Deck is 60 Hz.
- The macOS gamepad path is brand-new (weeks old), license-gated, and maintainer-untested at merge time; price for the macOS broker license is not stated separately - likely the same LizardByte license product as Windows ($14.99/yr or $49.99 lifetime), but that is an assumption.
- AV1 is irrelevant for a Mac host: no Apple Silicon hardware AV1 encoder through M5 per Sunshine's own encoder probes and PR text. HEVC (optionally Main10) is the best codec for Mac-to-Deck.

### Gaps
- No published end-to-end (glass-to-glass) latency measurement for a Mac host to a Steam Deck. Only host-side "host latency" numbers exist.
- No confirmation that HDR streaming from a macOS host works in any shipped build.
- Exact macOS broker price, trial availability, and whether rumble/gyro/touchpad are forwarded on macOS: not documented on pages I could read (the libvirtualhid `macos-setup.md` URL returned 404).
- Could not read the truncated tail of the v2026.1123/1126 release notes to list every included macOS PR.

---

## 2. macOS-focused Sunshine forks and third-party gamepad workarounds

### Takeaway
Several small forks filled the gaps before upstream did (virtual display, SCK audio/video, gamepad), but all are tiny hobby projects; the gamepad ones either require disabling AMFI or depend on another alpha-stage app that holds Apple's virtual-HID entitlement. With upstream merging SCK, native VT and a broker in Sep-Nov 2026, the forks' main remaining unique feature is the automatic client-matched virtual display (Lumen).

### Cited Findings
- **Lumen** (lumaaaaaa/Lumen; mirrors/forks trollzem/Lumen (404 on 26 Nov 2026) and saxlamen/Lumen): "Native macOS game streaming for Apple Silicon. Fork of Sunshine with system audio, virtual displays, gamepad support, and VideoToolbox fixes." Requires macOS 14+ and Apple Silicon; ScreenCaptureKit SCStream capture of a **virtual display created with the private CGVirtualDisplay API via a helper subprocess, matching the client's requested resolution and refresh rate, destroyed when the last client disconnects**; system audio via ScreenCaptureKit (no BlackHole); README self-reports ~15 ms encode for 1080p60 H.264 VideoToolbox and ~18 ms for HEVC on an M4 Mac mini, "1 ms encode-to-network"; only 1080p60 and 4K60 mentioned; HDR not mentioned; virtual gamepad via IOHIDUserDevice requires **AMFI disabled via Recovery Mode and binaries re-signed** with the HID entitlement (SIP can stay on); build-from-source install script. Repo stats: 0-7 stars, 20 commits in the original. — [lumaaaaaa/Lumen](https://github.com/lumaaaaaa/Lumen); [saxlamen/Lumen](https://github.com/saxlamen/Lumen)
- **srikanthamsa/sunshine-macos-gamepads**: Sunshine fork that forwards Moonlight controller state over a local socket to **OpenJoystickDriver (OJD)**, a separately signed/notarized app that already holds the virtual-HID entitlement and creates the pad via IOHIDUserDevice; SIP stays enabled; pad appears as "Xbox Adaptive Controller" (045e:0b0c); up to 4 pads; rumble disabled; no motion/touchpad/battery; OJD is "pre-release alpha" and its API changes between alphas; tested on macOS 27.2 arm64 per README; 10 stars. An open issue reports no gamepad input with OJD 0.6.0-alpha.3 and none in CrossOver/Wine with the SDLCompatible persona. — [sunshine-macos-gamepads](https://github.com/srikanthamsa/sunshine-macos-gamepads); [its issue #3](https://github.com/srikanthamsa/sunshine-macos-gamepads/issues/3)
- **ahhTou/sunshine-mod**: personal fork "optimising macOS ScreenCaptureKit capture and VideoToolbox encode latency" (listed in search results only; not read). — [ahhTou/sunshine-mod](https://github.com/ahhTou/sunshine-mod)
- Apple developer forum threads (2025-2026) state macOS has no public virtual game-controller framework and ask for a way to expose a virtual gamepad without restricted entitlements. — [Apple Developer Forums thread 812774](https://developer.apple.com/forums/thread/812774); [thread 820708](https://developer.apple.com/forums/thread/820708)
- Karabiner-DriverKit-VirtualHIDDevice implements a virtual keyboard and mouse (not a gamepad) with DriverKit. — [pqrs-org/Karabiner-DriverKit-VirtualHIDDevice](https://www.github.com/pqrs-org/Karabiner-DriverKit-VirtualHIDDevice)

### Inferences
- The structural reason gamepads were missing for years is Apple's restricted `com.apple.developer.hid.virtual.device` entitlement: only a vendor with Apple's per-team approval can ship a signed virtual HID gamepad that works with SIP/AMFI on. LizardByte's "Virtual HID Broker" and OJD are the two projects that say they have it.
- Lumen's CGVirtualDisplay approach is the only found host that natively gives "virtual display at the client's exact mode" on macOS; upstream Sunshine has no virtual-display option on macOS (all `dd_*` options are Windows-only, see section 1 config citation).

### Gaps
- Apollo, Vibepollo and similar Sunshine forks: I found no evidence of macOS builds in this session (search results listed only third-party mirrors); my background understanding is that Apollo is Windows-only, but I did not verify that against the Apollo repo. No project named "Vibepollo" with macOS hosting was confirmed.
- No independent testing of Lumen's latency claims or its behaviour on macOS 26 / M5.

---

## 3. Moonlight on Steam Deck (client side)

### Takeaway
The Deck is a strong Moonlight client: hardware decode times are sub-millisecond to ~2 ms even for 4K120 AV1 10-bit, and Moonlight-qt has HDR on Linux/Deck since mid-2024. The observed problems are in gamescope presentation/frame pacing (mostly docked at 4K HDR), not decode. For a Mac host the codec will be HEVC (or H.264); AV1 decode on the Deck is irrelevant because the Mac cannot encode it.

### Cited Findings
- Steam Deck OLED (SteamOS 3.8.15, Jul-Sep 2026) hardware-decoded an AV1 10-bit HDR 4K120 Sunshine stream with reported decode times 0.51 ms, 0.63 ms and (one overlay) 2.12 ms; frame-queue delay ranged 0.03-21.14 ms; in Gaming Mode rendering fell to ~54-60 fps (23-40 fps with HDR+VSync) while Desktop Mode reached ~90-120 fps; cause unresolved (gamescope composition vs Moonlight Vulkan/libplacebo). This was docked to a 4K TV with a Windows RTX 5080 host. — [gamescope issue #2469](https://github.com/ValveSoftware/gamescope/issues/2469)
- Moonlight-qt gained HDR support for Linux / Steam Deck in June 2024. — [GamingOnLinux, 2024-06](https://gamingonlinux.com/2024/06/moonlight-pc-for-game-streaming-via-sunshine-gets-hdr-support-for-linux-steam-deck)
- Moonlight FAQ: decode latency "varies widely depending on your client hardware, bitrate, stream frame rate, and stream resolution"; increasing frame rate to 90 or 120 fps may reduce decode latency on some devices; the overlay numbers are not a full end-to-end measurement. — [Moonlight FAQ](https://github.com/moonlight-stream/moonlight-docs/wiki/Frequently-Asked-Questions)
- A Steam Deck client asking a macOS (M1) Sunshine host for 120 fps received 90 fps (host-side cap, see #2745). — [Sunshine issue #2745](https://github.com/LizardByte/Sunshine/issues/2745)
- Guides recommend 1280x800 stream resolution to match the Deck panel, HEVC as the "sweet spot" codec on the Deck, and treating 90 Hz as optional when pacing/network are stable (secondary blog sources). — [positioniseverything HDR-to-OLED-Deck guide](https://www.positioniseverything.net/how-to-stream-hdr-games-from-a-pc-to-an-oled-steam-deck/); [tech-insider Sunshine/Moonlight setup 2026](https://tech-insider.org/sunshine-moonlight-streaming-setup-2026/)
- A moonlight-qt issue notes that mouse input feels less sluggish on the Steam Deck Moonlight client than on the macOS Moonlight client (client-side comparison). — [moonlight-qt issue #1929](https://github.com/moonlight-stream/moonlight-qt/issues/1929)

### Inferences
- On the Deck's internal 1280x800 panel, HEVC decode cost will be negligible (if 4K120 AV1 is ~0.5-2 ms). The end-to-end budget with a Mac host is dominated by the host (7 ms at 1080p with native VT on M5; far worse on the stable build) plus Deck frame queue/vsync (up to one refresh interval, 11 ms at 90 Hz).
- HDR on the Deck OLED will not be usable from a Mac host today because the host side has no shipped HDR capture, regardless of Moonlight's support.

### Gaps
- No sourced number for Moonlight-qt's maximum bitrate on the Deck, or measured network latency on a wired/USB link. Not found in this session.
- No Deck-internal-display (1280x800@90) measurements with HEVC specifically.
- Did not confirm the current Moonlight-qt version/flatpak release date.

---

## 4. Steam Remote Play with a Mac host

### Takeaway
Valve officially supports macOS as a Remote Play host and non-Steam shortcuts "may work but [are] not officially supported"; Valve has been actively improving Remote Play in 2026 (HDR to Deck OLED, AV1, the very-low-latency Pyrowave codec which is listed for macOS in Steam Beta). But I found no confirmed report of a Mac host streaming a non-Steam game (e.g. WoW/Battle.net) to a Steam Deck, and no documentation of Apple Silicon hardware encoding in Remote Play - this path is plausible and cheap to test but unverified.

### Cited Findings
- Valve's Remote Play FAQ (as quoted in search results; the page body itself did not render for me): streaming from a macOS host is supported on macOS 10.8 and newer; "Streaming non-Steam games in the Steam library may work but is not officially supported." — [Steam Support: Steam Remote Play](https://help.steampowered.com/en/faqs/view/0689-74B8-92AC-10F2)
- 2019 user report: non-Steam shortcuts stopped being streamable from a MacBook host after a client update (only a greyed-out "install" button). Old; may be outdated. — [Steam community: Unable to stream Non-Steam games on Mac OSX 10.15.1](https://steamcommunity.com/groups/homestream/discussions/0/1643178512745213024/)
- Steam client became native Apple Silicon in a June 2025 beta (Steam version 1749753892+). — [Tom's Hardware](https://www.tomshardware.com/video-games/pc-gaming/steam-beta-gets-native-apple-silicon-support-the-only-public-arm-version-of-steam)
- 26 Nov 2025 report: on the native Apple Silicon Steam beta, Remote Play showed Windows and Steam Deck hosts as "Not Available" to the Mac client; no Valve reply in thread. (Mac-as-client, but shows Remote Play regressions on the ARM client.) — [Steam Client Beta discussion](https://steamcommunity.com/groups/SteamClientBeta/discussions/0/684112827030497580/)
- 29 Jul 2026 Steam Beta: "Added support for HDR streaming on Steam Deck OLED"; AV1 streaming on Steam Deck only with the experimental SteamRT3 client. Article does not list host OS/encoder support. — [GamingOnLinux, 2026-07-29](https://www.gamingonlinux.com/2026/07/steam-beta-adds-hdr-streaming-on-steam-deck-oled/)
- 22 Sep 2026 Steam Beta: experimental **Pyrowave** Remote Play codec (GPU intra-only codec by Hans-Kristian Arntzen), "available in the Steam Beta" on **macOS and Windows**, on Linux only with the SteamRT3 client, enabled in System settings on Steam Deck/SteamOS; off by default; uses ~5-10x the bandwidth of other codecs (fixed bitrate selectable 100-500 Mbit/s); Valve recommends wiring both machines with at least Gigabit Ethernet; described as "extremely low end to end latency with a good network"; HDR automatic if both ends support it; optional 4:4:4. The article does not state which role (host/client) each platform supports. — [GamingOnLinux, 2026-09](https://www.gamingonlinux.com/2026/09/steam-beta-adds-experimental-new-pyrowave-video-codec-for-remote-play/)
- A Steam Deck news item notes a Steam Client Beta added HEVC encoding when streaming *to* macOS (Mac as client). — [steamdeck.com news](https://www.steamdeck.com/id/news?p=94)

### Inferences
- If the wired USB-C link provides >=1 Gbit/s IP, Pyrowave (100-500 Mbit/s, GPU encode/decode on both ends) is the one stack designed for exactly "fat wired link, minimal latency" - and unlike Sunshine it would bring Valve's own controller forwarding (Steam Input) for free. Whether Pyrowave encode works on an Apple Silicon *host* and decode on the Deck in Nov 2026 is not confirmed by any source I read.
- Remote Play's controller path on a macOS host would hand WoW a Steam-virtualised controller only if Steam can inject one on macOS; otherwise Steam Input would send keyboard/mouse. Not verified.

### Gaps
- No source confirming Mac host -> Steam Deck Remote Play of a non-Steam game in 2025-2026, nor quality/latency figures, nor whether Remote Play uses VideoToolbox hardware encode on Apple Silicon.
- No source on whether Remote Play/Steam Link host discovery works across a point-to-point USB network (it relies on LAN discovery; behaviour on a USB NCM/RNDIS link was not found). Needs a hands-on test or the link researcher's input.
- Whether Battle.net's launcher handoff (shortcut launches Battle.net, which launches WoW) breaks Remote Play's game-window tracking on macOS: not found.

---

## 5. Parsec

### Takeaway
Parsec can host on Apple Silicon macOS and has a Linux client that can be run on the Deck in Desktop Mode, and at least one user found its Mac-host latency clearly better than (pre-Nov-2026) Sunshine - but Parsec's own docs say macOS hosts have no gamepad support and are "best for productivity", so it is a keyboard/mouse-only path too.

### Cited Findings
- Parsec macOS app page: "Gamepads are not available for macOS hosts"; host feature matrix lists gamepad support as Windows yes / macOS no (matrix page is old). — [Parsec App for macOS](https://support.parsec.app/hc/en-us/articles/32381394408596-Parsec-App-for-macOS); [Parsec Feature Matrix](https://support.parsec.app/hc/en-us/articles/4407194154253-Feature-Matrix)
- Parsec hosting page: macOS devices "are currently best for productivity, and do not have controller or full support for mouse in first person games at this time" (page date not shown). — [Parsec: Hosting and Permissions](https://support.parsec.app/hc/en-us/articles/4422936497165-Hosting-and-Permissions)
- macOS hosting requirements: macOS 10.15+, 2019 or later Mac hardware incl. Apple M1 recommended; manual permission grants. — [Parsec: Install on macOS](https://support.parsec.app/hc/en-us/articles/4423549357837-Install-Parsec-app-on-macOS)
- Clients: Windows, Linux, macOS, Android, plus a Chromium web client; no official Steam Deck app - only the Linux client via Desktop Mode (secondary, Dutch-language guide). — [Parsec specs via search summary](https://support.parsec.app/hc/en-us/articles/4425688194189); [tech-insider.org (NL)](https://tech-insider.org/nl/?p=658)
- Community workaround: **GuestPad**, "a gamepad adapter to make GamePad forwarding work on MacOS hosts when using Parsec" - Apple Silicon, macOS 15+, needs separate "PadLink" install, modifies the Parsec app bundle; unofficial preview. — [Broomm/guestpad](https://github.com/Broomm/guestpad)
- Mac mini M4 user (Jul 2026, wired): "both Parsec and even TeamViewer perform way better than sunshine in terms of latency" (comparison against Sunshine 2026.715, before native VT/SCK). — [Sunshine issue #5441](https://github.com/LizardByte/Sunshine/issues/5441)

### Inferences
- Parsec is a viable fallback for a KB+M-mapped WoW session but requires an account/online auth, and the Linux client on SteamOS runs outside Valve's packaging (Desktop Mode / added as non-Steam app), so hardware decode quality on the Deck is unverified.

### Gaps
- No 2026 confirmation of Parsec Linux client behaviour (hardware decode, 90 fps) on SteamOS 3.8; no measured Mac-host latency numbers; no statement on whether "mouse in first person games" (relative mouse) on macOS hosts has been fixed - this matters for WoW's right-click camera turn.

---

## 6. Other remote-desktop options (NoMachine, RustDesk, Jump Desktop, Splashtop, Apple Screen Sharing, AnyDesk, Rainway, Chrome Remote Desktop, VNC)

### Takeaway
I found no evidence that any general remote-desktop product offers game-grade latency plus gamepad passthrough from a macOS host to a Linux client; searches surfaced only two newer niche projects (Glass, Remio) with self-reported claims. Treat this whole category as "not competitive with Sunshine/Moonlight or Steam Remote Play; unverified".

### Cited Findings
- **Glass** (open source): "Low-latency remote desktop for macOS and Linux" hosts, browser-based viewer, README self-claims ~20 ms delay on a Mac; Linux host support beta/Wayland; no gamepad claim found. — [Ntarasiuk/glass](https://github.com/Ntarasiuk/glass)
- **Remio**: vendor page claims macOS hosts, Linux clients and 1:1 gamepad passthrough (marketing claim, unverified). — [remio.net](https://remio.net/)
- TeamViewer was reported as lower-latency than mid-2026 Sunshine on a Mac mini M4 host (one user, cursor latency). — [Sunshine issue #5441](https://github.com/LizardByte/Sunshine/issues/5441)

### Inferences
- None of these is likely to beat a Nov-2026 Sunshine pre-release (7 ms host latency, HEVC hardware encode) for a game at 90 fps; none is documented to inject a virtual gamepad on macOS (the same Apple entitlement barrier applies to every vendor).

### Gaps
- Not researched to citable depth (no sources fetched): NoMachine, RustDesk, Jump Desktop/Fluid, Splashtop, AnyDesk, Chrome Remote Desktop, VNC, Apple Screen Sharing High Performance, Rainway. Unsourced background knowledge only, to be verified before use in the report: NoMachine, RustDesk, AnyDesk, Splashtop, Chrome Remote Desktop and VNC have Linux clients but are desktop-oriented (typically <=60 fps, no gamepad injection on macOS hosts); Jump Desktop's Fluid protocol has no native Linux client as far as I know; Apple Screen Sharing "High Performance" mode is Apple-silicon Mac-to-Mac only; Rainway shut down. None of these statements was verified in this session.

---

## 7. Virtual display on macOS at 1280x800 @ 90/120 Hz, lid closed / independent of the built-in panel

### Takeaway
Upstream Sunshine has no macOS virtual-display feature; you must supply the display yourself (BetterDisplay virtual screen, HDMI dummy plug) or use the Lumen fork, which creates a CGVirtualDisplay matching the client's requested mode. I found no source that confirms the full combination "BetterDisplay virtual screen + Sunshine + 120 Hz + lid closed" working.

### Cited Findings
- Sunshine docs: all `dd_*` display-device options are Windows-only; macOS only has `output_name` to select an existing display by id. — [Sunshine docs: Configuration](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2configuration.html)
- Sunshine v2026.906 on macOS now enumerates displays through libdisplaydevice and can "apply or restore display changes", and wakes a sleeping display when a capture session starts (#5338, #5291). — [Release v2026.906.222525](https://github.com/LizardByte/Sunshine/releases/tag/v2026.906.222525)
- Lumen: CGVirtualDisplay (private API, macOS 14+) virtual display matching the client's requested resolution and refresh rate, created per session and destroyed afterwards; SCK captures it "at the client's requested frame rate". README does not address lid-closed operation. — [lumaaaaaa/Lumen](https://github.com/lumaaaaaa/Lumen)
- BetterDisplay offers virtual screens with configurable resolution, custom resolutions and display disconnect; its wiki warns that mirroring setups involving virtual screens can fail or revert; the BetterDummy predecessor states compatibility with headless mode on Apple Silicon and notes that "Virtual Displays have some intrinsic limitations in current macOS versions". — [waydabber/BetterDisplay](https://GitHub.com/waydabber/BetterDisplay); [BetterDisplay wiki: Fully scalable HiDPI desktop](https://github.com/waydabber/BetterDisplay/wiki/Fully-scalable-HiDPI-desktop)
- 120 fps capture/encode on macOS: upstream native-VT PR lists 4K120 manual tests (M5 Mac Studio); the long-standing issue is delivery capped at 90 fps when 120 is requested. — [PR #6086](https://github.com/LizardByte/Sunshine/pull/6086); [Issue #2745](https://github.com/LizardByte/Sunshine/issues/2745)
- A third-party streaming-setup doc ("fauxput") describes a macOS virtual-display streaming setup (seen in search results only; not read). — [fauxput streaming setup](https://bdelwood.github.io/fauxput/streaming-setup.html)

### Inferences
- The cleanest route for "Deck-native 1280x800 (16:10), 90 Hz, independent of the MacBook panel" is a virtual display whose refresh rate is >= the stream fps; BetterDisplay is the mainstream tool, Lumen automates it. WoW's native macOS client lets you choose the monitor and a windowed/fullscreen resolution in its Graphics settings, so running it on a virtual display should be possible, but I have no source confirming it.
- 16:10 at 1280x800 is also exactly a scaled MacBook mode, so simply streaming the built-in display at a scaled resolution (lid open) is the zero-extra-software fallback; the ProMotion panel is 120 Hz.

### Gaps
- No source confirming ScreenCaptureKit delivers a true 120 fps from a virtual (CGVirtualDisplay/BetterDisplay) display on macOS 26, nor whether virtual displays' refresh pacing is real vsync.
- Clamshell requirements (power + external display, or whether a virtual display alone keeps an Apple Silicon MacBook awake with the lid closed) were not researched to a citable source. Background (unverified): Apple's clamshell mode normally requires AC power and an external display; a virtual display alone is generally not sufficient and users rely on dummy plugs or tools that prevent lid-close sleep.
- No source on HDMI dummy plugs supporting 1280x800@90/120 on Apple Silicon.

---

## 8. Input path for World of Warcraft (gamepad vs. keyboard/mouse mapping)

### Takeaway
WoW has had native gamepad support since 9.0.1 (Oct 2020) via `/console GamePadEnable 1`, and according to a 2026 third-party tool it reads pads through a bundled SDL2 (with a per-install `gamecontrollerdb.txt`) on macOS too - which means a virtual HID gamepad on the Mac is likely to be seen by WoW even when Apple's GameController framework ignores it. With the Nov-2026 Sunshine pre-release + licensed Virtual HID Broker a true gamepad path now exists; the robust fallback (works on any host, incl. stable Sunshine, Parsec) is to let Steam Input on the Deck emit keyboard/mouse.

### Cited Findings
- Native gamepad support arrived in patch 9.0.1; enable with `/console GamePadEnable 1`; bind via the normal Key Bindings UI; left stick movement, right stick camera; CVars include `GamePadCursorCentering`, `GamePadEmulateCtrl/Shift/Alt`, `GamePadCursorLeftClick/RightClick`, `GamePadFaceMovement`, `GamePadEmulateEsc`, `GamePadForceXInput`; shoulder buttons act as Ctrl/Shift modifiers by default (community guide, 17 Oct 2020; tested with Xbox 360/One pads; no macOS statements). — [Blizzard forums: Guide to the new gamepad/controller support in 9.0.1](https://us.forums.blizzard.com/en/wow/t/guide-to-the-new-gamepadcontroller-support-in-901/683913)
- macOS specifics (old reports): Xbox One controller worked with WoW's native support on a Mac while a PS5 DualSense was not registered by WoW although other apps saw it. — [Blizzard forums: WoW for mac not working with PS5 game controller](https://us.forums.blizzard.com/en/wow/t/wow-for-mac-not-working-with-ps5-game-controller/796945); [WoW not recognizing PS4 controller on Mac](https://us.forums.blizzard.com/en/wow/t/wow-not-recognizing-ps4-controller-on-mac/689955)
- 2026 third-party tool "ForeverPad": states WoW bundles SDL2 and reads controllers through SDL; mappings go in `gamecontrollerdb.txt` in each flavor's `WTF` folder (paths given for Windows and macOS, `_retail_`, `_classic_`, etc.); tested on macOS 26.5.2 with SDL 2.32; notes macOS's GameController framework ignores generic DInput pads; also states ConsolePort 3.3.10 is blocked by client addon restrictions in the build it tested ("World of Warcraft: Forever" 1.60.1.70790), so native gamepad bindings are used there. Secondary source, not verified against the client. — [lcx0cd/foreverpad](https://github.com/lcx0cd/foreverpad)
- ConsolePort is the main gamepad UI addon; PC Gamer (2025-2026 era) describes it as an "excellent gamepad friendly addon"; its wiki notes the legacy version needed third-party KB/M emulation while modern versions build on native gamepad support. — [PC Gamer](https://www.pcgamer.com/games/world-of-warcraft/playing-world-of-warcraft-with-a-controller-might-become-my-preferred-playstyle-thanks-to-this-excellent-gamepad-friendly-addon-thats-letting-me-enjoy-azeroth-from-my-couch); [ConsolePort wiki](https://github.com/seblindfors/ConsolePort/wiki/1.-Instructions)
- Can a client-only controller be presented to the Mac? Yes in principle since Sep-Nov 2026: Sunshine pre-release + Virtual HID Broker (Xbox/DS4/DualSense/Switch Pro/generic profiles); earlier experimental device was recognised by SDL/XInput-style consumers and Steam but **not** by Apple GameController.framework; libvirtualhid later added "let GameController decode virtual Xbox controllers" (#208, Nov 2026 pre-release). — [Sunshine README](https://github.com/LizardByte/Sunshine); [PR #5171](https://github.com/LizardByte/Sunshine/pull/5171); [libvirtualhid releases](https://github.com/LizardByte/libvirtualhid/releases)
- Workaround without host gamepad emulation: Steam Input can translate Deck controls into keyboard and mouse events for any non-Steam shortcut (e.g. Moonlight), mapping the cursor to a stick or trackpad and frequently used keys to buttons. — [nerdburglars: Master controller support on Steam Deck](https://nerdburglars.net/how-to-master-controller-support-on-steam-deck-from-unplayable-to-perfect/); [nerdburglars: Steam Deck with mouse and keyboard](https://nerdburglars.net/gameguides/how-to-play-steam-deck-games-with-mouse-and-keyboard/)
- Host-side KB/M quality notes for macOS: Sunshine forwards keyboard/mouse via CoreGraphics synthetic input; Command is not forwarded by Moonlight (Right Option = Command); 2026 fixes for modifier state, left/right modifier identity, scroll scaling, and "mouse clicks dropped after a cursor warp" (libvirtualhid #205); reports of laggy remote cursor/mouse on macOS hosts. — [Sunshine docs: Getting Started](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2getting__started.html); [Release v2026.516.143833](https://github.com/LizardByte/Sunshine/releases/tag/v2026.516.143833); [libvirtualhid releases](https://github.com/LizardByte/libvirtualhid/releases); [moonlight-qt issue #1895](https://github.com/moonlight-stream/moonlight-qt/issues/1895)

### Inferences
- Because WoW (per ForeverPad) consumes controllers via SDL rather than only Apple's GameController framework, the virtual pad most likely to "just work" in WoW on macOS is an SDL-known identity (Xbox-style profile); the earlier failure mode "GameController.framework doesn't see it" is probably not fatal for WoW. This is an inference chain from two secondary sources - needs an on-device test.
- KB+M mapping through Steam Input is acceptable for WoW in principle (the game is natively KB+M, and pre-9.0 ConsolePort worked exactly this way), but it loses analog movement/camera and makes WoW's mouselook dependent on relative-mouse behaviour over the stream - the area where macOS hosts have had the most bugs (cursor warp, laggy cursor). The native-gamepad route avoids mouse emulation for camera entirely, which is a strong reason to prefer it.
- Deck trackpads as mouse + back paddles as modifiers is the usual Deck WoW layout when running WoW locally; the same layout applies unchanged when the target is Moonlight.

### Gaps
- No Blizzard documentation found on which controllers/framework WoW's macOS client supports in 2026; no report of WoW on macOS recognising a Sunshine/OJD virtual gamepad.
- No Moonlight-specific documentation found on how Steam Input KB/M events vs. Moonlight's own gamepad capture interact in Gaming Mode (e.g. needing a Steam Input layout that sends only KB/M so Moonlight does not also forward a gamepad).
- ConsolePort status on macOS/Apple Silicon and on the current retail build was not verified.

---

## 9. Blizzard ToS / Warden concerns (streaming your own session; input remapping)

### Takeaway
There is no official Blizzard statement that self-hosted streaming (Sunshine/Moonlight, Steam Remote Play) of your own client to your own device is allowed or forbidden. The EULA's "Cloud Computing" clause (1.C.v) targets unauthorized third-party cloud/streaming services; community opinion on whether it covers self-hosting is split, and Blizzard declines to give yes/no answers. One-to-one remapping is generally regarded as fine; automation/multi-action input and input broadcasting are the enforced area.

### Cited Findings
- EULA Section 1.C.v ("Cloud Computing") as quoted on Blizzard's forums: prohibits use "in connection with any unauthorized third-party 'cloud computing' services, 'cloud gaming' services, or any software or service designed to enable the unauthorized streaming or transmission of Game content from a third-party server to any device", and "does not prohibit the use of any service that has been authorized by Blizzard." — [Blizzard forums: Clarity on supported streaming options (20-22 Sep 2026)](https://us.forums.blizzard.com/en/wow/t/clarity-on-supported-streaming-options/2356149)
- In that Sep 2026 thread a user asked specifically about Sunshine/Moonlight desktop-to-laptop and Steam Remote Play; no Blizzard staff replied; a community member argued Sunshine's self-description as a "cloud gaming server" makes it risky; the Remote Play question went unanswered. — [same thread](https://us.forums.blizzard.com/en/wow/t/clarity-on-supported-streaming-options/2356149)
- May 2025 thread on streaming WoW from one's own PC to a Steam Deck: no staff reply; posters cite an older blue post saying "you aren't going to get a 'Yes' or 'No' answer as there are too many variables to consider"; opinions split between "clause targets third-party services, own machines not banned though not explicitly approved" and "your PC becomes a third-party server". — [Blizzard forums: A question about streaming the game to a Steam Deck and the TOS](https://us.forums.blizzard.com/en/wow/t/a-question-about-streaming-the-game-to-a-steam-deck-and-the-tos/2105089)
- GeForce NOW is an authorized service for WoW (announced via NVIDIA 30 May 2024; Blizzard confirmed on forums). — [MassivelyOP, 2024-06-03](https://massivelyop.com/2024/06/03/world-of-warcraft-arrives-on-geforce-nows-cloud-service-though-blizzard-hasnt-confirmed-it/)
- Input: community consensus in Blizzard forum threads is that key remapping "has never been an issue"; the problem is one key press executing more than one command, and Blizzard's 2020 policy change targeted software that mirrors keystrokes to multiple clients. — [Blizzard forums: Blizzard banning all software that emulates a key input](https://us.forums.blizzard.com/en/wow/t/blizzard-banning-all-software-that-emulates-a-key-input/956893?page=2)
- Steam Deck users report never having read of bans for remote desktop or Deck play (anecdotal). — [Blizzard forums: Steam Deck and WoW](https://us.forums.blizzard.com/en/wow/t/steam-deck-and-wow/1289787)

### Inferences
- In the user's setup the WoW client runs unmodified on its supported platform (macOS) and nothing touches the game process; the stream host only captures the screen and injects OS-level HID/synthetic input. Practical risk appears low and I found no report of action taken for self-hosted streaming, but it is formally a grey area, not an explicitly permitted use. Keep Steam Input layouts strictly one-press-one-action (no turbo/macros/sequences).

### Gaps
- Did not read the EULA text on blizzard.com directly, nor locate the original blue post. No information found on Warden behaviour toward synthetic (CGEvent) input or virtual HID devices specifically.

---

## 10. Real-world reports: M-series Mac host -> Steam Deck (or other Moonlight clients)

### Takeaway
Reports are sparse and mostly from GitHub rather than Reddit; they describe a Mac host that until Nov 2026 was clearly worse than a Windows host (90 fps cap, laggy cursor, 30-120 ms encoder latency, IDR errors, no gamepad), with the developers who fixed these issues testing on exactly this class of hardware (M4/M5 Macs, Steam Deck client).

### Cited Findings
- MacBook Pro M4 / macOS 26.5 host with a **Steam Deck Moonlight client** was the test rig for the first working upstream macOS virtual-gamepad PR (May-Sep 2026). — [PR #5171](https://github.com/LizardByte/Sunshine/pull/5171)
- Steam Deck client requesting 120 fps from an M1 MacBook Pro host gets 90 fps (2024; issue still open Nov 2026). — [Issue #2745](https://github.com/LizardByte/Sunshine/issues/2745)
- Mac mini M4, wired, Jul 2026: remote cursor lag; Parsec/TeamViewer felt much better. — [Issue #5441](https://github.com/LizardByte/Sunshine/issues/5441)
- macOS 26 host -> Linux Moonlight client: frame rate halved after upgrading 2026.516 -> 2026.906. — [Issue #5697](https://github.com/LizardByte/Sunshine/issues/5697)
- SCK PR tester (M4, macOS 26.5.2): default VideoToolbox H.264 path showed frozen/green frames on the client (attributed to pre-existing issue #5469, later addressed by disabling LTR frames in #6086). — [PR #5511](https://github.com/SunshineStream/Sunshine/pull/5511); [PR #6086](https://github.com/LizardByte/Sunshine/pull/6086)
- Hacker News commenter: an M2 Air cannot run iOS simulators and Sunshine simultaneously without thermal throttling (anecdote about host load). — [Hacker News item 50436655](https://news.ycombinator.com/item?id=50436655)
- M4 Mac mini / macOS Tahoe 26.1 user got Sunshine working (Jan 2026) only via Homebrew beta + .app wrapper, and needed automatic login for auto-start. — [Discussion #777](https://github.com/orgs/LizardByte/discussions/777)
- DEV Community post "How I fixed Sunshine screen sharing on macOS Tahoe: the native wrapper method" (seen in results, not read) corroborates the Tahoe permission problem for non-.app installs. — [dev.to](https://dev.to/sanjayajoseph/how-i-fixed-sunshine-screen-sharing-on-macos-tahoe-the-native-wrapper-method-558g)

### Inferences
- Expect the experience to depend heavily on the exact Sunshine build: stable 2026.914 = the complaints above; a build containing #5511 + #6086 (+ #5807 and the broker for gamepad) = likely close to a Windows host for SDR HEVC at 1280x800, with fps above 90 and HDR still unproven.
- An M5 MacBook Pro running WoW at 120 fps plus a hardware HEVC encode has ample headroom (native VT used ~20% of one core on M5 Mac Studio), but capture + game on the same GPU and thermals on battery are untested.

### Gaps
- Reddit (r/SteamDeck, r/MoonlightStreaming, r/macgaming, r/wow) threads did not surface in search results; no first-hand report of WoW specifically streamed Mac -> Deck was found. No user reports yet (as of 26 Nov 2026) for the days-old pre-releases with gamepad support.

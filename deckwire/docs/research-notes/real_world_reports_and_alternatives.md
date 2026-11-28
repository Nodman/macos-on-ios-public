# Real-world reports and alternatives: Steam Deck as a wired display/controller for a Mac running WoW

Research date: 2026-11-26. Evidence tags used below:
**[M]** = measured number from a primary report (overlay stats, review measurements);
**[A]** = anecdote / single user report;
**[V]** = vendor or project self-claim;
**[S]** = taken from a search-result snippet only, page not fetched in this session (lower confidence).

Headline for the report writer: I found **no public report of anyone streaming a Mac to a Steam Deck over a direct USB-C cable**, and very few reports of Mac-host -> Deck streaming at all. The comparable evidence (PC host -> Deck over wired LAN) shows the Deck side is not the bottleneck (about 1 ms network, 0.5-2 ms decode). The weak link in the user's plan is the macOS host software (Sunshine on macOS is rough: install, audio, gamepad), not latency.

---

## 1. Real-world reports of streaming from a Mac (Apple Silicon) to a Steam Deck

### Takeaway
Evidence is thin: no independent benchmark of Mac-host -> Steam Deck streaming was found. What exists says Sunshine on Apple Silicon can be made to work (VideoToolbox encode, ScreenCaptureKit capture) but is the least polished Sunshine platform: painful install, system audio needs a loopback device, gamepad emulation historically unsupported, color/cursor defects reported.

### Cited Findings
- Sunshine upstream lists macOS 14+ (a fork's copy of the table says 14.2+) with VideoToolbox hardware encoding and ScreenCaptureKit capture; its platform table marks every virtual gamepad type as unsupported on macOS. [S for the upstream table, fetched via a fork README] — [LizardByte/Sunshine](https://github.com/LizardByte/Sunshine); [saxlamen/Lumen README](https://github.com/saxlamen/Lumen)
- Older official docs state plainly "Gamepads are not currently supported" on macOS (v0.18) and a v2025.628 getting-started page says gamepads do not work; however the current master configuration reference describes a "Virtual HID Broker" as the default macOS gamepad backend. These conflict; which release first shipped macOS gamepad support was not confirmed. [S] — [Sunshine v0.18 usage](https://docs.lizardbyte.dev/projects/sunshine/v0.18.0/about/usage.html); [Sunshine v2025.628 getting started](https://docs.lizardbyte.dev/projects/sunshine/v2025.628.4510/md_docs_2getting__started.html); [Sunshine master configuration](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2configuration.html)
- Sunshine docs: on macOS Sunshine "can only access microphones"; to stream system audio you need Soundflower or BlackHole (example `audio_sink = BlackHole 2ch`). macOS key quirks: Command keys are not forwarded by Moonlight; Right Option is mapped to Cmd. [S] — [Sunshine v2025.628 getting started](https://docs.lizardbyte.dev/projects/sunshine/v2025.628.4510/md_docs_2getting__started.html)
- LizardByte discussion #777 "Un-installable state of Sunshine on modern macOS (Apple Silicon / Sequoia)" (opened 2025-06-26, replies to 2026-01-12): Homebrew build failures, release assets that were not Mac app bundles, bare binary could not be granted Screen Recording permission ("no display or encoder" fatal error), and the OP notes no virtual gamepad so "controller-based Moonlight clients won't work". Maintainer: use `sunshine-beta` Homebrew formula; prebuilt bottles added Jan 2026. One user (2026-01-12) reports success on an M4 Mac mini, macOS Tahoe 26.1, using a community wrapper that produces `Sunshine.app` and then granting Screen Recording + Accessibility. [A] — [LizardByte discussion #777](https://github.com/orgs/LizardByte/discussions/777)
- A Hacker News commenter using a macOS Sunshine host reports colors had to be fixed manually and cursor hiding caused problems (described as a known defect). [A][S] — [HN item 50436655](https://news.ycombinator.com/item?id=50436655)
- "Lumen", a community Sunshine fork for Apple Silicon, advertises native system audio (ScreenCaptureKit, no BlackHole), virtual displays, gamepad support and VideoToolbox fixes; a sibling repo's README (which returned 404 when fetched) was quoted in search as claiming ~1 ms encode-to-network latency with H.264 VideoToolbox on an M4 Mac mini and an "All-IDR" bug in upstream Sunshine on Apple Silicon. Self-reported, tiny project (7 stars on the fork that loaded), no third-party validation, no Steam Deck test. [V][S] — [saxlamen/Lumen](https://github.com/saxlamen/Lumen); [trollzem/Lumen (404 on fetch)](https://github.com/trollzem/Lumen)
- Moonlight-qt's performance overlay shows host-side processing latency when the host is Sunshine, which is the tool to use to measure the Mac encode cost. [S] — [moonlight-qt releases](https://www.github.com/moonlight-stream/moonlight-qt/releases)
- Steam Remote Play: Valve's support page lists macOS as a supported host and says streaming non-Steam games "may work but is not officially supported" (WoW/Battle.net is non-Steam). Steam got a native Apple Silicon client in beta in 2025. No Apple-Silicon-host -> Deck quality report was found. [S] — [Steam Support Remote Play FAQ](https://help.steampowered.com/faqs/view/0689-74B8-92AC-10F2); [Tom's Hardware on native Apple Silicon Steam](https://www.tomshardware.com/video-games/pc-gaming/steam-beta-gets-native-apple-silicon-support-the-only-public-arm-version-of-steam)
- Steam Remote Play on Deck has a reported bug where the session is denied after the Deck switches network adapter (Wi-Fi -> dock Ethernet); the poster's fix was to use Sunshine+Moonlight instead. Relevant to any wired/USB-NIC plan. [A][S] — [Steam Community thread](https://steamcommunity.com/app/1675200/discussions/0/3812912347573005051)

### Inferences
- The most likely working recipe today is Sunshine-beta (or a fork such as Lumen) on the Mac + Moonlight (Flatpak) on the Deck, H.264/HEVC via VideoToolbox, BlackHole (or a fork with ScreenCaptureKit audio) for sound. Expect an afternoon of setup, not a turnkey experience.
- Because macOS virtual-gamepad support is uncertain, the safer control path is keyboard/mouse events: Moonlight forwards mouse and keyboard reliably, so Deck buttons/trackpads mapped to keys via Steam Input should work regardless of host gamepad support (see section 6).
- 120 fps is irrelevant for this client: the Deck panel is 60 Hz (LCD) or 90 Hz (OLED), so the Mac only needs to render/encode 1280x800 at 60/90.

### Gaps
- No Reddit/YouTube report of Mac -> Deck streaming with overlay numbers could be retrieved (Reddit is poorly indexed by the search tool used; r/macgaming and r/MoonlightStreaming threads likely exist but were not surfaced).
- Parsec (macOS host -> Deck client) was not verified in this session; no source found on Parsec's Linux client quality on Deck in 2026.
- HDR from a macOS Sunshine host: no source found; assume unsupported/untested.
- Whether Sunshine on macOS can sustain 90 fps capture via ScreenCaptureKit without frame pacing issues: no measurement found.

---

## 2. Direct cable links (no router) for Moonlight/Steam streaming to a Steam Deck

### Takeaway
Nobody appears to have documented Mac <-> Deck over a single USB-C cable. Wired PC -> Deck measurements show ~1 ms network latency and 0.5-2 ms decode even at 4K120 / 150 Mbps, so a wired link is more than sufficient; the practical wired path with evidence behind it is Ethernet (USB-C Ethernet adapter or dock on the Deck) with static IPs and manual IP entry in Moonlight.

### Cited Findings
- [M] gamescope issue #2469 (opened 2026-10-08; tests Jul-Sep 2026): Steam Deck OLED (docked, SteamOS 3.8.15), host Ryzen 7800X3D + RTX 5080 running Sunshine/Apollo, 3840x2160 @ 120 fps AV1 10-bit HDR, requested 154.5 Mbps (max measured ~150.5 Mbps). Moonlight overlay: network latency 1 ms (variance 0), average decode time 0.51-0.63 ms (2.12 ms in a later run), host processing latency 4.2-5.1 ms (avg 4.4-4.7), render time incl. VSync 6.95-9.37 ms. — [ValveSoftware/gamescope #2469](https://github.com/ValveSoftware/gamescope/issues/2469)
- [M] Same issue: in SteamOS Gaming Mode Moonlight decoded 120 fps but rendered only ~23-60 fps on the external 4K display (Desktop Mode: ~90-120 fps); "jitter drops" ~47-50% despite 0% network drops; no confirmed fix. This is a 4K-external-display case, not the 1280x800 internal panel. — [ValveSoftware/gamescope #2469](https://github.com/ValveSoftware/gamescope/issues/2469)
- [A] r/SteamDeck "Tips for game streamers" (2025-04-06): a commenter reports wiring "significantly reduce[s] your latency, I only have 1 ms of network latency now" (wired via router, not direct cable). [S] — [r/SteamDeck thread mirror](https://reddit.birdcat.cafe/r/SteamDeck/comments/1jsiexg/tips_for_game_streamers/mlonzu2/?context=3)
- [A] CachyOS forum: a Deck user saw Moonlight "Decoding Latency" >= 100-200 ms when Moonlight ran inside a Big Picture session on that distro, versus 0.51 ms decode from the desktop; i.e. the session/compositor path can dominate, not the decoder. [S] — [CachyOS forum](https://discuss.cachyos.org/t/handheld-steam-deck-moonlight-qt-decoding-latency-very-high/3108)
- [A] Direct static-IP Ethernet between two machines for Moonlight is described in r/cloudygamer (PC-to-PC, both ends given static IPs); Moonlight's guidance when discovery fails is to add the host by IP manually. [S] — [r/cloudygamer thread mirror](https://reddit.birdcat.cafe/r/cloudygamer/comments/tcr4e4/how_to_perfectly_optimize_your_moonlight_setup/ls7x3k1/?context=3); [Moonlight Setup Guide](https://github.com/moonlight-stream/moonlight-docs/wiki/Setup-Guide)
- [A] Deck dock Ethernet can underperform: users report the official dock's port stuck at 100 Mbps / ~90 Mbps throughput while a laptop on the same cable got ~400 Mbps, and drops/freezes with the official dock that a different dock cured. Fine for a 20-50 Mbps 800p stream, relevant if targeting 150 Mbps. [S] — [Steam Community thread 1](https://steamcommunity.com/app/1675200/discussions/3/6063574907529372895); [Steam Community thread 2](https://steamcommunity.com/app/1675200/discussions/3/6126609705332047529)
- [M] USB4/Thunderbolt IP networking, PC-to-PC: a Level1Techs test of two Strix Halo systems measured ~0.5 ms ICMP ping on both USB4 and Ethernet (USB4 marginally lower). Intel quotes up to 20 Gbps for Thunderbolt 4 networking. [S] — [Level1Techs](https://forum.level1techs.com/t/ryzen-ai-halo-usb4-clustering-with-rdma-testing-notes/253117); [Intel support article](https://www.intel.com/content/www/us/en/support/articles/000101491.html)
- [A] USB4 networking between a non-Apple USB4 PC (Framework) and a Mac is reported to work on any USB4 port. [S] — [Framework community](https://community.frame.work/t/thunderbolt-networking-to-mac-studio-or-mini/79979)
- A generic "how to connect Steam Deck to PC" guide states a plain USB-C data cable gives file transfer/charging only, "no display or streaming"; it also asserts USB tethering support without evidence. Low-quality source (Alibaba buying guide). [S] — [Alibaba guide](https://electronics.alibaba.com/buyingguides/how-to-connect-steam-deck-to-pc-a-practical-guide)

### Inferences
- Budget for a wired Mac -> Deck stream at 1280x800: host capture+encode ~4-8 ms (PC NVENC measured 4.2-5.1 ms; Mac VideoToolbox unmeasured), network ~1 ms, decode ~0.5-2 ms, plus client render/VSync ~7-11 ms at 90 Hz. Roughly 15-25 ms added on top of the game's own latency, i.e. 1-2 frames at 90 Hz. This is an estimate assembled from the numbers above, not a measurement of this setup.
- The proven cable-only fallback if USB-C gadget networking does not pan out: USB-C Ethernet adapter (or dock) on the Deck + Ethernet (or a second USB-C Ethernet adapter) on the Mac, static IPs or link-local, add host by IP in Moonlight. Two small dongles and a short Cat6 cable; no reports found of this failing in principle.
- Use Moonlight rather than Steam Remote Play on a cabled link because of the adapter-switch bug and because WoW is a non-Steam title.
- If the 4K-docked Gaming Mode render-halving bug also affects the internal panel, running Moonlight from Desktop Mode is the workaround to test.

### Gaps
- No report found of a Mac <-> Steam Deck USB-C-to-USB-C network link (the Deck acting as a USB Ethernet gadget, or the Mac doing so). The other researchers cover feasibility; from the real-world-evidence side it is undocumented territory.
- The Steam Deck's port is USB 3.2 Gen 2 (not USB4/Thunderbolt), so Thunderbolt Bridge networking with the Mac is not available on the Deck; I did not fetch a source for this in this session (background knowledge).
- No measured numbers for Moonlight at exactly 1280x800 @ 90 fps on the Deck's internal panel over a wired link were retrieved.

---

## 3. Direct wireless without infrastructure (Mac hotspot, Deck hotspot, travel router)

### Takeaway
A pocket travel router with the Mac on Ethernet and the Deck on 5/6 GHz a metre away is the commonly recommended pragmatic setup, but I found no published Moonlight latency measurements for it; Mac-hosted and Deck-hosted hotspots are both flaky per user reports and should be treated as last resorts.

### Cited Findings
- macOS Internet Sharing over Wi-Fi: Apple Community users report the channel pop-up not working (sharing stuck on 2.4 GHz on a 2019 iMac), sharing that works on 2.4 GHz but "crushes under 5Ghz", and on Sequoia needing to toggle sharing repeatedly before name/password/channel changes stick. [A][S] — [Apple Community 253292493](https://communities.apple.com/es/thread/253292493?page=1); [Apple Community 8385718](https://discussions.apple.com/thread/8385718); [Apple Community 255789345](https://discussions.apple.com/thread/255789345?page=1)
- macOS Tahoe: a user reports that sharing a LAN connection via Wi-Fi worked on Sonoma but after upgrading to Tahoe no network was created at all; no fix in thread. [A][S] — [Apple Community 256193207](https://discussions.apple.com/thread/256193207)
- macOS/iPadOS 26.2 raised the maximum 5 GHz channel width for Wi-Fi 6E Macs from 80 MHz to 160 MHz, but only as a client connected to a 5 GHz network; nothing about hosting. — [MacRumors 2026-01-05](https://www.macrumors.com/2026/01/05/wifi-6e-macs-ipads-bandwidth-increase/)
- Steam Deck as hotspot: a how-to notes the Desktop Mode "hotspot" button does not work on the Deck and uses `create_ap` instead, with a warning that force-stopping it can leave Wi-Fi unmanaged until `unmanaged-devices=interface-name:wlan0` is removed from NetworkManager.conf. Band not stated. [A][S] — [okoken blog](https://okoken.github.io/post/to-enable-wifi-hotspot-in-steamdeck-for-steamlink-etc)
- Steam Deck OLED Wi-Fi: recurring reports of instability on DFS channels and after wake; advice is to use non-DFS 5 GHz channels 36-48 or 149-165. [A][S] — [nerdburglars](https://nerdburglars.net/troubleshoot-oled-steam-deck-wifi-connection-problems/); [SteamDeckHQ / CryoByte33](https://steamdeckhq.com/news/cryobyte33-fix-wi-fi-on-your-steam-deck-oled/)
- Travel routers: GL.iNet markets hotel use (captive-portal bypass, Ethernet WAN); reviews single out Beryl AX (GL-MT3000) as adequate and Slate 7 / Beryl 7 (Wi-Fi 7) as faster; a 2026 "hotel room gaming" roundup claims latency testing with Steam Deck but the numbers were not retrievable. One reviewer anecdote: Deck on the router's LAN port gave "rock-solid latency". [V][A][S] — [GL.iNet blog](https://www.gl-inet.com/blog/bypass-captive-portals-and-device-limits-with-glinet-router); [Android Authority Beryl AX](https://www.androidauthority.com/glinet-beryl-ax-travel-router-3625513); [roundup](https://fuhrmannmanagement.com/?p=21947)
- Counter-example: a GL.iNet forum user saw Moonlight metrics get worse on a Steam Deck OLED over 5 GHz after moving to a GL.iNet Flint 2 (MT6000); no root cause given. [A][S] — [GL.iNet forum](https://forum.gl-inet.com/t/performance-metrics-in-moonlight-streaming-app-worsened-after-upgrading/52484)
- Sunshine's troubleshooting guide: stability and consistency (low latency variance, no packet loss) matter more than raw bandwidth. [S] — [Sunshine troubleshooting](https://docs.lizardbyte.dev/projects/sunshine/latest/md_docs_2troubleshooting.html)

### Inferences
- Ranking by expected reliability: wired Ethernet (direct or via travel router LAN) > own travel router on a clean non-DFS 5 GHz / 6 GHz channel (Deck OLED has Wi-Fi 6E) with the Mac wired to it > Deck `create_ap` hotspot > macOS Internet Sharing hotspot.
- A travel router also gives the Mac/Deck internet (via hotel Wi-Fi/Ethernet as WAN) while keeping the stream on a private LAN, which the direct cable does not unless the Mac shares its Wi-Fi.
- Hotel rooms are RF-noisy; a same-room 5 GHz link is usually fine for an 800p stream at 15-30 Mbps but will have occasional jitter spikes that a cable avoids. No numbers found to quantify this.

### Gaps
- Could not confirm from Apple documentation which bands/channels current macOS (Tahoe 26.x) Internet Sharing offers, or whether a 6 GHz hosted network is possible. Flag as unverified as of Nov 2026.
- No measured Moonlight overlay numbers for "Deck on dedicated travel router in same room" were found.
- Whether the Deck (LCD or OLED chipsets) supports 5 GHz AP mode under SteamOS 3.8 was not confirmed.

---

## 4. Typical end-to-end latency of Moonlight on Steam Deck; perceptibility for WoW; 90 Hz / sharpness / HDR

### Takeaway
On a wired link the Moonlight pipeline on a Deck adds on the order of one to two frames; for a tab-target MMO this is widely considered a non-issue. 90 fps to the OLED works but users call it the practical ceiling, and HDR streaming to the Deck OLED is still beta-quality and has no documented macOS-host path.

### Cited Findings
- [M] Deck OLED overlay stats with a strong host: network 1 ms, decode 0.51-2.12 ms, host processing 4.2-5.1 ms, render incl. VSync ~7-9 ms (4K120 AV1 case). — [gamescope #2469](https://github.com/ValveSoftware/gamescope/issues/2469)
- [M, old] A TechSpot in-home comparison found Moonlight occasionally in the 18-20 ms range (not Deck-specific). [S] — [TechSpot Steam Remote Play vs Moonlight](https://www.techspot.com/article/2198-steam-remote-play-vs-moonlight/)
- [A] A Deck user streams at 90 fps "because anything higher than that gets wonky"; some Deck users report HEVC stuttering vs H.264. [S] — [infosec.pub Lemmy thread (2025-06-08)](https://old.infosec.pub/post/29581413)
- Moonlight overlay caveat: figures do not include display/input latency and are diagnostic rather than end-to-end. [S] — [macmyths guide](https://macmyths.com/best-android-settings-for-handheld-pc-game-streaming/)
- HDR to Deck OLED (guide dated 2026-10-19): requires host GPU HEVC Main10 (or AV1 10-bit) and an HDR display mode on the host; recommends starting at 60 fps and only then trying 90; known problems are flashing/color artifacts, stream not starting until input, overexposure when HDR toggles mismatch, stutter at 90 fps, HDR option missing on some Moonlight/SteamOS builds; HDR described as "still marked beta"; Linux hosts experimental; macOS hosts not mentioned; no latency figures. — [positioniseverything.net](https://www.positioniseverything.net/how-to-stream-hdr-games-from-a-pc-to-an-oled-steam-deck/)
- A full video guide for Steam Deck Moonlight HDR exists on r/MoonlightStreaming (2024-11-07). [S] — [r/MoonlightStreaming mirror](https://redlib.hackliberty.org/r/MoonlightStreaming/comments/1glz46i/full_video_guide_for_steam_deck_moonlight_hdr)
- Resolution mismatch: guides note a 1280x800 virtual display can limit in-game resolution options and that the host often has to be switched to 16:10 manually when streaming to the Deck. [S] — [Apollo issue #1365](https://github.com/ClassicOldSong/Apollo/issues/1365)

### Inferences
- WoW has a global cooldown of roughly 1-1.5 s and server round-trips of tens of ms; an added 15-25 ms of local stream latency is well below what most MMO players notice. Camera mouselook/trackpad turning is where it would be felt first.
- For sharpness, the Mac should render at exactly 1280x800 (or an integer multiple, downscaled by the encoder) so the Deck shows a 1:1 stream; at 25-40 Mbps HEVC an 800p stream is close to visually lossless on a 7.4 inch panel, and will look much better than native Deck rendering at 75% render scale because the Mac can run high settings and full render scale. (Inference; no side-by-side source found.)
- On a MacBook the built-in display is 16:10 already (e.g. 1280x800-equivalent scaled modes exist), which avoids the aspect-ratio problem PC users hit; a virtual display would be needed only to keep the lid closed or the Mac screen free.

### Gaps
- No Digital Foundry-style camera-measured end-to-end latency for Moonlight on Deck LCD vs OLED was retrieved.
- No LCD-vs-OLED Deck decode comparison numbers were retrieved.

---

## 5. WoW native performance: Steam Deck vs Apple Silicon; Mac power/heat for travel

### Takeaway
The user's Deck experience (~40 fps, reduced settings, ~75% render scale) is typical for demanding content: reviews report 60+ fps in quiet zones but drops to ~20 fps in crowds/raids at ~22 W and 2-2.5 h battery. Apple Silicon Pro-class Macs deliver roughly 80-140 fps at high settings, so the Mac has 2-3x headroom even before lowering the render target to 800p.

### Cited Findings
- [M/review] SteamDeckHQ, WoW: Midnight on Steam Deck (2026-03-25): "anything from 90 FPS down to 20 FPS in extreme cases"; comfortably above 60 fps outside crowded cities/large events; suggests graphics slider 6 for open world, 1 for dungeons, and 60% resolution scale for high-end Mythic content; ~22 W draw, 75-80 C, battery 2-2.5 h; Proton Experimental; ConsolePort recommended. — [SteamDeckHQ review](https://steamdeckhq.com/game-reviews/steam-deck/world-of-warcraft-midnight/)
- [A] Other guides: crowded areas can fall to ~20 fps; a ProtonDB user reports 15-25 fps in some map sections; upscaling makes the image "very blurry"; older guidance was a 30 fps cap at low settings. [S] — [bo3.gg guide](https://bo3.gg/games/articles/wow-steamdeck-setup-guide-installation-and-best-settings); [Blizzard forum](https://us.forums.blizzard.com/en/wow/t/steam-deck-and-wow/1289787)
- Install path is still unofficial: Battle.net Windows installer as a non-Steam game under Proton Experimental; Blizzard has no native Linux client (Notebookcheck, 2026-11-06, about the newly launched "World of Warcraft: Forever", described there as a reboot of the original WoW experience; a Reddit user ran it "surprisingly well" at default settings with a 30 fps cap, and beta reports suggested 60 fps at preset 5). — [Notebookcheck](https://www.notebookcheck.net/Fancy-questing-on-Steam-Deck-WoW-Forever-runs-amazing-here-s-how.1444087.0.html)
- [A] Mac: single MacGamingDB report, MacBook Pro M4 Pro (14-core CPU / 20-core GPU, 24 GB), High preset with view distance/detail/clutter at 5, 4K external at 60-70% render scale: 120-140 fps open world, ~100 fps Silvermoon, up to 100 fps Mythic+, 80-100 fps raids; user pins fans at ~4,500 RPM with Macs Fan Control for more stable fps (audible). — [MacGamingDB](https://macgamingdb.app/games/world-of-warcraft)
- [A] Mac Studio M4 Max owner: at 1440p, 120 fps only in open world / places without water. M2 Max MacBook Pro at graphics level 10: 60-80 fps; another user 150-200 fps at high settings after dropping render scale to 80%. [S] — [Blizzard forum M4 Max thread](https://us.forums.blizzard.com/en/wow/t/mac-studio-m4-max/2071235)
- [V] Apple's marketing claim: WoW: The War Within runs 16.7x faster than on an Intel MacBook Pro. [S] — [9to5Mac](https://9to5mac.com/2026/03/04/latest-macbook-pro-battery-life-unaffected-despite-a-big-change/)
- [M/review] MacBook Pro under gaming load: RTINGS says gaming cuts runtime to around two hours and names heat and fan noise as the trade-off on M5 Pro/Max 16-inch; Notebookcheck measured an M5 Max drawing 96 W at the start of a stress test and lists "loud fan under load" as a con for the base M5 MacBook Pro. [S] — [RTINGS MacBook Pro 16 (M5, 2026)](https://www.rtings.com/laptop/reviews/apple/macbook-pro-16-m5-2026); [Notebookcheck M5 Max review](https://www.notebookcheck.net/M5-Max-with-inconsistent-performance-and-throttling-issues-Apple-MacBook-Pro-14-Review.1246064.0.html); [Notebookcheck M5 review](https://www.notebookcheck.net/Apple-MacBook-Pro-M5-2025-review-The-fastest-single-core-performance-in-the-world.1144391.0.html)
- [A] A MacRumors poster reports WoW capped at "60 fps, no fan noise" (chip not identified in the snippet). [S] — [MacRumors M4 gaming thread](https://forums.macrumors.com/threads/m4-gaming.2443114)

### Inferences
- As a stream host the Mac only has to render 1280x800 at 60-90 fps, roughly a quarter of the pixels of its own panel at a lower frame cap than 120; power draw, heat and fan noise should fall far below the 120-fps-at-Retina case. Capping WoW's foreground fps to 90 (or 60 for a Deck LCD) is the single biggest travel-friendliness lever. No measurement found.
- The Mac can also charge the Deck over the same USB-C cable if that is the link, at the cost of faster Mac battery drain; with the Mac on its charger this is a non-issue. (Inference.)

### Gaps
- No WoW-specific wattage/fan/battery measurements for an M5-family MacBook Pro at 120 vs 90 vs 60 fps were found; recommend the user measure with `powermetrics`.
- Closed-lid operation: not researched with sources in this session. Background knowledge (unverified here): macOS sleeps on lid close unless an external display and power are attached or sleep is overridden (e.g. `pmset disablesleep`, Amphetamine); running a hot game in a closed bag is thermally inadvisable. A virtual-display-capable host (e.g. the Lumen fork's claim) would be needed for true headless use.
- "M5 MacBook Pro at 120 fps" (the user's own figure) could not be corroborated by an independent benchmark; the only M5 video found was criticized for low settings.

---

## 6. Controls: how people play WoW on Deck, and how they map when the Deck is only a streaming client

### Takeaway
Deck players use WoW's built-in gamepad mode plus the ConsolePort addon (maintained for Midnight 12.0.x); when the Deck is a streaming client the robust mapping is Steam Input -> keyboard/mouse over Moonlight, because gamepad passthrough depends on Sunshine's uncertain macOS virtual-gamepad support.

### Cited Findings
- WoW controller support is enabled under Options > Gamepad; ConsolePort maps abilities to buttons and makes menus controller-navigable. — [Notebookcheck (2026-11-06)](https://www.notebookcheck.net/Fancy-questing-on-Steam-Deck-WoW-Forever-runs-amazing-here-s-how.1444087.0.html)
- SteamDeckHQ: ConsolePort makes Midnight "fully playable with a controller", feels built-in, and with practice approaches keyboard-and-mouse performance; limit other addons because they raise CPU/GPU load. — [SteamDeckHQ review](https://steamdeckhq.com/game-reviews/steam-deck/world-of-warcraft-midnight/)
- ConsolePort releases 3.1.27 (2026-03-09) and 3.1.30 (2026-03-22) list 12.0.0/12.0.1 support; PC Gamer calls ConsolePort the crucial component of controller-friendly WoW at Midnight launch. A Deck-specific ConsolePort-inspired addon "Handheld Heroes" exists (work in progress). [S] — [CurseForge ConsolePort file](https://www.curseforge.com/wow/addons/console-port/files/7796551); [PC Gamer](https://www.pcgamer.com/games/world-of-warcraft/playing-world-of-warcraft-with-a-controller-might-become-my-preferred-playstyle-thanks-to-this-excellent-gamepad-friendly-addon-thats-letting-me-enjoy-azeroth-from-my-couch); [Handheld Heroes](https://www.curseforge.com/wow/addons/handheld-heroes)
- "World of Warcraft: Forever" reportedly adds native Xbox controller support (reported for ROG Xbox Ally X). [S] — [Digital Citizen](https://www.digitalcitizen.life/world-of-warcraft-forever-runs-well-on-rog-xbox-ally-x-with-native-controller-support/)
- Sunshine on macOS: gamepad emulation unsupported in older docs / platform table; newer config docs mention a Virtual HID Broker backend; keyboard and mouse input are on by default; Cmd is not forwarded and Right Option maps to Cmd. [S] — [Sunshine master configuration](https://docs.lizardbyte.dev/projects/sunshine/master/md_docs_2configuration.html); [Sunshine v2025.628 getting started](https://docs.lizardbyte.dev/projects/sunshine/v2025.628.4510/md_docs_2getting__started.html)
- MoonDeck (Decky plugin) is what r/SteamDeck users recommend for launching Moonlight streams from Gaming Mode. [S] — [r/SteamDeck "Please install MoonDeck" mirror](https://libreddit.app.runonflux.io/r/SteamDeck/comments/1kaf1dy/please_install_moon_deck)

### Inferences
- Two workable control designs for the streamed setup: (a) Moonlight added as a non-Steam game with a Steam Input layout that emits keyboard keys and mouse (right trackpad = mouse, back grips = modifiers), which needs nothing on the Mac beyond Sunshine's Accessibility permission; (b) true gamepad passthrough + ConsolePort on the Mac WoW client, which needs working virtual-gamepad support in the Mac host (newer Sunshine or Lumen) and should be tested first.
- WoW Mac modifiers: avoid bindings that need Cmd because Moonlight does not forward it.

### Gaps
- No report found of ConsolePort used through a Moonlight stream to a macOS WoW client.
- Whether WoW's native macOS client recognizes a Sunshine virtual HID gamepad was not verified.
- No canonical Steam Input community layout for "WoW via Moonlight" was retrieved.

---

## 7. Alternatives to reach the real goal (higher fps / better graphics WoW on the Deck screen while traveling)

### Takeaway
GeForce NOW is the only cloud service confirmed to carry WoW and has a native Deck app with 90 fps on the OLED, but it needs good internet, which is exactly what hotels lack. On-device frame generation (lsfg-vk) and a faster Windows/SteamOS handheld are the offline alternatives. Everything else (glasses, iPad, portable monitor) swaps the Deck screen for another screen driven directly by the Mac.

### Cited Findings

**GeForce NOW on Steam Deck**
- WoW (Dragonflight-era retail and Classic) joined GeForce NOW in 2024. [S] — [TweakTown](https://www.tweaktown.com/news/99947/world-of-warcraft-now-playable-on-the-cloud-iconic-mmo-arrives-geforce/index.html); [Wowhead](https://wowhead.com/diablo-4/fr/news/wow-now-available-on-geforce-now-cloud-gaming-service-dragonflight-classic-sod-342219)
- NVIDIA blog (2024-08-15): CurseForge addon support for WoW on GFN, 25+ top addons toggled from an in-game "Addons" button, for Ultimate and Priority members (incl. Day Pass), across retail and Classic; explicitly lists Steam Deck among devices. ConsolePort inclusion not stated. — [NVIDIA blog](https://blogs.nvidia.com/?p=73643)
- Nov 2026: GFN reportedly added "World of Warcraft: Forever" at launch with ~100 CurseForge addons and a launch-week free-access window ending 2026-11-11. Snippet-level; exact source page not fetched. [S] — [GamingOnLinux GFN coverage (context)](https://gamingonlinux.com/2026/02/geforce-now-celebrates-six-years-with-new-games-like-delta-force-and-pubg-blindspot); [TweakTown feed item](https://www.tweaktown.com/rss/click/news/114525/?c=news-mf)
- Native Steam Deck app launched 2025-05-29: up to 4K60 when docked, HDR10, DLSS 4/Reflex on supported titles, NVIDIA claims up to 50% longer battery life than local play. — [NVIDIA blog](https://blogs.nvidia.com/blog/geforce-now-thursday-steam-deck/)
- RTX 5080-class Ultimate upgrade (announced Aug 2025) raised the Deck app from 60 to up to 90 fps on the Deck OLED; Ultimate stayed at $19.99/month ($99.99 per six months); 100 hours/month cap with 15 h rollover (one source cites $5.99 per extra 15 h block, unverified). [S] — [Notebookcheck](https://www.notebookcheck.net/Nvidia-upgrading-GeForce-Now-with-RTX-5080-GPUs-bringing-higher-frame-rates-to-Steam-Deck-Legion-Go-S.1091421.0.html); [Engadget](https://engadget.com/gaming/pc/nvidias-geforce-now-game-streaming-gets-rtx-5080-gpus-better-image-quality-and-more-193040331.html); [PC Gamer](https://www.pcgamer.com/hardware/graphics-cards/nvidia-announces-the-biggest-launch-in-geforce-now-rtx-history-rtx-5080-performance-local-style-installs-better-game-streaming-quality-and-more)
- Pros: no Mac needed, max settings, less Deck heat/battery. Cons: depends on hotel internet (latency, jitter, captive portals), limited addon catalogue, monthly fee and hour cap. (Pros/cons are synthesis of the above.)

**Streaming from a home PC over the internet**
- Moonlight's setup guide warns some corporate/public Wi-Fi networks block streaming and suggests Tailscale; a Tailscale-oriented guide recommends starting at H.264 15-25 Mbps 60 fps and warns relayed (non-direct) paths add latency. [S] — [Moonlight Setup Guide](https://github.com/moonlight-stream/moonlight-docs/wiki/Setup-Guide); [pulsegeek Tailscale/ZeroTier guide](https://pulsegeek.com/articles/remote-play-over-internet-with-tailscale-or-zerotier/)

**Improving WoW on the Deck itself**
- Lossless Scaling frame generation on SteamOS: the `lsfg-vk` Vulkan layer got an unofficial Decky plugin (decky-lsfg-vk) in July 2025 (press: "up to 3x FPS", with a public dispute because lsfg-vk's author was not involved and declines support for plugin users); requires owning Lossless Scaling on Steam; a Sept 2026 report says plugin v0.14.1 moved to lsfg-vk 2.0.0 with per-game profiles and no launch-option editing (single source). — [decky-lsfg-vk GitHub](https://github.com/xXJSONDeruloXx/decky-lsfg-vk); [GamingOnLinux 2025-07](https://gamingonlinux.com/2025/07/lossless-scaling-frame-gen-gets-a-decky-loader-steam-deck-plugin-but-theres-drama); [Notebookcheck](https://www.notebookcheck.net/Steam-Deck-gets-unofficial-Lossless-Scaling-plug-in-claiming-up-to-3x-FPS-boosts-but-there-s-a-catch.1058545.0.html); [GameBusiness.jp 2026-09-15](https://www.gamebusiness.jp/article/2026/09/15/28051.html)
- Settings levers documented for WoW on Deck: graphics slider 1-6 by content, 60% resolution scale for heavy content, disable the default per-game TDP-limited profile, limit addons. — [SteamDeckHQ review](https://steamdeckhq.com/game-reviews/steam-deck/world-of-warcraft-midnight/)

**More powerful handhelds**
- WoW: Forever reportedly runs well on the ROG Xbox Ally X with native controller support, at a ~13 W power setting in beta. [S] — [Digital Citizen](https://www.digitalcitizen.life/world-of-warcraft-forever-runs-well-on-rog-xbox-ally-x-with-native-controller-support/)
- A WoW-on-handhelds article says ROG Ally X / Legion Go class devices have more headroom than the Deck and can hold 45+ fps in raids / large Void incursions at higher power modes. Page returned 403 on fetch; snippet only. [S] — [MobaFire](https://www.mobafire.com/article/wow-on-handhelds-can-you-really-raid-in-midnight)
- Legion Go 2 uses the same Ryzen Z2 Extreme as the ROG Xbox Ally X with 32 GB vs 24 GB RAM; MSI Claw 8 AI+ beat the Xbox Ally X in PCMag tests per a BGR roundup. [S] — [BGR](https://bgr.com/2237375/gaming-handhelds-more-powerful-than-rog-xbox-ally-x/); [Windows Central](https://www.windowscentral.com/gaming/msi-claw-8-ai-plus-vs-rog-ally-x)
- One 2026 comparison states no mainstream handheld ships a certified Thunderbolt port (Legion Go 2 / MSI Claw carry USB4). Low-authority source; note that some Intel-based handhelds have been marketed with Thunderbolt 4, so treat as unverified. [S] — [tech-insider.org](https://tech-insider.org/usb4-vs-thunderbolt-4-vs-thunderbolt-5-2026/)
- Steam Deck successor: Valve (Pierre-Loup Griffais) says work on a Steam Deck 2 continues; the 2028 date is an unconfirmed leak (KeplerL2); Valve denied a Z2-based Deck. Nothing purchasable in 2026. — [igor'sLAB](https://www.igorslab.de/en/steam-deck-2-is-officially-still-in-development-but-2028-is-just-a-rumor-so-far/); [TechSpot](https://www.techspot.com/news/109255-steam-deck-2-may-not-arrue-until-2028.html)

**AR glasses with the Mac (user already owns glasses)**
- XREAL guidance: mismatched IPD causes blur/incomplete image and eye strain; One Pro comes in M (57-66 mm) and L (66-75 mm) sizes plus software IPD adjustment (which slightly reduces max screen size/distance); brightness rocker, 3-level electrochromic dimming, color temperature controls. Tom's Hardware review: games are fun but "eye strain takes hold quicker, especially with text". [S] — [XREAL IPD adjust docs](https://tutorials.xreal.com/docs/glasses/one-series/osd/ipd-adjust); [XREAL One series specs](https://tutorials.xreal.com/docs/glasses/one-series/spec); [Tom's Hardware review](https://www.tomshardware.com/peripherals/wearable-tech/xreal-one-pro-review)

**Xbox Cloud Gaming / others**
- No source found listing WoW on Xbox Cloud Gaming or any cloud service other than GeForce NOW. (Absence of evidence; not a confirmed negative.)

### Inferences
- For an offline hotel room, the ranking by "fps on the Deck screen" is: Mac -> Deck local stream (if host software cooperates) > lsfg-vk frame generation on the Deck (40 -> 80 displayed fps, with added input latency and UI artifacts; no WoW-specific report found) > settings tuning alone.
- A newer x86 handheld with USB4 (Legion Go 2, MSI Claw 8 AI+, ROG Xbox Ally X) would allow USB4/Thunderbolt-style IP networking to the Mac over one cable (the PC-to-PC and PC-to-Mac reports in section 2 suggest ~0.5 ms links), which the Deck's USB 3.2 port cannot do; but such a handheld also runs WoW better natively, reducing the need to stream at all.
- With glasses, text-heavy MMO UI is the eye-strain trigger: shrink the virtual screen, lower brightness, set IPD correctly, raise WoW UI scale, use prescription inserts if needed, take breaks. (Synthesis; inserts and 120 Hz mode not sourced.)

### Gaps
- iPad/iPhone as the Mac's display with a clip-on controller (Sidecar, Moonlight iOS + Backbone/Kishi): not researched with sources; Moonlight's iOS app does support MFi/PS/Xbox controllers ([App Store listing](https://apps.apple.com/app/id1000551566)), but no Mac-host report was retrieved. Sidecar's suitability for games (latency, 60 Hz cap) unverified.
- Portable USB-C monitor + controller: no sources gathered; it is the zero-software option (DisplayPort alt mode from the Mac, native 120 fps on a 120 Hz panel) but abandons the handheld form factor.
- GFN data usage per hour, GFN latency from hotel networks, and whether ConsolePort is in GFN's WoW addon list: not found.
- FSR 4 / in-game FSR / CMAA specifics for WoW on Deck and 40/45 Hz mode guidance: no 2026 source retrieved beyond the SteamDeckHQ settings above.
- Legion Go 2 / MSI Claw 8 AI+ WoW raid benchmarks: none found.

---

## 8. Existing projects/products for "Steam Deck as a second monitor / external display"

### Takeaway
There is no hardware display-input mode on the Deck and no product that makes it a cabled monitor; every "Deck as second screen" solution found is Sunshine/Moonlight plus a virtual display on the host, well-trodden on Windows (Apollo) and Linux (Dual Screen Mode) and essentially undocumented on macOS.

### Cited Findings
- "Dual Screen Mode": open-source tool for Linux/KDE Plasma hosts that creates a virtual display, configures Sunshine to stream it and adds toggle shortcuts, marketed as turning the Deck into a Wii U-style second screen; v0.1.4 fixed touch landing on the wrong monitor. [S] — [heldgames guide](https://heldgames.com/guides/dual-screen-mode-steam-deck-wii-u-gamepad); [GameGPU](https://en.gamegpu.com/news/zhelezo/utilita-dual-screen-mode-prevrashchaet-steam-deck-v-besprovodnoj-gejmpad-wii-u-dlya-pk)
- Windows: Apollo (Sunshine fork) auto-creates a client-matched virtual display and turns off physical monitors; users call the monitor handling "just works". Manual virtual-display-driver setups are fragile (games launch on the wrong display, 16:10 must be set manually, disabling the physical monitor can drop the virtual one). [A][S] — [Apollo issue #1365](https://github.com/ClassicOldSong/Apollo/issues/1365); [virtual display gist](https://gist.github.com/iamthenuggetman/6d0884954653940596d463a48b2f459c)
- MoonDeck (Decky plugin) is the commonly recommended Gaming Mode front-end for Moonlight streams. [S] — [r/SteamDeck mirror](https://libreddit.app.runonflux.io/r/SteamDeck/comments/1kaf1dy/please_install_moon_deck)
- macOS: the only virtual-display-capable host found is the small Lumen fork (self-claimed). Mac users asking how to use a Deck as a second screen in Steam forums are pointed to Remote Play / Steam Link, with lag and freezing reported over Wi-Fi. [A][S] — [saxlamen/Lumen](https://github.com/saxlamen/Lumen); [Steam Link discussion](https://steamcommunity.com/app/353380/discussions/0/3410930083336815783)
- The reverse direction is the only one with hardware products: a $69 add-on gives the Deck a second screen, and the Deck can drive external displays (even an Apple Studio Display). Not what the user wants. [S] — [Notebookcheck](https://www.notebookcheck.net/This-69-add-on-gives-your-Steam-Deck-a-second-screen-even-though-it-s-not-officially-supported.1123851.0.html); [MacRumors forum](https://forums.macrumors.com/threads/apple-studio-display-with-valve-steam-deck-works.2343486)

### Inferences
- The Deck's USB-C port is DisplayPort-out only; "Deck as monitor" always means network video streaming, so a "wired" solution is really "IP network over a cable" (Ethernet dongles or USB networking) carrying Moonlight.
- On a MacBook, mirroring or streaming the built-in display (set to a 1280x800-like scaled mode) avoids needing a virtual display at all, at the cost of the Mac's own screen being occupied and lit.

### Gaps
- Deskreen and Duet-style apps on SteamOS: no sources retrieved on how well they work with a Mac host (Deskreen is browser/WebRTC based and generally higher-latency; unverified here).
- No article explicitly titled "use Steam Deck as an external display for a Mac" with test results was found.

# 4:4:4 and HDR for the PyroWave stream from the Mac

Research notes, 1 December 2026. Read-only study of the sources. Nothing here was run on hardware.

- `pf:` = `.upstream/punktfunk` at `4fb9261` (Punktfunk 0.48.0). `pw:` = `.upstream/pyrowave` at
  `a32b05e`. `p6:` = `mac-host/patches/0006-…patch`, line numbers in the patch file.
- Tags: **[source]** = read in code, with path and line. **[measured]** = from `STATUS.md`.
  **[inference]** = my reasoning, not checked.

## Short answer

| Item | Possible with the stock client? | What blocks it today | Effort |
|---|---|---|---|
| **HDR** (10-bit 4:2:0, BT.2020 PQ) | **yes** | Only our host: `can_encode_10bit` says no for PyroWave on macOS, and patch 6 refuses 10-bit and P010 buffers. Capture, white lift, HDR virtual display and the Metal encoder's P010 input already exist. | **small** |
| **4:4:4** (8-bit SDR) | **yes** | `can_encode_444` says no for PyroWave on macOS. Capture gives BGRA; the Metal encoder needs Y, Cb, Cr as three R8 surfaces, so we need one Metal RGB→YCbCr pass. | **medium** |
| **4:4:4 + HDR together** (10-bit 4:4:4) | client: yes; host: no | Three places: a macOS rule in the handshake drops 4:4:4 at 10-bit; capture refuses 10-bit 4:4:4; the Metal encoder takes 8-bit only for 4:4:4. Needs a change in the vendored Metal code. | **large** |
| 10-bit SDR | not worth it | macOS gives no 10-bit SDR source; the stream would only widen 8-bit codes. SCK's 10-bit SDR buffers are BT.601 and untagged. | skip |

- The client asks for both 4:4:4 and HDR. If both are enabled on the host but 10-bit 4:4:4 is not,
  **HDR wins and the session is 4:2:0**: depth is chosen first, then the macOS rule drops 4:4:4.
  **[source]** `pf:crates/host/punktfunk-host/src/native/handshake.rs:1833-1842`, `:1879-1880`
- So the owner picks per session with the client's HDR switch: HDR on gives HDR 4:2:0, HDR off
  gives 4:4:4 SDR. **[inference]** from the line above

## 1. Upstream PyroWave Metal encoder

- Encoder create takes 4:2:0 and 4:4:4. **[source]** `pw:metal/pyrowave_encoder.mm:1135-1160`;
  header `pw:metal/pyrowave_metal.h:127-137`
- GPU input (`pyrowave_gpu_input`), two layouts only. **[source]** `pw:metal/pyrowave_metal.h:174-185`
  - One biplanar surface, NV12 (1 byte a sample) or P010 style (2 bytes: `x420`, `xf20`). Read as
    `R8Unorm`/`RG8Unorm` or `R16Unorm`/`RG16Unorm`. **[source]** `pyrowave_encoder.mm:1081-1095`
  - Biplanar is **refused for 4:4:4**: "Biplanar NV12 input has half resolution chroma".
    **[source]** `pyrowave_encoder.mm:1060-1066`
  - Three single-plane surfaces, always read as **`R8Unorm`**. Works for 4:2:0 and 4:4:4 (chroma
    size follows the encoder). **[source]** `pyrowave_encoder.mm:1102-1118`, `:1018-1020`
- CPU input: NV12, YUV420P, YUV444P, all 8-bit. **[source]** `pyrowave_metal.h:151-157`;
  check `pyrowave_encoder.mm:955-968`
- So in Metal:
  - **4:4:4 is implemented**, at 8-bit, through three R8 surfaces or the CPU path.
  - **10-bit is implemented only as 4:2:0 P010.** No 10-bit 4:4:4: the three-plane path is R8 only.
  - No RGB input. The Vulkan API has `pyrowave_encoder_encode_gpu_scaled` (RGB → YCbCr, HDR10,
    R16 planes) and `set_ycbcr_scaling_factor`; Metal has neither. **[source]** `pw:pyrowave.h:459-463`,
    `:494-555`; grep of `pw:metal/` finds no `scaled` or `scaling_factor`
- P010 is read as 16-bit UNORM, "so the 10-bit values are slightly scaled". **[source]**
  `pyrowave_metal.h:176`. This is the same contract the Linux host feeds Vulkan PyroWave
  (`code10 << 6`) and the client reads back. **[source]** `pf:crates/host/pf-encode/src/enc/linux/rgb2yuv444_10.comp:11-13`;
  `pf:…/pyrowave_open.rs:101-104`. So no rescale is needed. **[inference]**
- The wavelet reads float from the texture, so depth is only the plane format. **[source]**
  `pf:crates/host/pf-encode/src/resolve.rs:283-284` ("Wavelet is depth-agnostic");
  `pf:…/linux/pyrowave_open.rs:260-265`
- Sequence header (8 bytes): `chroma_resolution`, `color_primaries`, `transfer_function`,
  `ycbcr_transform`, `ycbcr_range`, `chroma_siting`, one bit each. No bit depth. **[source]**
  `pw:metal/pyrowave_bitstream.hpp:34-48`; enums `pw:bitstream/bitstream.md:225-260`
  - Metal packetize fills only size, sequence and `chroma_resolution`. **[source]**
    `pw:metal/pyrowave_bitstream.cpp:445-453`
  - The host stamps siting LEFT and, for PQ, primaries + transfer + matrix. **[source]**
    `pf:crates/host/pf-encode-core/src/pyrowave_wire.rs:25-40`. Patch 6 passes `pq = false`.
    **[source]** `p6:396-398`

## 2. The Deck's stock client

- **4:4:4: yes.**
  - With PyroWave preferred, the client asks 4:4:4 on the Full chroma switch alone, without the
    HEVC 4:4:4 probe. **[source]** `pf:crates/client/pf-client-core/src/session.rs:647-655`;
    log text `pf:clients/session/src/main.rs:392-399` ("PyroWave … decodes full chroma on any GPU")
  - The log line "4:4:4 requested" confirms the Deck sent `VIDEO_CAP_444`. **[source]**
    `handshake.rs:1896-1909` prints it only then
  - Decoder opens at 4:4:4 from the Welcome's `chroma_format`. **[source]** `session.rs:844-851`;
    `pf:crates/client/pf-client-video/src/video_pyrowave.rs:856-862`
  - Presenter: the direct-scanout lane declines 4:4:4; the frame goes through the planar CSC pass.
    **[source]** `pf:crates/client/pf-presenter/src/vk/mod.rs:857-863`; `pf-presenter/src/csc.rs:30-31`
- **10-bit: yes.**
  - `ten_bit_decodable` is true when PyroWave is preferred and its probe passed. **[source]**
    `pf:crates/client/pf-client-video/src/video_caps.rs:444-469`. Log: `client_supports_10bit=true`
  - Decoder uses R16_UNORM planes for depth ≥ 10, "MSB-packed 10-bit codes". Gate: R16_UNORM
    storage images, else the open fails. **[source]** `video_pyrowave.rs:257-258`, `:795-808`;
    `pf-presenter/src/vk/present.rs:659-668`
- **HDR (PQ, BT.2020): yes, if Steam's HDR setting is on.**
  - Colour comes from the negotiated `ColorInfo`; the sequence header's colour bits are not read.
    **[source]** `video_pyrowave.rs:9-10`, `:694-695`; `session.rs:833-842`
  - `hdr_presentable` is always true off Windows. Log: `client_wants_hdr=true`. **[source]**
    `video_caps.rs:378-396`
  - HDR follows the frame's PQ flag. No HDR10 surface → tone-map to SDR and log "PQ (HDR10)
    stream tone-mapped to SDR". **[source]** `present.rs:14-15`, `:359-385`
  - The Flatpak vendors the gamescope WSI layer. HDR10 appears only when gamescope's `hdr_enabled`
    (Steam's HDR display setting) is on; checked on SteamOS 3.8.16 per the comment. **[source]**
    `pf:packaging/flatpak/io.unom.punktfunk.yml:93-125`
- The Linux host already sends this client 4:4:4, 10-bit and PQ PyroWave (six CSC shaders).
  **[source]** `pf:crates/host/pf-encode/src/enc/linux/pyrowave_open.rs:119-134`, `:266-273`

## 3. macOS capture (ScreenCaptureKit, `pf-capture`)

- What a session asks for. **[source]** `pf:crates/host/pf-capture/src/macos/plan.rs:31-54`

  | Session | SCK delivers | Encoder gets |
  |---|---|---|
  | 8-bit 4:2:0 | `420f` (full) / `420v`, BT.709 matrix | same |
  | 4:4:4 (8-bit) | `BGRA`, sRGB colour space | `BGRA` |
  | HDR 4:2:0 | `l10r` (packed 10-bit RGB, BT.2100 PQ) | `xf20`/`x420` from the host's white-lift pass |
  | 10-bit SDR | `xf20`/`x420`, BT.601, untagged | same |
  | 4:4:4 + 10-bit | refused: "10-bit 4:4:4 capture is not built on macOS" | — |

  Colour space and matrix: **[source]** `pf:crates/host/pf-capture/src/macos/mod.rs:180-189`;
  BT.601 note `plan.rs:25-28`
- HDR white lift: one Metal compute pass, `l10r` → BT.2020 Y'CbCr 4:2:0 in a 10-bit biplanar
  buffer, white moved from 100 to 203 nits, chroma = 2×2 mean, codes stored `code << 6`. Runs on
  the capture queue and waits for the GPU. **[source]** `pf-capture/src/macos/white.rs:1-8`, `:55-79`;
  `plan.rs:56-100`
- PyroWave sessions are always full range, so HDR gives `xf20`. **[source]**
  `pf:crates/host/punktfunk-host/src/session_plan.rs:188`; `plan.rs:42`
- VideoToolbox today:
  - 4:4:4: gets `BGRA` and converts it itself. **[source]** `pf:crates/host/pf-encode/src/resolve/macos.rs:74-77`;
    `pf-capture/src/open.rs:188-191`
  - HDR: gets the lifted `xf20`/`x420`. **[source]** `plan.rs:47-50`
- What PyroWave Metal needs:
  - **HDR: nothing new.** The lifted `xf20` buffer is a biplanar P010 surface, which the encoder
    takes directly (`pyrowave_encoder.mm:1081-1095`). **[inference]**
  - **4:4:4: a Metal pass BGRA → three full-size R8 surfaces** (BT.709, full range). Capture has no
    4:4:4 YCbCr format in its plan (`plan.rs:102-109`), and the encoder refuses biplanar 4:4:4
    anyway. Whether SCK could deliver `444f` is **unknown** (not in source).
- Prior art to copy:
  - Coefficients: `pf:…/enc/linux/rgb2yuv444.comp:32-51` (BT.709 full range, 8-bit).
  - Metal-in-Rust structure (pipeline from MSL source, IOSurface textures, pool, wait):
    `pf-capture/src/macos/white.rs`.

## 4. Negotiation: why the session fell to 8-bit 4:2:0

- **10-bit:** `can_encode_10bit(PyroWave)` returns true only on Windows or Linux with the
  `pyrowave` feature. macOS → false. **[source]** `pf:crates/host/pf-encode/src/resolve.rs:273-287`
  - Called via `ten_bit_gates` → `gpu_can_10bit=false` → `bit_depth=8`, `session_hdr=false`, and
    `display_hdr=false`. **[source]** `handshake.rs:1832-1842`, `:1996-2003`
- **4:4:4:** `can_encode_444(PyroWave)` is `cfg!(any(linux, windows))`. macOS → false. No probe
  runs for PyroWave. **[source]** `resolve.rs:243-247`
  - The log text "the GPU declined the 4:4:4 encode profile probe" is only the last `else` of the
    reason chain. **[source]** `handshake.rs:1898-1908`
  - The ingest gate is open for PyroWave on every OS. **[source]** `handshake.rs:1876-1877`
- **macOS 10-bit rule:** a 10-bit session on macOS stays 4:2:0. **[source]** `handshake.rs:1878-1880`
- **Our own guards:** patch 6 refuses 4:4:4, 10-bit and HDR at open, and any buffer but `420f`.
  **[source]** `p6:761-785`, `p6:798-812`. Patch 7's test pins both answers to false.
  **[source]** `mac-host/patches/0007-…patch:134-142`
- 10-bit SDR cannot happen on macOS even with `can_encode_10bit` true: `codec_carries_sdr10` needs a
  real 10-bit SDR source for PyroWave off Linux, and macOS has none. **[source]** `handshake.rs:2045-2050`,
  `pf:crates/host/punktfunk-host/src/capture.rs:454-465`
- What must change: see the change lists below.

## 5. Bitrate

- `kbps_for`: bpp × 1.625 for 4:4:4, × 1.15 for 10-bit, × width × height × Hz. **[source]**
  `pf:crates/core/punktfunk-core/src/pyrowave.rs:70-85`
- The host pins this from the granted chroma and depth. **[source]**
  `pf:crates/host/punktfunk-host/src/native/bitrate.rs:157-176`
- At 1280×800@90 (92.16 Mpixel/s), 2.0 bpp (`BPP_MAX`, `pyrowave.rs:15`). Arithmetic **[source]**
  formula:

  | Session | bpp used | Rate |
  |---|---|---|
  | 4:2:0 8-bit (today) | 2.0 | 184 Mbit/s (matches the log) |
  | 4:2:0 10-bit (HDR) | 2.3 | 212 Mbit/s |
  | 4:4:4 8-bit | 3.25 | **300 Mbit/s** |
  | 4:4:4 10-bit | 3.7375 | **344 Mbit/s** |

- The cable carried UDP clean at 1000 Mbit/s Mac→Deck. **[measured]** `STATUS.md` test 3
- Patch 10 (bitrate override, in progress) also feeds this pin. Check that the override and the
  4:4:4/10-bit factors compose as wanted. **[inference]**

## 6. Virtual display and HDR

- Yes. The host's virtual display has an HDR mode: `CGVirtualDisplayMode` with
  `transferFunction: 1` (private API). **[source]**
  `pf:crates/host/pf-vdisplay/src/vdisplay/macos_virtual.rs:42-53`, `:209`, `:245-251`, `:292-294`
- It is lit from the verdict's `display_hdr`: verdict → `prepare_launch` → `set_hdr`. **[source]**
  `pf:crates/host/punktfunk-host/src/native/launch.rs:222-224`; `pf-vdisplay/src/vdisplay/macos.rs:209-211`
- `display_hdr = lit_hdr && gpu_can_10bit`. So `display_hdr=false` in the log is only the
  `can_encode_10bit` answer. **[source]** `handshake.rs:1996-2003`
- `capture_supports_hdr=true` in the log means `hdr_displays()` was true, i.e. this macOS has the
  HDR mode initializer. **[source]** `capture.rs:416-419`; `pf-vdisplay/src/vdisplay/macos.rs:71-73`
- So enabling 10-bit for PyroWave also lights the display in HDR. Nothing else to add.
  **[inference]**

## Change list A: HDR (do first)

New patch after 10. No vendored-code change.

1. `pf-encode/src/resolve.rs`, `can_encode_10bit`: PyroWave also true on macOS when
   `self.inputs.features.pyrowave` (and Apple silicon, as patch 7's `offered`).
2. `pf-encode/src/enc/macos/pyrowave_metal_mode.rs`:
   - `check_open`: accept `bit_depth == 10 && hdr && full_range` at 4:2:0. Keep refusing 10-bit
     SDR, 8-bit HDR and 4:4:4 at 10-bit.
   - `check_frame`: take the session's depth. 10-bit: `PixelFormat::P010` with `xf20` only.
     8-bit: `420f` as today.
   - Header comment: say what it takes now.
3. `pf-encode/src/enc/macos/pyrowave_metal.rs`:
   - Keep `pq = p.hdr && p.bit_depth >= 10` from open; pass it to `packetize_frame` (now `false`,
     `p6:398`).
   - Open log: depth and transfer instead of "8-bit 4:2:0".
   - `log_first` text: BT.2020 PQ for HDR.
4. Tests:
   - `pyrowave_metal_mode` table: HDR 4:2:0 opens; `xf20` passes for a 10-bit session and fails
     for an 8-bit one; `420f` fails for a 10-bit one.
   - `resolve/macos.rs` (patch 7's `pyrowave_is_offered_at_8_bit_420_only`): 10-bit true, 4:4:4
     still false. Rename it.
   - Ignored Mac smoke test: encode an `xf20` buffer through `PyroWaveMetalEncoder` at
     `bit_depth 10, hdr true`; check byte 7 of the sequence header has `0x08|0x10|0x20|0x80`.
5. `mac-host/ci/decode_check.mm`: a 10-bit mode (P010 input dump, `r16Unorm` decode targets,
   PSNR on 10-bit codes).

Test off-device (CI, hosted macOS VM, family gate relaxed):
- Unit tables on every target. Smoke test + decode_check on the VM.
- Loopback with `PUNKTFUNK_CLIENT_HDR=1` on `punktfunk-probe` (`pf:clients/probe/src/main.rs:915-921`).
  Expect `bit_depth=10 session_hdr=true display_hdr=true`. **Unknown:** whether the VM's macOS 26
  has the HDR mode initializer; if not, `capture_supports_hdr=false` and loopback stays SDR.

Test on the device:
- Steam → Display → HDR on. Client: HDR on, Full chroma off (or on: HDR wins, see the top).
- Host log: `encode bit depth bit_depth=10 session_hdr=true display_hdr=true`; first buffer
  `format=xf20 … matrix=ITU_R_2020`.
- Deck client log: no "tone-mapped to SDR" line; swapchain `hdr10_format=Some(…HDR10_ST2084…)`.
- Look: an HDR test pattern or WoW with HDR; SDR desktop white not grey and not blinding.
- Perf: `PUNKTFUNK_PERF=1` GPU times; capture stats `lift_us` (`pf-capture/src/macos/mod.rs:745`).
  Target: still 85+ fps, no loss at 212 Mbit/s.

## Change list B: 4:4:4 SDR

New patch after A.

1. `pf-encode/src/resolve.rs`, `can_encode_444`: PyroWave also true on macOS with the feature.
2. New `pf-encode/src/enc/macos/pyrowave_metal_csc.rs`:
   - MSL kernel: `BGRA` texture (from the capture IOSurface) → three full-size R8 textures.
     BT.709 full range, coefficients from `rgb2yuv444.comp:32-51`. Clamp to the source edge.
   - Three IOSurface-backed one-component 8-bit buffers (a `CVPixelBufferPool` of `L008`), so the
     encoder can wrap them. **[inference]** that `L008` surfaces pass `plane_matches`
     (`pyrowave_encoder.mm:1037-1054` accepts non-planar surfaces).
   - Own command queue; commit and `waitUntilCompleted` before `encode_gpu`, as `white.rs` does.
     PyroWave's Metal API takes no wait event. **[source]** `pyrowave_metal.h:197-200`
3. `pyrowave_metal.rs`:
   - `open`: `chroma = PYROWAVE_CHROMA_SUBSAMPLING_444` for a 4:4:4 session (now fixed 420, `p6:348`).
   - `submit`: for 4:4:4, run the CSC, pass the three surfaces in `planes[0..3]`, and keep them plus
     the BGRA buffer in `InFlight` until `retire`.
4. `pyrowave_metal_mode.rs`: `check_open` accepts `Yuv444` at 8-bit SDR full range
   (`pyrowave_mode_fits_rdo(w, h, true)`); `check_frame` accepts `BGRA` for a 4:4:4 session.
5. Tests:
   - CSC vs a CPU reference on colour bars and a 1-pixel coloured text pattern: each plane within
     1 code.
   - Mode table rows for 4:4:4.
   - Smoke test encodes a BGRA buffer at 4:4:4; `decode_check` gets a 4:4:4 mode (full-size
     chroma, `PYROWAVE_CHROMA_SUBSAMPLING_444`, now fixed 420 at `mac-host/ci/decode_check.mm:105`).
   - Loopback with `PUNKTFUNK_CLIENT_444=1`; expect `chroma=Yuv444` in the host log.

Test on the device:
- Client: HDR off, Full chroma on, PyroWave.
- Host log: `encode chroma chroma=Yuv444`; rate pin about 300 Mbit/s.
- Look: red, blue and magenta text on dark and light backgrounds; compare 4:2:0 and 4:4:4
  screenshots of the same screen.
- Perf: Mac GPU time (test 4 had 0.55 ms median at 4:2:0 with WoW); Deck frame pacing, since 4:4:4
  leaves direct scanout for the CSC pass.

## Change list C: 4:4:4 + HDR (only if wanted after A and B)

1. Vendored Metal encoder (a local patch like patch 2): in `wrap_gpu_input`, read the three-plane
   path's bytes per element and wrap R16 planes as `R16Unorm` (same check as
   `pyrowave_encoder.mm:1081-1087`). Or allow biplanar 4:4:4 (drop the refusal at `:1060-1066`).
2. `pf-capture/src/macos/plan.rs:36-38`: allow HDR 4:4:4 (`l10r` + a 4:4:4 lift).
3. `white.rs`: a 4:4:4 kernel variant writing full-size R16 Y, Cb, Cr (or RG16 CbCr).
4. `handshake.rs:1878-1880`: exempt PyroWave from the macOS 10-bit 4:4:4 rule. This is upstream
   host code, not our backend.
5. Backend: CSC/lift output to the encoder at 4:4:4 10-bit; `check_open`/`check_frame` rows.
6. Rate 344 Mbit/s.
- Effort large: four layers, one of them vendored upstream code, and the capture plan's own tests.

## Recommended order

1. **HDR 4:2:0 (list A).** Smallest change, no new GPU code, reuses the path VideoToolbox already
   uses. Proves the Deck's HDR presentation end to end.
2. **4:4:4 SDR (list B).** One new Metal pass. Gives the sharp coloured text.
3. Decide after using both: if HDR 4:2:0 text is good enough, or 4:4:4 SDR games look good enough,
   stop. Only then **list C**.
4. Skip 10-bit SDR.

## Risks and unknowns until tried on hardware

- Deck HDR presentation: needs Steam's HDR setting on and the Flatpak's WSI layer working on the
  owner's SteamOS (comment checked 3.8.16; owner runs 3.9.5). **unknown**
- R16_UNORM storage-image support on RADV Van Gogh for the 10-bit decoder. Likely yes. **unknown**
- Lift pass cost at 90 fps: it waits for the GPU on the capture queue, before the encode.
  **unknown**; VideoToolbox HDR sessions use the same pass.
- PyroWave Metal 4:4:4 encode time and the Deck's 4:4:4 CSC pass cost at 90 fps: never run.
  Test 4 measured 4:2:0 only. **unknown**
- HDR picture: SDR content is streamed at 203 nits white; the Deck OLED tone-maps PQ above its
  peak. How WoW looks in HDR on macOS is **unknown**.
- Chroma siting: the lift pass averages 2×2 (centre); the stamp says LEFT. The client reads
  neither bit, so at most a half-pixel chroma shift. **[inference]** from `white.rs:56-79`,
  `pyrowave_wire.rs:25-40`, `video_pyrowave.rs:9-10`
- Whether SCK can deliver a 4:4:4 YCbCr format (would avoid the CSC pass in list B). **unknown**
- A client update may change these gates. Pin the Flatpak (see `mac-host/README.md` step 6).

# mac-host: PyroWave encoder for the Punktfunk macOS host

A patch series against Punktfunk v0.48.0 (commit `4fb9261`, see `../upstream.lock`). It adds a
PyroWave encoder to the macOS host, using the Metal port that ships in upstream PyroWave's
`metal/` directory (commit `a32b05e`, MIT). With it, a Deck client that selects PyroWave gets
a stream from the Mac and decodes it with the PyroWave decoder it already has.

**State: builds, links, encodes and streams on a hosted macOS 26 VM; not run on a real Mac or
with a Deck.** CI ([`deckwire-mac-host.yml`](../../.github/workflows/deckwire-mac-host.yml))
applies the series, compiles and links the Objective-C++ natively with no source change,
encodes 1280×800 frames through the Rust backend and decodes them again with upstream's own
Metal decoder (PSNR checked), runs the tests, clippy and Punktfunk's gates, builds an ad-hoc
signed app you can download, and runs a loopback session on the runner: virtual display,
ScreenCaptureKit, this encoder, and Punktfunk's reference client receiving PyroWave. The VM's
GPU is paravirtual and refuses the encoder as shipped (no Apple7 family), so every encode there
runs with that one gate relaxed. The real GPU, timing, the Deck's client and decoder, and
colours on the Deck remain for the owner's Mac: see [What was verified](#what-was-verified)
and [Still to verify on the Mac](#still-to-verify-on-the-mac).

**To use it, start at [On the Mac](#on-the-mac-get-the-app-run-it-stream).**

| Path | What |
|---|---|
| `patches/0001…0014-*.patch` | The series, from `git format-patch --zero-commit --no-signature`, in order |
| `apply.sh` | Applies the series onto a clean checkout of the pin, as commits on a branch. POSIX `sh`; on failure it puts the checkout back as it found it |
| `ci/decode_check.mm`, `ci/build-decode-check.sh` | Decodes PyroWave AUs with upstream's Metal decoder and compares them with the input (PSNR per plane, and against swapped chroma). `--p010` checks the HDR smoke test's 10-bit dump, `--yuv444` the 4:4:4 one. CI and owner tool, not part of the series |
| `ci/relax-gpu-family.sh` | **CI only:** lets a Mac2-family (paravirtual) GPU past upstream's Apple7 gate. Never in a build for a real Mac |
| `ci/loopback.sh` | Host plus Punktfunk's reference client (`punktfunk-probe`) on one Mac, PyroWave asked for, received stream decoded |

## The series

| # | Commit | What it does |
|---|---|---|
| 1 | `feat(codec): vendor the upstream PyroWave Metal encoder` | Copies the encoder half of upstream `metal/` byte for byte into `crates/codec/pyrowave-metal-sys/vendor/pyrowave-metal`. Adds the MIT licence, a note of origin (`DECKWIRE-VENDOR.txt`) and `scripts/vendor-pyrowave-metal.sh`, which re-vendors from the pin with `git archive` and leaves the source checkout as it is. Adds the new tree to the third-party notices (regenerated), the SBOM and `compliance/vendored-components.md` |
| 2 | `fix(codec): clamp the Metal encoder's RDO saving to 16 bits` | Local patch 0001, recorded under `patches/`: the Metal version of Punktfunk's pyrowave-sys patch 0002. A guard; see below |
| 3 | `feat(codec): add pyrowave-metal-sys, the Metal encoder crate` | The sys crate. `build.rs` compiles the sources with `cc` as Objective-C++ under ARC and links Metal, IOSurface, Foundation, CoreGraphics and `objc`. The C bindings are written by hand, with tests that check them against the header's text and the C struct layout. The `bitstream-oracle` feature builds upstream's C++ packetize on any target, Linux included, as a test oracle |
| 4 | `feat(host/encode): build the PyroWave wire framing on macOS` | Lets `pyrowave_wire` and `pyrowave_mode_fits_rdo` build on macOS. Adds `packetize_frame`, a packetize step shared by both PyroWave C APIs. It is tested against a Rust model of upstream's packetize and against upstream's own C++ through the oracle. Adds the crate to the path filters of the workflows whose builds reach it |
| 5 | `refactor(host/encode): packetize Vulkan PyroWave via packetize_frame` | *Optional.* The Linux and Windows `pyrowave_ffi` packetize step now calls `packetize_frame`, so only one copy of that step exists. No behaviour change. Patches 6 to 9 apply without it |
| 6 | `feat(host/encode): encode PyroWave on macOS with the Metal port` | `enc/macos/pyrowave_metal.rs` (the backend and an ignored Mac smoke test), `pyrowave_metal_mode.rs` (pure rules for which sessions and buffers it accepts), the dispatch in `resolve/macos.rs`, and the crate in `macos-host.yml`'s path filters. The smoke test's Cb and Cr are different ramps, and with `DECKWIRE_PYROWAVE_DUMP=<dir>` it writes each frame's input and AU for `ci/decode_check` |
| 7 | `feat(host/encode): offer PyroWave from a macOS host` | `wire_caps` advertises `CODEC_PYROWAVE`. The test `pyrowave_and_av1_are_never_offered` becomes `pyrowave_is_offered_at_8_bit_420_only` |
| 8 | `fix(packaging/macos): build the menu bar UI with Swift 6.3` | Not PyroWave: the pinned menu bar UI (`packaging/macos/HostUI`) does not compile with Xcode 26.6 / Swift 6.3.3 (`System.swift`, `Reopen.afterExit`: in an untyped array literal `app.path` resolves to the method `path(percentEncoded:)`), so `bundle.sh` fails. Types the array as `[String]`. Found by the first CI bundle |
| 9 | `feat(host): advertise the deckwire cable address over mDNS` | *Optional.* The host's mDNS advert also carries its address on the deckwire cable (10.77.90.0/30), after a Steam Frame adapter's, as stock Punktfunk does for that adapter. `punktfunk_core::discovery::side_link_ips_of` is pure and unit-tested, including how the stock client then ranks the cable against Wi-Fi. Nothing else needs it |
| 10 | `feat(host): let PUNKTFUNK_PYROWAVE_BPP outrank the client's quality` | *Optional.* Upstream's `PUNKTFUNK_PYROWAVE_BPP` (row `pyrowave_bpp`, 0.25–4.0) applied only to clients that send no quality; the stock clients always send one, at most 2.0. Set in the environment (`host.env`), it now wins for every PyroWave session, up to 4.0. Unset, or set only in the web console, nothing changes. Logs `PyroWave quality from PUNKTFUNK_PYROWAVE_BPP, not the client's` once per session. 4.0 is the most the stock client's decode slot holds with headroom: it sizes one frame for 6 bits a pixel (`pf-client-video/src/video_pyrowave/payload.rs`, `au_capacity`) and drops a larger one |
| 11 | `feat(host/encode): encode PyroWave HDR on macOS` | HDR: 10-bit 4:2:0, BT.2020 PQ, full range. `can_encode_10bit` says yes for PyroWave on Apple silicon. The backend opens 10-bit HDR sessions, takes the capture's white-lifted `xf20` (P010) buffers and stamps BT.2020 PQ on each sequence header. 10-bit SDR and 4:4:4 stay refused. SDR output is byte-identical to patch 10 (smoke test AUs compared). Adds the ignored smoke test `an_xf20_buffer_encodes_into_a_bt2020_pq_au` |
| 12 | `feat(host/encode): encode PyroWave 4:4:4 on macOS` | 8-bit SDR 4:4:4. `can_encode_444` says yes for PyroWave on Apple silicon. New `enc/macos/pyrowave_metal_csc.rs`: one Metal pass from capture's `BGRA` to three IOSurface planes (Y', Cb, Cr, BT.709 full range, the Linux `rgb2yuv444.comp` coefficients), then the encoder's three-plane input at 4:4:4. Local patch 0002 doubles the Metal encoder's `payload_data` for 4:4:4, as pyrowave-sys patch 0001 does for Vulkan (unbounded GPU writes otherwise). 10-bit 4:4:4 stays refused. 4:2:0 SDR and HDR AUs are byte-identical to patch 11. Adds two ignored GPU tests: `a_bgra_buffer_encodes_into_a_444_au`, `bgra_converts_like_the_cpu_twin` |
| 13 | `fix(capture/macos): ask ScreenCaptureKit for half a frame interval` | The stream's `minimumFrameInterval` was exactly one session period; ScreenCaptureKit then skips frames that land a little early, and a 90 Hz display gave 84–85 new fps (judder on camera turns). Now half a period (`plan::interval_timescale`). The display still caps the rate, and the host's capture credit grabs at the session rate and keeps the latest frame, so a faster source costs no extra encodes |
| 14 | `perf(host/encode): take the CPU wait out of the 4:4:4 conversion` | The 4:4:4 pass waited on the CPU for the GPU before each encode: 3.5–4.6 ms a frame under a game. Local patch 0003 adds `pyrowave_encoder_encode_gpu_after`: the encode's command buffer first waits on the GPU for a caller's `MTLEvent`. The pass now signals a shared event and returns. A failed pass signals from the CPU (no hang) and the next retire drops the frame. 4:2:0 still calls `encode_gpu`. All smoke-test AUs (4:2:0 SDR, HDR, 4:4:4) are byte-identical to patch 13 |

## On the Mac: get the app, run it, stream

### 1. Get the app

**Download the CI build (recommended).** Every push that changes the series, its scripts or
the workflow builds the app on a hosted macOS 26 runner
([workflow](../../.github/workflows/deckwire-mac-host.yml)). Open the repository's **Actions**
tab, workflow **deckwire mac-host**, the newest green run on branch
`claude/festive-brown-b3qf7x` (at the time of writing: [run 4](https://github.com/Nodman/macos-on-ios-public/actions/runs/46173271862),
artifact `punktfunk-host-deckwire-d958863ac975c6ccb499c3414547bd098508a091`, kept until
2027-02-26), and at
the bottom of its summary page download the artifact
`punktfunk-host-deckwire-<commit>` (you must be signed in to GitHub; artifacts expire after 90
days, after which "Re-run all jobs" makes a new one). It holds `Punktfunk-Host-deckwire.zip`
and `READ-ME-FIRST.txt`, which names the deckwire commit and the patched tree it was built
from. Then:

```sh
cd ~/Downloads && unzip Punktfunk-Host-deckwire.zip     # "Punktfunk Host.app"
mkdir -p ~/Applications/deckwire && mv "Punktfunk Host.app" ~/Applications/deckwire/
xattr -dr com.apple.quarantine ~/Applications/deckwire/"Punktfunk Host.app"
```

Keep it out of `/Applications`, where the stock app lives (see step 2). The build is
**ad-hoc signed and not notarised**: without the `xattr` line Gatekeeper refuses it. It has the
web console (bun is bundled) and the menu bar UI, and no virtual gamepads (those need a
provisioning profile; deckwire's input comes over the USB gadget anyway).

**Or build it yourself.** You need an Apple silicon Mac, **full Xcode**, not only the Command
Line Tools (`bundle.sh` always builds the menu bar UI, whose strings step runs `xcstringstool`;
on the CI image that tool exists only inside `Xcode_26.6.app`, and `actool` for the icon comes
from Xcode too). Patch 8 makes the UI build with Xcode 26.6; another Xcode may need its own
fix. Also rustup (the repo pins Rust
1.96.0 and rustup installs it), CMake (`brew install cmake`, for the vendored libopus) and
network access for bun. These are the commands CI runs:

```sh
cd deckwire && scripts/fetch-upstream.sh
git clone .upstream/punktfunk ~/src/punktfunk-deckwire
sh mac-host/apply.sh ~/src/punktfunk-deckwire        # branch deckwire/pyrowave-metal
cd ~/src/punktfunk-deckwire
cargo build --release --locked -p punktfunk-host
BUN="$(sh packaging/macos/fetch-bun.sh)"
sh packaging/macos/build-payloads.sh -u "$BUN" -o /tmp/pf-payloads
sh packaging/macos/bundle.sh -b target/release/punktfunk-host -i - -v 0.48.0 \
  -o ~/Applications/deckwire -u "$BUN" -w /tmp/pf-payloads
```

`bundle.sh` prints the app's path. Without `-u` and `-w` the bundle has no web console; pair
through the menu bar or `ctl` then (step 5). With CMake 4, `export
CMAKE_POLICY_VERSION_MINIMUM=3.5` first if the libopus build complains about
`cmake_minimum_required`.

Before streaming, the native checks CI also runs (they take minutes, not the full build):

```sh
cargo test -p pyrowave-metal-sys
cargo test -p pf-encode -p pf-capture --features pf-encode/pyrowave --lib pyrowave_metal \
  -- --ignored --test-threads=1 --nocapture
```

The second is the encoder smoke test. On an Apple-family GPU it should pass as shipped; CI's
VM needs the family gate relaxed (see [What was verified](#what-was-verified)), so on the Mac
it runs as shipped for the first time. To also check the
picture, set `DECKWIRE_PYROWAVE_DUMP=/tmp/pw-dump` for it, then build and run the decode check
against upstream PyroWave's own Metal decoder:

```sh
sh ~/path/to/deckwire/mac-host/ci/build-decode-check.sh ~/path/to/deckwire/.upstream/pyrowave /tmp/dc
/tmp/dc/decode_check /tmp/pw-dump 1280 800 30 35
/tmp/dc/decode_check --p010 /tmp/pw-dump/hdr 1280 800 30 35   # the HDR test's frames
/tmp/dc/decode_check --yuv444 /tmp/pw-dump/444 1280 800 30 30  # the 4:4:4 test's frames
```

### 2. Get the stock host out of the way

The patched app has the stock app's bundle id (`io.unom.punktfunk.host`), ports (native 9777,
management 47990, web console 47992), login agent and config folder (`~/.config/punktfunk`).
Only one host serves per config folder: a second launch finds the lock
(`~/.config/punktfunk/host.lock`), asks the running host to show its window and quits. **So if
the stock host is running, opening the patched app silently brings up the stock one.**

1. In the stock app's menu bar item, turn **Start at Login** off, then **Quit Punktfunk Host**.
2. Check nothing serves: `pgrep -lf punktfunk-host` prints nothing.
3. Open the patched app from `~/Applications/deckwire`. Do not turn its **Start at Login** on
   while you test; the login agent would then start whichever copy registered last.

To go back: quit the patched app, delete or move it, open the stock app from `/Applications`
and turn **Start at Login** on again. macOS may ask for its permissions again, because the
grants follow the signature and the patched app replaced them (step 3). `~/.config/punktfunk`
is shared and untouched by either: pairings, identity and settings carry over both ways.

### 3. Permissions, again after every new build

The setup window lists them; each **Allow** opens macOS's prompt or the System Settings page
(Privacy & Security):

| Grant | Needed for deckwire? |
|---|---|
| Screen & System Audio Recording | **Yes.** Without it there is no picture |
| System Audio Recording Only | Yes, for sound over the stream |
| Local Network (macOS asks once) | **Yes.** Without it the Deck can neither find nor reach the host |
| Accessibility (macOS 27: Device Control and Data Access) | **No**, if all input comes over the USB gadget. Declined, the host keeps retrying its keyboard and mouse injector in the background and network input does nothing |

An ad-hoc signature is a hash of this exact build. **Every new build (each CI artifact, each
local rebuild) is a different app to macOS**: grant Screen Recording, System Audio and Local
Network again, then use **Reopen Punktfunk Host**. If a grant looks on but capture still
fails, remove the old "Punktfunk Host" entry in System Settings with **−** and grant again.

### 4. Settings: `host.env`, not the command line

The app is started by Finder or launchd, so environment variables on a command line never reach
it. The host reads `~/.config/punktfunk/host.env` at start (`hostsys/app_loop.rs`,
`apply_host_env`): `KEY=value` lines, and only `PUNKTFUNK_*` and `RUST_LOG` are taken. Then
**Restart Punktfunk Host** in the menu. For the first test:

```sh
cat >> ~/.config/punktfunk/host.env <<'EOF'
RUST_LOG=info,pf_encode=debug
PUNKTFUNK_PERF=1
PUNKTFUNK_ENCODER=pyrowave
EOF
```

`PUNKTFUNK_PERF=1` logs PyroWave's GPU time per pass every 2 s. `PUNKTFUNK_ENCODER=pyrowave`
makes PyroWave the default for a client whose codec is on Automatic.

To raise PyroWave quality past the client's 2.0 bits per pixel (patch 10):

- `PUNKTFUNK_PYROWAVE_BPP=3` in `host.env`; the host clamps it to 0.25–4.0. It replaces the
  client's own value for every PyroWave session; Automatic still adapts below it.
- Rate at 1280×800@90: 2.0 → 184 Mbit/s, 3.0 → 276 Mbit/s, 4.0 → 369 Mbit/s.
- Check the log: `PyroWave quality from PUNKTFUNK_PYROWAVE_BPP, not the client's`, then
  `encoder bitrate … resolved_kbps=276480 pyrowave_bpp=3.0`.
- `PUNKTFUNK_PYROWAVE_MAX_MBPS` still caps the rate. Remove the line to go back.

HDR (patch 11) is on by default once the client asks for it:

- Deck: Steam → Settings → Display → **Enable HDR** on. Without it the client tone-maps the
  PQ stream to SDR and logs "PQ (HDR10) stream tone-mapped to SDR".
- Client: HDR on (it sends `VIDEO_CAP_HDR` from this switch). HDR wins over Full chroma: the
  session stays 4:2:0.
- Host: nothing. Row `ten_bit` (`PUNKTFUNK_10BIT`) is on by default. To stay SDR, set
  `PUNKTFUNK_10BIT=0` in `host.env`, or turn HDR off in the client.
- macOS: nothing. The host lights its virtual display in HDR itself (`capture_supports_hdr=true`
  in the log). A mirrored physical display needs to be HDR-capable.
- Rate: ×1.15 for 10-bit. 2.0 → 212 Mbit/s, `PUNKTFUNK_PYROWAVE_BPP=4` → 424 Mbit/s.
- Log: `encode bit depth bit_depth=10 session_hdr=true display_hdr=true`, `pyrowave-metal
  encoder open … bit_depth=10 colour="BT.2020 PQ"`, first buffer `format=xf20`,
  `matrix=ITU_R_2020`.
- Known: capture's lift writes centre-sited chroma; the stream says left and the client draws
  left. Up to half a pixel of chroma shift in HDR only.

4:4:4 (patch 12), SDR only:

- Client: **HDR off**, **Full chroma** on. With HDR on the session is HDR 4:2:0 (a 10-bit
  session on macOS stays 4:2:0). `PUNKTFUNK_10BIT=0` in `host.env` also forces SDR.
- Host: nothing. Row `chroma_444` (`PUNKTFUNK_444`) is on by default.
- Rate: ×1.625. 2.0 → 300 Mbit/s, `PUNKTFUNK_PYROWAVE_BPP=4` → 599 Mbit/s. The client's
  4:4:4 decode slot holds 9 bits a pixel; 4.0 uses 6.5, so the host's 4.0 cap is safe.
- Log: `encode chroma … chroma=Yuv444`, `pyrowave-metal encoder open … chroma="4:4:4"`, first
  buffer `format=BGRA`. With `PUNKTFUNK_PERF=1`: `pyrowave-metal 4:4:4 conversion per frame (no CPU wait)`
  with `cpu_us` and `gpu_us`.

`PYROWAVE_PRECISION` (upstream's shader precision switch) is not a `PUNKTFUNK_` variable, so
`host.env` cannot set it; run the binary from a terminal for that:
`"…/Punktfunk Host.app/Contents/MacOS/punktfunk-host" serve`. The log is `~/.config/punktfunk/logs/host.log` (menu: **Open Logs Folder**).

### 5. Pair the Deck

A Deck that was paired with this Mac's stock host is still paired: the identity and the
pairings live in `~/.config/punktfunk`, which both apps use. Otherwise:

- **Menu bar:** **Pair a Device** shows a 4-digit PIN for two minutes. On the Deck: the
  Punktfunk Decky panel, the host under **Needs access**, **Use a PIN instead…**, type the PIN.
  A host the Deck found by mDNS also offers **Request access**, approved in the menu bar.
- **Terminal:** `"…/Punktfunk Host.app/Contents/MacOS/punktfunk-host" ctl pair arm` opens the
  window, `ctl pair status` shows the PIN.
- **Web console:** **Devices → Pair a device** (CI builds include it).
- **A host added by address pairs by PIN only** (Punktfunk's pairing guide). That is the case
  for the cable address, step 7.

### 6. The Deck's client

The Deck runs the stock Punktfunk client: the Flatpak `io.unom.punktfunk`, launched by the
Decky plugin. The host here is pinned at v0.48.0; the Flatpak updates itself. PyroWave
(`CODEC_PYROWAVE`) and the bitstream v1 are in the pinned protocol, so a current client should
work, but a client that moves ahead of the host's protocol or of PyroWave's bitstream version
can break it. Record what you test with, and hold it there:

```sh
flatpak list --app --columns=application,version,origin,active | grep punktfunk   # write it down
flatpak mask io.unom.punktfunk          # add --user if it was installed with --user
flatpak mask --remove io.unom.punktfunk # to let it update again
```

To go back to a recorded version: `flatpak remote-info --log <origin> io.unom.punktfunk` lists
commits, `flatpak update --commit=<commit> io.unom.punktfunk` installs one.

In the client, **Settings → Video codec → PyroWave (wired LAN)**. Upstream treats PyroWave as a
wired-only codec: over Wi-Fi the client shows "PyroWave needs a wired link; this device is on
Wi-Fi", and with **Bitrate** on Automatic it lowers PyroWave quality when the network falls
short. For the first test over Wi-Fi, expect that; judge the picture over the cable or set the
bitrate to Fixed. If the client stays on Automatic, `PUNKTFUNK_ENCODER=pyrowave` (step 4) picks
PyroWave anyway.

### 7. Over the cable

The Mac's end of the cable is 10.77.90.2 (the Deck is 10.77.90.1, `deck-plugin`). The host
listens on every interface, so the address works as soon as the link is up.

- **Patch 9** makes the host's mDNS advert carry 10.77.90.2 too, as stock Punktfunk does for a
  Steam Frame adapter network. Without it, a Deck on the cable alone sees no advert.
- **With the Deck's Wi-Fi also on, the client may still dial the Wi-Fi address.** The stock
  client picks the candidate sharing the longest address prefix with one of its own, so it
  depends on the two Wi-Fi addresses (a unit test pins both outcomes). For the first cable
  test, **turn the Deck's Wi-Fi off**, or add the host by address:
  - Decky panel → **Open Punktfunk** → **Add host** → `10.77.90.2`, pair by PIN (step 5).
  - Or, in Desktop Mode: `flatpak run --command=punktfunk io.unom.punktfunk pair 10.77.90.2`,
    then `… launch 10.77.90.2`.
- **Check which path the stream took:** the host log's `client connected` line carries
  `peer=<address>:<port>`; it must be 10.77.90.1. (`ctl summary` names the client, not its
  address.)

### 8. What to look for in the host log, in order

- `pyrowave-metal device created` with `ms` (decode shaders), then `pyrowave-metal encoder
  open` with `create_ms` (encode shaders), the mode and the budget.
- `pyrowave-metal first capture buffer` with the format (`420f`; `xf20` in HDR), matrix and
  siting tags.
- No `pyrowave-metal` warnings. Those lines are PyroWave's own messages: shader compile
  failures, unsupported GPU, failed command buffers.
- Every 2 s, `pyrowave-metal GPU timing` lines (`encode compute`, `encode command buffer` …)
  giving ms per frame. Write those down for STATUS.md. (CI's VM printed only `encode command
  buffer` and "GPU pass timestamps are not supported by this device"; an Apple GPU should give
  the per-pass lines too.)
- The session's codec: `video codec negotiated codec=PyroWave`, and on the Deck the stats
  overlay names PyroWave.

On the Deck: a picture, correct colours (compare against an HEVC session of the same content),
and the client's frame-rate overlay.

## Still to verify on the Mac

CI ran on "Apple M1 (Virtual)" with an "Apple Paravirtual device" GPU (Mac2 family, not Apple7).
Nothing below can be settled there:

- **The real GPU.** The encoder as shipped refused the VM's GPU; every encode in CI ran with the
  family gate relaxed. Shader compiles and results on an Apple-family GPU (the M5) are untested.
- **Capture at the Deck's mode under load.** CI's loopback captured a 1280×800 virtual display
  at 60 Hz on an idle VM desktop for 20 s. 90 Hz, a game drawing, long sessions (IOSurface pool
  behaviour over hours) and the lid closed have not been tried.
- **Timing.** The VM's figures (below) say nothing about the M5.
- **The Deck's decoder and client.** CI decoded with upstream's Metal decoder and received with
  Punktfunk's reference client (`punktfunk-probe`), not the Deck's Vulkan decoder and Linux
  client. Same bitstream and transpiled shaders, different runtime.
- **Colour on the Deck** (range, matrix, chroma siting as displayed), pairing, the cable, and the
  stock-host coexistence steps above.

### When it fails, look here first (most likely first)

1. **No picture at all, or the stock host shows up instead.** Steps 2 and 3: the stock host
   still running (the patched launch then just quits), or Screen Recording not granted to *this*
   build. The host log says which.
2. **The capture buffer refused at submit.** A `'420v'` buffer means capture did not get full
   range. A plane-size message from PyroWave (`Input surface plane …`) means ScreenCaptureKit's
   planes are padded or a different size than the session. Check `pf-capture/src/macos/mod.rs`
   and `plan.rs`, and the first-buffer log line. CI's loopback passed this point on the VM
   (`420f`, 1280×800, BT.709, siting Left), so a failure here is specific to the real display
   setup.
3. **The first open fails or is slow.** Device creation compiles the decode shaders and the
   first encoder about nine more MSL sources, synchronously on the opening thread; the two log
   lines give the times. A compile failure shows as a `pyrowave-metal` warning naming the
   shader. CI compiled all of them on macOS 26's Metal compiler, but for a paravirtual GPU, not
   an Apple-family one. `PYROWAVE_PRECISION=2` selects the FP32 variants (run the binary from a
   terminal to set it, step 4).
4. **Capture stalls after some frames, or memory grows:** IOSurfaces are not coming back to the
   capture pool. Suspect the autorelease pools in `pyrowave_metal.rs` and the buffers held in
   `InFlight` and `abandoned`.
5. **A picture that is wrong (blocky, shifted, wrong colours) while the Deck reports no errors.**
   CI rules out swapped or misplaced planes in the encoder glue (decode PSNR, below). Left:
   ScreenCaptureKit's buffers themselves, and the colour path on the Deck. Dump a capture
   buffer and run `ci/decode_check` on it, or run upstream's round trip
   (`../phase0/test4-pyrowave`) on the same frames, to tell encoder, glue and Deck apart. Soft
   or shifted colour edges point at chroma siting: compare the first-buffer siting tag with
   the "left" the stream signals.
6. **The Deck connects over Wi-Fi although the cable is in.** Step 7.
7. **Low frame rate:** the GPU time per frame from step 8, then contention with the game
   (Metal has no way to raise one queue's priority), then the one-frame-in-flight design.

## What was verified

### On a hosted macOS 26 runner (CI)

Workflow [`deckwire-mac-host.yml`](../../.github/workflows/deckwire-mac-host.yml), runner
`macos-26`: macOS 26.7.2, "Apple M1 (Virtual)", 3 cores, Xcode 26.6 (Apple clang 21), Rust
1.96.0 from the pin's `rust-toolchain.toml`. Its GPU is an "Apple Paravirtual device": Metal
family Mac2 but not Apple7, compute `threadExecutionWidth` 32. Every row below passed in
[run 4](https://github.com/Nodman/macos-on-ios-public/actions/runs/46173271862) (all three
jobs green); runs 1–3 found the defects listed in the series table and the CI fixes.

| Check | Result |
|---|---|
| `apply.sh` under `/bin/sh` and under the real `/bin/bash` 3.2.57 | both apply; identical trees |
| `cargo build -vv -p pyrowave-metal-sys`: **first native compile and link of the Objective-C++** | passes with no change to `build.rs` or the vendored sources |
| `cargo test -p pyrowave-metal-sys`, plain and with `bitstream-oracle` | pass on macOS (the test binary links the compiled archive) |
| Smoke test **as shipped** | fails as expected on this GPU: `pyrowave-metal create the device: unsupported device (-5)`, a terminal encoder error, from upstream's Apple7 gate. CI checks that this is the reason |
| Smoke test **with the family gate relaxed** (`ci/relax-gpu-family.sh`, CI only; the 32-wide SIMD checks stay) | **passes**: device creation and all encode shaders compile on macOS 26's Metal compiler; 4 dense 1280×800 `420f` frames at 147 Mbit/s and 90 fps: 204 148, 204 100, 204 068 and 204 164 B against a 204 166 B budget, sequence 1, 2, 3, 4, colour bits 0x10 (left siting); then a datagram-chunked AU (1408-byte windows) with the next sequence |
| Decode of those 5 AUs with **upstream's Metal decoder** (`ci/decode_check`, PSNR against the test's input planes) | 5 of 5 decode completely. **Y 35.7–38.4 dB, Cb 62.4–63.4 dB, Cr 59.2–65.1 dB**; Cb and Cr against the swapped input planes 13.8 dB. Floors: 30 dB luma, 35 dB chroma. The luma pattern is an XOR texture, hard for a wavelet codec at 1.6 bit/pixel; the chroma ramps are smooth. A swapped, shifted or wrong plane would land near the 14 dB figure |
| `cargo fmt --all --check` | clean |
| `cargo test` pyrowave-metal-sys, pf-encode-core, pf-encode, pf-capture, with `pf-encode/pyrowave` | pass on macOS: 4, 39, 38 (13 ignored GPU tests, the smoke test among them) and 123 (1 ignored), including `pyrowave_is_offered_at_8_bit_420_only` |
| the same without `pyrowave` | pass: 4, 15, 34 (12 ignored), 123 (1 ignored) |
| `cargo clippy --all-targets -D warnings`, the same crates with and without `pyrowave`, natively | clean |
| `cargo clippy --all-targets -D warnings -p punktfunk-host -p punktfunk-encode-worker`, natively (no stubbed C now) | clean |
| `check-workflow-paths.py`, `check-writing.py` (base: the pin), `check-unsafe-hygiene.sh`, `check-crate-groups.py`, `check-host-layers.py` (each with `--self-test` where it has one); the audit job's vendor-row check | clean |
| THIRD-PARTY-NOTICES drift (after `cargo fetch`, which the generator's `--offline` metadata needs) | no drift |
| `cargo build --release --locked -p punktfunk-host` | passes (about 18 minutes on the 3-core VM, cold cache) |
| `build-payloads.sh` with the pinned bun 1.4.4 (web console, plugin runner) | passes |
| Menu bar UI (`swift build` of `packaging/macos/HostUI`, Swift 6.3.3) | failed at the pin (`System.swift:123`, see patch 8); passes with patch 8 |
| `bundle.sh -b target/release/punktfunk-host -i - -v 0.48.0 -o … -u <bun> -w <payloads>` | passes: "valid on disk, satisfies its Designated Requirement", `Signature=adhoc`, `flags=0x10002(adhoc,runtime)`; Gatekeeper rejects it, as expected for an un-notarised build. `punktfunk-host --version` from the bundle prints `punktfunk-host 0.48.0`. Uploaded as the artifact (about 59 MB) |
| `xcstringstool` | only in `Xcode_26.6.app/Contents/Developer/usr/bin`, not in `/Library/Developer/CommandLineTools`: a local build needs full Xcode |
| The runner image's privacy state | SIP disabled; the system and user TCC databases grant Screen Recording to `/bin/bash`, the hosted-compute agent and the provisioner, so a host started from a CI shell may capture. A real Mac grants nothing of this |
| **Loopback session** (`ci/loopback.sh`): the bundled host (family gate relaxed) as `punktfunk1-host --source virtual`, Punktfunk's `punktfunk-probe --codec pyrowave --mode 1280x800x60` on 127.0.0.1 for 20 s | **works end to end**: `video codec negotiated codec=PyroWave`; virtual display created (1280×800@60); ScreenCaptureKit's first frame `420f`, 1280×800, BT.709; `pyrowave-metal device created` in about 1.5 s, `encoder open … budget_kib=185` with `create_ms` about 0.9–1.0 s (VM); datagram-aligned packetization (1408-byte windows); first buffer tags matrix `ITU_R_709_2`, siting `Left`; 53–57 new frames a second from capture; **818 frames received by the probe, 0 mismatched** (148 MB); no `pyrowave-metal` warnings. **The received stream decodes** with upstream's Metal decoder after its 1408-byte windows are removed: the first 600 frames, none partial. The first frame's luma (`loopback.pyrowave.frame0.pgm` in the `loopback-logs` artifact) is the VM's 1280×800 desktop, menu bar, Dock and a system-audio permission prompt, sharp and in place. Chroma of the live stream was not compared against anything |

Every number here is from a VM. The encode sizes and PSNR describe the codec on that input,
not the M5. With `PUNKTFUNK_PERF=1` the loopback logged `encode command buffer: 2.4–2.7 ms per
iteration` and the probe a host-side capture-to-sent p50 of about 5.3 ms; on a paravirtual GPU
and 3 virtual cores these say nothing about the M5. The VM also reports "GPU pass timestamps
are not supported by this device", so the per-pass split is still to be measured on the Mac.

### On Linux (the development container)

The nine-patch series was applied with `apply.sh` to a fresh clone of the pin; the tree is
identical to the one the patches were exported from. Rust 1.96.0, x86_64.

| Check | Result |
|---|---|
| `cargo test -p pyrowave-metal-sys --features bitstream-oracle` | 3 passed |
| `cargo test -p pf-encode-core --features pyrowave` | 72 passed |
| `cargo test -p pf-encode --features pyrowave` | 103 passed, 23 ignored GPU tests |
| `cargo test -p pf-encode-core -p pf-encode` (no `pyrowave`) | pass; the PyroWave modules are compiled out |
| `cargo test -p punktfunk-core --lib discovery` (patch 9) | 17 passed, 4 of them new |
| `cargo clippy -D warnings --all-targets`, punktfunk-core, pyrowave-metal-sys, pf-encode-core, pf-encode with `pyrowave` (this compiles the Linux backend patch 5 touches, against a real pyrowave-sys) | clean |
| `cargo fmt --all --check`, `check-workflow-paths.py`, `check-writing.py`, `check-unsafe-hygiene.sh`, `check-crate-groups.py`, `check-host-layers.py` | clean |

Earlier, before CI existed, the series was also type-checked for `aarch64-apple-darwin` from
Linux with stubbed C, and `apply.sh` was tested in 17 failure and success scenarios under
`dash`, `bash --posix` and `bash` 5 (it is POSIX `sh`). CI now does the native builds.

**Not verified anywhere:** an Apple-family GPU, timing on real hardware, the Deck's Vulkan
decoder and client on this encoder's output, and that the committed MSL matches the `.comp`
files (regenerating it needs glslang and spirv-cross). A Windows build of patch 5 was not run.

## Can the Deck decode it?

Yes, as far as reading the source can tell. The parts are:

- **Same codec version.** Punktfunk's vendored Vulkan PyroWave is upstream `a32b05e`
  (`crates/codec/pyrowave-sys/vendor/pyrowave/PUNKTFUNK-VENDOR.txt`, line 3). That is the
  same commit as the Metal port. The bitstream was frozen as v1 on 2026-10-03
  (`bitstream/bitstream.md`, lines 1–7). Upstream generates the Metal shaders from the same
  `shaders/*.comp` files the Vulkan encoder compiles (`metal/shaders/transpile.sh`).
- **Same header and block format.** `BitstreamHeader`, `BitstreamSequenceHeader`,
  `BitstreamPacket`, `SequenceCountMask`, the decomposition constants and the quantizer code
  functions are the same in `metal/pyrowave_bitstream.hpp` (lines 22–107) and the vendored
  `pyrowave_common.hpp` (lines 20–145). The structs are identical after whitespace is
  normalised; the quantizer functions do the same arithmetic and differ only in formatting.
  The Metal `packetize` and the vendored Vulkan `Encoder::Impl::packetize`
  (`pyrowave_encoder.cpp`, lines 1095–1163) build the sequence header the same way: size,
  sequence, `total_blocks`, chroma, and zeroed colour bits. They use the same block order
  and split rule. The Metal one is the code the oracle tests run.
- **Same wire framing outside the codec.** This is Punktfunk's own layer: dense mode (one
  packet per frame) or datagram-aligned windows, and left chroma siting stamped into the
  colour byte. The Mac backend produces it with the same `pyrowave_wire` code as Linux. The
  packetize step is literally shared (patch 4, plus patch 5 for Linux and Windows).
- **Colour.** The Metal header always signals full range, BT.709 and centre siting. The Deck
  client ignores the header's colour bits and uses the negotiated `Welcome::color`
  (`pf-client-video/src/video_pyrowave.rs`, lines 9–10 and 694). Punktfunk always negotiates
  full range for PyroWave (`session_plan.rs`, `full_range()`). That makes macOS capture
  request `420f`, 8-bit 4:2:0 at full range under the BT.709 matrix (`pf-capture/src/macos/plan.rs`,
  `request()`); HDR, `xf20` (patch 11). The backend refuses any other buffer. ScreenCaptureKit's chroma siting is not
  documented; the backend logs the first buffer's matrix and siting tags so it can be checked.
  On CI's VM (macOS 26.7.2) the first buffer was `420f`, matrix `ITU_R_709_2`, siting `Left`:
  what the stream signals.
- **Sequence counter.** Linux needs Punktfunk patch 0007 because it alternates two encoder
  handles. The Mac backend uses one handle and never rebuilds it, so the counter advances by
  exactly 1 per encode. On `reset()` it keeps the handle on purpose: a new handle restarts the
  counter, and the decoder then drops frames until the count passes its last-seen value.

**Patch 2 is a guard, not a fix.** Of Punktfunk's 11 listed local patches, only 0002 touches
encoder output. It clamps the per-block rate saving in `analyze_rate_control` to the 16 bits
an `RDOperation` packs. The Metal shader has the same code without the clamp, and patch 2
adds it at the same point. At `a32b05e` the clamp never changes a value, for two reasons:

- **The saving is bounded.** `payload_cost` is a `ushort` per 8×8 block, so a 32×32 block's
  rate cost is at most `(16·(65535+24)+64+31)>>5 = 32 782` words. A saving can therefore
  exceed 65535 only if the subtraction `cost[i−1] − cost[i]` wraps.
- **It never wraps.** In `wavelet_quant`, each 8×8 block's cost never rises with the quant
  level:
  - Its significant coefficients can only fall.
  - Its quality planes shrink while the shifted plane code stays the same.
  - The step from one quality plane to none also lowers it.
  - The `+24`, `+64` and `>>5` steps keep that order.

So the patch is a cheap guard that keeps the Metal and Vulkan rate control identical, should
upstream change either property. It is not a demonstrated overrun.

The other patches do not apply to the Mac encoder:

- 0001 (4:4:4 buffer size): carried as local patch 0002 since patch 12 (see the series table).
- 0005, 0009, 0013: Vulkan devices and loaders.
- 0007: sequence counter for two handles; not needed with one.
- 0008, 0011, 0012, 0014, 0015: decoder only.
- 0010: plane-view caching. The Mac equivalent would be caching the IOSurface textures; it is
  a speed change, not a correctness one.

(`PUNKTFUNK-VENDOR.txt` lists 11 patches, but `patches/` also holds
`0013-confirm-one-import.patch`.)

## Design decisions

- **One frame in flight.** The Metal encoder object has one set of scratch buffers, and the
  next encode overwrites the previous result. `submit` first packetizes the frame before it,
  then commits. `poll` waits for the GPU, packetizes and builds the access unit. The host
  calls `poll` right after `submit` (`native/stream/encode.rs`, `drain_ready`), so this
  matches the Linux default depth of 1. Overlapping two frames would need two handles and a
  Metal version of Punktfunk patch 0007. That is not done.
- **One PyroWave device per process, never destroyed.** Creating a device compiles shaders.
  The header says to share one, and encoders must not outlive it. A failed creation is kept,
  because it fails the same way every time. The device is created on the first PyroWave
  session, not when the host starts; both steps log how long they took.
- **Every call into PyroWave runs inside an `objc2` autorelease pool.** The encode thread has
  no pool of its own. Metal's `commandBuffer` and encoder factories return autoreleased
  objects, which would otherwise pile up and hold every frame's IOSurface.
- **Capture buffers are held while the GPU may read them.** A frame's `CVPixelBuffer` is held
  until the frame is packetized. A frame that `reset()` forfeits is held until the next
  packetize, which waits on the queue that runs it. `Drop` waits for an encode still in flight
  before releasing its buffer.
- **Refused modes (terminal errors).** 10-bit 4:4:4, 10-bit SDR, 8-bit HDR, studio range, odd
  sizes, and sizes past the 16-bit RDO block index are refused at `open`. Buffers that are not
  the session's own (`420f`; `xf20` in HDR; `BGRA` at 4:4:4) are refused at `submit`.
  Negotiation never offers these modes anyway: a 10-bit session on macOS stays 4:2:0, macOS has
  no 10-bit SDR source, and the backend's refusal is a second check. A buffer whose size differs from the session's is a
  plain error, as on Linux.
- **No cropping, scaling or cursor blending** (`EncoderCaps::default()`). When a mirrored head
  is framed, the host falls back to the captured size. ScreenCaptureKit draws the pointer.
- **Advertised when built with `pyrowave` on Apple silicon**, without probing the GPU, as
  Linux and Windows do. Every Apple silicon GPU meets the encoder's needs (Apple7 or later,
  32-wide SIMD groups). On an unexpected GPU the open fails cleanly: on CI's paravirtual GPU
  it fails with `unsupported device (-5)` as a terminal encoder error.
- **`applied_bitrate_bps` returns `None`, as the Linux PyroWave backend does.** The host then
  keeps the rate it asked for. Two facts make any other answer useless or harmful:
  - The host caps the read-back at its own request (`applied_budget_kbps` in
    `native/bitrate.rs`), so the 64 KiB-per-frame floor could never show.
  - The budget's integer division made the read-back up to `8·fps` bit/s short. The host read
    that as a short apply and sent `EncoderLimit` to the client.
- **`PUNKTFUNK_PERF=1`** logs PyroWave's GPU time per pass every 2 s. Use it for the timing
  measurement on the M5.
- **Build flags.** `build.rs` always uses release flags (`-O2`, `NDEBUG`), like pyrowave-sys.
  All three sources compile as Objective-C++ (`-x objective-c++ -fobjc-arc -std=c++14`);
  upstream's CMake compiles the `.cpp` file as plain C++. CoreGraphics is linked so
  `MTLCreateSystemDefaultDevice` finds the GPU in a test binary that has no ScreenCaptureKit.
  These flags compiled and linked unchanged on Xcode 26.6 (Apple clang 21).

Known and left as is:
- **The packet queries wait with no timeout.** They call Metal's `waitUntilCompleted`; Linux
  bounds its fence wait at 5 s. A hung command buffer ends only when Metal's own GPU watchdog
  fails it. Adding a timeout needs an upstream API change.
- **No warm-up at host start.** The first PyroWave session pays for the shader compiles.


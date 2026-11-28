# mac-host: PyroWave encoder for the Punktfunk macOS host

A patch series against Punktfunk v0.48.0 (commit `4fb9261`, see `../upstream.lock`). It adds a
PyroWave encoder to the macOS host, using the Metal port that ships in upstream PyroWave's
`metal/` directory (commit `a32b05e`, MIT). With it, a Deck client that selects PyroWave gets
a stream from the Mac and decodes it with the PyroWave decoder it already has.

**State: written. Type-checked for `aarch64-apple-darwin` from Linux, with the Objective-C++
not compiled. The pure logic is unit-tested on Linux. Nothing has run on a Mac.** The
Objective-C++ has never been compiled here, and no frame has been encoded. See
[What was verified](#what-was-verified).

| Path | What |
|---|---|
| `patches/0001…0007-*.patch` | The series, from `git format-patch`, in order |
| `apply.sh` | Applies the series onto a clean checkout of the pin, as commits on a branch |

## The series

| # | Commit | What it does |
|---|---|---|
| 1 | `feat(codec): vendor the upstream PyroWave Metal encoder` | Copies the encoder half of upstream `metal/` byte for byte into `crates/codec/pyrowave-metal-sys/vendor/pyrowave-metal`. Adds the MIT licence, a note of origin (`DECKWIRE-VENDOR.txt`) and `scripts/vendor-pyrowave-metal.sh`, which re-vendors from the pin. Adds the new tree to the third-party notices (regenerated), the SBOM and `compliance/vendored-components.md` |
| 2 | `fix(codec): clamp the Metal encoder's RDO saving to 16 bits` | Local patch 0001, recorded under `patches/`: the Metal version of Punktfunk's pyrowave-sys patch 0002 (see below) |
| 3 | `feat(codec): add pyrowave-metal-sys, the Metal encoder crate` | The sys crate. `build.rs` compiles the sources with `cc` as Objective-C++ under ARC and links Metal, IOSurface, Foundation and `objc`. The C bindings are written by hand, with tests that check them against the header's text and the C struct layout |
| 4 | `feat(host/encode): build the PyroWave wire framing on macOS` | Lets `pyrowave_wire` and `pyrowave_mode_fits_rdo` build on macOS. Adds `packetize_frame`, a packetize step shared by both PyroWave C APIs, with model-based tests |
| 5 | `refactor(host/encode): packetize Vulkan PyroWave via packetize_frame` | *Optional.* The Linux and Windows `pyrowave_ffi` packetize step now calls `packetize_frame`, so only one copy of that step exists. No behaviour change. Patches 6 and 7 apply without it |
| 6 | `feat(host/encode): encode PyroWave on macOS with the Metal port` | `enc/macos/pyrowave_metal.rs` (the backend), `pyrowave_metal_mode.rs` (pure rules for which sessions and buffers it accepts) and the dispatch in `resolve/macos.rs` |
| 7 | `feat(host/encode): offer PyroWave from a macOS host` | `wire_caps` advertises `CODEC_PYROWAVE`. The test `pyrowave_and_av1_are_never_offered` becomes `pyrowave_is_offered_at_8_bit_420_only` |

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
  and split rule.
- **Same wire framing outside the codec.** This is Punktfunk's own layer: dense mode (one
  packet per frame) or datagram-aligned windows, and left chroma siting stamped into the
  colour byte. The Mac backend produces it with the same `pyrowave_wire` code as Linux. The
  packetize step is literally shared (patch 4, plus patch 5 for Linux and Windows).
- **Colour.** The Metal header always signals full range, BT.709 and centre siting. The Deck
  client ignores the header's colour bits and uses the negotiated `Welcome::color`
  (`pf-client-video/src/video_pyrowave.rs`, lines 9–10 and 694). Punktfunk always negotiates
  full range for PyroWave (`session_plan.rs`, `full_range()`). That makes macOS capture
  request `420f`, 8-bit 4:2:0 at full range under the BT.709 matrix (`pf-capture/src/macos/plan.rs`,
  `request()`). The backend refuses any other buffer.
- **Sequence counter.** Linux needs Punktfunk patch 0007 because it alternates two encoder
  handles. The Mac backend uses one handle and never rebuilds it, so the counter advances by
  exactly 1 per encode. On `reset()` it keeps the handle on purpose: a new handle restarts the
  counter, and the decoder then drops frames until the count passes its last-seen value.

**One real difference, fixed by patch 2.** Of Punktfunk's 11 listed local patches, only 0002
changes encoder output. The Metal rate-control shader has the same bug that patch fixes: it
adds a block's full 32-bit saving to the bucket total but stores only 16 bits of it (see the
generated MSL around `analyze_rate_control`). A frame can therefore go over its byte target.
The Metal block packer writes with no bounds check, so going past the buffer's slack is an
out-of-bounds GPU write. This does not break decoding, but it is a real bug. Patch 2 adds the
same clamp. The other patches do not apply to the Mac encoder:

- 0001 (4:4:4 buffer size): 4:4:4 is refused here.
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
  because it fails the same way every time.
- **Every call into PyroWave runs inside an `objc2` autorelease pool.** The encode thread has
  no pool of its own. Metal's `commandBuffer` and encoder factories return autoreleased
  objects, which would otherwise pile up and hold every frame's IOSurface.
- **The `CVPixelBuffer` is retained until its frame is packetized**, so the capture pool
  cannot reuse the surface while the GPU is still reading it.
- **Refused modes (terminal errors).** 4:4:4, any 10-bit or HDR session, studio range, odd
  sizes, and sizes past the 16-bit RDO block index are refused at `open`. Buffers that are not
  full-range NV12 are refused at `submit`. Negotiation never offers these modes anyway:
  `can_encode_444` and `can_encode_10bit` already return false for PyroWave on macOS, and the
  backend's refusal is a second check. A buffer whose size differs from the session's is a
  plain error, as on Linux.
- **No cropping, scaling or cursor blending** (`EncoderCaps::default()`). When a mirrored head
  is framed, the host falls back to the captured size. ScreenCaptureKit draws the pointer.
- **Advertised when built with `pyrowave` on Apple silicon**, without probing the GPU, as
  Linux and Windows do. Every Apple silicon GPU meets the encoder's needs (Apple7 or later,
  32-wide SIMD groups). On an unexpected GPU the open fails cleanly.
- **`applied_bitrate_bps`** reports the rate the per-frame budget actually enforces. That is
  the requested rate, or more when the 64 KiB-per-frame floor applies (about 31 Mbit/s at
  60 Hz). The Linux backend reports nothing here.
- **`PUNKTFUNK_PERF=1`** logs PyroWave's GPU time per pass every 2 s. Use it for the timing
  measurement on the M5.
- **Build flags.** `build.rs` always uses release flags (`-O2`, `NDEBUG`), like pyrowave-sys.
  All three sources compile as Objective-C++ (`-x objective-c++ -fobjc-arc -std=c++14`);
  upstream's CMake compiles the `.cpp` file as plain C++.
- **Commit trailers.** The commits end with `Co-Authored-By` / `Claude-Session` trailers.
  Punktfunk's `AGENTS.md` and `scripts/ci/check-writing.py` reject `Co-Authored-By`. Strip the
  trailers before proposing these commits anywhere that runs that check. Nothing else in the
  series fails it.

## What was verified

All of this ran in a Linux container (x86_64, no Mac, no GPU), with Rust 1.96.0 from the
repo's `rust-toolchain.toml` and the `aarch64-apple-darwin` target installed. The final
series was applied with `apply.sh` to a fresh clone of the pin, and every check below ran on
that copy. The resulting tree is identical to the one the patches were exported from.

| Check | Result |
|---|---|
| `cargo test -p pyrowave-metal-sys` (Linux) | 2 passed: struct layout, and the header still declares what is bound. A deliberately mutated header made the second test fail |
| `cargo test -p pf-encode-core --features pyrowave` | 69 passed (65 at the pin) |
| `cargo test -p pf-encode --features pyrowave` | 103 passed, 23 ignored GPU tests (99 at the pin) |
| `cargo test -p pf-encode-core` / `-p pf-encode` (no `pyrowave`) | pass; the PyroWave modules are compiled out |
| `cargo clippy -D warnings`, Linux, pf-encode-core + pf-encode, with and without `pyrowave` | clean. This compiles the Linux backend that patch 5 touches, against a real pyrowave-sys build |
| `cargo clippy -D warnings --target aarch64-apple-darwin`, pyrowave-metal-sys + pf-encode-core + pf-encode (+ pf-capture), with and without `pyrowave` | clean: the macOS backend type-checks against the real objc2 crates |
| `cargo clippy -D warnings --all-targets --target aarch64-apple-darwin -p punktfunk-host -p punktfunk-encode-worker` | clean (see the stub note below) |
| `cargo fmt --all --check`; `check-unsafe-hygiene.sh`; `check-crate-groups.py`; `check-host-layers.py`; the audit job's vendor-row check; regenerating the notices (no drift) | clean |
| `check-writing.py` | clean apart from the trailers above |
| `scripts/vendor-pyrowave-metal.sh` | reproduces the vendored tree, local patch included, byte for byte |
| `apply.sh` | applies onto a fresh pin. Refuses, with an error, a checkout at another commit, one with local changes, an existing branch, or a path that is not a repo. Works with no git identity configured |
| `pyrowave_bitstream.cpp` under the build flags | parses with Linux clang (`-fsyntax-only`, using GNUstep's runtime as a stand-in) |

The host type-check is complete except for C code. With no macOS SDK, `ring` and
`aws-lc-sys` cannot compile their C, so a stand-in compiler that writes empty objects was used
for those build scripts. `cargo check` does not link, so all Rust type-checks. For the same
reason, pyrowave-metal-sys's own build script skips the native build on a Linux host, with a
warning.

**Not verified at all:** compiling the `.mm` files, linking, Metal shader compilation at run
time, any encode, timing, picture quality, and decoding on the Deck. Also not checked: that
the committed MSL matches the `.comp` files (it cannot be regenerated without glslang and
spirv-cross, and the pinned clone is shallow), and a Windows build of patch 5.

## On the Mac: apply, build, try

You need: an Apple silicon Mac, Xcode or its Command Line Tools (`xcode-select --install`),
and rustup (the repo pins Rust 1.96.0 and rustup installs it itself).

1. Get a checkout of the pin and apply the series:
   ```sh
   cd deckwire && scripts/fetch-upstream.sh
   git clone .upstream/punktfunk ~/src/punktfunk-deckwire
   mac-host/apply.sh ~/src/punktfunk-deckwire        # branch deckwire/pyrowave-metal
   cd ~/src/punktfunk-deckwire
   ```
2. Build and test the new crate alone first, which is the fastest way to see the native
   compile. Its test calls into the compiled archive:
   ```sh
   cargo test -p pyrowave-metal-sys
   cargo test -p pf-encode -p pf-capture --features pf-encode/pyrowave
   ```
   The second command also runs the macOS-only resolve tests, including
   `pyrowave_is_offered_at_8_bit_420_only`.
3. Build the host as Punktfunk documents (`pyrowave` is a default feature):
   ```sh
   cargo build --release --locked -p punktfunk-host
   ```
   Then bundle and sign it with `packaging/macos/bundle.sh`, ad-hoc signing (`-i -`) on your
   own Mac (see `packaging/macos/README.md`). Grant Screen Recording.
4. Run the host with timing on: `PUNKTFUNK_PERF=1`, and `RUST_LOG=info` (or
   `pf_encode=debug`). Pair the Deck, pick **PyroWave** as the codec in the Deck client, and
   connect. If the Deck states no codec preference, `PUNKTFUNK_ENCODER=pyrowave` on the host
   pins PyroWave.
5. What to look for in the host log, in order:
   - `pyrowave-metal encoder open (8-bit 4:2:0, full range)` with the mode and budget.
   - No `pyrowave-metal` warnings. Those lines are PyroWave's own messages: shader compile
     failures, unsupported GPU, failed command buffers.
   - Every 2 s, `pyrowave-metal GPU timing` lines (`encode compute`,
     `encode command buffer` …) giving ms per frame. Write those down for STATUS.md.
6. On the Deck: a picture, correct colours (compare against an HEVC session of the same
   content), and the client's frame-rate overlay.

### When it fails, look here first (most likely first)

1. **The native compile or link of pyrowave-metal-sys** (step 2). Run `cargo build -vv -p
   pyrowave-metal-sys` and read the clang command. Likely causes: a flag (`-x objective-c++`
   reaching every file, `-std=c++14`), a missing framework (add it in `build.rs`), or C++
   library linking.
2. **Shaders compiling at run time** (`newLibraryWithSource`) on macOS 26's Metal compiler.
   Upstream has tested only older Macs. Look for `pyrowave-metal` warnings naming a shader.
   The `PYROWAVE_PRECISION=2` environment variable selects the FP32 shader variants.
3. **The capture buffer refused at submit.** A `'420v'` buffer means capture did not get
   full range. A plane-size message from PyroWave (`Input surface plane …`) means
   ScreenCaptureKit's planes are padded or a different size than the session. Check
   `pf-capture/src/macos/mod.rs` and `plan.rs`.
4. **Capture stalls after some frames, or memory grows:** IOSurfaces are not coming back to
   the capture pool. Suspect the autorelease pools in `pyrowave_metal.rs` and the
   `CVPixelBuffer` retained in `InFlight`.
5. **A picture that is wrong (blocky, shifted, wrong colours) while the Deck reports no
   errors:** the encoder output or the colour matrix. Run upstream's own round trip
   (`../phase0/test4-pyrowave`) on the same frames to tell the Metal encoder apart from this
   glue code.
6. **Low frame rate:** the GPU time per frame from step 5, then contention with the game
   (Metal has no way to raise one queue's priority), then the one-frame-in-flight design.

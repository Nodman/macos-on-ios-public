# Verification ledger

Levels: **written** (code exists) · **unit-tested** (pure logic tested off-device) ·
**type-checked** (compiles or type-checks for the target, not run) · **device-verified** (run on the real Mac and Deck).

Development so far happened in a Linux container with no Mac and no Steam Deck attached.
Nothing below is device-verified unless it says so.

| Component | Level | Notes |
|---|---|---|
| Phase 0 test kit | written | Python tools, Deck scripts and the upstream Vulkan build ran in a Linux container. Vulkan encode works on a software GPU; decode crashes there, so no round trip was measured. macOS tools not compiled or run; an independent read-through found 16 defects (wrong measurements, false passes and fails), all fixed. |
| Deck plugin: composite gadget | unit-tested | Network + DualSense + mouse/keyboard on one gadget; build and teardown tested against a fake configfs. Start, stop, crash and signal paths tested after an independent review found nine defects, all fixed. USB 3 speed in device mode and macOS acceptance not run. |
| Deck plugin: trackpad mouse | unit-tested | Pure logic and the daemon loop tested with stubs; feel not tried on a device. |
| Deck plugin: USB network bring-up | unit-tested | DHCP exchange tested, socket path tested on loopback; NetworkManager and macOS DHCP not run. |
| Deck plugin: panel | type-checked | `tsc --skipLibCheck` and the rollup build pass. |
| Mac host: PyroWave Metal encoder backend | type-checked (partial), unit-tested | 7-patch series in `mac-host/`. Pure logic tested on Linux, including against upstream's real packetize code; Rust type-checks for Apple Silicon macOS with C dependencies stubbed. An independent review found the bindings and wire format correct and seven other defects, all fixed. The Objective-C++ has never been compiled and nothing has run on a Mac. |
| Bitstream compatibility, Mac encoder to Deck decoder | source-analysed | Same PyroWave commit on both sides, identical structs and packet framing. A guard against a byte-budget overshoot is ported from Punktfunk's Vulkan-side fix; the overshoot was shown unreachable at this commit. Not measured. |

## Phase 0 results (fill in from the real hardware)

| Test | Result | Date | Notes |
|---|---|---|---|
| 1. Virtual display at 90 Hz | not run | | |
| 2. Lid closed | not run | | |
| 3. Network + controller on one gadget, link speed | not run | | |
| 4. PyroWave Metal round trip and timing | not run | | |

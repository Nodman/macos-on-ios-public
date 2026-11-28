# deckwire (working name)

A Steam Deck as a plug-and-play wired display and controller for an Apple Silicon Mac, over one USB-C cable.
The Mac renders; the Deck shows the picture (PyroWave codec) and sends its controls back as real USB devices.

This is a separate pet project that lives in this repository only because it was the one available.
It shares nothing with the `macos-on-ios` code in the other top-level folders.

Read `docs/plan.md` for the phases and the ranked risks, and `STATUS.md` for what has actually been verified.

## When you are back at the hardware

Nothing here has run on a Mac or a Steam Deck yet. In order:

1. Run the four hardware tests: `phase0/README.md`. They decide whether the plan holds and which fallbacks apply.
   Record the results in `STATUS.md`.
2. Build the Mac host with the PyroWave encoder: `mac-host/README.md`. The first native compile and the
   standalone smoke test come before any streaming.
3. Install the Deck plugin and work through its device checklist: `deck-plugin/README.md`.
4. Stream with PyroWave selected on the Deck, first over any network, then over the cable.

Expect first-run fixes in the Mac-side code: the Swift and Objective-C++ were written without a Mac to compile on.
Each README lists the likeliest failures in order.

## Layout

| Path | What |
|---|---|
| `docs/` | Plan, research report, raw research notes |
| `upstream.lock` | Pinned upstream repositories and commits |
| `scripts/fetch-upstream.sh` | Clones the pins into `.upstream/` (not committed) |
| `deck-plugin/` | Decky plugin for the Deck: USB gadget (network + DualSense + mouse/keyboard), trackpad mouse. Fork of Deck as Controller. |
| `mac-host/` | Patch series against the pinned Punktfunk for a Metal PyroWave encoder on the Mac host |
| `phase0/` | The four hardware truth tests: scripts and harnesses to run on the real Mac and Deck |
| `STATUS.md` | Verification ledger |
| `NOTICE.md` | Credits and licences of the projects this builds on |

## Rules

- Nothing counts as working until it is verified on the real devices. `STATUS.md` records the level reached:
  written, unit-tested, type-checked, device-verified.
- Upstream code is pinned in `upstream.lock`; large upstreams are carried as patches, not copied in.
- Keep every upstream copyright notice. No code from projects without a licence (deckjoy has none).
- All input from the Deck goes over the USB gadget, not the network. See `docs/plan.md` for why.

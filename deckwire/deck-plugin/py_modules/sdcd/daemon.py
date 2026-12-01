"""Controller-mode daemon: makes the Deck a game controller for a host, over Bluetooth
(a paired host) or a USB cable (option "connection": "usb", see usb.py and wired.py).

Talks to the Decky plugin over stdio using JSON lines:
  stdin  commands: {"cmd": "pair"} | {"cmd": "stop"} | {"cmd": "screen"}
                   {"cmd": "connect", "address": str (optional)}
                   {"cmd": "forget", "address": str}
                   {"cmd": "options", <any of options.RUNTIME_OPTIONS>}
                   {"cmd": "type", "text": str}  (wired: type text on the host's keyboard)
  stdout events:   {"type": "state", ...} | {"type": "error", "message": str}
                   {"type": "stopped", "reason": str}
                   {"type": "option", "key": str, "value": ...}  (changed on the Deck: save it)
The controller type ("profile") sets the Bluetooth identity, so it's fixed for
the daemon's lifetime; the plugin restarts the daemon to change it. The same goes
for "connection". In wired mode the USB gadget (functions, speed, identity) is built
once at start and kept until the daemon stops: everything that changes while connected,
like the trackpad mode, is handled here in userspace.
"""
import json
import logging
import os
import signal
import queue
import socket
import sys
import threading
import time

import dbus
import dbus.mainloop.glib
from gi.repository import GLib

from . import bluez, hid, usb, wired
from .deck import (DeckController, DeckInput, SharedDeckController, SharedInput,
                   haptic_pulse_cmd, parse_mask, rebind_all, shared_mode_input)
from .mousekbd import BUTTON_LEFT, BUTTON_RIGHT, MouseKeyboard
from .options import DEFAULT_OPTIONS, RUNTIME_OPTIONS, validate
from .pointer import PadRouter, PadSettings, ToggleChord
from .profiles import DEFAULT_PROFILE, Battery, Encoder, get_profile, profile_list

log = logging.getLogger("sdcd")

PAIRING_SECONDS = 180
RECONNECT_INTERVAL = 5.0
QAM_TAP_MAX = 0.6  # seconds: tap ⋯ toggles the screen
QAM_HOLD_STOP = 2.0  # seconds: hold ⋯ stops controller mode
BATTERY = "/sys/class/power_supply/BAT1"
BT_ADDRESS = "/sys/class/bluetooth/hci0/address"
USB_POLL = 0.5  # seconds between checks for a computer on the USB cable


class Hosts:
    """Remembered hosts, most recent first, each with the profile it was paired as."""

    def __init__(self, settings_dir: str):
        self.path = os.path.join(settings_dir, "hosts.json")
        try:
            with open(self.path) as f:
                self.items = json.load(f)
        except (OSError, ValueError):
            self.items = []
        for h in self.items:
            h.setdefault("profile", DEFAULT_PROFILE)  # hosts saved before profiles existed

    def get(self, address: str) -> dict | None:
        return next((h for h in self.items if h["address"] == address), None)

    def remember(self, address: str, name: str, profile: str):
        self.items = ([{"address": address, "name": name, "profile": profile}]
                      + [h for h in self.items if h["address"] != address])
        self._save()

    def forget(self, address: str):
        self.items = [h for h in self.items if h["address"] != address]
        self._save()

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w") as f:
            json.dump(self.items, f)


def read_battery() -> Battery:
    try:
        with open(f"{BATTERY}/capacity") as f:
            percent = int(f.read())
        with open(f"{BATTERY}/status") as f:
            status = f.read().strip()
    except (OSError, ValueError):
        return Battery()
    return Battery(percent=percent, charging=status in ("Charging", "Full"))


def bt_address_bytes() -> bytes:
    """The Deck's Bluetooth address (a stable serial number in wired mode too)."""
    try:
        with open(BT_ADDRESS) as f:
            return bytes.fromhex(f.read().strip().replace(":", ""))
    except (OSError, ValueError):
        return bytes(6)


class Output:
    """JSON lines to stdout, written by a thread of their own so that no caller ever waits
    for the reader of stdout. When it stops reading, new lines are dropped (put() returns
    False) once QUEUE lines are waiting."""

    QUEUE = 256

    def __init__(self):
        self.queue: queue.Queue = queue.Queue(self.QUEUE)
        self.dropped = 0
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None

    def put(self, line: str) -> bool:
        with self.lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True, name="stdout")
                self.thread.start()
        try:
            self.queue.put_nowait(line)
            return True
        except queue.Full:
            self.dropped += 1
            return False

    def _run(self):
        while True:
            line = self.queue.get()
            if line is None:
                return
            try:
                sys.stdout.write(line)
                sys.stdout.flush()
            except (OSError, ValueError):
                pass

    def close(self, timeout: float = 2.0):
        """Write what's queued (for at most `timeout` seconds), then stop the writer."""
        if self.thread is None:
            return
        try:
            self.queue.put(None, timeout=timeout)
        except queue.Full:
            return
        self.thread.join(timeout)


class Daemon:
    def __init__(self, settings_dir: str, options: dict, commands: bool = True, grab: bool = True):
        """commands: read commands from stdin (the Decky plugin); without, run until a signal.
        grab: take the Deck controller when a host connects (wired mode can run without)."""
        self.options = {**DEFAULT_OPTIONS, **validate(options)}
        self.usb = self.options["connection"] == "usb"
        self.commands = commands
        self.grab = grab
        self.profile = get_profile(self.options["profile"])
        if self.usb and not self.profile.usb_descriptor:
            log.warning("%s has no wired mode; using %s", self.profile.id, DEFAULT_PROFILE)
            self.profile = get_profile(DEFAULT_PROFILE)
        self.usb_fd: int | None = None
        self.wired: wired.WiredStack | None = None
        self.mousekbd: MouseKeyboard | None = None
        self.typing_thread: threading.Thread | None = None
        self.router: PadRouter | None = None
        self.pad_lock = threading.Lock()  # router: the Deck reader vs. option changes
        self.chord = ToggleChord(self.options["toggle_chord"])
        self.hosts = Hosts(settings_dir)
        self.loop = GLib.MainLoop()
        self.output = Output()
        # Wired: whether to take the controller when a computer is attached. "connect" takes it
        # at once (upstream's behaviour); "manual" leaves the cable to the network until the
        # panel's "Use as controller" switch (the "controller" command) turns this on. Hold ⋯
        # gives the controller back and turns it off, without dropping the cable.
        self.want_controller = self.options["controller_grab"] == "connect"
        # Wired only: read the controller beside Steam instead of taking it (see deck.py).
        self.shared = self.usb and self.options["controller_access"] == "shared"
        self.grabbed = False  # this process took the controller at some point: rebind on exit
        self.state_lock = threading.Lock()  # emit_state runs on several threads
        self.link_lock = threading.Lock()
        self.link: hid.Link | usb.Link | None = None
        self.encoder: Encoder | None = None
        self.session_thread: threading.Thread | None = None
        self.link_name = ""
        self.stopping = threading.Event()
        self.reconnect_now = threading.Event()
        self.stop_reason = "stopped"
        self.adapter: bluez.Adapter | None = None
        self.last_state: dict | None = None
        # Deck screen blanking is drawn by the plugin frontend; we only own the flag.
        self.screen_off = False
        self.battery = read_battery()
        self.tick_count = 0
        # Reconnect automatically after link loss, but not after the host disconnected us.
        self.auto_reconnect = True
        # Host to reconnect to; defaults to the most recent one paired as this profile.
        self.target: str | None = next(
            (h["address"] for h in self.hosts.items if h["profile"] == self.profile.id), None)
        self.stats_since = time.monotonic()

    # ---- IPC -------------------------------------------------------------

    def emit(self, **event) -> bool:
        """One JSON line on stdout. Never raises and never blocks: a closed pipe or terminal
        (plugin gone, ssh dropped) must not kill the thread that called it, and a full pipe or
        a paused terminal (Konsole Ctrl-S) must not stall the Deck reader (and with it the
        hold-⋯ escape) or the main loop (and with it SIGTERM). Returns False if dropped."""
        return self.output.put(json.dumps(event) + "\n")

    def emit_state(self):
        if self.link:
            state = "connected"
        elif self.usb:
            state = "waiting"  # for a computer on the USB cable
        elif self.adapter and self.adapter.pairing_open():
            state = "pairing"
        elif self.auto_reconnect and self.target:
            state = "reconnecting"
        else:
            state = "idle"
        event = dict(type="state", state=state, host=self.link_name, target=self.target,
                     hosts=self.hosts.items, screen_off=self.screen_off, options=self.options,
                     profiles=profile_list(),
                     wired=self.wired.status() if self.wired else None,
                     mouse_available=self.mousekbd is not None,
                     keyboard_leds=self.mousekbd.leds if self.mousekbd else 0,
                     controller_wanted=self.want_controller)
        with self.state_lock:
            if event == self.last_state:
                return
            # remembered only once queued: a dropped state is sent again on the next call
            if self.emit(**event) is not False:
                self.last_state = json.loads(json.dumps(event))  # deep copy

    def _stdin_loop(self):
        for line in sys.stdin:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            cmd = msg.get("cmd")
            if cmd == "stop":
                self.stop("stopped")
            elif cmd in ("pair", "connect", "forget") and self.usb:
                continue  # Bluetooth only
            elif cmd == "pair":
                GLib.idle_add(self._open_pairing)
            elif cmd == "connect":
                self._connect(msg.get("address"))
            elif cmd == "forget":
                self._forget(msg.get("address", ""))
            elif cmd == "screen":
                self.toggle_screen()
            elif cmd == "options":
                self.options.update({k: v for k, v in validate(msg).items() if k in RUNTIME_OPTIONS})
                if self.encoder:
                    self.encoder.set_options(self.options)
                self._apply_pad_options()
                self.emit_state()
            elif cmd == "type":
                self._type_text(str(msg.get("text", "")))
            elif cmd == "controller" and self.usb:
                self.set_controller(bool(msg.get("on")))
        self.stop("plugin went away")

    def set_controller(self, on: bool):
        """Wired: take the controller (as soon as a computer is attached) or give it back to
        Steam, while the cable (network, mouse, keyboard) stays up."""
        self.want_controller = on
        if not on:
            with self.link_lock:
                link = self.link
            if link:
                link.close()  # the session ends; deck.release() hands the controller back
        self.emit_state()

    # ---- trackpads and keyboard (wired) ------------------------------------

    def _apply_pad_options(self):
        self.chord.set_partner(self.options.get("toggle_chord"))
        with self.pad_lock:
            router = self.router
            if router:
                router.set_settings(PadSettings.from_options(self.options))
                if router.set_mode(self.options.get("pad_mode", "")) and self.mousekbd:
                    # Under pad_lock, so the reader can't send a button it routed in the old
                    # mode after this; without waiting (timeout 0), so the reader isn't held
                    # up: what the host can't take now, the reader's flush() retries.
                    _safe(self.mousekbd.release, 0)

    def _toggle_pad_mode(self, deck: DeckController):
        """The chord: switch the trackpads between the DualSense touchpad and the mouse."""
        if not self.mousekbd or not self.router:
            _safe(deck.rumble, 0, 120, 0.15)  # no mouse function in this gadget
            return
        mode = "touchpad" if self.router.mode == "mouse" else "mouse"
        self.options["pad_mode"] = mode
        self._apply_pad_options()
        log.info("trackpads: %s", mode)
        self.emit(type="option", key="pad_mode", value=mode)
        # two ticks on both pads for mouse, one for touchpad
        _safe(deck.haptic, haptic_pulse_cmd(2, 1500, 40000, 2 if mode == "mouse" else 1))
        self.emit_state()

    def _type_text(self, text: str):
        kbd = self.mousekbd
        if not kbd or not text:
            return
        if not self.wired or not self.wired.host_connected():
            self.emit(type="error", message="Connect the cable first.")
            return

        def run():
            skipped = kbd.type_text(text, self.stopping)
            if skipped:
                self.emit(type="error", message=f"Couldn't type: {skipped[:20]}")
        self.typing_thread = threading.Thread(target=run, daemon=True, name="typing")
        self.typing_thread.start()

    def _connect(self, address: str | None):
        host = self.hosts.get(address) if address else self.hosts.get(self.target or "")
        if not host:
            return
        if host["profile"] != self.profile.id:
            self.emit(type="error", message=f"{host['name']} was paired as a different controller "
                                            "type. Switch the type, or pair it again.")
            return
        self.target = host["address"]
        self.auto_reconnect = True
        link = self.link
        if link and link.address != self.target:
            link.close()  # switching hosts; the session ends and we reconnect to the new one
        self.reconnect_now.set()
        self.emit_state()

    def _forget(self, address: str):
        if not self.hosts.get(address):
            return
        if self.link and self.link.address == address:
            self.link.close()
        self.hosts.forget(address)
        if self.target == address:
            self.target = next((h["address"] for h in self.hosts.items
                                if h["profile"] == self.profile.id), None)
        GLib.idle_add(lambda: self.adapter.remove_device(address) and False)
        self.emit_state()

    # ---- lifecycle -------------------------------------------------------

    def run(self):
        dbus.mainloop.glib.threads_init()
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        signal.signal(signal.SIGTERM, lambda *_: self.stop("terminated"))
        signal.signal(signal.SIGINT, lambda *_: self.stop("interrupted"))
        # a closed terminal or a dropped ssh session must still give the controller back
        signal.signal(signal.SIGHUP, lambda *_: self.stop("hangup"))
        self.emit(type="state", state="starting", host="", target=None, hosts=self.hosts.items,
                  screen_off=False, options=self.options)
        try:
            if self.usb:
                loops = (self._stdin_loop, self._usb_loop)
                self._start_usb()
            else:
                loops = (self._stdin_loop, self._listen_loop, self._reconnect_loop)
                bluez.enter_gamepad_mode(self.profile)
                self.adapter = bluez.Adapter(dbus.SystemBus(), self.profile)
                if not self.target:
                    self.adapter.open_pairing(PAIRING_SECONDS)
            if not self.commands:
                loops = loops[1:]  # no plugin on stdin (the CLI): run until a signal
            for target in loops:
                threading.Thread(target=target, daemon=True, name=target.__name__).start()
            GLib.timeout_add_seconds(2, self._tick)
            self.emit_state()
            self.loop.run()
        except Exception as e:
            log.exception("daemon failed")
            self.stop_reason = f"error: {e}"
        finally:
            self._cleanup()
            self.emit(type="stopped", reason=self.stop_reason)
            self.output.close()

    def toggle_screen(self):
        if self.link:
            self.screen_off = not self.screen_off
        self.emit_state()

    def stop(self, reason: str):
        if self.stopping.is_set():
            return
        self.stop_reason = reason
        self.stopping.set()
        if self.link:
            self.link.close()
        GLib.idle_add(self.loop.quit)

    def _cleanup(self):
        self.stopping.set()  # also after a startup failure: every helper thread winds down
        if self.link:
            self.link.close()
        if self.session_thread:
            self.session_thread.join(timeout=3)
        if self.grabbed:
            # Only what this process took: a refused start (the cable is another process's)
            # must not hand interfaces back to usbhid under that process's grab.
            rebind_all()
        if self.usb:
            if self.typing_thread:
                self.typing_thread.join(timeout=2)
            if self.mousekbd:
                self.mousekbd.close()  # writers and the LED reader stop using the fd first
            self.mousekbd = None
            if self.usb_fd is not None:  # the session (and its USB threads) has ended
                fd, self.usb_fd = self.usb_fd, None
                os.close(fd)
            if self.wired:
                self.wired.stop()
            return
        try:
            bluez.restore_stock()
        except Exception:
            log.exception("restoring bluetoothd failed")

    def _tick(self):
        """Every 2 s: expire the pairing window, refresh battery, log link stats, update UI."""
        if self.adapter and self.adapter.pairing_until and not self.adapter.pairing_open():
            self.adapter.close_pairing()
        self.tick_count += 1
        if self.tick_count % 5 == 0:  # every 10 s
            self.battery = read_battery()
            link = self.link
            if link:
                for report in self.profile.side_reports(self.battery):
                    link.send_extra(report)
                now = time.monotonic()
                log.info("link: %.0f reports/s sent, %d skipped (link busy)",
                         link.sent / (now - self.stats_since), link.skipped)
                link.sent = link.skipped = 0
                self.stats_since = now
        if self.wired:
            self.wired.refresh_state()  # for `deckwire-gadget status`: time-based warnings
        self.emit_state()
        return True

    def _open_pairing(self):
        self.adapter.open_pairing(PAIRING_SECONDS)
        self.emit_state()
        return False

    # ---- connections -----------------------------------------------------

    def _listen_loop(self):
        """Hosts connecting to us: first pairing, or a host that reconnects itself."""
        ctrl_srv, intr_srv = hid.listen(hid.PSM_CTRL), hid.listen(hid.PSM_INTR)
        while not self.stopping.is_set():
            # Python 3.14+ adds cid/bdaddr_type to L2CAP addresses; only the bdaddr matters
            ctrl, address = ctrl_srv.accept()
            address = address[0]
            intr_srv.settimeout(10)
            try:
                intr, address2 = intr_srv.accept()
                address2 = address2[0]
            except socket.timeout:
                ctrl.close()
                continue
            if address2 != address:
                ctrl.close()
                intr.close()
                continue
            self._start_session(ctrl, intr, address)

    def _reconnect_loop(self):
        """Reconnect to the target host while not connected (like a real controller)."""
        while not self.stopping.is_set():
            self.reconnect_now.wait(RECONNECT_INTERVAL)
            self.reconnect_now.clear()
            address = self.target
            if (self.stopping.is_set() or self.link or not self.auto_reconnect
                    or not address or self.adapter.pairing_open()):
                continue
            try:
                ctrl, intr = hid.connect(address)
            except OSError as e:
                log.info("reconnect to %s failed: %s", address, e)
                continue
            self._start_session(ctrl, intr, address)

    def _start_usb(self):
        mac = bt_address_bytes()
        spec = wired.spec_from_options(self.options, self.profile, mac)
        self.wired = wired.WiredStack(spec, net=bool(self.options.get("usb_net", True)),
                                      on_change=self.emit_state, controller=self.grab,
                                      who="the deckwire plugin" if self.commands
                                      else "deckwire-gadget")
        self.wired.start()  # raises if USB mode is off or the port is taken
        # /dev/hidgN appear once udev has seen the gadget
        if "dualsense" in spec.functions:
            self.usb_fd = usb.open_hidg(self.wired.hidg_path("dualsense"), self.profile, mac)
        if "mousekbd" in spec.functions:
            fd = os.open(self.wired.hidg_path("mousekbd"), os.O_RDWR | os.O_NONBLOCK)
            self.mousekbd = MouseKeyboard(fd)
            self.mousekbd.start_rx(self.stopping, self.emit_state)

    def _usb_loop(self):
        """Wired mode: start a session whenever a computer has set up the controller."""
        has_hid = self.usb_fd is not None or self.mousekbd is not None
        try:
            while not self.stopping.is_set():
                self.wired.poll()
                if (self.grab and self.want_controller and has_hid and not self.link
                        and self.wired.host_connected()):
                    self._start_usb_session()
                self.stopping.wait(USB_POLL)
        except Exception as e:
            log.exception("wired mode failed")
            self.stop(f"error: {e}")

    def _start_usb_session(self):
        with self.link_lock:
            if self.link or self.stopping.is_set():
                return
            deck = SharedDeckController() if self.shared else DeckController()
            encoder = self.profile.new_encoder()
            encoder.set_options(self.options)
            latest = SharedInput()
            # shared: the trackpads are Steam's, so there is nothing to route
            self.router = None if self.shared else PadRouter(
                self.options.get("pad_mode", ""), PadSettings.from_options(self.options),
                mouse_available=self.mousekbd is not None)
            link = usb.Link(self.usb_fd, self.profile,
                            get_report=lambda: encoder.encode(latest.take(), self.battery),
                            on_rumble=lambda low, high, duration: _safe(deck.rumble, low, high, duration))
            self.link = link
            self.encoder = encoder
            self.session_thread = threading.Thread(target=self._session, args=(link, deck, latest),
                                                   daemon=True, name="session")
            self.session_thread.start()

    def _start_session(self, ctrl, intr, address: str):
        with self.link_lock:
            if self.link or self.stopping.is_set():
                ctrl.close()
                intr.close()
                return
            deck = DeckController()
            encoder = self.profile.new_encoder()
            encoder.set_options(self.options)
            latest = SharedInput()
            link = hid.Link(ctrl, intr, address, self.adapter.mac_bytes, self.profile,
                            get_report=lambda: encoder.encode(latest.take(), self.battery),
                            has_urgent=lambda: latest.urgent,
                            on_rumble=lambda low, high, duration: _safe(deck.rumble, low, high, duration),
                            on_haptic=lambda cmd: _safe(deck.haptic, cmd),
                            on_output=lambda msg: encoder.handle_output(msg, self.adapter.mac_bytes))
            encoder.start_bluetooth()
            self.link = link
            self.encoder = encoder
            try:
                if self.profile.host_sniff:
                    hid.allow_sniff(ctrl, intr)
                else:
                    hid.keep_active(address)
            except OSError as e:
                log.warning("could not set sniff mode: %s", e)
            self.session_thread = threading.Thread(target=self._session, args=(link, deck, latest),
                                                   daemon=True, name="session")
            self.session_thread.start()

    def _session(self, link: hid.Link | usb.Link, deck: DeckController, latest: SharedInput):
        if self.usb:
            name = "your computer (USB)"
        else:
            name = self.adapter.device_name(link.address)
            self.hosts.remember(link.address, name, self.profile.id)
            self.target = link.address
            self.auto_reconnect = True
            GLib.idle_add(self.adapter.close_pairing)
        self.link_name = name
        log.info("connected to %s (%s) as %s%s", name, link.address, self.profile.id,
                 "; controller shared with Steam" if self.shared else "")
        try:
            if not self.shared:  # shared mode unbinds nothing, so there is nothing to rebind
                self.grabbed = True  # set first: a grab that fails half way is undone at exit too
            deck.grab()
        except Exception as e:
            log.exception("could not open the Deck controller")
            self.emit(type="error", message=f"Could not {'read' if self.shared else 'take over'} "
                                            f"the Deck controller: {e}")
            link.close()
        else:
            self.screen_off = self.options["screen_off"]
            if self.mousekbd:
                _safe(self.mousekbd.release)  # nothing held over from an earlier session
            self.emit_state()
            threading.Thread(target=self._read_deck, args=(link, deck, latest), daemon=True,
                             name="deck-reader").start()
            self.stats_since = time.monotonic()
            for report in self.profile.side_reports(self.battery):
                link.send_extra(report)
            link.run()
        finally:
            deck.release()
            if self.mousekbd:
                _safe(self.mousekbd.release)
            self.screen_off = False
            with self.link_lock:
                self.link = None
                self.encoder = None
                self.router = None
                self.link_name = ""
            log.info("disconnected from %s%s", name,
                     " (host removed the pairing)" if link.unplugged
                     else " (by host)" if link.closed_by_host else "")
            if link.unplugged:
                self._forget(link.address)
                GLib.idle_add(self._open_pairing)
            elif link.closed_by_host:
                self.auto_reconnect = False
            self.emit_state()

    def _read_deck(self, link: hid.Link | usb.Link, deck: DeckController, latest: SharedInput):
        """Feed Deck reports to the host. Whatever goes wrong in here ends the session (and
        so gives the controller back) instead of leaving the host with frozen input and no
        hold-⋯ escape."""
        try:
            if self.shared:
                self._read_shared_loop(link, deck, latest)
            else:
                self._read_deck_loop(link, deck, latest)
        except Exception:
            log.exception("Deck input failed; ending the session")
            link.close()

    def _read_shared_loop(self, link: usb.Link, deck: DeckController, latest: SharedInput):
        """Shared with Steam: sticks, buttons and triggers go to the computer. No ⋯ chord, tap
        or hold here (⋯ is SteamOS's) and no haptic ticks (Steam gives them)."""
        mask = parse_mask(self.options["controller_mask"])  # validated: never raises here
        while link.alive.is_set():
            try:
                raw = deck.read()
            except OSError as e:
                log.warning("Deck controller read failed: %s", e)
                link.close()
                return
            if self.mousekbd:
                _safe(self.mousekbd.flush)  # a key-up owed from "Type on the computer"
            state = DeckInput.parse(raw) if raw else None
            if state is None:
                continue
            latest.update(shared_mode_input(state, mask))
            link.notify_input()

    def _read_deck_loop(self, link: hid.Link | usb.Link, deck: DeckController, latest: SharedInput):
        qam_down_at = None
        qam_ours = True  # the current ⋯ press is for the plugin, not for the host
        last_config = time.monotonic()
        pads_clicked = (False, False)
        while link.alive.is_set():
            try:
                raw = deck.read()
            except OSError as e:
                log.warning("Deck controller read failed: %s", e)
                link.close()
                return
            now = time.monotonic()
            if now - last_config > 5:  # re-assert settings in case the controller reset
                _safe(deck.configure)
                last_config = now
            state = DeckInput.parse(raw) if raw else None
            if self.mousekbd:
                # On every report (the Deck sends one every ~4 ms): motion and buttons the host
                # couldn't take yet, and a key-up still owed after the host stalled mid-keystroke
                # (else the computer auto-repeats that key until the session ends).
                _safe(self.mousekbd.flush)
            if state is None:
                continue
            # ⋯ (QAM) is ours unless the option passes it on to a controller type
            # that has the button; then Steam + ⋯ is ours instead.
            qam = state.qam
            if qam and qam_down_at is None:
                qam_ours = (not (self.options["qam_to_host"] and self.profile.qam_button)
                            or state.steam)
            state.qam = qam and not qam_ours
            # Wired: ⋯ + the chord button switches the trackpads (and hides that button press)
            if self.usb and self.chord.update(qam, state):
                self._toggle_pad_mode(deck)
            # In mouse mode the router takes the pads from the DualSense. The mouse report goes
            # out under the same lock, so a mode switch (release()) can't land between routing
            # and sending and leave a button held in the new mode. move() never waits.
            with self.pad_lock:
                mouse = self.router.route(state, now) if self.router else None
                if mouse is not None and self.mousekbd:
                    try:
                        self.mousekbd.move(mouse.dx, mouse.dy, mouse.wheel, mouse.pan, mouse.buttons)
                    except OSError as e:  # host gone; the session ends through the DualSense link
                        log.debug("mouse report failed: %s", e)
            latest.update(state)
            link.notify_input()

            # Steam normally gives a haptic tick when a trackpad is clicked; we own the pads now.
            # (In mouse mode the clicks are mouse buttons, still with the tick.)
            clicked = ((state.lpad_click, state.rpad_click) if mouse is None
                       else (bool(mouse.buttons & BUTTON_RIGHT), bool(mouse.buttons & BUTTON_LEFT)))
            if self.options["pad_haptics"] and not self.profile.host_haptics:
                for left, (was, now_down) in ((True, (pads_clicked[0], clicked[0])),
                                              (False, (pads_clicked[1], clicked[1]))):
                    if now_down and not was:
                        log.debug("trackpad click (%s): haptic tick", "left" if left else "right")
                        _safe(deck.click_pulse, left)
            pads_clicked = clicked

            # Our ⋯ press: tap toggles the screen. Holding ⋯ always stops.
            if qam and qam_down_at is None:
                qam_down_at = now
            elif qam and now - qam_down_at >= QAM_HOLD_STOP:
                _safe(deck.rumble, 0, 200)
                time.sleep(0.15)
                if self.usb and self.commands:
                    # The plugin over the cable: give the controller back to Steam but keep the
                    # cable (the network carries the stream). "Use as controller" in the panel
                    # takes it again.
                    log.info("controller given back from the Deck (hold ⋯); the cable stays up")
                    self.emit(type="released_from_deck")
                    self.set_controller(False)
                else:
                    self.stop("stopped from the Deck")
                return
            elif not qam and qam_down_at is not None:
                if qam_ours and now - qam_down_at <= QAM_TAP_MAX and not self.chord.used:
                    self.toggle_screen()
                qam_down_at = None


def _safe(fn, *args):
    try:
        fn(*args)
    except OSError as e:
        log.debug("%s failed: %s", getattr(fn, "__name__", fn), e)

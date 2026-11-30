"""Put the USB network interface in firewalld's trusted zone while the link is up.

Found on the Deck: firewalld's input chain ends in `reject with icmpx admin-prohibited`, so the
Mac's DHCP DISCOVER never reached the server. `firewall-cmd --zone=trusted --change-interface=usb0`
(runtime only) fixed it there. The earlier zone goes to RECORD_FILE first, so `down` and
`--restore` can undo it after a crash. firewalld keeps the binding by name while usb0 is gone.
"""
import json
import logging
import os
import re

log = logging.getLogger("sdcd.firewall")

ZONE = "trusted"
RECORD_FILE = "/run/deckwire/firewall.json"
NOT_RUNNING, NOT_FOUND = 252, 127  # firewall-cmd's exit code; run_command's for a missing program
_ZONE_NAME = re.compile(r"^[A-Za-z0-9_.+-]+$")


class FirewallError(RuntimeError):
    pass


def _last_line(out: str) -> str:
    """The result line: run_command mixes stderr (warnings) into the output."""
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    return lines[-1] if lines else ""


class Firewall:
    def __init__(self, run, record_file: str | None = None):
        """`run(*args) -> (exit code, output)`, as net.run_command."""
        self.run = run
        self._record_file = record_file
        # what open() did, for status(); no commands run in status()
        self.state = {"firewalld": None, "zone": None, "opened": False, "error": None}

    @property
    def record_file(self) -> str:
        return self._record_file or RECORD_FILE

    def _cmd(self, *args: str) -> tuple[int, str]:
        return self.run("firewall-cmd", *args)

    def firewalld(self) -> str:
        """"running", "not running" or "not installed". Raises FirewallError when it can't
        tell (timeout, D-Bus error): then nothing may be taken as undone."""
        code, out = self._cmd("--state")
        if code == NOT_FOUND:
            return "not installed"
        if code == 0 and _last_line(out) == "running":
            return "running"
        if code == NOT_RUNNING:
            return "not running"
        raise FirewallError(f"firewall-cmd --state: {out.strip()} (code {code})")

    def zone_of(self, ifname: str) -> str | None:
        """The zone the interface is bound to, None if none. Raises FirewallError if unknown."""
        code, out = self._cmd(f"--get-zone-of-interface={ifname}")
        line = _last_line(out)
        if code == 0 and _ZONE_NAME.match(line):
            return line
        if line == "no zone":  # firewall-cmd exits 2 for this
            return None
        raise FirewallError(f"firewall-cmd --get-zone-of-interface={ifname}: {out.strip()} "
                            f"(code {code})")

    def open(self, ifname: str) -> dict:
        """Put `ifname` in the trusted zone. Never raises: a failure is logged and kept in
        the state, and the link goes on without it."""
        self.state = {"firewalld": None, "zone": None, "opened": False, "error": None}
        try:
            self.state["firewalld"] = self.firewalld()
            if self.state["firewalld"] != "running":
                log.info("firewalld %s: nothing to open for %s", self.state["firewalld"], ifname)
                return self.state
            old = self._read_record()
            if old and old["ifname"] != ifname:
                self._undo(old)  # one record: an older one for another interface goes first
                old = None
            previous = self.zone_of(ifname)
            if previous == ZONE and old:
                previous = old.get("previous")  # left by an earlier run: keep its original zone
            if previous == ZONE:
                log.info("firewall: %s is already in the %s zone", ifname, ZONE)
                self.state["zone"] = ZONE
                return self.state
            self._write_record({"ifname": ifname, "previous": previous})
            self._check(f"--zone={ZONE}", f"--change-interface={ifname}")
        except (FirewallError, OSError) as e:
            log.warning("couldn't open %s in the firewall; the Mac's DHCP requests may be "
                        "rejected: %s", ifname, e)
            self.state["error"] = str(e)
            return self.state
        self.state.update(zone=ZONE, opened=True)
        log.info("firewall: %s moved to the %s zone (was %s); undone when the link stops",
                 ifname, ZONE, previous or "no zone")
        return self.state

    def recheck(self, ifname: str) -> bool:
        """After open(): is `ifname` still trusted? `firewall-cmd --reload` drops runtime
        bindings. If it was lost, open it again. True if it had to."""
        if not self.state.get("opened"):
            return False
        try:
            if self.zone_of(ifname) == ZONE:
                return False
        except FirewallError as e:
            log.warning("firewall: couldn't check the zone of %s: %s", ifname, e)
            return False
        log.warning("firewall: %s left the %s zone (firewall reloaded?); opening it again",
                    ifname, ZONE)
        self.open(ifname)
        self.state["reopened"] = True
        return True

    def close(self):
        """Undo open(), from RECORD_FILE (also after a crash). Safe when open() never ran.
        If it can't tell what firewalld has, the record stays for the next clean-up."""
        record = self._read_record()
        self.state = {**self.state, "zone": None, "opened": False}
        if not record:
            return
        try:
            self._undo(record)
        except FirewallError as e:
            log.warning("couldn't undo the firewall change for %s (kept for the next "
                        "clean-up): %s", record["ifname"], e)
            self.state["error"] = str(e)

    def _undo(self, record: dict):
        """Raises FirewallError, keeping the record, if the undo can't be done or checked."""
        ifname, previous = record["ifname"], record.get("previous")
        if self.firewalld() == "running":
            current = self.zone_of(ifname)
            if current != ZONE:
                log.info("firewall: %s is in %s now, not %s; leaving it", ifname, current, ZONE)
            elif previous:
                self._check(f"--zone={previous}", f"--change-interface={ifname}")
                log.info("firewall: %s back in the %s zone", ifname, previous)
            else:
                self._check(f"--zone={ZONE}", f"--remove-interface={ifname}")
                log.info("firewall: %s removed from the %s zone", ifname, ZONE)
        # firewalld stopped or gone: its runtime settings went with it
        self._remove_record()

    def _check(self, *args: str):
        code, out = self._cmd(*args)
        if code:
            raise FirewallError(f"firewall-cmd {' '.join(args)}: {out.strip()} (code {code})")

    def _read_record(self) -> dict | None:
        try:
            with open(self.record_file) as f:
                record = json.load(f)
            return record if isinstance(record, dict) and record.get("ifname") else None
        except (OSError, ValueError):
            return None

    def _write_record(self, record: dict):
        os.makedirs(os.path.dirname(self.record_file), exist_ok=True)
        tmp = f"{self.record_file}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(record, f)
        os.replace(tmp, self.record_file)

    def _remove_record(self):
        try:
            os.remove(self.record_file)
        except OSError:
            pass

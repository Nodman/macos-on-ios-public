import os
import re

from sdcd import gadget as g

MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")


def test_deterministic_and_distinct():
    host, dev = g.ncm_macs("FVAA12345678")
    assert (host, dev) == g.ncm_macs("FVAA12345678")
    assert host != dev
    assert MAC_RE.match(host) and MAC_RE.match(dev)
    assert g.ncm_macs("FVAA12345679") != (host, dev)


def test_locally_administered_unicast():
    for serial in ("", "x", "FVAA12345678", "0" * 64):
        for mac in g.ncm_macs(serial):
            first = int(mac[:2], 16)
            assert first & 0x02, mac  # locally administered
            assert not first & 0x01, mac  # unicast


def test_known_value():
    """Pinned so a refactor can't silently give every Deck new MACs (the Mac would see a new
    network service each time)."""
    assert g.derive_mac("FVAA12345678", "host") == g.derive_mac("FVAA12345678", "host")
    import hashlib
    digest = hashlib.sha256(b"deckwire:ncm:host:FVAA12345678").digest()
    expected = bytearray(digest[:6])
    expected[0] = (expected[0] | 2) & 0xFE
    assert g.derive_mac("FVAA12345678", "host") == ":".join(f"{b:02x}" for b in expected)


def test_deck_serial_sources(tmp_path):
    dmi = tmp_path / "class/dmi/id"
    os.makedirs(dmi)
    assert g.deck_serial(str(tmp_path), fallback="USBSERIAL") == "USBSERIAL"
    (dmi / "product_uuid").write_text("1234-abcd\n")
    assert g.deck_serial(str(tmp_path)) == "1234-abcd"
    (dmi / "product_serial").write_text("FVAA12345678\n")
    assert g.deck_serial(str(tmp_path)) == "FVAA12345678"
    (dmi / "product_serial").write_text("To be filled by O.E.M.\n")
    assert g.deck_serial(str(tmp_path)) == "1234-abcd"

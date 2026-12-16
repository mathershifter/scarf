from ipaddress import IPv4Address
from pathlib import Path

import pytest

import scarf.scanner as scanner_module
from scarf.scanner import ProbeResult, Scanner


@pytest.mark.parametrize(
    ("allow_ip_reuse", "verify_identity"),
    [(False, True), (True, False)],
)
def test_scanner_wires_ip_reuse_to_device_identity_verification(
    monkeypatch, allow_ip_reuse, verify_identity
):
    known_hosts = Path("/tmp/scarf-known-hosts")
    received = {}

    def fake_device(target, **kwargs):
        received["target"] = target
        received.update(kwargs)
        return received

    monkeypatch.setattr(scanner_module, "Device", fake_device)
    scanner = Scanner(
        ["192.0.2.10"],
        auth=("admin", "secret"),
        known_hosts=known_hosts,
        allow_ip_reuse=allow_ip_reuse,
    )

    device = scanner._device_for(
        ProbeResult(
            endpoint=IPv4Address("192.0.2.10"),
            reachable=True,
            fingerprint="SHA256:observed",
        )
    )

    assert device["target"] == "192.0.2.10"
    assert device["identity"] == "SHA256:observed"
    assert device["known_hosts"] == known_hosts
    assert device["verify_identity"] is verify_identity

from types import SimpleNamespace

import pytest

from pcbridge.tools import adb_transport


def fake_runner_factory(stdout=b"", stderr=b"", returncode=0):
    calls = []

    def runner(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)

    return runner, calls


@pytest.mark.parametrize("host,port", [
    ("100.64.0.12", 37421),
    ("192.168.1.40", 38881),
    ("10.0.0.4", 41417),
    ("172.20.1.2", 41418),
    ("fd7a:115c:a1e0::1234", 40231),
])
def test_validate_endpoint_accepts_private_lan_and_tailnet_addresses(host, port):
    assert adb_transport.validate_endpoint(host, port).endswith(f":{port}")


@pytest.mark.parametrize("host,port", [
    ("8.8.8.8", 38123),
    ("127.0.0.1", 38123),
    ("169.254.1.4", 38123),
    ("192.168.1.3", 5555),
    ("example.com", 38123),
    ("https://100.64.0.1", 38123),
    ("100.64.0.1/path", 38123),
    ("100.64.0.1", 0),
    ("100.64.0.1", 65536),
])
def test_validate_endpoint_rejects_public_or_unsafe_targets(host, port):
    with pytest.raises(adb_transport.WirelessAdbError):
        adb_transport.validate_endpoint(host, port)


def test_pair_sends_code_via_stdin_not_process_arguments():
    runner, calls = fake_runner_factory(stdout=b"Successfully paired to 100.64.0.12:37421")
    result = adb_transport.pair(
        "100.64.0.12", 37421, "123456", runner=runner, executable="adb-test"
    )
    args, kwargs = calls[0]
    assert args == ["adb-test", "pair", "100.64.0.12:37421"]
    assert kwargs["input"] == b"123456\n"
    assert "123456" not in " ".join(args)
    assert "123456" not in result
    assert kwargs["timeout"] == 25


def test_pair_rejects_bad_pairing_code_before_running_adb():
    runner, calls = fake_runner_factory(stdout=b"Successfully paired")
    with pytest.raises(adb_transport.WirelessAdbError, match="six digits"):
        adb_transport.pair("100.64.0.12", 37421, "12-34", runner=runner, executable="adb-test")
    assert calls == []


def test_pair_requires_adb_to_confirm_success():
    runner, _ = fake_runner_factory(stdout=b"Pairing failed: bad code")
    with pytest.raises(adb_transport.WirelessAdbError, match="Pairing failed"):
        adb_transport.pair("100.64.0.12", 37421, "123456", runner=runner, executable="adb-test")


def test_connect_uses_only_the_validated_private_endpoint():
    runner, calls = fake_runner_factory(stdout=b"connected to 100.64.0.12:40231")
    assert "connected to" in adb_transport.connect(
        "100.64.0.12", 40231, runner=runner, executable="adb-test"
    )
    assert calls[0][0] == ["adb-test", "connect", "100.64.0.12:40231"]


def test_connect_rejects_legacy_or_unconfirmed_endpoint():
    runner, _ = fake_runner_factory(stdout=b"failed to connect")
    with pytest.raises(adb_transport.WirelessAdbError, match="failed to connect"):
        adb_transport.connect("100.64.0.12", 40231, runner=runner, executable="adb-test")


def test_disconnect_targets_only_the_requested_private_endpoint():
    runner, calls = fake_runner_factory(stdout=b"disconnected 100.64.0.12:40231")
    adb_transport.disconnect("100.64.0.12", 40231, runner=runner, executable="adb-test")
    assert calls[0][0] == ["adb-test", "disconnect", "100.64.0.12:40231"]


def test_parse_devices_and_choose_exactly_one_authorized_device():
    output = """List of devices attached
usb-serial\tdevice product:phone
100.64.0.12:40231\tdevice product:tailnet
bad\toffline
"""
    devices = adb_transport.parse_devices(output)
    assert [row["serial"] for row in devices] == ["usb-serial", "100.64.0.12:40231", "bad"]
    with pytest.raises(adb_transport.WirelessAdbError, match="More than one"):
        adb_transport.resolve_device_serial("", output)
    assert adb_transport.resolve_device_serial("usb-serial", output) == "usb-serial"


def test_device_selection_requires_an_authorized_exact_serial():
    with pytest.raises(adb_transport.WirelessAdbError, match="No USB or private"):
        adb_transport.resolve_device_serial("", "List of devices attached\n")
    with pytest.raises(adb_transport.WirelessAdbError, match="not currently connected"):
        adb_transport.resolve_device_serial("somebody-elses-phone", "List of devices attached\nphone\tdevice\n")


@pytest.mark.parametrize("serial", [
    "USB-DEVICE-SERIAL",
    "emulator-5554",
    "100.64.0.12:40231",
    "192.168.1.40:37421",
    "[fd7a:115c:a1e0::1234]:40231",
])
def test_validate_device_serial_accepts_local_and_private_transports(serial):
    assert adb_transport.validate_device_serial(serial) == serial


@pytest.mark.parametrize("serial", [
    "8.8.8.8:40231",
    "203.0.113.5:40231",
    "100.64.0.12:5555",
    "example.com:40231",
    "localhost:5555",
    "[2001:4860:4860::8888]:40231",
    "fd7a:115c:a1e0::1234:40231",
])
def test_validate_device_serial_rejects_public_or_malformed_network_transports(serial):
    with pytest.raises(adb_transport.WirelessAdbError):
        adb_transport.validate_device_serial(serial)


def test_automatic_device_selection_ignores_public_network_transports():
    output = "List of devices attached\n8.8.8.8:40231\tdevice\nUSB-DEVICE-SERIAL\tdevice\n"
    assert adb_transport.resolve_device_serial("", output) == "USB-DEVICE-SERIAL"


def test_explicit_public_network_device_selection_is_refused():
    output = "List of devices attached\n8.8.8.8:40231\tdevice\n"
    with pytest.raises(adb_transport.WirelessAdbError, match="private"):
        adb_transport.resolve_device_serial("8.8.8.8:40231", output)

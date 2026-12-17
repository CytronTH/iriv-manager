"""Unit tests for Quectel, SIMCom, and Generic AT command response parsers."""

from __future__ import annotations

from app.modules.cellular.drivers.base import BaseModemDriver, csq_to_rssi_dbm
from app.modules.cellular.drivers.quectel import QuectelDriver
from app.modules.cellular.drivers.simcom import SimcomDriver
from app.modules.cellular.serial_transport import ATResponse


def test_quectel_qeng_lte_parser() -> None:
    resp = ATResponse(
        command='AT+QENG="servingcell"',
        lines=['+QENG: "servingcell","NOCONN","LTE","FDD",520,03,1A2B3C4,125,1850,3,5,5,1234,-86,-10,-69,16,45'],
        raw="",
        ok=True,
    )
    parsed = QuectelDriver.parse_qeng_servingcell(resp)
    assert parsed is not None
    assert parsed["rat"] == "4G LTE"
    assert parsed["band"] == "B3 (FDD)"
    assert parsed["rsrp"] == -86
    assert parsed["rsrq"] == -10
    assert parsed["rssi_dbm"] == -69
    assert parsed["sinr"] == 16
    assert parsed["pci"] == 125
    assert parsed["earfcn"] == 1850


def test_quectel_usbnet_parser() -> None:
    resp = ATResponse(
        command='AT+QCFG="usbnet"',
        lines=['+QCFG: "usbnet",1'],
        raw="",
        ok=True,
    )
    assert QuectelDriver.parse_usbnet(resp) == "ECM"


def test_simcom_cpsi_lte_parser() -> None:
    resp = ATResponse(
        command="AT+CPSI?",
        lines=["+CPSI: LTE,Online,520-03,0x1234,123456,125,EUTRAN-BAND3,1850,5,5,-11,-89,-62,15"],
        raw="",
        ok=True,
    )
    parsed = SimcomDriver.parse_cpsi(resp)
    assert parsed is not None
    assert parsed["rat"] == "4G LTE"
    assert parsed["band"] == "B3"
    assert parsed["rsrp"] == -89
    assert parsed["rsrq"] == -11
    assert parsed["sinr"] == 15


def test_generic_csq_and_cops_parsers() -> None:
    csq, ber = BaseModemDriver.parse_csq(ATResponse("AT+CSQ", ["+CSQ: 22,99"], "", True))
    assert csq == 22
    assert ber == 99
    assert csq_to_rssi_dbm(csq) == -69
    assert csq_to_rssi_dbm(99) is None

    op, rat = BaseModemDriver.parse_cops(ATResponse("AT+COPS?", ['+COPS: 0,0,"AIS 4G LTE",7'], "", True))
    assert op == "AIS 4G LTE"
    assert rat == "LTE"


def test_parse_cpin_error_codes() -> None:
    assert BaseModemDriver.parse_cpin(ATResponse("AT+CPIN?", [], "", False, "+CME ERROR: SIM not inserted")) == "NOT INSERTED"
    assert BaseModemDriver.parse_cpin(ATResponse("AT+CPIN?", [], "", False, "+CME ERROR: 10")) == "NOT INSERTED"
    assert BaseModemDriver.parse_cpin(ATResponse("AT+CPIN?", [], "", False, "+CME ERROR: 100")) == "UNKNOWN"
    assert BaseModemDriver.parse_cpin(ATResponse("AT+CPIN?", [], "", False, "+CME ERROR: 11")) == "SIM PIN"
    assert BaseModemDriver.parse_cpin(ATResponse("AT+CPIN?", [], "", False, "+CME ERROR: 12")) == "SIM PUK"
    assert BaseModemDriver.parse_cpin(ATResponse("AT+CPIN?", ["+CPIN: READY"], "", True)) == "READY"


def test_serial_auto_candidates_skips_non_modem_bridges_and_ttyacm(monkeypatch) -> None:
    """Verify /dev/ttyACM0, /dev/ttyACM1, and FTDI/CH340 /dev/ttyUSB2 are NEVER auto-probed as cellular modems."""
    from types import SimpleNamespace
    import app.modules.cellular.serial_transport as st_mod

    fake_ports = [
        SimpleNamespace(device="/dev/ttyACM0", description="USB Dual_Serial RS485", manufacturer="QinHeng", vid=0x1A86, pid=0x55D2, interface="RS485"),
        SimpleNamespace(device="/dev/ttyACM1", description="USB Dual_Serial RS232", manufacturer="QinHeng", vid=0x1A86, pid=0x55D2, interface="RS232"),
        SimpleNamespace(device="/dev/ttyUSB2", description="FT232R USB UART (RS485)", manufacturer="FTDI", vid=0x0403, pid=0x6001, interface=""),
    ]
    monkeypatch.setattr(st_mod, "list_ports", SimpleNamespace(comports=lambda: fake_ports))
    # Even if /dev/ttyUSB2 and /dev/ttyUSB3 exist on the filesystem, blind fallback must NOT probe them
    monkeypatch.setattr(st_mod.os.path, "exists", lambda p: p in ("/dev/ttyUSB2", "/dev/ttyUSB3", "/dev/ttyACM0", "/dev/ttyACM1"))

    scanned = st_mod.scan_serial_ports()
    by_dev = {p["device"]: p for p in scanned}
    assert by_dev["/dev/ttyACM0"]["port_kind"] == "onboard_serial"
    assert by_dev["/dev/ttyACM1"]["port_kind"] == "onboard_serial"
    assert by_dev["/dev/ttyUSB2"]["port_kind"] == "usb_serial"
    assert by_dev["/dev/ttyUSB2"]["is_non_modem_bridge"] == 1

    transport = st_mod.SerialATTransport(port="auto")
    assert transport._select_auto_candidates() == []

    # When a real Quectel modem is attached, it is tagged cellular_modem and selected cleanly
    fake_ports_with_modem = [
        *fake_ports,
        SimpleNamespace(device="/dev/ttyUSB3", description="Quectel EC25 AT", manufacturer="Quectel", vid=0x2C7C, pid=0x0125, interface="AT"),
    ]
    monkeypatch.setattr(st_mod, "list_ports", SimpleNamespace(comports=lambda: fake_ports_with_modem))
    scanned2 = st_mod.scan_serial_ports()
    by_dev2 = {p["device"]: p for p in scanned2}
    assert by_dev2["/dev/ttyUSB3"]["port_kind"] == "cellular_modem"
    assert transport._select_auto_candidates() == ["/dev/ttyUSB3"]

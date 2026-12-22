import pytest

from benchkit import regmap
from benchkit.codec import crc16_modbus
from bus_monitor.decoders import build_can, build_stream, custom, nmea, obd
from bus_monitor.decoders.base import LineDecoder, RawDecoder
from bus_monitor.decoders.j1939 import FMI, J1939Decoder, split_id
from bus_monitor.decoders.serial_misc import Sdi12Decoder, decode_dmx, sdi12_crc_chars


def rtu(*body: int) -> bytes:
    b = bytes(body)
    return b + crc16_modbus(b).to_bytes(2, "little")


def can(can_id, data, ext=True):
    return {"id": can_id, "ext": ext, "data": bytes.fromhex(data) if isinstance(data, str) else data}


# Raw and lines -----------------------------------------------------------------

def test_raw_cuts_at_idle_and_at_chunk():
    d = RawDecoder(chunk=4)
    assert [i["bytes"] for i in d.feed(b"\x01\x02\x03\x04\x05")] == ["01 02 03 04"]
    assert d.idle()[0]["bytes"] == "05"
    assert d.idle() == []


def test_lines_split_on_cr_and_lf_and_flag_binary():
    d = LineDecoder()
    items = d.feed(b"hello\r\nwor") + d.feed(b"ld\n\xff\xfe\n")
    assert [i["fields"]["text"] for i in items[:2]] == ["hello", "world"]
    assert items[2]["faults"] == ["bytes that are not text"]


# NMEA ---------------------------------------------------------------------------

GGA = "$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47"
RMC = "$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A"
VTG = "$GPVTG,054.7,T,034.4,M,005.5,N,010.2,K*48"
GSV = "$GPGSV,2,1,08,01,40,083,46,02,17,308,41,12,07,344,39,14,22,228,45*75"
GLL = "$GPGLL,4916.45,N,12311.12,W,225444,A,*1D"


@pytest.mark.parametrize("line", [GGA, RMC, VTG, GSV, GLL])
def test_nmea_examples_have_good_checksums(line):
    r = nmea.parse(line)
    assert r["ok"] and not r["faults"], r


def test_nmea_gga_fields():
    f = nmea.parse(GGA)["fields"]
    assert f["lat"] == pytest.approx(48.1173) and f["lon"] == pytest.approx(11.516667)
    assert f["satellites"] == 8 and f["altitude_m"] == 545.4 and f["fix"] == "GPS fix"


def test_nmea_rmc_vtg_gsv_gll_fields():
    r = nmea.parse(RMC)["fields"]
    assert r["speed_kn"] == 22.4 and r["magvar_deg"] == -3.1 and r["status"] == "Valid"
    assert nmea.parse(VTG)["fields"]["speed_kmh"] == 10.2
    g = nmea.parse(GSV)["fields"]
    assert g["in_view"] == 8 and len(g["satellites"]) == 4 and g["satellites"][3] == \
        {"prn": 14, "elevation": 22, "azimuth": 228, "snr": 45}
    gll = nmea.parse(GLL)["fields"]
    assert gll["lat"] == pytest.approx(49.274167) and gll["lon"] == pytest.approx(-123.185333)


def test_nmea_bad_checksum_is_a_fault():
    r = nmea.parse(GGA[:-2] + "48")
    assert not r["ok"] and "checksum" in r["faults"][0]


def test_nmea_no_fix_is_a_fault():
    line = "GPGGA,123519,,,,,0,00,,,M,,M,,"
    r = nmea.parse(f"${line}*{nmea.checksum(line):02X}")
    assert r["ok"] and r["faults"] == ["GPS reports no position fix"]


def test_nmea_stream_decoder():
    d = build_stream("nmea")
    items = d.feed((GGA + "\r\n" + RMC[:20]).encode()) + d.feed((RMC[20:] + "\r\n").encode())
    assert [i["fields"]["sentence"] for i in items] == ["GGA", "RMC"]


# Modbus RTU sniff ----------------------------------------------------------------

MAP = regmap.parse("""
format = "ddt-register-map/1"
id = "test-meter"
[registers.voltage]
address = 0
table = "input"
scale = 0.1
unit = "V"
alarm_above = 250
[registers.status]
address = 1
table = "input"
fault_bits = { 2 = "Over temperature" }
""")


def test_rtu_sniff_names_registers_by_map():
    d = build_stream("modbus-rtu", {"test-meter": MAP}, {1: "test-meter"})
    req = rtu(1, 4, 0, 0, 0, 2)
    resp = rtu(1, 4, 4, 0x09, 0x0A, 0x00, 0x04)  # 2314 -> 231.4 V, status bit 2
    items = d.feed(req + resp[:3]) + d.feed(resp[3:])
    assert items[0]["fields"]["role"] == "request"
    assert items[1]["fields"]["voltage"] == 231.4 and items[1]["units"]["voltage"] == "V"
    assert items[1]["faults"] == ["status: Over temperature"]


def test_rtu_sniff_alarm_and_exception():
    d = build_stream("modbus-rtu", {"test-meter": MAP}, {1: "test-meter"})
    items = d.feed(rtu(1, 4, 0, 0, 0, 1) + rtu(1, 4, 2, 0x0A, 0x28))  # 260.0 V
    assert items[1]["faults"] == ["voltage above 250 V"]
    exc = d.feed(rtu(1, 0x83, 2))[0]
    assert "Illegal data address" in exc["faults"][0]


def test_rtu_sniff_groups_noise():
    d = build_stream("modbus-rtu")
    items = d.feed(b"\x55\xaa\x13\x37\x00") + d.idle()
    assert len(items) == 1 and not items[0]["ok"] and "CRC" in items[0]["faults"][0]


def test_rtu_sniff_without_map_names_by_address():
    d = build_stream("modbus-rtu")
    items = d.feed(rtu(7, 3, 0, 100, 0, 1) + rtu(7, 3, 2, 0, 42))
    assert items[1]["fields"]["holding_100"] == 42


# Modbus TCP ----------------------------------------------------------------------

def test_mbap_request_reply_and_exception():
    d = build_stream("mbap", {"test-meter": MAP}, {1: "test-meter"})
    req = bytes.fromhex("0001 0000 0006 01 04 0000 0001")
    resp = bytes.fromhex("0001 0000 0005 01 04 02 0909")
    exc = bytes.fromhex("0002 0000 0003 01 83 02")
    items = d.feed(req + resp + exc)
    assert items[0]["fields"]["role"] == "request" and items[0]["fields"]["transaction"] == 1
    assert items[1]["fields"]["voltage"] == 231.3
    assert "Illegal data address" in items[2]["faults"][0]


def test_mbap_resyncs_on_garbage():
    d = build_stream("mbap")
    items = d.feed(b"\xff\xff\xff" + bytes.fromhex("0001 0000 0006 01 03 0000 0001"))
    assert not items[0]["ok"] and items[0]["bytes"] == "ff ff ff"
    assert items[1]["fields"]["function"] == 3


# J1939 ---------------------------------------------------------------------------

def test_j1939_id_split():
    assert split_id(0x18FECA00) == {"priority": 6, "pgn": 65226, "sa": 0, "da": 255, "pf": 0xFE, "ps": 0xCA}
    p = split_id(0x18EA0017)  # request (PDU1) from 0x17 to 0x00
    assert p["pgn"] == 59904 and p["da"] == 0 and p["sa"] == 0x17


def test_j1939_eec1_and_et1():
    d = J1939Decoder()
    eec1 = d.feed_can(can(0x0CF00400, "F07D7D401F00F07D"))[0]
    assert eec1["fields"]["engine_speed"] == 1000.0 and eec1["fields"]["actual_torque"] == 0
    assert eec1["fields"]["pgn_name"].startswith("EEC1")
    et1 = d.feed_can(can(0x18FEEE00, "5AFFFFFFFFFFFFFF"))[0]
    assert et1["fields"]["coolant_temp"] == 50 and "fuel_temp" not in et1["fields"]


def test_j1939_sensor_error_indicator_is_a_fault():
    item = J1939Decoder().feed_can(can(0x18FEEE00, "FEFFFFFFFFFFFFFF"))[0]
    assert item["faults"] == ["coolant temp: the sender reports a sensor error"]


def test_j1939_dm1_single_frame():
    item = J1939Decoder().feed_can(can(0x18FECA00, "04FF6E000301FFFF"))[0]
    f = item["fields"]
    assert f["lamp_amber_warning"] == "on" and f["lamp_mil"] == "off"
    assert f["codes"] == [{"spn": 110, "fmi": 3, "oc": 1, "spn_name": "Engine coolant temperature",
                           "fmi_text": FMI[3]}]
    assert any("SPN 110" in x and "shorted to high" in x for x in item["faults"])


def test_j1939_dm1_no_codes_is_quiet():
    item = J1939Decoder().feed_can(can(0x18FECA00, "0000000000000000"))[0]
    assert item["faults"] == [] and item["fields"]["codes"] == []


def test_j1939_dm1_over_bam():
    d = J1939Decoder()
    # Two codes: 14 bytes, BAM in 2 packets. SPN 100 FMI 1 OC 2; SPN 0x7FFF0 (high bits) FMI 4 OC 1
    payload = bytes.fromhex("40FF" "64000102" "F0FFE401")
    cm = bytes([32, len(payload), 0, 2, 0xFF, 0xCA, 0xFE, 0x00])
    assert d.feed_can(can(0x1CECFF00, cm))[0]["fields"]["pgn"] == 60416
    assert d.feed_can(can(0x1CEBFF00, bytes([1]) + payload[:7])) == []
    item = d.feed_can(can(0x1CEBFF00, bytes([2]) + payload[7:] + b"\xff\xff"))[0]
    codes = item["fields"]["codes"]
    assert item["fields"]["transport"] and item["fields"]["lamp_mil"] == "on"
    assert codes[0]["spn"] == 100 and codes[0]["fmi"] == 1 and codes[0]["oc"] == 2
    assert codes[1]["spn"] == 0x7FFF0 and codes[1]["fmi"] == 4


def test_all_32_fmi_texts():
    assert sorted(FMI) == list(range(32)) and all(FMI.values())


# OBD-II --------------------------------------------------------------------------

def test_obd_mode01_pids():
    d = build_can("obd2")
    rpm = d.feed_can(can(0x7E8, "04410C1AF8000000", ext=False))[0]
    assert rpm["fields"]["engine_speed"] == 1726.0 and rpm["fields"]["module"] == "0"
    assert d.feed_can(can(0x7E8, "03410D3C00000000", ext=False))[0]["fields"]["vehicle_speed"] == 60
    assert d.feed_can(can(0x7E8, "03410582", ext=False))[0]["fields"]["coolant_temp"] == 90
    assert d.feed_can(can(0x7E9, "03411180", ext=False))[0]["fields"]["throttle"] == 50.2
    assert d.feed_can(can(0x7E8, "03412FFF", ext=False))[0]["fields"]["fuel_level"] == 100.0
    assert d.feed_can(can(0x7E8, "0441423A98", ext=False))[0]["fields"]["module_voltage"] == 15.0


def test_obd_request_and_mil():
    d = build_can("obd2")
    req = d.feed_can(can(0x7DF, "02010C0000000000", ext=False))[0]
    assert req["fields"]["pids"] == ["0C"] and req["faults"] == []
    mil = d.feed_can(can(0x7E8, "064101830007E500", ext=False))[0]
    assert mil["fields"]["mil"] == "on" and mil["fields"]["dtc_count"] == 3 and mil["faults"]


def test_obd_dtcs_single_and_multi_frame():
    d = build_can("obd2")
    item = d.feed_can(can(0x7E8, "0643020133821700", ext=False))[0]
    assert item["fields"]["codes"] == ["P0133", "B0217"]
    assert item["faults"] == ["Trouble code P0133 (stored)", "Trouble code B0217 (stored)"]
    # Four codes need 10 bytes: first frame and one consecutive frame.
    assert d.feed_can(can(0x7E8, "100A430401004101", ext=False)) == []
    item = d.feed_can(can(0x7E8, "21C1E2FFFF000000", ext=False))[0]
    assert item["fields"]["codes"] == ["P0100", "C0101", "U01E2", "U3FFF"]


def test_obd_dtc_letters():
    assert [obd.dtc(a, b) for a, b in ((0x01, 0x33), (0x41, 0x23), (0x81, 0x00), (0xC1, 0x00))] == \
        ["P0133", "C0123", "B0100", "U0100"]


def test_obd_negative_reply_is_a_fault_but_pending_is_not():
    d = build_can("obd2")
    assert "Service not supported" in d.feed_can(can(0x7E8, "037F0911", ext=False))[0]["faults"][0]
    assert d.feed_can(can(0x7E8, "037F0378", ext=False))[0]["faults"] == []


def test_obd_request_frame():
    assert obd.request_frame(1, 0x0C) == (0x7DF, bytes.fromhex("02010C0000000000"))
    assert obd.request_frame(3, None, ext=True) == (0x18DB33F1, bytes.fromhex("0103000000000000"))
    with pytest.raises(ValueError):
        obd.request_frame(4, None)  # clearing codes is not offered


# CANopen -------------------------------------------------------------------------

def test_canopen_nmt_heartbeat_emcy_sdo():
    d = build_can("canopen")
    assert d.feed_can(can(0x000, "0105", ext=False))[0]["summary"] == "NMT Start node 5"
    hb = d.feed_can(can(0x705, "05", ext=False))[0]
    assert hb["fields"]["state"] == "Operational"
    emcy = d.feed_can(can(0x085, "1043080000000000", ext=False))[0]
    assert emcy["fields"]["error_text"] == "Temperature" and emcy["fields"]["error_code"] == "4310"
    assert "Node 5 EMCY 4310" in emcy["faults"][0] and "temperature" in emcy["faults"][0]
    cleared = d.feed_can(can(0x085, "0000000000000000", ext=False))[0]
    assert cleared["faults"] == []
    read = d.feed_can(can(0x605, "4018100100000000", ext=False))[0]
    assert read["fields"]["index"] == "1018" and "SDO read" in read["summary"]
    reply = d.feed_can(can(0x585, "4318100178563412", ext=False))[0]
    assert reply["fields"]["value"] == 0x12345678
    abort = d.feed_can(can(0x585, "8000200000000206", ext=False))[0]
    assert "Object does not exist" in abort["faults"][0]


def test_canopen_sync_and_pdo():
    d = build_can("canopen")
    assert d.feed_can(can(0x080, "", ext=False))[0]["fields"]["function"] == "SYNC"
    pdo = d.feed_can(can(0x18A, "0102", ext=False))[0]
    assert pdo["fields"]["function"] == "TPDO1" and pdo["fields"]["node"] == 10


# SDI-12 --------------------------------------------------------------------------

def test_sdi12_measurement_and_data():
    d = Sdi12Decoder()
    items = d.feed(b"0M!00013\r\n0D0!0+1.23-4.5+100\r\n")
    assert items[0]["fields"]["name"] == "Start measurement"
    assert items[1]["fields"] == {"role": "reply", "address": "0", "seconds": 1, "values": 3}
    assert items[3]["fields"]["values"] == [1.23, -4.5, 100.0]


def test_sdi12_identify():
    d = Sdi12Decoder()
    items = d.feed(b"1I!113EXAMPLE SENSOR100SN42\r\n")
    assert items[1]["fields"]["vendor"] == "EXAMPLE" and items[1]["fields"]["serial"] == "SN42"


def test_sdi12_crc_checked_after_mc():
    d = Sdi12Decoder()
    good = "0+3.14" + sdi12_crc_chars(b"0+3.14")
    items = d.feed(f"0MC!00011\r\n0D0!{good}\r\n0D0!0+3.15{good[-3:]}\r\n".encode())
    assert items[3]["faults"] == [] and items[3]["fields"]["values"] == [3.14]
    assert "CRC" in items[5]["faults"][0]


# DMX ------------------------------------------------------------------------------

def test_dmx_frame():
    item = decode_dmx(bytes([0, 255, 0, 128]) + bytes(509))
    assert item["fields"]["slots"] == 512 and item["fields"]["channels"] == {"1": 255, "3": 128}
    assert decode_dmx(bytes(600))["faults"]


def test_dmx_rdm_checksum():
    body = bytes([0xCC, 0x01, 24]) + bytes(6) + bytes(6) + bytes([0, 1, 0, 0, 0, 0x10, 0x00, 0x60, 0])
    good = body + (sum(body) & 0xFFFF).to_bytes(2, "big")
    assert decode_dmx(good)["faults"] == []
    assert "RDM checksum" in decode_dmx(good[:-1] + b"\x00")["faults"][0]


def test_dmx_stream_cuts_at_idle():
    d = build_stream("dmx")
    assert d.feed(bytes([0, 10, 20])) == []
    assert d.idle()[0]["fields"]["channels"] == {"1": 10, "2": 20}


# Frame definitions ---------------------------------------------------------------

def builtin(fid):
    defs, problems = custom.load_all()
    assert problems == []
    return defs[fid]


def test_balboa_style_clear_to_send_is_good():
    d = custom.CustomDecoder(builtin("balboa-style-spa"))
    items = d.feed(bytes.fromhex("7E 05 10 BF 06 5C 7E 7E 05 10 BF 06"))
    assert len(items) == 1 and items[0]["ok"] and items[0]["fields"]["type"] == "Clear to send"
    assert items[0]["fields"]["channel"] == 0x10


def test_balboa_style_bad_crc_and_junk():
    d = custom.CustomDecoder(builtin("balboa-style-spa"))
    items = d.feed(bytes.fromhex("00 11 7E 05 10 BF 06 5D 7E"))
    assert "outside a frame" in items[0]["faults"][0]
    assert not items[1]["ok"] and items[1]["faults"][0] == "crc8: frame says 5D, bytes give 5C"


def test_balboa_style_status_message_fields():
    from benchkit.codec import crc8
    body = bytes([0x1D, 0xFF, 0xAF, 0x13, 0, 0, 0x64, 9, 30]) + bytes(19)
    frame = b"\x7e" + body + bytes([crc8(body, 0x07, 0x02, 0x02)]) + b"\x7e"
    assert len(frame) == 0x1D + 2
    item = custom.CustomDecoder(builtin("balboa-style-spa")).feed(frame)[0]
    assert item["ok"] and item["fields"]["message"] == "Status update"
    assert item["fields"]["water_temperature"] == 100 and item["fields"]["hour"] == 9


def test_sync_length_crc16_example_and_fault_table():
    body = bytes([2, 0x10, 2])
    frame = b"\xaa\x55" + body + crc16_modbus(body).to_bytes(2, "little")
    item = custom.CustomDecoder(builtin("sync-length-crc16")).feed(frame)[0]
    assert item["ok"] and item["faults"] == ["status: Error"]


def test_field_types_and_bits():
    defn = custom.parse("""
format = "bus-monitor-frame/1"
id = "types"
[framing]
length = 12
[[fields]]
name = "a"
offset = 0
type = "s16le"
[[fields]]
name = "b"
offset = 2
type = "u16be"
scale = 0.1
add = -40
unit = "C"
[[fields]]
name = "c"
offset = 4
type = "f32be"
[[fields]]
name = "d"
offset = 8
type = "bits"
bit = 4
width = 3
enum = { 5 = "Five" }
[[fields]]
name = "e"
offset = -3
type = "ascii"
length = 3
""")
    import struct
    frame = (-2).to_bytes(2, "little", signed=True) + (650).to_bytes(2, "big") + struct.pack(">f", 1.5) \
        + bytes([0b01010000]) + b"abc"
    f = custom.decode_frame(defn, frame)["fields"]
    assert f == {"a": -2, "b": 25.0, "c": 1.5, "d": "Five", "e": "abc"}


@pytest.mark.parametrize("text, error", [
    ('format = "x"\nid = "a1"', "format"),
    ('format = "bus-monitor-frame/1"\nid = "A B"', "id"),
    ('format = "bus-monitor-frame/1"\nid = "ab"\n[checksum]\ntype = "md5"', "checksum type"),
    ('format = "bus-monitor-frame/1"\nid = "ab"\n[[fields]]\nname = "x"\ntype = "u128"', "type"),
    ('format = "bus-monitor-frame/1"\nid = "ab"\n[framing]\nstart = "zz"', "start"),
    ('format = "bus-monitor-frame/1"\nid = "ab"\nrm = 1', "unknown"),
    ('format = "bus-monitor-frame/1"\nid = "ab"\n[[fields]]\nname = "x"\ntype = "bits"\nbit = 6\nwidth = 4', "bit"),
])
def test_frame_definition_checks(text, error):
    with pytest.raises(custom.FrameError, match=error):
        custom.parse(text)


def test_frame_definition_size_limit():
    with pytest.raises(custom.FrameError, match="larger"):
        custom.parse("#" * (custom.MAX_TEXT + 1))


# VE.Direct (through benchkit's parser) ------------------------------------------

vedirect = pytest.importorskip("benchkit.vedirect")


def test_vedirect_block_decoded_with_units():
    block = vedirect.make_block({"PID": "0xA053", "V": "12800", "I": "-1200", "CS": "3", "ERR": "0"})
    d = build_stream("vedirect")
    items = d.feed(b"\r\n" + block[2:])  # starts exactly at a block
    assert len(items) == 1 and items[0]["ok"]
    f = items[0]["fields"]
    assert f["voltage"] == 12.8 and items[0]["units"]["voltage"] == "V" and f["state"] == "Bulk"


def test_vedirect_error_code_and_bad_checksum_are_faults():
    d = build_stream("vedirect")
    good = vedirect.make_block({"V": "12800", "ERR": "2"})
    items = d.feed(good + good[:-1] + bytes([(good[-1] + 1) & 0xFF]))
    assert items[0]["faults"] == ["Error 2: Battery voltage too high"]
    assert not items[1]["ok"] and "checksum" in items[1]["faults"][0]

"""Sözleşme, çerçeve ayırma ve çözme testleri (Görev 1)."""
import random
import struct

import pytest

from ground_station import contract as c
from ground_station.telemetry.decode import FrameError, decode_frame
from ground_station.telemetry.frames import FrameBuffer
from ground_station.tools.telemetry_sim import frame, oukb_packet, payload_packet


# ---- belgedeki test vektörleri
def test_crc_known_vector():
    assert c.crc16_ccitt_false(b"123456789") == 0x29B1


def test_packet_sizes():
    assert struct.calcsize(c.PAYLOAD_FMT) == struct.calcsize(c.OUKB_FMT) == c.PACKET_SIZE == 37
    assert c.FRAME_SIZE == 45


def test_documented_byte_offsets():
    packet = oukb_packet(vspeed=-12.3, lat=38.1234567, batt=11.7)
    assert packet[9:11] == bytes.fromhex("85FF")
    assert packet[25:29] == bytes.fromhex("872DB916")
    assert packet[36] == 0x75


# ---- çözme
def test_decode_payload():
    data = decode_frame(frame(0x02, payload_packet(
        counter=7, ticks=123, status=0b00100011, lat=38.5, lon=-32.25, gps_alt=1500.2, sats=9, fix=2,
        baro=-10.5, batt=11.1, science=bytes(range(17))), rssi=-101, snr_db=-3.25))
    assert data["source"] == c.PAYLOAD and data["mode"] == c.UCUS
    assert (data["counter"], data["ticks"]) == (7, 123)
    assert (data["lat"], data["lon"], data["gps_alt_m"]) == (38.5, -32.25, 1500.2)
    assert (data["sats"], data["fix"], data["baro_alt_m"], data["batt_v"]) == (9, 2, -10.5, 11.1)
    assert (data["rssi_dbm"], data["snr_db"]) == (-101, -3.25)
    assert data["science_hex"] == bytes(range(17)).hex()


def test_decode_oukb():
    data = decode_frame(frame(0x01, oukb_packet(
        status=1, baro=3000.2, vspeed=-12.3, pressure=701.5, acc=(1.25, -2.5, 9), ang=(-90, 45.5, 179.99))))
    assert data["source"] == c.OUKB and data["mode"] == c.UCUS
    assert (data["baro_alt_m"], data["vspeed_ms"], data["pressure_hpa"]) == (3000.2, -12.3, 701.5)
    assert (data["acc_x_g"], data["acc_y_g"], data["acc_z_g"]) == (1.25, -2.5, 9)
    assert (data["ang_x_deg"], data["ang_y_deg"], data["ang_z_deg"]) == (-90, 45.5, 179.99)


@pytest.mark.parametrize("status,mode", [(0, c.RAMPA), (0b10, c.UCUS), (0b10010, c.INIS)])
def test_payload_mode(status, mode):
    assert decode_frame(frame(0x02, payload_packet(status=status)))["mode"] == mode


@pytest.mark.parametrize("bad", [dict(fix=0), dict(fix=3), dict(status=0), dict(lat=0, lon=0), dict(lat=95)])
def test_invalid_position_is_none(bad):
    data = decode_frame(frame(0x02, payload_packet(**bad)))
    assert not data["valid_fix"] and data["lat"] is data["lon"] is data["gps_alt_m"] is None


def test_2d_fix_has_no_altitude():
    data = decode_frame(frame(0x02, payload_packet(fix=1)))
    assert data["valid_fix"] and data["lat"] and data["gps_alt_m"] is None


def test_saturated_value_is_marked():
    data = decode_frame(frame(0x01, oukb_packet(vspeed=3276.7)))
    assert data["saturated"] == ["vspeed_ms"]


@pytest.mark.parametrize("raw,code", [
    (frame(0x07, payload_packet()), "UNKNOWN_CHANNEL"),
    (frame(0x02, payload_packet(source_id=0x55)), "BAD_SOURCE"),
    (frame(0x01, payload_packet()), "BAD_SOURCE"),          # görev yükü paketi Ö-UKB kanalında
])
def test_rejected_frames(raw, code):
    with pytest.raises(FrameError) as e:
        decode_frame(raw)
    assert e.value.code == code


# ---- çerçeve ayırma
GOOD = [frame(0x02, payload_packet(counter=i)) for i in range(5)]


def good(chunks):
    return [chunk.raw for chunk in chunks if chunk.ok]


def test_every_split_gives_same_frames():
    stream = b"".join(GOOD)
    rng = random.Random(1)
    for _ in range(100):
        buffer, out, i = FrameBuffer(), [], 0
        while i < len(stream):
            n = rng.randint(1, 60)
            out += buffer.feed(stream[i:i + n])
            i += n
        assert good(out) == GOOD and all(chunk.ok for chunk in out)


def broken(position, value):
    raw = bytearray(GOOD[0])
    raw[position] = value
    return bytes(raw)


@pytest.mark.parametrize("bad,reason", [
    (broken(20, GOOD[0][20] ^ 1), "CRC_ERROR"), (broken(2, 39), "BAD_LENGTH"),
    (GOOD[0][:25], "CRC_ERROR"), (b"garbage\xaa", "NO_SYNC"), (b"\xaa\x55" * 20, "BAD_LENGTH"),
])
def test_bad_data_does_not_lose_the_next_frame(bad, reason):
    out = FrameBuffer().feed(bad + GOOD[1] + GOOD[2])
    assert good(out) == GOOD[1:3]
    assert [chunk.reason for chunk in out if not chunk.ok] == [reason]
    assert b"".join(chunk.raw for chunk in out) == bad + GOOD[1] + GOOD[2]      # hiç bayt kaybolmaz


def test_sync_bytes_inside_packet():
    raw = frame(0x02, payload_packet(science=b"\xaa\x55\x28" * 5 + b"\xaa\x55"))
    assert good(FrameBuffer().feed(GOOD[0][:10] + raw + GOOD[1])) == [raw, GOOD[1]]


def test_partial_frame_reported_at_the_end():
    buffer = FrameBuffer()
    assert buffer.feed(GOOD[0][:30]) == []
    assert [chunk.reason for chunk in buffer.finish()] == ["PARTIAL_FRAME"]


def test_random_noise_is_bounded():
    buffer, rng = FrameBuffer(), random.Random(2)
    for _ in range(500):
        assert not good(buffer.feed(rng.randbytes(100)))
    assert len(buffer._buf) < c.FRAME_SIZE and len(buffer._junk) < 256

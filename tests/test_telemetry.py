"""Çalıştırma (depo kökünden): python -m pytest tests"""
import random
import re
from pathlib import Path

import pytest

from common.protocol import packet as proto
from ground_station.telemetry.decode import decode_frame
from ground_station.telemetry.frames import MAX_JUNK, FrameBuffer

EXAMPLES = Path(__file__).parents[1] / "common" / "protocol" / "examples.md"


def telem(seq, **kw):
    base = dict(state=4, lat=38.0262, lon=32.509, alt_m=450.0, acc_g=(0, 0, 1),
                gyro_dps=(0, 0, 0), rpy_deg=(-2.0, 1.5, 120.0), lidar_cm=450,
                lz=87, batt_mv=7900, flags=3)
    return proto.encode(proto.TYPE_TELEMETRY, seq, seq * 100, proto.telemetry(**{**base, **kw}))


def good(chunks):
    return [c.raw for c in chunks if c.ok]


def bad(chunks):
    return [c for c in chunks if not c.ok]


def test_protocol_examples():
    text = EXAMPLES.read_text(encoding="utf-8")
    blocks = re.findall(r"### (\d+)\..*?```\n([0-9A-F ]+)\n```", text, re.S)
    packets = {int(n): bytes.fromhex(h) for n, h in blocks}
    d = decode_frame(packets[3])
    assert (d["state"], d["altitude"], d["lidar_distance"], d["landing_score"]) == ("DESCENT", 450, 4.5, 87)
    assert d["latitude"] == pytest.approx(38.0262) and "frame" not in d   # kamera yok
    lost = decode_frame(packets[4])                 # GNSS_OK=0: eski konum kullanılmamalı
    assert "latitude" not in lost and "longitude" not in lost
    assert "lidar_distance" not in decode_frame(packets[1])  # 0xFFFF
    assert decode_frame(packets[5])["state"] == "ARMED"
    assert decode_frame(packets[6])["event"] == "APOGEE"
    assert decode_frame(packets[8])["ack"] == "OK"
    out = FrameBuffer().feed(b"".join(packets.values()))
    assert len(good(out)) == 9                      # 10. örneğin CRC'si bozuk
    # v0.3 alanları
    assert (d["landing_status"], d["landing_zone"], d["flatness"], d["slope"], d["obstacle"]) == (
        "SAFE", "E", 92, 4.2, "NO")
    assert d["imu_status"] == "OK" and d["roll"] == pytest.approx(-2.0)
    assert decode_frame(packets[2])["lidar_status"] == "OUT_OF_RANGE" and "lidar_distance" not in decode_frame(packets[2])
    assert decode_frame(packets[4])["imu_status"] == "OK"
    lz = decode_frame(packets[9])                   # 0x04 LANDING_ZONE
    assert lz["type"] == "LANDING_ZONE" and lz["landing_zone"] == "E" and lz["landing_status"] == "SAFE"
    assert lz["lz_latitude"] == pytest.approx(38.02621) and lz["lz_longitude"] == pytest.approx(32.50905)
    assert lz["landing_score"] == 87


def test_random_splits_give_same_frames():
    rng = random.Random(1)
    frames = [telem(i) for i in range(100)]
    stream = b"".join(frames)
    for _ in range(50):
        buf, out, i = FrameBuffer(), [], 0
        while i < len(stream):
            n = rng.randint(1, 80)
            out += buf.feed(stream[i:i + n])
            i += n
        assert good(out) == frames and not bad(out)


def test_every_single_bit_error_is_rejected():
    """Bozuk paket asla kabul edilmemeli, arkasından gelen sağlam paketler bulunmalı."""
    raw = telem(5)
    following = [telem(i) for i in range(6, 13)]
    for bit in range(len(raw) * 8):
        broken = bytearray(raw)
        broken[bit // 8] ^= 1 << (bit % 8)
        assert good(FrameBuffer().feed(bytes(broken) + b"".join(following))) == following, bit


def test_recovers_after_every_possible_truncation():
    """Paket herhangi bir yerinde kesilse bile sonraki sağlam paketler bulunmalı."""
    for cut in range(1, 50):
        out = FrameBuffer().feed(telem(1) + telem(2)[:cut] + telem(3) + telem(4) + telem(5))
        assert [decode_frame(r)["seq"] for r in good(out)] == [1, 3, 4, 5], cut
        assert len(bad(out)) == 1


def test_sync_and_end_bytes_inside_payload():
    raw = telem(0x55AA, lidar_cm=0x55AA, batt_mv=0x55AA)
    assert raw.count(proto.SYNC) >= 3
    assert good(FrameBuffer().feed(raw * 3)) == [raw] * 3


def test_corrupt_len_of_unknown_type_recovers():
    for length in (255, 65, 64, 10):                # sahte başlık: 64'e kadar beklenir
        fake = proto.SYNC + bytes([length, 0x7E])
        out = FrameBuffer().feed(fake + b"".join(telem(i) for i in range(10)))
        assert [decode_frame(r)["seq"] for r in good(out)] == list(range(10))


def test_noise_memory_is_bounded_and_no_byte_is_lost():
    rng = random.Random(2)
    stream = b"".join(rng.randbytes(rng.randint(0, 90)) + telem(i) for i in range(300))
    buf, out = FrameBuffer(), []
    for i in range(0, len(stream), 7):
        out += buf.feed(stream[i:i + 7])
        assert len(buf._buf) < 268 + 7 and len(buf._junk) < MAX_JUNK
    out += buf.finish()
    assert b"".join(c.raw for c in out) == stream
    assert [decode_frame(r)["seq"] for r in good(out)] == list(range(300))


def test_finish_returns_half_packet():
    buf = FrameBuffer()
    assert buf.feed(telem(1)[:20]) == []
    assert buf.finish()[0].reason == "yarım paket"
    assert buf.finish() == []


def test_invalid_values_are_omitted():
    d = decode_frame(telem(1, lidar_cm=proto.INVALID_U16, lz=proto.INVALID_U8, flags=0))
    assert not {"lidar_distance", "landing_score", "latitude", "longitude"} & d.keys()
    assert "landing_status" not in d and d["range_errors"] == []
    assert (d["lidar_status"], d["gnss_status"], d["imu_status"]) == ("ERROR", "ERROR", "ERROR")  # v0.3: IMU_OK=0


def test_out_of_range_drops_only_that_sensor():
    d = decode_frame(telem(1, lat=99.0, lz=150))
    assert d["range_errors"] == ["GNSS", "LZ_SCORE"]
    assert "latitude" not in d and "landing_score" not in d
    assert d["lidar_distance"] == 4.5 and d["altitude"] == 450
    assert (d["lidar_status"], d["gnss_status"]) == ("OK", "ERROR")   # aralık dışı konum = GNSS hatası


def test_unknown_type_is_named_not_crashed():
    raw = proto.encode(0x7E, 1, 1, b"abc")
    assert decode_frame(good(FrameBuffer().feed(raw))[0])["type"] == "0x7E"


def test_wrong_payload_length_raises_valueerror():
    with pytest.raises(ValueError):
        decode_frame(proto.encode(proto.TYPE_TELEMETRY, 1, 1, b"abc"))


def test_imu_not_ok_drops_imu_values():
    """FLAGS.IMU_OK=0: IMU değerleri geçersiz, sözlüğe konmaz (GNSS_OK=0 ile aynı kural)."""
    d = decode_frame(telem(1, flags=0b001))          # GNSS_OK=1, IMU_OK=0
    assert d["imu_status"] == "ERROR"
    assert not any(k in d for k in ("roll", "pitch", "yaw", "acc_x", "gyr_x"))
    assert d["latitude"] == pytest.approx(38.0262)


def test_v03_fields_range_and_invalid():
    ok = decode_frame(telem(1, flags=0b011 | (2 << 2), lz_zone=ord("A"), flatness=100, slope_deg=90.0, obstacle=1))
    assert (ok["landing_status"], ok["landing_zone"], ok["flatness"], ok["slope"], ok["obstacle"]) == (
        "RISKY", "A", 100, 90.0, "YES") and not ok["range_errors"]
    none = decode_frame(telem(2, flags=0b011))       # status 0, zone 0, alanlar geçersiz: boş kalır
    assert not any(k in none for k in ("landing_status", "landing_zone", "flatness", "slope", "obstacle"))
    bad_values = decode_frame(telem(3, flags=0b011, lz_zone=ord("Z"), flatness=101, slope_deg=120.0, obstacle=2))
    assert sorted(bad_values["range_errors"]) == ["FLATNESS", "LZ_ZONE", "OBSTACLE", "SLOPE"]
    assert not any(k in bad_values for k in ("landing_zone", "flatness", "slope", "obstacle"))

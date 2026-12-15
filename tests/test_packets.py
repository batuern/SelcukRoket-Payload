"""LandingResult -> 0x04 LANDING_ZONE yükü ve 17 baytlık bilimsel veri (telsiz önerisi)."""
import struct

from common.protocol.packet import LANDING_ZONE_FMT, TYPE_LANDING_ZONE, decode, encode
from navigation.landing_zone import criteria as c
from navigation.landing_zone.fusion import NO_SAFE_ZONE, OK, SUSPENDED, LandingResult
from navigation.landing_zone.packets import (SCIENCE_LEN, SensorState, landing_zone_payload,
                                             parse_science_bytes, science_bytes)
from navigation.landing_zone.terrain import TerrainResult


def _ok():
    return LandingResult(10.0, OK, "E", 87.4, c.SAFE, 38.026211, 32.509055)


def test_landing_zone_payload_matches_batu_protocol():
    p = landing_zone_payload(_ok())
    assert len(p) == struct.calcsize(LANDING_ZONE_FMT) == 11
    zone, lat, lon, score, status = struct.unpack(LANDING_ZONE_FMT, p)
    assert (chr(zone), score, status) == ("E", 87, 1)
    assert abs(lat / 1e7 - 38.026211) < 1e-6 and abs(lon / 1e7 - 32.509055) < 1e-6
    frame = encode(TYPE_LANDING_ZONE, 1, 10_000, p)
    assert decode(frame)["payload"] == p


def test_no_safe_zone_sends_least_risky_as_unsafe():
    r = LandingResult(10.0, NO_SAFE_ZONE, "B", 30.0, c.UNSAFE, 38.0, 32.5)
    zone, _, _, score, status = struct.unpack(LANDING_ZONE_FMT, landing_zone_payload(r))
    assert (chr(zone), score, status) == ("B", 0, 3)


def test_suspended_sends_empty_zone():
    zone, lat, lon, score, status = struct.unpack(LANDING_ZONE_FMT,
                                                  landing_zone_payload(LandingResult(1.0, SUSPENDED)))
    assert (zone, lat, lon, score, status) == (0, 0, 0, 0, 0)


def test_science_bytes_are_17_and_roundtrip():
    t = TerrainResult("E", flatness=0.92, obstacle=False, slope_deg=4.3, sensor_confidence=81)
    s = SensorState(lidar_m=12.34, touchdown=False, decision_age_s=0.5, zones_observed=7)
    b = science_bytes(_ok(), s, t)
    assert len(b) == SCIENCE_LEN == 17
    d = parse_science_bytes(b)
    assert d["score"] == 87 and d["label"] == "SAFE" and d["zone"] == "E"
    assert abs(d["lat"] - 38.026211) < 1e-6 and abs(d["lon"] - 32.509055) < 1e-6
    assert d["flatness"] == 0.92 and d["slope_deg"] == 4.25 and d["obstacle"] is False and d["coverage"] == 81
    assert d["lidar_m"] == 12.34 and d["zones_observed"] == 7 and abs(d["decision_age_s"] - 0.4) < 1e-9
    assert d["imu_ok"] and d["gnss_ok"] and d["lidar_ok"] and not d["suspended"]


def test_science_bytes_special_values():
    s = SensorState(imu_ok=False, lidar_ok=False, lidar_m=None, touchdown=True, released=True, decision_age_s=99)
    d = parse_science_bytes(science_bytes(LandingResult(1.0, SUSPENDED), s))
    assert d["score"] is None and d["zone"] is None and d["label"] is None and d["suspended"]
    assert d["flatness"] is None and d["slope_deg"] is None and d["coverage"] is None
    assert d["lidar_m"] is None and not d["lidar_out_of_range"]
    assert d["touchdown"] and d["released"] and not d["imu_ok"] and not d["lidar_ok"]
    assert d["decision_age_s"] == 3.0
    d = parse_science_bytes(science_bytes(_ok(), SensorState(lidar_out_of_range=True)))
    assert d["lidar_out_of_range"] and d["lidar_m"] is None


def test_science_packet_fits_radio_budget():
    """Telsiz paketi 37 bayt = 20 ortak + 17 bilimsel (Haberleşme raporu)."""
    assert 20 + SCIENCE_LEN == 37

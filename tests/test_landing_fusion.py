"""Çalıştırma (depo kökünden): python -m pytest tests/test_landing_fusion.py"""
import pytest

from navigation.gnss.navdata import NavData
from navigation.gnss.nmea import distance_m, offset_m
from navigation.landing_zone import criteria as c
from navigation.landing_zone.fusion import (NO_SAFE_ZONE, OK, SUSPENDED, LandingDecider,
                                            imu_gate, zone_coordinates)
from navigation.landing_zone.terrain import TerrainResult

LAT, LON = 38.0247, 32.5069


def nav(roll=2.0, pitch=-3.0, gnss=True, age=0.2):
    return NavData(10.0, LAT if gnss else None, LON if gnss else None, 1030.0 if gnss else None,
                   roll, pitch, 87.0, gnss, age if gnss else None, "gyro", 9, 0.9)


ZONES = [
    TerrainResult("A", 0.92, False, 4.0, "HIGH", 90.0, east_m=3.0, north_m=-2.0),
    TerrainResult("B", 0.55, True, 11.0, "LOW", 85.0, east_m=-4.0, north_m=5.0),
]


def test_zone_coordinates_roundtrip():
    lat, lon = zone_coordinates(LAT, LON, 30.0, -20.0)
    e, n = offset_m(LAT, LON, lat, lon)
    assert e == pytest.approx(30.0, abs=0.01) and n == pytest.approx(-20.0, abs=0.01)
    assert distance_m(LAT, LON, lat, lon) == pytest.approx(36.06, abs=0.05)


def test_best_zone_with_coordinates():
    r = LandingDecider().decide(ZONES, nav())
    assert r.status == OK and r.zone == "A" and r.label == c.SAFE
    e, n = offset_m(LAT, LON, r.latitude, r.longitude)
    assert (e, n) == pytest.approx((3.0, -2.0), abs=0.01)
    assert r.coordinate_source == "zone"
    assert "BEST LANDING ZONE" in r.format() and "Latitude:" in r.format()


@pytest.mark.parametrize("roll,pitch", [(30, 0), (0, -28), (20, 20)])
def test_excessive_tilt_suspends(roll, pitch):
    d = LandingDecider()
    good = d.decide(ZONES, nav())
    r = d.decide(ZONES, nav(roll=roll, pitch=pitch))
    assert r.status == SUSPENDED and "aşırı açı" in r.reasons[0]
    assert d.last_valid is good                      # son geçerli karar korunur
    assert r.to_packet_fields()["lz_score"] == 0xFF


def test_fast_swing_suspends():
    r = LandingDecider().decide(ZONES, nav(), tilt_rate_dps=120)
    assert r.status == SUSPENDED and "hızlı salınım" in r.reasons[0]


def test_missing_imu_suspends():
    ok, reasons = imu_gate(None)
    assert not ok and reasons == ["IMU yok"]


def test_no_gnss_still_picks_zone_but_risky_without_coordinates():
    r = LandingDecider().decide(ZONES, nav(gnss=False))
    assert r.status == OK and r.zone == "A" and r.latitude is None
    assert r.label == c.RISKY and "GNSS yok" in r.reasons[0]


def test_stale_gnss_treated_as_missing():
    r = LandingDecider().decide(ZONES, nav(age=5.0))
    assert r.latitude is None and r.label == c.RISKY


def test_missing_zone_offset_uses_payload_position():
    zones = [TerrainResult("A", 0.92, False, 4.0, "HIGH", 90.0)]
    r = LandingDecider().decide(zones, nav())
    assert (r.latitude, r.longitude) == (LAT, LON) and r.coordinate_source == "payload"


def test_all_unsafe_sends_least_risky_zone():
    """Güvenli bölge yoksa bile en az riskli gözlenmiş bölge UNSAFE etiketiyle, koordinatıyla gelir."""
    r = LandingDecider().decide([ZONES[1]], nav())
    assert r.status == NO_SAFE_ZONE and r.zone == "B" and r.label == c.UNSAFE
    assert r.latitude is not None and r.ranking == [("B", 0.0, c.UNSAFE)]


def test_least_risky_prefers_zone_without_obstacle():
    rock = TerrainResult("A", 0.95, True, 2.0, "HIGH", 95.0, east_m=0, north_m=0)    # engel
    steep = TerrainResult("B", 0.90, False, 14.0, "HIGH", 95.0, east_m=6, north_m=0)  # dik
    r = LandingDecider().decide([rock, steep], nav())
    assert r.status == NO_SAFE_ZONE and r.zone == "B"


def test_no_observed_zone_sends_nothing():
    r = LandingDecider().decide([TerrainResult("A")], nav())
    assert r.status == NO_SAFE_ZONE and r.zone is None
    assert r.to_packet_fields()["lz_zone"] == 0


def test_packet_fields():
    f = LandingDecider().decide(ZONES, nav()).to_packet_fields()
    assert f["lz_score"] == 90 and f["lz_status"] == 1 and f["lz_zone"] == ord("A")
    assert abs(f["lz_lat_e7"] - round(LAT * 1e7)) < 300   # ~2 m ofset


def test_packet_fields_for_each_status():
    """Sümeyra'nın GCS'i için: hangi durumda ne gelir."""
    ok = LandingDecider().decide(ZONES, nav())
    assert ok.gcs_fields() == {"landing_score": 90, "landing_status": "SAFE", "landing_zone": "A"}
    none = LandingDecider().decide([ZONES[1]], nav())
    assert none.to_packet_fields()["lz_score"] == 0
    assert none.gcs_fields() == {"landing_score": 0, "landing_status": "UNSAFE", "landing_zone": "B"}
    assert none.to_packet_fields()["lz_lat_e7"] is not None
    susp = LandingDecider().decide(ZONES, nav(roll=40))
    assert susp.to_packet_fields()["lz_score"] == 0xFF and susp.gcs_fields() == {}

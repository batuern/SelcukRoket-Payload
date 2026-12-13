"""Çalıştırma (depo kökünden): python -m pytest tests/test_gnss_navdata.py"""
import pytest

from navigation.gnss.navdata import NavFuser
from navigation.gnss.nmea import (GnssFix, GnssValidator, NmeaStream, checksum_ok, distance_m,
                                  offset_m, parse, with_checksum)
from navigation.imu.orientation import Orientation

# Konya civarı (Selçuk Üniversitesi), 38.0247 N 32.5069 E
GGA = "GNGGA,123519.00,3801.4820,N,03230.4140,E,1,09,0.9,1020.5,M,36.0,M,,"
RMC = "GNRMC,123519.00,A,3801.4820,N,03230.4140,E,1.94,84.4,121226,,,A"


def gga(utc="123519.00", lat="3801.4820", lon="03230.4140", q=1, sv=9, hdop=0.9, alt=1020.5):
    return with_checksum(f"GNGGA,{utc},{lat},N,{lon},E,{q},{sv:02d},{hdop},{alt},M,36.0,M,,")


def test_checksum():
    s = with_checksum(GGA)
    assert checksum_ok(s)
    assert not checksum_ok(s[:-1] + ("0" if s[-1] != "0" else "1"))
    assert not checksum_ok(GGA)                               # $ ve * yok
    # gerçek u-blox cümlesi (sağlaması bilinen)
    assert checksum_ok("$GPGGA,092750.000,5321.6802,N,00630.3372,W,1,8,1.03,61.7,M,55.2,M,,*76")


def test_parse_gga_rmc():
    g = parse(with_checksum(GGA))
    assert g["latitude"] == pytest.approx(38.0247, abs=1e-6)
    assert g["longitude"] == pytest.approx(32.5069, abs=1e-6)
    assert (g["fix_quality"], g["num_sv"], g["hdop"], g["altitude"]) == (1, 9, 0.9, 1020.5)
    r = parse(with_checksum(RMC))
    assert r["status_ok"] and r["speed_mps"] == pytest.approx(1.94 * 0.514444)
    assert parse(with_checksum("GNGSV,3,1,11,01,02,03,04")) is None    # desteklenmeyen tip


def test_south_west_hemispheres():
    g = parse(with_checksum("GPGGA,1,3401.0000,S,05830.0000,W,1,08,1.0,10.0,M,,M,,"))
    assert g["latitude"] < 0 and g["longitude"] < 0


def test_empty_fields_are_none_not_zero():
    g = parse(with_checksum("GNGGA,123519.00,,,,,0,00,99.99,,,,,,"))
    assert g["latitude"] is None and g["altitude"] is None and g["fix_quality"] == 0


def test_stream_merges_rmc_and_gga():
    st = NmeaStream()
    assert st.feed(with_checksum(RMC), 1.0) is None
    fix = st.feed(with_checksum(GGA), 1.0)
    assert fix.valid and fix.speed_mps == pytest.approx(0.998, abs=0.01)
    assert fix.course_deg == 84.4


def test_rmc_void_invalidates():
    st = NmeaStream()
    st.feed(with_checksum(RMC.replace(",A,3801", ",V,3801")), 1.0)
    fix = st.feed(with_checksum(GGA), 1.0)
    assert not fix.valid and "fix yok" in fix.reasons


@pytest.mark.parametrize("kw,reason", [
    (dict(q=0), "fix yok"),
    (dict(sv=4), "az uydu"),
    (dict(hdop=8.5), "HDOP"),
    (dict(lat="0000.0000", lon="00000.0000"), "0,0"),
])
def test_invalid_fixes_rejected(kw, reason):
    fix = NmeaStream().feed(gga(**kw), 1.0)
    assert not fix.valid and any(reason in r for r in fix.reasons)


def test_jump_rejected_then_recovers():
    st = NmeaStream()
    assert st.feed(gga(), 1.0).valid
    jump = st.feed(gga(utc="123520.00", lat="3802.4820"), 2.0)        # ~1.85 km / 1 s
    assert not jump.valid and "sıçrama" in jump.reasons[0]
    near = st.feed(gga(utc="123521.00", lat="3801.4830"), 3.0)        # ~2 m: geçerli
    assert near.valid


def test_bad_checksum_counted():
    st = NmeaStream()
    assert st.feed(with_checksum(GGA)[:-2] + "00", 1.0) is None
    assert st.bad_checksum == 1


def test_distance_and_offset():
    d = distance_m(38.0247, 32.5069, 38.0257, 32.5069)
    assert d == pytest.approx(111.2, abs=0.5)                         # 0.001° enlem ~111 m
    e, n = offset_m(38.0247, 32.5069, 38.0247, 32.5079)
    assert n == pytest.approx(0, abs=1e-6) and e == pytest.approx(87.6, abs=0.5)


# ---------------- NavData

def ori(t, roll, pitch=0.0, yaw=0.0):
    return Orientation(t, roll, pitch, yaw, "gyro", True, abs(roll))


def valid_fix(t, lat=38.0247):
    return GnssValidator().check(GnssFix(t, latitude=lat, longitude=32.5069, altitude=1020.0,
                                         fix_quality=1, num_sv=9, hdop=0.9))


def test_navdata_interpolates_orientation_and_uses_latest_fix():
    nf = NavFuser()
    for i in range(11):
        nf.add_orientation(ori(i * 0.01, roll=i * 1.0, yaw=355 + i))   # yaw 360'ı geçiyor
    nf.add_fix(valid_fix(0.0))
    nd = nf.at(0.055)
    assert nd.roll == pytest.approx(5.5)
    assert nd.yaw == pytest.approx(0.5)                                 # 360.5 -> 0.5
    assert nd.gnss_fix and nd.latitude == pytest.approx(38.0247)
    assert nd.gnss_age_s == pytest.approx(0.055)


def test_navdata_stale_gnss_not_used():
    nf = NavFuser()
    nf.add_fix(valid_fix(0.0))
    for i in range(300):
        nf.add_orientation(ori(i * 0.01, 0))
    nd = nf.at(2.99)
    assert not nd.gnss_fix and nd.latitude is None and nd.roll == 0     # 2.99 s > 2 s
    assert nd.gnss_age_s == pytest.approx(2.99)


def test_navdata_ignores_invalid_fix_and_future_fix():
    nf = NavFuser()
    for i in range(50):
        nf.add_orientation(ori(i * 0.01, 0))
    bad = GnssFix(0.1, latitude=0.0, longitude=0.0, fix_quality=0)
    nf.add_fix(GnssValidator().check(bad))
    nf.add_fix(valid_fix(0.45))
    assert not nf.at(0.2).gnss_fix                                      # geçersiz atıldı
    assert nf.at(0.46).gnss_fix                                         # gelecek fix kullanılmaz


def test_navdata_no_imu_no_orientation():
    nf = NavFuser()
    nf.add_fix(valid_fix(1.0))
    nd = nf.at(1.1)
    assert nd.roll is None and nd.gnss_fix

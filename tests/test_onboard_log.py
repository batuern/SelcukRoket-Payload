"""Görev yükü üzeri kayıt (şartname EK-5 1.5) ve 5 Hz kontrolü (şartname 4.3.7).
Çalıştırma: python -m pytest tests/test_onboard_log.py"""
import csv
import os

from navigation.gnss.navdata import NavData
from navigation.landing_zone.fusion import LandingDecider
from navigation.landing_zone.onboard_log import OnboardLogger, rate_hz
from navigation.landing_zone.score import rank_zones
from navigation.landing_zone.terrain import TerrainResult

ZONES = [TerrainResult("A", 0.92, False, 4.0, "HIGH", 90.0, east_m=3.0, north_m=-2.0),
         TerrainResult("B", 0.55, True, 11.0, "LOW", 85.0, east_m=-4.0, north_m=5.0)]


def nav(t):
    return NavData(t, 38.0247, 32.5069, 1030.0, 2.0, -3.0, 87.0, True, 0.2, "gyro", 9, 0.9)


def read(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_writes_nav_zones_and_decisions(tmp_path):
    decider = LandingDecider()
    with OnboardLogger(str(tmp_path), "s1") as log:
        for i in range(50):                       # 10 Hz, 5 s
            n = nav(i * 0.1)
            log.nav(n)
            if i % 2 == 0:                        # 5 Hz karar
                _, scores = rank_zones(ZONES)
                log.zones(n.timestamp, scores)
                log.decision(decider.decide(ZONES, n))
    d = os.path.join(str(tmp_path), "s1")
    assert len(read(os.path.join(d, "nav.csv"))) == 50
    assert len(read(os.path.join(d, "zones.csv"))) == 50          # 25 karar x 2 bölge
    dec = read(os.path.join(d, "decisions.csv"))
    assert len(dec) == 25 and dec[0]["zone"] == "A" and dec[0]["status"] == "OK"
    assert rate_hz(os.path.join(d, "nav.csv")) >= 9.9
    assert rate_hz(os.path.join(d, "decisions.csv")) >= 5.0       # şartname 4.3.7


def test_missing_values_are_empty_not_zero(tmp_path):
    with OnboardLogger(str(tmp_path), "s2") as log:
        log.nav(NavData(1.0, None, None, None, 1.0, 2.0, 3.0, False))
    row = read(os.path.join(str(tmp_path), "s2", "nav.csv"))[0]
    assert row["latitude"] == "" and row["gnss_fix"] == "0"


def test_unwritable_card_does_not_crash(tmp_path):
    blocker = tmp_path / "dosya"
    blocker.write_text("x")                       # klasör yerine dosya: makedirs başarısız
    log = OnboardLogger(str(blocker), "s3")
    log.nav(nav(0.0))
    log.close()
    assert log.errors >= 1

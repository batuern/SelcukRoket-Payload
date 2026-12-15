"""Yere değme tespiti: havada asla bırakmama, yerde 1 s içinde bırakma.
Çalıştırma: python -m pytest tests/test_touchdown.py"""
import pytest

from navigation.touchdown.detector import Sample, TouchdownDetector
from navigation.touchdown.sim import NO_RELEASE_SCENARIOS, SCENARIOS, run


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_never_releases_in_air(scenario):
    for seed in range(40):
        r = run(scenario, seed)
        assert r["release_t"] is not None, (scenario, seed)
        assert not r["in_air"], (scenario, seed, r)


@pytest.mark.parametrize("scenario", ["normal", "rock", "drag", "gust", "deploy_shock", "lidar_fail", "baro_fail"])
def test_releases_within_one_second(scenario):
    for seed in range(40):
        assert run(scenario, seed)["latency"] < 1.0


def test_both_sensors_failed_still_releases_but_later():
    lat = [run("both_fail", s)["latency"] for s in range(20)]
    assert all(2.5 < x < 4.0 for x in lat)


@pytest.mark.parametrize("scenario", NO_RELEASE_SCENARIOS)
def test_no_release_without_any_altitude_sensor(scenario):
    """LiDAR, basınç ve GNSS yoksa yere yakınlık bilinemez: bırakma yapılmaz (zaman sayacı yok)."""
    for seed in range(20):
        assert run(scenario, seed)["release_t"] is None


def test_detector_has_no_timer_arming():
    """Aviyonik revizyon planı / ÖTR UKB xxiii: kurtarma kararında zaman sayacı kullanılmaz."""
    import inspect
    assert "arm_after_s" not in inspect.signature(TouchdownDetector).parameters
    det = TouchdownDetector(ground_alt_m=None, gnss_ground_alt_m=None)
    for k in range(3000):                                     # 30 s, hiçbir irtifa sensörü yok
        d = det.update(Sample(k * 0.01, None, (0, 0, 4.0 if k == 1500 else 1.0), None, (0, 0, 0)))
        assert not d.release
    assert not det.armed


def test_high_altitude_shock_is_ignored():
    det = TouchdownDetector(ground_alt_m=1000.0)
    for k in range(50):
        d = det.update(Sample(k * 0.01, 150.0, (0.0, 0.0, 7.0), 1150.0 - 15 * k * 0.01))
        assert not d.release
    assert not det.armed


def test_lidar_says_airborne_blocks_release():
    det = TouchdownDetector(ground_alt_m=1000.0)
    det.update(Sample(0.0, 5.0, (0, 0, 1), 1005.0))          # ARM (LiDAR < 10 m)
    for k in range(1, 200):                                   # basınç "durdu" + çarpma ama LiDAR 4 m
        d = det.update(Sample(k * 0.01, 4.0, (0, 0, 4.0 if k == 50 else 1.0), 1004.0))
        assert not d.release


def test_release_is_latched():
    det = TouchdownDetector(ground_alt_m=1000.0)
    det.released = 1.0
    assert det.update(Sample(2.0, 50.0, (0, 0, 1), 1050.0)).release

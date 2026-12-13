"""Taşlı arazi çalışması: yere dik tek ışın alanın ~%20'sini, konik tarama ~tamamını tarar.
Çalıştırma: python -m pytest tests/test_scan_coverage.py"""
import numpy as np

from navigation.landing_zone.scan_coverage import one


def _avg(mode, rate, tilt, spin, n=15):
    rng = np.random.default_rng(3)
    res = [one(rng, mode, rate, tilt, spin, 0.6) for _ in range(n)]
    return sum(s for s, _ in res) / n, sum(c for _, c in res) / n


def test_nadir_beam_covers_small_part_of_landing_area():
    seen, cov = _avg("nadir", 1000, 0, 0)
    assert cov < 0.35 and seen < 0.35


def test_faster_nadir_sampling_does_not_widen_coverage():
    _, cov1 = _avg("nadir", 1000, 0, 0)
    _, cov10 = _avg("nadir", 10000, 0, 0)
    assert abs(cov10 - cov1) < 0.05


def test_conical_scan_covers_almost_everything():
    seen_n, _ = _avg("nadir", 1000, 0, 0)
    seen_c, cov_c = _avg("cone", 10000, 20, 20)
    assert cov_c > 0.9 and seen_c > seen_n + 0.4


def test_survey_strip_conical_scan_covers_strip_while_gliding():
    """Parafoil ileri giderken (16.5-18.4 m/s) taranan şerit: konik tarama ~%90+, yere dik ışın ~%15."""
    from navigation.landing_zone.scan_coverage import survey_strip
    rng = np.random.default_rng(5)
    nadir = [survey_strip(rng, "nadir", 1000, 0, 0)[0] for _ in range(6)]
    rng = np.random.default_rng(5)
    cone = [survey_strip(rng, "cone", 10000, 20, 20)[0] for _ in range(6)]
    assert sum(nadir) / 6 < 0.3 and sum(cone) / 6 > 0.85

"""Çalıştırma (depo kökünden): python -m pytest tests/test_landing_zone.py"""
import pytest

from navigation.landing_zone import criteria as c
from navigation.landing_zone.demo import EXAMPLE
from navigation.landing_zone.score import (WEIGHTS, format_report, rank_zones, score_zone,
                                           status_code)
from navigation.landing_zone.terrain import TerrainResult


def tr(**kw):
    base = dict(zone="A", flatness=0.92, obstacle=False, slope_deg=4.0, free_area="HIGH",
                sensor_confidence=90.0)
    return TerrainResult(**{**base, **kw})


def test_weights_match_notion_formula():
    assert WEIGHTS == {"flatness": 0.35, "obstacle_free": 0.30, "slope": 0.15,
                       "free_area": 0.10, "sensor_confidence": 0.10}
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


def test_notion_zone_a_example():
    r = score_zone(tr())
    # 0.35·92 + 0.30·100 + 0.15·60 + 0.10·100 + 0.10·90 = 90.2
    assert r.score == pytest.approx(90.2, abs=0.1) and r.label == c.SAFE


def test_from_dict_halime_format():
    t = TerrainResult.from_dict({"zone": "B", "flatness": 0.55, "obstacle": "YES", "slope": 11,
                                 "free_area": "low", "sensor_confidence": 0.85})
    assert (t.obstacle, t.slope_deg, t.free_area, t.sensor_confidence) == (True, 11, "LOW", 85.0)
    assert TerrainResult.from_dict({"zone": "X", "free_area": "huge"}).free_area is None


def test_obstacle_vetoes_even_if_rest_perfect():
    r = score_zone(tr(flatness=1.0, slope_deg=0, obstacle=True))
    assert r.score == 0 and r.label == c.UNSAFE and r.vetoed_by == ["obstacle_free"]
    assert r.raw_score == pytest.approx(69.0)          # vetosuz formül engelli bölgeye 69 verirdi


def test_veto_can_be_disabled():
    r = score_zone(tr(obstacle=True), veto=False)
    assert r.score == pytest.approx(60.2, abs=0.1) and r.label == c.RISKY


@pytest.mark.parametrize("kw", [dict(slope_deg=12), dict(flatness=0.3), dict(free_area="LOW"),
                                dict(free_area=3.0), dict(sensor_confidence=20)])
def test_each_unsafe_criterion_vetoes(kw):
    assert score_zone(tr(**kw)).label == c.UNSAFE


def test_unknown_values_never_safe():
    r = score_zone(TerrainResult(zone="Q"))
    assert r.label == c.RISKY and r.score == pytest.approx(50.0)
    assert score_zone(tr(slope_deg=None)).label == c.RISKY


def test_criteria_thresholds():
    assert c.slope(4.9)[1] == c.SAFE and c.slope(7)[1] == c.RISKY and c.slope(10.1)[1] == c.UNSAFE
    assert c.flatness(0.85)[1] == c.SAFE and c.flatness(0.6)[1] == c.RISKY
    assert c.free_area(12.0) == (100.0, c.SAFE) and c.free_area(7.5) == (50.0, c.RISKY)
    assert c.obstacle_free(None, height_m=0.2)[1] == c.RISKY
    assert c.obstacle_free(None, height_m=0.4)[1] == c.UNSAFE
    assert c.slope(-6)[1] == c.RISKY                    # işaret önemsiz


def test_rank_and_select_two_zones():
    """Ara kontrol maddesi: en az iki zone karşılaştırılıp biri seçilebiliyor mu?"""
    best, results = rank_zones([TerrainResult.from_dict(z) for z in EXAMPLE])
    assert best.zone == "A"
    assert [r.zone for r in results] == ["A", "C", "B"]
    assert "Selected Landing Zone = Zone A" in format_report(best, results)


def test_no_safe_zone_returns_none():
    best, results = rank_zones([tr(zone="A", obstacle=True), tr(zone="B", slope_deg=20)])
    assert best is None
    assert "YOK" in format_report(best, results)


def test_tie_is_deterministic():
    best, _ = rank_zones([tr(zone="B"), tr(zone="A")])
    assert best.zone == "A"


def test_status_code():
    assert [status_code(x) for x in (None, c.SAFE, c.RISKY, c.UNSAFE)] == [0, 1, 2, 3]


def test_unobserved_zone_never_selected():
    """Simülasyonda bulunan hata: hiç görülmemiş bölge 'bilinmiyor=50' ile seçiliyordu."""
    unseen = TerrainResult(zone="Z", sensor_confidence=90)
    best, _ = rank_zones([unseen, tr(zone="A", slope_deg=14)])
    assert best is None
    best, _ = rank_zones([unseen, tr(zone="A")])
    assert best.zone == "A"

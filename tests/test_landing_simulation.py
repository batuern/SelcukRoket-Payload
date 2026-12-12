"""Uçtan uca simülasyon testleri (her biri tek bir gerçekçi iniş, ~0.5 s).
Kapsamlı Monte Carlo: python -m navigation.landing_zone.validate"""
import math

from navigation.landing_zone import criteria as c
from navigation.landing_zone.fusion import NO_SAFE_ZONE, OK
from navigation.landing_zone.scenario import Config, Rock, Terrain, run, zone_truth
from navigation.landing_zone.terrain_lidar import LidarSample, analyze


def test_flat_ground_selects_safe_zone_with_coordinates():
    out = run(Terrain(2, 0, 0.02, [], 3), Config(lidar_max_m=40, use_mag=True, seed=3))
    r = out["result"]
    assert r.status == OK and r.label == c.SAFE and r.latitude is not None
    seen = [z for z in out["zones"] if z.slope_deg is not None]
    assert len(seen) >= 2
    assert all(abs(z.slope_deg - 2) < 2.0 for z in seen)


def test_steep_slope_refuses_to_pick():
    out = run(Terrain(14 * math.cos(1), 14 * math.sin(1), 0.02, [], 1),
              Config(lidar_max_m=40, use_mag=True, seed=1))
    assert out["result"].status == NO_SAFE_ZONE


def test_rock_under_lidar_track_is_detected():
    """LiDAR'ın üstünden geçtiği taş yakalanmalı (geçmediği taşı tek noktalı LiDAR göremez)."""
    cfg = Config(lidar_max_m=40, use_mag=True, seed=2, wind_mps=(0.0, 0.0), swing_deg=(6, 6))
    t_fall = cfg.start_alt_m / cfg.descent_mps
    ter = Terrain(1, 0, 0.02, [Rock(0.0, 0.0, 1.0, 0.6)], 2)       # tam iniş noktasında
    out = run(ter, cfg)
    center = next(z for z in out["zones"] if z.zone == "E")
    assert center.obstacle is True
    assert out["result"].zone != "E"
    assert zone_truth(ter, center, out["land"])[1] is True
    assert t_fall > 0


def test_analyze_noise_floor_makes_flat_ground_flat():
    """Düz zemin + 3 cm gürültü: gürültü tabanı çıkarılınca düzlük yüksek, engel yok."""
    pts = []
    for i in range(300):
        a = i * 0.21
        roll, pitch = 10 * math.sin(a), 10 * math.cos(a * 0.7)
        cos_tilt = math.cos(math.radians(roll)) * math.cos(math.radians(pitch))
        d = 10.0 / cos_tilt + 0.03 * math.sin(i * 1.7)              # düz zemine eğik ışın
        pts.append(LidarSample(i * 0.01, d, roll, pitch, 0, 0, 0, 10.0))
    e = next(z for z in analyze(pts) if z.zone == "E")
    assert e.flatness > 0.8 and e.obstacle is False and e.slope_deg < 2

"""Yere değme tespiti için senaryo simülasyonu (sensör akışı üretir).

Senaryolar: normal iniş, taşa iniş (LiDAR kesilir), yerde sürüklenme, havada sert sarsıntı,
yüksekte paraşüt açılma şoku, LiDAR arızası, basınç arızası, LiDAR + basınç arızası,
LiDAR + basınç arızası iken havada sarsıntı, LiDAR + basınç + GNSS arızası.
Ölçüm hızı 100 Hz (IMU ile aynı), GNSS 10 Hz.

Çalıştırma: python -m navigation.touchdown.sim
"""
import math
import random

from navigation.touchdown.detector import Sample, TouchdownDetector

GROUND_ALT = 1030.0     # Aksaray civarı, m
GNSS_GROUND_ALT = 1032.0  # rampada ölçülen GNSS irtifası (basınçtan farklı referans)
MOUNT_M = 0.25          # LiDAR'ın yerdeyken gördüğü mesafe (montaj yüksekliği)
FAIL_LIDAR = ("lidar_fail", "both_fail", "both_fail_gust", "all_fail")
FAIL_BARO = ("baro_fail", "both_fail", "both_fail_gust", "all_fail")


def stream(seed=0, descent=None, scenario="normal", rate=100):
    """(samples, touchdown_t) üretir."""
    r = random.Random(seed)
    v = descent if descent is not None else r.uniform(9, 20)
    alt0 = 60.0
    t_td = alt0 / v
    out, dt = [], 1.0 / rate
    gnss_bias = r.uniform(-5, 5)          # MAX-M10S dikey hatası (sabit kısım)
    k = 0
    t = 0.0
    while t < t_td + 6.0:
        h = max(0.0, alt0 - v * t)
        on_ground = t >= t_td
        # LiDAR
        if scenario in FAIL_LIDAR:
            lid = None
        elif on_ground:
            lid = None if scenario == "rock" else MOUNT_M + r.gauss(0, 0.02)
        else:
            swing = math.radians(10) * math.sin(2 * math.pi * 0.5 * t)
            lid = (h / math.cos(swing) + r.gauss(0, 0.05)) if h / math.cos(swing) <= 200 else None
            if lid is not None and lid < 0.2:
                lid = None
            if r.random() < 0.03:
                lid = None
        # IMU
        a = [r.gauss(0, 0.05), r.gauss(0, 0.05), 1.0 + r.gauss(0, 0.05)]
        if not on_ground:
            a[0] += 0.3 * math.sin(2 * math.pi * 0.5 * t)
        if scenario == "deploy_shock" and 0.5 <= t < 0.55:
            a[2] += 6.0                                  # yüksekte açılma şoku
        if scenario == "gust" and abs(t - (t_td - 1.5)) < 0.05:
            a[0] += 3.0                                  # yere 1.5 s kala sert sarsıntı
        if on_ground and t - t_td < 0.06:
            a[2] += r.uniform(4, 9)                      # çarpma
        if on_ground and scenario == "drag":
            a[0] += 0.8 * math.sin(2 * math.pi * 1.3 * t) # paraşüt yerde sürüklüyor
        # jiroskop: havada salınım (~30 °/s), yerde ~0 (sürüklenirken dönüş)
        if not on_ground:
            w = 2 * math.pi * 0.5 * 10 * math.cos(2 * math.pi * 0.5 * t)
            gyro = (w + r.gauss(0, 1), 12 * math.sin(2 * math.pi * 0.42 * t) + r.gauss(0, 1), 15 + r.gauss(0, 1))
        elif scenario == "drag":
            gyro = (25 * math.sin(2 * math.pi * 1.3 * t), r.gauss(0, 1), r.gauss(0, 1))
        else:
            gyro = (r.gauss(0, 0.5), r.gauss(0, 0.5), r.gauss(0, 0.5))
        if scenario == "both_fail_gust" and abs(t - 3.5) < 0.05:
            a[0] += 3.0                                  # havada, IMU-yalnız ARM'dan sonra sarsıntı
        # basınç (BMP581 ~0.1 m gürültü)
        baro = None if scenario in FAIL_BARO else GROUND_ALT + h + r.gauss(0, 0.1)
        if scenario == "drag" and on_ground:
            baro = GROUND_ALT + 0.3 * abs(math.sin(2 * math.pi * 0.7 * t)) + r.gauss(0, 0.1)
        gnss = None
        if k % max(1, rate // 10) == 0 and scenario != "all_fail":
            gnss = GNSS_GROUND_ALT + h + gnss_bias + r.gauss(0, 2.0)
        out.append(Sample(t, lid, tuple(a), baro, gyro, gnss))
        t += dt
        k += 1
    return out, t_td


def run(scenario="normal", seed=0, descent=None, ground_known=True):
    samples, t_td = stream(seed, descent, scenario)
    det = TouchdownDetector(GROUND_ALT if ground_known else None, GNSS_GROUND_ALT)
    for s in samples:
        d = det.update(s)
        if d.release:
            return dict(release_t=d.t, touchdown_t=t_td, latency=d.t - t_td, reasons=d.reasons,
                        in_air=d.t < t_td)
    return dict(release_t=None, touchdown_t=t_td, latency=None, reasons=[], in_air=False)


SCENARIOS = ["normal", "rock", "drag", "gust", "deploy_shock", "lidar_fail", "baro_fail", "both_fail",
             "both_fail_gust"]
NO_RELEASE_SCENARIOS = ["all_fail"]   # LiDAR + basınç + GNSS yok: bırakma yapılmamalı


def main():
    print("| Senaryo | Bırakıldı | Havada bırakma | Gecikme ort. / en kötü (s) | Gerekçe (örnek) |")
    print("|---|---|---|---|---|")
    for sc in SCENARIOS + NO_RELEASE_SCENARIOS:
        res = [run(sc, seed) for seed in range(200)]
        rel = [x for x in res if x["release_t"] is not None]
        air = sum(x["in_air"] for x in res)
        lat = [x["latency"] for x in rel if not x["in_air"]]
        lat_s = f"{sum(lat) / len(lat):.2f} / {max(lat):.2f}" if lat else "-"
        why = ", ".join(rel[0]["reasons"]) if rel else "-"
        print(f"| {sc} | {len(rel)}/{len(res)} | {air} | {lat_s} | {why} |")


if __name__ == "__main__":
    main()

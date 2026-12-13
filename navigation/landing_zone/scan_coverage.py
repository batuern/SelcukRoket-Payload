"""Taşlı arazi: LiDAR ışınının iniş alanını ne kadar taradığı ve taşların ne kadarının görüldüğü.

Alparslan'ın sorusu (13 Ara): "Taşlarda boyut sınırı var mı, yoksa her taşta mı LiDAR görmüyor?"

Cevap (bu çalışmanın sonucu): asıl sınır taş boyutu değil, KAPSAMA. Yere dik tek ışın (SF30/D, 0°)
zeminde ince bir çizgi çizer: görev yükünün rüzgârla sürüklendiği yol + salınımın küçük
sapmaları. 18 × 18 m iniş alanının ~%20'si taranır; çizginin üstüne denk gelmeyen taş, boyutu ne
olursa olsun görülmez. Ölçüm hızını artırmak çizgiyi sıklaştırır ama genişletmez.

Işın bir açıyla eğilip döndürülürse (konik tarama) zeminde daralan halkalar (spiral) çizer ve
alanın tamamına yakını taranır.

Model: sadece geometri (gerçek açılar), taşın görülmesi = taşın üstüne en az 2 ölçüm düşmesi.
Arazi düz; iniş hızı 9-20 m/s (şartname 4.2.8); rüzgâr ±3 m/s; salınım 5-15°; LiDAR 150 m'de açılır.
--parafoil: parafoilin ileri hızı da eklenir (V2.1 tasarım dokümanı: yerde 16.5-18.4 m/s, L/D 1.5-2).

Çalıştırma: python -m navigation.landing_zone.scan_coverage --runs 100 [--parafoil]
"""
import argparse
import math

import numpy as np

AREA_M = 18.0                   # 3 × 3 bölge, 6 m
ROCKS = 10                      # alanda ~3 taş / 100 m²
CELL_M = 0.25                   # kapsama ızgarası

# ad, mod, ölçüm/s, eğim açısı (°), dönüş (tur/s)
SETUPS = [("Yere dik, 100 Hz (şu an)", "nadir", 100, 0, 0),
          ("Yere dik, 1000 Hz", "nadir", 1000, 0, 0),
          ("Yere dik, 10 000 Hz", "nadir", 10000, 0, 0),
          ("Konik tarama 15°, 10 tur/s, 5000 Hz", "cone", 5000, 15, 10),
          ("Konik tarama 20°, 20 tur/s, 10 000 Hz", "cone", 10000, 20, 20),
          ("Konik tarama 20°, 25 tur/s, 20 000 Hz", "cone", 20000, 20, 25)]
DIAMETERS = [0.4, 0.6, 1.0]


def one(rng, mode, rate, tilt_deg, spin_hz, dia, start_alt=150.0, max_range=200.0, forward=(0.0, 0.0)):
    """forward: parafoilin yatay hava hızı aralığı (m/s). Parafoil V2.1: yerde 16.5-18.4 m/s."""
    vz, wx, wy = rng.uniform(9, 20), rng.uniform(-3, 3), rng.uniform(-3, 3)
    vf, hd = rng.uniform(*forward), rng.uniform(0, 2 * np.pi)
    wx, wy = wx + vf * np.cos(hd), wy + vf * np.sin(hd)
    sr, sp = np.radians(rng.uniform(5, 15)), np.radians(rng.uniform(5, 15))
    fr, fp = rng.uniform(0.4, 0.7), rng.uniform(0.35, 0.6)
    ph1, ph2, yaw0 = rng.uniform(0, 6.28, 3)
    T = start_alt / vz
    lx, ly = wx * T, wy * T
    rx, ry = lx + rng.uniform(-9, 9, ROCKS), ly + rng.uniform(-9, 9, ROCKS)

    t = np.arange(0.0, T, 1.0 / rate)
    alt = start_alt - vz * t
    keep = alt > 0.3
    t, alt = t[keep], alt[keep]
    ramp = np.minimum(1.0, t / 2.0)
    phi = ramp * sr * np.sin(2 * np.pi * fr * t + ph1)
    th = ramp * sp * np.sin(2 * np.pi * fp * t + ph2)
    ps = yaw0 + np.radians(15.0) * t
    if mode == "nadir":
        bx, by, bz = np.zeros_like(t), np.zeros_like(t), -np.ones_like(t)
    else:
        tl, az = np.radians(tilt_deg), 2 * np.pi * spin_hz * t
        bx, by, bz = np.sin(tl) * np.cos(az), np.sin(tl) * np.sin(az), -np.cos(tl) * np.ones_like(t)
    # gövde -> dünya: Rz(yaw) Ry(pitch) Rx(roll)
    y1, z1 = by * np.cos(phi) - bz * np.sin(phi), by * np.sin(phi) + bz * np.cos(phi)
    x2, z2 = bx * np.cos(th) + z1 * np.sin(th), -bx * np.sin(th) + z1 * np.cos(th)
    ux, uy = x2 * np.cos(ps) - y1 * np.sin(ps), x2 * np.sin(ps) + y1 * np.cos(ps)
    ok = z2 < -0.05
    d = np.where(ok, alt / np.where(ok, -z2, 1), np.inf)
    ok &= d <= max_range
    gx, gy = (wx * t + ux * d)[ok], (wy * t + uy * d)[ok]

    seen = 0
    for x0, y0 in zip(rx, ry):
        seen += int(np.count_nonzero(np.hypot(gx - x0, gy - y0) < dia / 2 * 0.8) >= 2)
    n = int(AREA_M / CELL_M)
    ci, cj = ((gx - lx + AREA_M / 2) / CELL_M).astype(int), ((gy - ly + AREA_M / 2) / CELL_M).astype(int)
    grid = np.zeros((n + 2, n + 2), bool)
    m = (ci >= 0) & (ci < n) & (cj >= 0) & (cj < n)
    for di in (-1, 0, 1):                  # bir ölçüm ~±0.25 m'yi "görülmüş" sayar
        for dj in (-1, 0, 1):
            grid[np.clip(ci[m] + di + 1, 0, n + 1), np.clip(cj[m] + dj + 1, 0, n + 1)] = True
    return seen / ROCKS, grid[1:-1, 1:-1].mean()


def survey_strip(rng, mode, rate, tilt_deg, spin_hz, width_m=30.0, h0=150.0, h1=40.0,
                 forward=(16.5, 18.4), vz=(9.0, 13.0)):
    """Parafoil süzülürken (h0 -> h1 irtifa) iz boyunca width_m genişliğindeki şeridin taranan oranı.

    Parafoil ileri gittiği için LiDAR ancak üstünden geçtiği araziyi görür; iniş bölgesi bu taranmış
    şeritten seçilip parafoil oraya yönlendirilmelidir. Dönüş: (kapsama oranı, şerit boyu m)."""
    vzz, vf = rng.uniform(*vz), rng.uniform(*forward)
    wx, wy = rng.uniform(-3, 3, 2)
    sr, sp = np.radians(rng.uniform(5, 15, 2))
    fr, fp = rng.uniform(0.4, 0.7), rng.uniform(0.35, 0.6)
    ph1, ph2 = rng.uniform(0, 6.28, 2)
    t = np.arange(0.0, (h0 - h1) / vzz, 1.0 / rate)
    alt = h0 - vzz * t
    x, y = (vf + wx) * t, wy * t                      # kanat yönü +x (yayıcı bar: görev yükü kanatla aynı yöne bakar)
    phi, th = sr * np.sin(2 * np.pi * fr * t + ph1), sp * np.sin(2 * np.pi * fp * t + ph2)
    if mode == "nadir":
        bx, by, bz = np.zeros_like(t), np.zeros_like(t), -np.ones_like(t)
    else:
        tl, az = np.radians(tilt_deg), 2 * np.pi * spin_hz * t
        bx, by, bz = np.sin(tl) * np.cos(az), np.sin(tl) * np.sin(az), -np.cos(tl) * np.ones_like(t)
    y1, z1 = by * np.cos(phi) - bz * np.sin(phi), by * np.sin(phi) + bz * np.cos(phi)
    x2, z2 = bx * np.cos(th) + z1 * np.sin(th), -bx * np.sin(th) + z1 * np.cos(th)
    d = alt / (-z2)
    gx, gy = x + x2 * d, y + y1 * d
    length = x[-1]
    nx, ny = int(length / 0.5), int(width_m / 0.5)
    gi = (gx / 0.5).astype(int)
    gj = ((gy - np.interp(gx, x, y) + width_m / 2) / 0.5).astype(int)
    m = (gi >= 0) & (gi < nx) & (gj >= 0) & (gj < ny)
    grid = np.zeros((nx, ny), bool)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            grid[np.clip(gi[m] + di, 0, nx - 1), np.clip(gj[m] + dj, 0, ny - 1)] = True
    return float(grid.mean()), float(length)


def study(runs=100, seed=1, forward=(0.0, 0.0)):
    rows = []
    for name, mode, rate, tilt, spin in SETUPS:
        cov, seen = [], {d: [] for d in DIAMETERS}
        for d in DIAMETERS:
            rng = np.random.default_rng(seed)
            for _ in range(runs):
                s, c = one(rng, mode, rate, tilt, spin, d, forward=forward)
                seen[d].append(s)
                cov.append(c)
        rows.append((name, float(np.mean(cov)), {d: float(np.mean(v)) for d, v in seen.items()}))
    return rows


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=int, default=100)
    p.add_argument("--serit", action="store_true",
                   help="parafoil süzülürken (150 -> 40 m) taranan 30 m genişliğindeki şeridin kapsaması")
    p.add_argument("--parafoil", action="store_true",
                   help="parafoilin ileri hızını ekle (V2.1 tasarımı: 16.5-18.4 m/s, düz süzülme)")
    a = p.parse_args(argv)
    if a.serit:
        print("Parafoil süzülürken taranan şerit (150 -> 40 m, ileri hız 16.5-18.4 m/s, şerit 30 m)\n")
        print("| LiDAR kurulumu | Şerit kapsaması | Şerit boyu |")
        print("|---|---|---|")
        for name, mode, rate, tilt, spin in SETUPS:
            rng = np.random.default_rng(1)
            res = [survey_strip(rng, mode, rate, tilt, spin) for _ in range(min(a.runs, 60))]
            print(f"| {name} | %{np.mean([c for c, _ in res]) * 100:.0f} | ~{np.mean([L for _, L in res]):.0f} m |")
        return
    fwd = (16.5, 18.4) if a.parafoil else (0.0, 0.0)
    print(f"18 × 18 m iniş alanı, {ROCKS} taş, iniş 9-20 m/s, ileri hız {fwd[0]:g}-{fwd[1]:g} m/s, "
          f"{a.runs} iniş/satır\n")
    print("| LiDAR kurulumu | Alan kapsaması | " + " | ".join(f"{d * 100:.0f} cm taş görüldü" for d in DIAMETERS) + " |")
    print("|---|---|" + "---|" * len(DIAMETERS))
    for name, cov, seen in study(a.runs, forward=fwd):
        print(f"| {name} | %{cov * 100:.0f} | " + " | ".join(f"%{seen[d] * 100:.0f}" for d in DIAMETERS) + " |")


if __name__ == "__main__":
    main()

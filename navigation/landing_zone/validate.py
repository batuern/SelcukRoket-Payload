"""Monte Carlo doğrulama: birçok rastgele iniş, gerçek değerlerle karşılaştırma, grafikler.

    python -m navigation.landing_zone.validate                 # 25 koşu/senaryo
    python -m navigation.landing_zone.validate --runs 50 --out sonuc/

Her senaryo farklı rüzgâr, salınım fazı, gürültü ve taş konumlarıyla tekrarlanır.
Ölçülen: eğim hatası, engel yakalama oranı, sahte engel oranı, YANLIŞ SEÇİM oranı
(seçilen bölgede gerçekte engel var ya da eğim > 10°), bölge kapsaması, IMU açı hatası.
"""
import argparse
import json
import math
import os
import random

from navigation.landing_zone.fusion import OK
from navigation.landing_zone.scenario import Config, Rock, Terrain, run, zone_truth

SCENARIOS = {
    "Düz çimen (2°, 2 cm)": dict(slope=2, rough=0.02, rocks=0),
    "Eğimli (7°)": dict(slope=7, rough=0.02, rocks=0),
    "Dik yamaç (14°)": dict(slope=14, rough=0.02, rocks=0),
    "Taşlı (0.5 m taşlar)": dict(slope=2, rough=0.02, rocks=3),
    "Pürüzlü tarla (8 cm)": dict(slope=2, rough=0.08, rocks=0),
}
# (menzil m, 1σ gürültü m). SF30/D: takımın COTS listesindeki LiDAR (Notion, 10 Ara);
# ±5 cm doğruluk (< 500 ölçüm/s) -> 1σ ~ 3 cm alındı.
LIDARS = {"TFmini Plus (12 m)": (12.0, 0.03), "LIDAR-Lite v3HP (40 m)": (40.0, 0.03),
          "LightWare SF30/D (200 m)": (200.0, 0.03)}
# LSM6DSV32X (görev yükü kartı, 15 Ara revizyonu; önceki LSM6DSOX) ve MPU6050: hiçbirinde manyetometre yok.
IMUS = {"LSM6DSV32X/MPU6050 (manyetometresiz)": False, "Manyetometreli IMU": True}
# Şartname 4.2.8: görev yükü iniş hızı 9-20 m/s
DESCENT_MPS = (9.0, 20.0)
# LiDAR'ın açılacağı irtifa: menzilden yüksek açmak anlamsız, 150 m üstü kararı uzatmaz
def start_alt(lidar_m):
    return max(60.0, min(lidar_m, 150.0))
CONFIGS = {f"{ln} + {im}": (lm, mag) for im, mag in IMUS.items() for ln, lm in LIDARS.items()}


def make(scn, seed, land_guess):
    r = random.Random(seed)
    rocks = []
    for _ in range(scn["rocks"]):
        rocks.append(Rock(land_guess[0] + r.uniform(-8, 8), land_guess[1] + r.uniform(-8, 8),
                          r.uniform(0.4, 0.8), r.uniform(0.4, 0.7)))
    ang = r.uniform(0, 2 * math.pi)
    return Terrain(scn["slope"] * math.cos(ang), scn["slope"] * math.sin(ang), scn["rough"], rocks, seed)


def one(scn, lidar, seed, use_mag=False, descent=DESCENT_MPS):
    lidar_m, noise = lidar if isinstance(lidar, tuple) else (lidar, 0.03)
    r = random.Random(seed * 7 + 1)
    cfg = Config(lidar_max_m=lidar_m, lidar_noise_m=noise, start_alt_m=start_alt(lidar_m),
                 seed=seed, use_mag=use_mag, descent_mps=r.uniform(*descent),
                 wind_mps=(r.uniform(-3, 3), r.uniform(-3, 3)),
                 swing_deg=(r.uniform(5, 15), r.uniform(5, 15)),
                 swing_hz=(r.uniform(0.4, 0.7), r.uniform(0.35, 0.6)))
    # iniş noktası ~ rüzgâr × süre (taşları onun çevresine koymak için)
    t_fall = cfg.start_alt_m / cfg.descent_mps
    land = (cfg.wind_mps[0] * t_fall, cfg.wind_mps[1] * t_fall)
    ter = make(scn, seed, land)
    out = run(ter, cfg)
    rows = []
    for z in out["zones"]:
        true_slope, true_obs = zone_truth(ter, z, out["land"])
        rows.append(dict(zone=z.zone, est_slope=z.slope_deg, true_slope=true_slope,
                         est_obs=z.obstacle, true_obs=true_obs, flat=z.flatness))
    res = out["result"]
    wrong = False
    if res.status == OK:
        sel = next(r_ for r_ in rows if r_["zone"] == res.zone)
        wrong = sel["true_obs"] or sel["true_slope"] > 10
    imu = [max(abs(a), abs(b)) for t, a, b in out["imu_err"] if t > 2.0]
    # Taş başına: LiDAR taşın üstüne yakından (<= 15 m) en az 2 kez düştü mü, düştüyse yakalandı mı
    from navigation.landing_zone.terrain_lidar import FINE_RANGE_M, ground_point, valid
    near = [ground_point(s_) for s_ in out["samples"]
            if valid(s_, lidar_m) and s_.distance_m <= FINE_RANGE_M]
    lx, ly = out["land"]
    rock_rows = []
    for rk in ter.rocks:
        hits = sum(1 for p in near if math.hypot(p[0] - rk.x, p[1] - rk.y) < rk.radius * 0.8)
        zone = next((z for z in out["zones"]
                     if abs(lx + z.east_m - rk.x) <= 3 and abs(ly + z.north_m - rk.y) <= 3), None)
        rock_rows.append(dict(sampled=hits >= 2, detected=bool(zone and zone.obstacle)))
    return dict(rows=rows, rocks=rock_rows, status=res.status, zone=res.zone, score=res.score, label=res.label,
                wrong=wrong, imu_mean=sum(imu) / len(imu), imu_max=max(imu),
                seen=sum(1 for r_ in rows if r_["est_slope"] is not None), out=out, terrain=ter)


def summarize(results):
    s = {}
    rows = [r for res in results for r in res["rows"]]
    seen = [r for r in rows if r["est_slope"] is not None]
    s["slope_mae"] = (sum(abs(r["est_slope"] - r["true_slope"]) for r in seen) / len(seen)) if seen else None
    judged = [r for r in rows if r["est_obs"] is not None]
    pos = [r for r in judged if r["true_obs"]]
    neg = [r for r in judged if not r["true_obs"]]
    s["obs_detect"] = sum(r["est_obs"] for r in pos) / len(pos) if pos else None
    s["false_obs"] = sum(r["est_obs"] for r in neg) / len(neg) if neg else None
    rk = [r for res in results for r in res["rocks"]]
    sampled = [r for r in rk if r["sampled"]]
    s["rock_sampled"] = len(sampled) / len(rk) if rk else None
    s["rock_detect_if_sampled"] = sum(r["detected"] for r in sampled) / len(sampled) if sampled else None
    s["wrong_sel"] = sum(r["wrong"] for r in results) / len(results)
    s["ok_rate"] = sum(r["status"] == OK for r in results) / len(results)
    s["zones_seen"] = sum(r["seen"] for r in results) / len(results)
    s["imu_mean"] = sum(r["imu_mean"] for r in results) / len(results)
    s["imu_max"] = max(r["imu_max"] for r in results)
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=25)
    ap.add_argument("--out", default="validation_out")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    table, keep = {}, {}
    for lname, (lm, mag) in CONFIGS.items():
        for sname, scn in SCENARIOS.items():
            res = [one(scn, lm, seed, mag) for seed in range(args.runs)]
            table[(lname, sname)] = summarize(res)
            keep[(lname, sname)] = res
            s = table[(lname, sname)]
            def pct(x):
                return "-" if x is None else f"{x:.0%}"
            print(f"{lname:48s} | {sname:22s} | eğim hatası {s['slope_mae']:.1f}° "
                  f"| taş görüldü {pct(s['rock_sampled'])}, görülünce yakalandı {pct(s['rock_detect_if_sampled'])} "
                  f"| sahte engel {pct(s['false_obs'])} | yanlış seçim {pct(s['wrong_sel'])} "
                  f"| karar {pct(s['ok_rate'])} | bölge {s['zones_seen']:.1f}/9")
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump({f"{k[0]} | {k[1]}": v for k, v in table.items()}, f, ensure_ascii=False, indent=2)
    try:
        from navigation.landing_zone import validate_plots
        validate_plots.plot_all(table, keep, args.out)
        print(f"Grafikler: {args.out}/")
    except ImportError as e:
        print(f"Grafik atlandı ({e}); pip install matplotlib")


if __name__ == "__main__":
    main()

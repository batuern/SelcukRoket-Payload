"""Gerçekçi iniş senaryosu simülatörü: donanım olmadan uçtan uca doğrulama.

Simüle edilenler:
- Arazi: eğimli düzlem + pürüzlülük (çimen/toprak) + taşlar / çalılar (engeller)
- Paraşütle iniş: sabit hızla, varsayılan 12 m/s (şartname 4.2.8: görev yükü 9-20 m/s),
  rüzgârla yatay sürüklenme
- Sarkaç salınımı: iki eksende, farklı frekans ve genlikte
- IMU: gerçek dönüşten üretilen ivme/jiro + gürültü + bias -> complementary filtre
- LiDAR: tek noktalı, menzil sınırlı (12 / 40 / 200 m), mesafeyle artan gürültü, rastgele kopma
- GNSS: 1 Hz, 2.5 m CEP gürültü (yavaş değişen bias + beyaz gürültü)

Gerçek açılar değil, FİLTREDEN çıkan açılar kullanılır: hatalar zincir boyunca birikir.
"""
import math
import random
from dataclasses import dataclass, field

from navigation.gnss.navdata import NavFuser
from navigation.gnss.nmea import GnssFix, GnssValidator
from navigation.imu.orientation import ComplementaryFilter, ImuSample, estimate_gyro_bias
from navigation.landing_zone.fusion import LandingDecider
from navigation.landing_zone.terrain_lidar import LidarSample, analyze

LAT0, LON0 = 38.0247, 32.5069


@dataclass
class Rock:
    x: float
    y: float
    radius: float
    height: float


@dataclass
class Terrain:
    slope_x_deg: float = 0.0          # doğuya doğru yükselen eğim
    slope_y_deg: float = 0.0
    roughness_m: float = 0.02         # çimen / toprak
    rocks: list = field(default_factory=list)
    seed: int = 0

    def height(self, x, y):
        h = math.tan(math.radians(self.slope_x_deg)) * x + math.tan(math.radians(self.slope_y_deg)) * y
        # deterministik pürüzlülük: birkaç sinüs (gerçek zeminde uzamsal korelasyon var)
        r = random.Random(self.seed)
        for _ in range(4):
            kx, ky, ph = r.uniform(1, 4), r.uniform(1, 4), r.uniform(0, 6.28)
            h += self.roughness_m * 0.7 * math.sin(kx * x + ky * y + ph)
        for rk in self.rocks:
            d = math.hypot(x - rk.x, y - rk.y)
            if d < rk.radius:
                h += rk.height * math.sqrt(1 - (d / rk.radius) ** 2)
        return h

    def obstacle_in(self, x0, x1, y0, y1):
        return any(x0 - r.radius < r.x < x1 + r.radius and y0 - r.radius < r.y < y1 + r.radius
                   and r.height > 0.3 for r in self.rocks)


@dataclass
class Config:
    start_alt_m: float = 60.0
    descent_mps: float = 12.0        # şartname 4.2.8: görev yükü iniş hızı 9-20 m/s
    wind_mps: tuple = (1.5, 0.8)
    swing_deg: tuple = (12.0, 9.0)     # roll, pitch genliği
    swing_hz: tuple = (0.55, 0.42)
    yaw_rate_dps: float = 15.0
    imu_rate: int = 100
    lidar_rate: int = 100
    lidar_max_m: float = 12.0
    lidar_noise_m: float = 0.03       # TFmini Plus 1σ < 3 cm; uzakta 0.2%/m eklenir
    lidar_dropout: float = 0.05
    imu_noise_g: float = 0.02
    imu_noise_dps: float = 0.3
    gyro_bias_dps: tuple = (0.8, -0.5, 0.3)
    gnss_cep_m: float = 2.5
    use_mag: bool = False             # False: yaw sadece jiro (MPU6050), başlangıç yönü bilinmez
    seed: int = 1


def _euler_rates_to_body(roll, pitch, droll, dpitch, dyaw):
    """Euler açı türevleri -> gövde açısal hızı (p, q, r), radyan."""
    p = droll - math.sin(pitch) * dyaw
    q = math.cos(roll) * dpitch + math.sin(roll) * math.cos(pitch) * dyaw
    r = -math.sin(roll) * dpitch + math.cos(roll) * math.cos(pitch) * dyaw
    return p, q, r


def _ray_distance(terrain, px, py, pz, ux, uy, uz, max_m):
    """Işın boyunca zemine mesafe (ikili arama). Menzil dışıysa None."""
    def above(t):
        return pz + t * uz > terrain.height(px + t * ux, py + t * uy)
    if above(max_m * 1.5):
        return None
    lo, hi = 0.0, max_m * 1.5
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if above(mid) else (lo, mid)
    return lo if lo <= max_m else None


def run(terrain, cfg=Config()):
    """Bir iniş simüle eder. Dönüş: dict (tahmin edilen bölgeler, karar, gerçekler, hatalar)."""
    rng = random.Random(cfg.seed)
    dt = 1.0 / cfg.imu_rate
    ph = (rng.uniform(0, 6.28), rng.uniform(0, 6.28))
    # GNSS hatası: yavaş değişen bias (CEP'in çoğu) + küçük beyaz gürültü
    sigma = cfg.gnss_cep_m / 1.1774
    gbias = [rng.gauss(0, sigma * 0.9), rng.gauss(0, sigma * 0.9)]

    calib = []
    for k in range(200):                       # rampada 2 s hareketsiz: bias kalibrasyonu
        calib.append(ImuSample(-2.0 + k * dt, rng.gauss(0, cfg.imu_noise_g), rng.gauss(0, cfg.imu_noise_g),
                               1 + rng.gauss(0, cfg.imu_noise_g),
                               *(b + rng.gauss(0, cfg.imu_noise_dps) for b in cfg.gyro_bias_dps)))
    filt = ComplementaryFilter(gyro_bias=estimate_gyro_bias(calib))
    for s in calib[-50:]:
        filt.update(s)
    fuser, validator = NavFuser(), GnssValidator()

    samples, truth_err = [], []
    x = y = 0.0
    alt = cfg.start_alt_m
    t, yaw = 0.0, rng.uniform(0, 360)
    land_x = land_y = 0.0
    while alt > 0.5:
        ramp = min(1.0, t / 2.0)            # salınım paraşüt açıldıktan sonra 2 s'de oturur
        a_r = ramp * math.radians(cfg.swing_deg[0]) * math.sin(2 * math.pi * cfg.swing_hz[0] * t + ph[0])
        a_p = ramp * math.radians(cfg.swing_deg[1]) * math.sin(2 * math.pi * cfg.swing_hz[1] * t + ph[1])
        d_r = ramp * math.radians(cfg.swing_deg[0]) * 2 * math.pi * cfg.swing_hz[0] * math.cos(2 * math.pi * cfg.swing_hz[0] * t + ph[0])
        d_p = ramp * math.radians(cfg.swing_deg[1]) * 2 * math.pi * cfg.swing_hz[1] * math.cos(2 * math.pi * cfg.swing_hz[1] * t + ph[1])
        yaw = (yaw + cfg.yaw_rate_dps * dt) % 360
        p, q, r = _euler_rates_to_body(a_r, a_p, d_r, d_p, math.radians(cfg.yaw_rate_dps))
        # ivmeölçer: yerçekimi (gövde çerçevesinde) + gürültü (sabit hızla iniş: net ivme ~0)
        acc = (-math.sin(a_p), math.sin(a_r) * math.cos(a_p), math.cos(a_r) * math.cos(a_p))
        imu = ImuSample(t, *(v + rng.gauss(0, cfg.imu_noise_g) for v in acc),
                        *(math.degrees(w) + b + rng.gauss(0, cfg.imu_noise_dps)
                          for w, b in zip((p, q, r), cfg.gyro_bias_dps)))
        o = filt.update(imu)
        fuser.add_orientation(o)
        truth_err.append((t, o.roll - math.degrees(a_r), o.pitch - math.degrees(a_p)))

        if int(round(t * cfg.imu_rate)) % cfg.imu_rate == 0:        # 1 Hz GNSS
            e = gbias[0] + rng.gauss(0, sigma * 0.3)
            n = gbias[1] + rng.gauss(0, sigma * 0.3)
            lat = LAT0 + math.degrees((y + n) / 6371000.0)
            lon = LON0 + math.degrees((x + e) / (6371000.0 * math.cos(math.radians(LAT0))))
            fuser.add_fix(validator.check(GnssFix(t, latitude=lat, longitude=lon, altitude=1020 + alt,
                                                  fix_quality=1, num_sv=10, hdop=0.9)))

        # LiDAR: GERÇEK açıyla ölçülür, FİLTRE açısıyla zemine izdüşürülür
        phi, th, ps = a_r, a_p, math.radians(yaw)
        ux = -(math.cos(ps) * math.sin(th) * math.cos(phi) + math.sin(ps) * math.sin(phi))
        uy = -(math.sin(ps) * math.sin(th) * math.cos(phi) - math.cos(ps) * math.sin(phi))
        uz = -(math.cos(th) * math.cos(phi))
        d = _ray_distance(terrain, x, y, alt, ux, uy, uz, cfg.lidar_max_m)
        if d is not None and rng.random() > cfg.lidar_dropout:
            d += rng.gauss(0, cfg.lidar_noise_m + 0.002 * d)   # 1σ tekrarlanabilirlik
        else:
            d = None
        # Konum: GNSS hızı integrali gibi, pencere içinde iyi göreli konum (küçük gürültü)
        samples.append(LidarSample(t, d, o.roll, o.pitch, yaw if cfg.use_mag else o.yaw,
                                   x + rng.gauss(0, 0.05), y + rng.gauss(0, 0.05), alt))
        x += cfg.wind_mps[0] * dt
        y += cfg.wind_mps[1] * dt
        alt -= cfg.descent_mps * dt
        t += dt
        land_x, land_y = x, y

    window = [s for s in samples if s.distance_m is not None]
    zones = analyze(samples, center=(land_x, land_y), max_range_m=cfg.lidar_max_m)
    nav = fuser.latest()
    result = LandingDecider().decide(zones, nav, t=t)
    return {"zones": zones, "result": result, "nav": nav, "samples": samples,
            "valid_lidar": len(window), "imu_err": truth_err, "land": (land_x, land_y),
            "lidar_seconds": cfg.lidar_max_m / cfg.descent_mps}


def zone_truth(terrain, zone, land, cell_m=6.0):
    """Bir bölgenin GERÇEK eğimi ve engel durumu (değerlendirme için)."""
    cx, cy = land[0] + zone.east_m, land[1] + zone.north_m
    x0, x1, y0, y1 = cx - cell_m / 2, cx + cell_m / 2, cy - cell_m / 2, cy + cell_m / 2
    slope = math.degrees(math.atan(math.hypot(math.tan(math.radians(terrain.slope_x_deg)),
                                              math.tan(math.radians(terrain.slope_y_deg)))))
    return slope, terrain.obstacle_in(x0, x1, y0, y1)

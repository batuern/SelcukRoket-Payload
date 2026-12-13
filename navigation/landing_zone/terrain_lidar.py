"""GEÇİCİ LiDAR arazi analizi — Halime'nin modülü gelene kadar.

Halime'nin görevi (LiDAR Veri İşleme / Arazi Analizi) henüz repoda yok. Landing Zone algoritmasını
gerçekçi veriyle test edebilmek için aynı çıktıyı (TerrainResult: Flatness, Obstacle, Slope,
Free Area, Sensor Confidence) üreten basit bir sürüm. Halime'nin modülü gelince bu dosya
silinir ya da onun için referans olarak kalır; Landing Zone kodu değişmez.

Yöntem:
1. Her LiDAR ölçümü IMU açıları ve görev yükü konumuyla zemin noktasına çevrilir:
       p_zemin = p_gövde + R(roll, pitch, yaw) · [0, 0, -d]
2. Noktalar görev yükünün etrafındaki ızgara bölgelere (varsayılan 3×3, 6 m) dağıtılır.
3. Her bölgede en küçük kareler düzlemi uydurulur:
       Slope    = düzlem eğimi
       Flatness = 1 - RMS(artık) / 0.20 m     (0.20 m ve üstü pürüzlülük -> 0)
       Obstacle = düzlemden 0.30 m'den yüksek nokta var mı
4. Free Area: bölge ve komşularında engel yoksa HIGH, bölgede yok ama komşuda varsa MEDIUM, bölgede varsa LOW.
5. Sensor Confidence: bölgedeki nokta sayısı ve geçerli ölçüm oranından.

Simülasyonla bulunan iki önemli düzeltme:
- Ölçüm gürültüsü (LiDAR ~3 cm + IMU açı hatası) tamamen düz zemini bile ~5 cm pürüzlü
  gösteriyor. Pürüzlülükten bu taban karesel olarak çıkarılır: sqrt(rms² - taban²).
- 15 m'den uzak ölçümler (40 m'lik LiDAR'da) eğim için kullanılır ama düzlük/engel için
  kullanılmaz: orada gürültü ve açı hatası 10 cm'yi aşıp sahte engel üretiyor.

Koordinatlar ENU (x doğu, y kuzey, z yukarı, m). Görev yükü konumu (x, y, z) pencere içinde
göreli olabilir (GNSS hızı integrali); bölge merkezleri bu çerçevede verilir.
"""
import math
from collections import defaultdict
from dataclasses import dataclass

from navigation.landing_zone.terrain import TerrainResult

LIDAR_MIN_M = 0.1
LIDAR_MAX_M = 12.0          # TFmini Plus. LIDAR-Lite v3HP için 40.
MAX_TILT_DEG = 20.0   # tek ölçüm eleme eşiği; karar askıya alma eşiği fusion.py'de 25° (bilerek farklı)
ROUGHNESS_ZERO_M = 0.20     # Flatness 0 olduğu pürüzlülük
OBSTACLE_M = 0.30
FINE_RANGE_M = 15.0         # düzlük / engel sadece bu mesafeden yakın ölçümlerle (uzakta gürültü + açı hatası büyük)
NOISE_FLOOR_M = 0.045       # LiDAR gürültüsü + IMU açı hatasının düzlüğe katkısı (simülasyonla ölçüldü)
MIN_POINTS_PER_ZONE = 8
GOOD_POINTS_PER_ZONE = 40


@dataclass(frozen=True)
class LidarSample:
    t: float
    distance_m: float | None      # None = ölçüm yok
    roll: float                   # derece (IMU, complementary filtre çıktısı)
    pitch: float
    yaw: float
    x: float                      # görev yükü konumu, m (ENU)
    y: float
    z: float                      # zemin referansına göre yükseklik (m)


def ground_point(s):
    phi, theta, psi = (math.radians(a) for a in (s.roll, s.pitch, s.yaw))
    zx = math.cos(psi) * math.sin(theta) * math.cos(phi) + math.sin(psi) * math.sin(phi)
    zy = math.sin(psi) * math.sin(theta) * math.cos(phi) - math.cos(psi) * math.sin(phi)
    zz = math.cos(theta) * math.cos(phi)
    d = s.distance_m
    return (s.x - d * zx, s.y - d * zy, s.z - d * zz)


def _tilt(s):
    c = math.cos(math.radians(s.roll)) * math.cos(math.radians(s.pitch))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def valid(s, max_m=LIDAR_MAX_M):
    return (s.distance_m is not None and LIDAR_MIN_M <= s.distance_m <= max_m
            and _tilt(s) <= MAX_TILT_DEG)


def fit_plane(pts):
    """z = a·x + b·y + c. Yetersiz yayılımda None."""
    n = len(pts)
    if n < 3:
        return None
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    mz = sum(p[2] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    syy = sum((p[1] - my) ** 2 for p in pts)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
    sxz = sum((p[0] - mx) * (p[2] - mz) for p in pts)
    syz = sum((p[1] - my) * (p[2] - mz) for p in pts)
    det = sxx * syy - sxy * sxy
    disc = math.sqrt(max(0.0, (sxx - syy) ** 2 / 4 + sxy ** 2))
    minor_std = math.sqrt(max(0.0, ((sxx + syy) / 2 - disc) / n))
    if det <= 1e-9 or minor_std < 0.15:
        return None
    a = (sxz * syy - syz * sxy) / det
    b = (syz * sxx - sxz * sxy) / det
    return a, b, mz - a * mx - b * my


def _robust_plane(pts):
    """İki geçişli: engel noktaları düzlemi bozmasın diye artığı büyük noktaları atıp yeniden uydur."""
    plane = fit_plane(pts)
    if plane is None:
        return None
    a, b, c = plane
    norm = math.sqrt(1 + a * a + b * b)
    res = [abs(p[2] - (a * p[0] + b * p[1] + c)) / norm for p in pts]
    med = sorted(res)[len(res) // 2]
    inliers = [p for p, r in zip(pts, res) if r <= max(0.10, 3 * med)]
    return fit_plane(inliers) if len(inliers) >= MIN_POINTS_PER_ZONE else plane


def analyze(samples, cell_m=6.0, grid=3, center=(0.0, 0.0), max_range_m=LIDAR_MAX_M,
            fine_range_m=FINE_RANGE_M, noise_floor_m=NOISE_FLOOR_M):
    """LiDAR penceresi -> bölge başına TerrainResult listesi.
    Bölge adları A, B, C... (soldan sağa, kuzeyden güneye). Ofset: bölge merkezinin
    görev yüküne (center) göre doğu/kuzey uzaklığı."""
    total = len(samples)
    good = [s for s in samples if valid(s, max_range_m)]
    valid_ratio = len(good) / total if total else 0.0
    half = grid * cell_m / 2
    cells = defaultdict(list)          # tüm noktalar (eğim)
    fine = defaultdict(list)           # yakın noktalar (düzlük, engel)
    for s in good:
        p = ground_point(s)
        i = int((p[0] - center[0] + half) // cell_m)
        j = int((center[1] + half - p[1]) // cell_m)
        if 0 <= i < grid and 0 <= j < grid:
            cells[(i, j)].append(p)
            if s.distance_m <= fine_range_m:
                fine[(i, j)].append(p)

    raw = {}
    for j in range(grid):
        for i in range(grid):
            pts = cells.get((i, j), [])
            plane = _robust_plane(pts) if len(pts) >= MIN_POINTS_PER_ZONE else None
            if plane is None:
                raw[(i, j)] = (None, None, None, len(pts))
                continue
            a, b, c = plane
            slope = math.degrees(math.atan(math.hypot(a, b)))
            near = fine.get((i, j), [])
            if len(near) < MIN_POINTS_PER_ZONE:
                raw[(i, j)] = (slope, None, None, len(pts))     # yakından görülmedi: düzlük/engel bilinmiyor
                continue
            local = _robust_plane(near) or plane
            a, b, c = local
            norm = math.sqrt(1 + a * a + b * b)
            res = [(p[2] - (a * p[0] + b * p[1] + c)) / norm for p in near]
            inl = [r for r in res if abs(r) <= OBSTACLE_M]
            rms = math.sqrt(sum(r * r for r in inl) / len(inl)) if inl else None
            if rms is not None:
                rms = math.sqrt(max(0.0, rms * rms - noise_floor_m ** 2))
            # tek bir gürültülü nokta engel sayılmasın: en az 2 nokta eşiği aşmalı
            obstacle = sum(1 for r in res if r > OBSTACLE_M) >= 2
            raw[(i, j)] = (slope, rms, obstacle, len(pts))

    out = []
    for j in range(grid):
        for i in range(grid):
            slope, rms, obstacle, n = raw[(i, j)]
            name = chr(ord("A") + j * grid + i)
            east = center[0] - half + (i + 0.5) * cell_m
            north = center[1] + half - (j + 0.5) * cell_m
            if slope is None:
                out.append(TerrainResult(name, sensor_confidence=_confidence(n, valid_ratio),
                                         east_m=east - center[0], north_m=north - center[1]))
                continue
            flat = max(0.0, 1.0 - rms / ROUGHNESS_ZERO_M) if rms is not None else None
            neigh = [raw.get((i + di, j + dj), (None,) * 4)[2]
                     for di in (-1, 0, 1) for dj in (-1, 0, 1) if (di, dj) != (0, 0)]
            if obstacle:
                free = "LOW"
            elif any(neigh):
                free = "MEDIUM"
            else:
                free = "HIGH"
            out.append(TerrainResult(name, round(flat, 3) if flat is not None else None, obstacle,
                                     round(slope, 2), free, _confidence(n, valid_ratio),
                                     east_m=east - center[0], north_m=north - center[1]))
    return out


def _confidence(n_points, valid_ratio):
    density = min(1.0, n_points / GOOD_POINTS_PER_ZONE)
    return round(100.0 * density * (0.5 + 0.5 * valid_ratio), 1)

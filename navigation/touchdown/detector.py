"""Yere değme tespiti: paraşütün yere değdiği anda bırakılması için.

Alparslan'ın isteği (13 Ara): "Yere değme tespitinin nasıl ve hangi verilerle yapılacağına dair
bir algoritma." Paraşüt bırakma servo/mekanik (EK-5 1.7: piroteknik yasak). Havada yanlışlıkla
bırakmak görev yükünü serbest düşüşe sokar ve iniş hızı 20 m/s'yi aşar (şartname 4.2.8), bu yüzden
"yanlış bırakma" "geç bırakma"dan çok daha kötüdür.

Kullanılan veriler (hepsi görev yükü kartında var, Aviyonik revizyon planı 15 Ara):
  LiDAR (SF30/D, yere dik)  : yere mesafe. Yerde ~montaj yüksekliği ya da en kısa menzilin
                              (0.2 m) altında kalıp ölçüm vermez.
  Basınç (BMP581)           : dikey hız. Paraşütle inişte 9-20 m/s, yerde ~0. EN AYIRT EDİCİ işaret.
  IMU (LSM6DSV32X, ±32 g)   : çarpma anındaki ivme tepesi (yere değme ~3-10 g).
  GNSS (MAX-M10S)           : yalnızca LiDAR ve basınç ikisi de arızalıyken ARM için irtifa.

Karar (3 işaretten en az 2'si):
  A. ÇARPMA      : |a| > 2.5 g, son 1.5 s içinde
  B. LiDAR YERDE : mesafe < 0.5 m, ya da son geçerli ölçüm 1.5 m'nin altındayken ölçüm kesildi
  C. DURDU       : basınçtan dikey hız |v| < 1.0 m/s, en az 0.5 s boyunca

Kilitler (hiçbiri geçmeden bırakma yok):
  1. ARM: LiDAR 10 m'nin altını görmüş olmalı ya da basınç irtifası kalkış seviyesine 15 m'den
     yakın olmalı (LiDAR arızasına karşı). Yüksekte çarpma (paraşüt açılma şoku) yok sayılır.
  2. HAVADA: geçerli LiDAR ölçümü > 3 m ise bırakma yok.
  3. HIZLI İNİŞ: son 0.3 s'de dikey hız > 4 m/s ise bırakma yok.
Yedek (sensör arızası):
  - Basınç tek başına çalışıyorsa: ARM'dan sonra "DURDU" 3 s sürerse bırakılır.
  - LiDAR ve basınç ikisi de yoksa: ARM GNSS irtifasıyla olur (kalkış noktasına göre < 25 m;
    GNSS dikey hatası ~5-10 m olduğu için pay büyük). Ondan sonra çarpma + 3 s boyunca
    hareketsizlik (ivme ~1 g VE jiroskop < 8 °/s; paraşüt altındaki salınım 20-40 °/s olduğu için
    havada sağlanmaz) yeterli sayılır.
  - LiDAR, basınç ve GNSS üçü de yoksa: bırakma YAPILMAZ (görev yükü paraşütle sürüklenebilir ama
    havada bırakma riski sıfır). Durum telemetride "bırakma yapılamıyor" olarak raporlanır.

Zaman sayacı kullanılmaz: ARM ve bırakma kararları yalnızca sensör verisine dayanır (Aviyonik
revizyon planı 4. madde, ÖTR UKB xxiii ile aynı ilke). Eski sürümdeki uçuş süresiyle ARM
(arm_after_s) bu yüzden kaldırıldı.

Hedef: yere değdikten sonra < 1 s'de bırakma, havada hiç bırakmama.
"""
from collections import deque
from dataclasses import dataclass, field

IMPACT_G = 2.5
IMPACT_WINDOW_S = 1.5
LIDAR_GROUND_M = 0.5
LIDAR_LAST_NEAR_M = 1.5
STILL_VZ_MPS = 1.0
STILL_MIN_S = 0.5
ARM_LIDAR_M = 10.0
ARM_BARO_AGL_M = 15.0
ARM_GNSS_AGL_M = 25.0         # GNSS dikey hatası ~5-10 m
AIRBORNE_LIDAR_M = 3.0
FAST_VZ_MPS = 4.0
FAST_WINDOW_S = 0.3
FALLBACK_S = 3.0
QUIET_GYRO_DPS = 8.0          # paraşüt altında salınım ~20-40 °/s; yerde ~0
VZ_WINDOW_S = 0.4


@dataclass
class Sample:
    t: float
    lidar_m: float | None = None          # None = ölçüm yok
    accel_g: tuple | None = None          # (ax, ay, az) g
    baro_alt_m: float | None = None       # deniz seviyesine göre ya da göreli, m
    gyro_dps: tuple | None = None         # (gx, gy, gz) °/s
    gnss_alt_m: float | None = None       # GNSS irtifası (m), yalnızca yedek ARM için


@dataclass
class Decision:
    release: bool
    t: float
    reasons: list = field(default_factory=list)


class TouchdownDetector:
    def __init__(self, ground_alt_m=None, gnss_ground_alt_m=None):
        """ground_alt_m: kalkış noktasının basınç irtifası (rampada ölçülür). Bilinmiyorsa None.
        gnss_ground_alt_m: kalkış noktasının GNSS irtifası (rampada ölçülür). LiDAR ve basınç
        ikisi de arızalıysa ARM için kullanılır. None ise o durumda bırakma yapılmaz."""
        self.ground_alt_m = ground_alt_m
        self.gnss_ground_alt_m = gnss_ground_alt_m
        self.imu_only_armed = False
        self.armed = False
        self.released = None
        self.last_impact_t = None
        self.last_lidar = None            # (t, m)
        self.lidar_blocked_since = None
        self.baro = deque()               # (t, alt)
        self.still_since = None
        self.fast_until = -1.0
        self.after_impact_quiet_since = None

    # --- sinyaller ---
    def _vz(self, t):
        """Basınçtan dikey hız (m/s, aşağı pozitif), son VZ_WINDOW_S'lik doğru uydurma."""
        pts = [(tt, a) for tt, a in self.baro if tt >= t - VZ_WINDOW_S]
        if len(pts) < 4 or pts[-1][0] - pts[0][0] < VZ_WINDOW_S * 0.7:
            return None
        n = len(pts)
        mt = sum(p[0] for p in pts) / n
        ma = sum(p[1] for p in pts) / n
        num = sum((p[0] - mt) * (p[1] - ma) for p in pts)
        den = sum((p[0] - mt) ** 2 for p in pts)
        return -num / den if den > 0 else None

    def update(self, s: Sample) -> Decision:
        t, why = s.t, []
        if self.released is not None:
            return Decision(True, t, ["daha önce bırakıldı"])

        # basınç
        vz = None
        if s.baro_alt_m is not None:
            self.baro.append((t, s.baro_alt_m))
            while self.baro and self.baro[0][0] < t - 2.0:
                self.baro.popleft()
            vz = self._vz(t)
        if vz is not None and vz > FAST_VZ_MPS:
            self.fast_until = t + FAST_WINDOW_S
        if vz is not None and abs(vz) < STILL_VZ_MPS:
            self.still_since = self.still_since if self.still_since is not None else t
        else:
            self.still_since = None

        # LiDAR
        lidar_ground = False
        airborne = False
        if s.lidar_m is not None:
            self.last_lidar = (t, s.lidar_m)
            self.lidar_blocked_since = None
            if s.lidar_m < LIDAR_GROUND_M:
                lidar_ground = True
            elif s.lidar_m > AIRBORNE_LIDAR_M:
                airborne = True
            if s.lidar_m < ARM_LIDAR_M:
                self.armed = True
        else:
            if self.lidar_blocked_since is None:
                self.lidar_blocked_since = t
            if self.last_lidar and self.last_lidar[1] < LIDAR_LAST_NEAR_M:
                lidar_ground = True       # en kısa menzilin altına indi / zemine dayandı

        # basınçla ARM (LiDAR arızasına karşı)
        if (not self.armed and self.ground_alt_m is not None and s.baro_alt_m is not None
                and s.baro_alt_m - self.ground_alt_m < ARM_BARO_AGL_M):
            self.armed = True

        # LiDAR ve basınç yoksa GNSS irtifasıyla ARM (yedek, zaman sayacı yok)
        if (not self.armed and self.gnss_ground_alt_m is not None and s.gnss_alt_m is not None
                and s.lidar_m is None and s.baro_alt_m is None
                and s.gnss_alt_m - self.gnss_ground_alt_m < ARM_GNSS_AGL_M):
            self.armed = self.imu_only_armed = True

        # IMU çarpma
        if s.accel_g is not None:
            g = sum(a * a for a in s.accel_g) ** 0.5
            if g > IMPACT_G and self.armed:
                self.last_impact_t = t
                self.after_impact_quiet_since = None
            else:
                rot = (sum(w * w for w in s.gyro_dps) ** 0.5) if s.gyro_dps is not None else None
                quiet = abs(g - 1.0) < 0.3 and (rot is None or rot < QUIET_GYRO_DPS)
                if self.imu_only_armed and rot is None:
                    quiet = False             # IMU-yalnız modda jiroskop şart
                if self.last_impact_t is not None and quiet:
                    self.after_impact_quiet_since = self.after_impact_quiet_since or t
                elif not quiet:
                    self.after_impact_quiet_since = None
        impact = self.last_impact_t is not None and t - self.last_impact_t <= IMPACT_WINDOW_S
        still = self.still_since is not None and t - self.still_since >= STILL_MIN_S

        if not self.armed:
            return Decision(False, t, ["ARM yok (LiDAR, basınç ya da GNSS yere yakınlık göstermedi)"])
        if airborne:
            return Decision(False, t, ["LiDAR > 3 m: havada"])
        if t < self.fast_until:
            return Decision(False, t, ["hızlı iniş sürüyor"])

        votes = []
        if impact:
            votes.append("çarpma")
        if lidar_ground:
            votes.append("LiDAR yerde")
        if still:
            votes.append("dikey hız ~0")
        if len(votes) >= 2:
            self.released = t
            return Decision(True, t, votes)

        # yedek: sensör arızası
        if self.still_since is not None and t - self.still_since >= FALLBACK_S:
            self.released = t
            return Decision(True, t, ["yedek: dikey hız 3 s boyunca ~0"])
        if (self.last_impact_t is not None and vz is None and s.lidar_m is None
                and self.after_impact_quiet_since is not None and t - self.after_impact_quiet_since >= FALLBACK_S):
            self.released = t
            return Decision(True, t, ["yedek: çarpmadan sonra 3 s hareketsiz (LiDAR + basınç yok)"])
        why = votes or ["işaret yok"]
        return Decision(False, t, why)

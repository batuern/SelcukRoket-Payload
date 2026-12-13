"""IMU'dan yönelim (roll / pitch / yaw): complementary filtre.

Neden complementary filtre:
- Jiroskop kısa vadede çok doğrudur ama integrali zamanla kayar (bias drift).
- İvmeölçer yerçekimine göre mutlak roll/pitch verir ama titreşimde ve ivmelenmede gürültülüdür.
- Filtre ikisini birleştirir: açı = α·(açı + jiro·dt) + (1-α)·ivmeölçer_açısı.
  α = τ / (τ + dt). τ ≈ 0.5 s, 100 Hz'de α ≈ 0.98 (literatürde yaygın değer).

Roket / paraşüt için iki ek koruma:
1. İVME GÜVEN KAPISI: |a| 1 g'den belirgin saparsa (paraşüt açılması, sarsıntı, serbest düşüş)
   ivmeölçer o adımda yerçekimini göstermiyordur; sadece jiroskop kullanılır.
2. BIAS KALİBRASYONU: Rampada hareketsizken jiroskop ortalaması alınır ve çıkarılır.

Yaw: Manyetometre varsa eğim-düzeltmeli pusula ile düzeltilir. Yoksa sadece jiroskop integralidir
ve zamanla kayar; çıktıda yaw_source="gyro" olarak işaretlenir (karar algoritması buna güvenmemeli).

Eksenler (sensör çerçevesi, MPU6050 düz duruyorken): z yukarı (+1 g okur), x ileri, y sol.
Açılar derece, açısal hız derece/s, ivme g.
Sadece standart kütüphane: Pi ve masaüstünde aynı kod çalışır.
"""
import math
from dataclasses import dataclass

G_TOLERANCE = 0.15          # |a| bu kadar g'den fazla saparsa ivmeölçere güvenme
DEFAULT_TAU_S = 0.5
MAX_DT_S = 0.5              # bundan uzun boşluk: veri kesilmiş, filtreyi ivmeölçerle yeniden başlat


@dataclass(frozen=True)
class ImuSample:
    t: float                         # s (monoton)
    ax: float                        # g
    ay: float
    az: float
    gx: float                        # derece/s
    gy: float
    gz: float
    mx: float | None = None          # manyetometre (birim önemsiz, yön kullanılır)
    my: float | None = None
    mz: float | None = None


@dataclass(frozen=True)
class Orientation:
    t: float
    roll: float                      # derece, [-180, 180]
    pitch: float                     # derece, [-90, 90]
    yaw: float                       # derece, [0, 360)
    yaw_source: str                  # "mag" (mutlak) | "gyro" (kayar, güvenme)
    accel_trusted: bool              # bu adımda ivmeölçer düzeltmesi yapıldı mı
    tilt: float                      # düşeyden toplam sapma, derece


def accel_angles(ax, ay, az):
    """İvmeölçerden roll, pitch (derece). Sadece yerçekimi varken doğru."""
    roll = math.degrees(math.atan2(ay, az))
    pitch = math.degrees(math.atan2(-ax, math.hypot(ay, az)))
    return roll, pitch


def tilt_compensated_heading(mx, my, mz, roll_deg, pitch_deg):
    """Eğim düzeltmeli manyetik yön (derece, 0-360). Manyetik sapma (declination) eklenmez."""
    r, p = math.radians(roll_deg), math.radians(pitch_deg)
    xh = mx * math.cos(p) + my * math.sin(r) * math.sin(p) + mz * math.cos(r) * math.sin(p)
    yh = my * math.cos(r) - mz * math.sin(r)
    return math.degrees(math.atan2(-yh, xh)) % 360.0


def _wrap180(a):
    return (a + 180.0) % 360.0 - 180.0


def yaw_for_packet(yaw_deg):
    """Protokoldeki YAW alanı i16 × 0.01° (en fazla ±327.67°): 0-360 sığmaz.
    Pakete [-180, 180) aralığında gönderilir; GCS isterse 0-360'a çevirir (yaw % 360).
    (Sümeyra'nın sorusu, GCS README "Ekipten beklenen cevaplar" Elif #3)"""
    return (yaw_deg + 180.0) % 360.0 - 180.0


def tilt_from(roll_deg, pitch_deg):
    c = math.cos(math.radians(roll_deg)) * math.cos(math.radians(pitch_deg))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def estimate_gyro_bias(samples):
    """Hareketsiz durumdaki örneklerden jiroskop bias'ı (gx, gy, gz)."""
    if not samples:
        return (0.0, 0.0, 0.0)
    n = len(samples)
    return (sum(s.gx for s in samples) / n, sum(s.gy for s in samples) / n,
            sum(s.gz for s in samples) / n)


class ComplementaryFilter:
    def __init__(self, tau_s=DEFAULT_TAU_S, gyro_bias=(0.0, 0.0, 0.0), g_tolerance=G_TOLERANCE):
        self.tau = tau_s
        self.bias = gyro_bias
        self.g_tol = g_tolerance
        self._state = None           # (t, roll, pitch, yaw)

    def reset(self):
        self._state = None

    def _init(self, s):
        roll, pitch = accel_angles(s.ax, s.ay, s.az)
        if s.mx is not None:
            yaw, src = tilt_compensated_heading(s.mx, s.my, s.mz, roll, pitch), "mag"
        else:
            yaw, src = 0.0, "gyro"
        self._state = (s.t, roll, pitch, yaw)
        return Orientation(s.t, roll, pitch, yaw, src, True, tilt_from(roll, pitch))

    def update(self, s):
        if self._state is None or not (0 < s.t - self._state[0] <= MAX_DT_S):
            return self._init(s)
        t0, roll, pitch, yaw = self._state
        dt = s.t - t0
        p = math.radians(s.gx - self.bias[0])
        q = math.radians(s.gy - self.bias[1])
        r = math.radians(s.gz - self.bias[2])

        # Jiroskop: gövde açısal hızından Euler açısı türevleri (küçük açı varsayımı YOK)
        phi, theta = math.radians(roll), math.radians(pitch)
        cos_t = math.cos(theta)
        if abs(cos_t) < 1e-3:            # pitch ±90°: yaw/roll tanımsız, en az kötü yaklaşım
            cos_t = math.copysign(1e-3, cos_t)
        phi_dot = p + (q * math.sin(phi) + r * math.cos(phi)) * math.tan(theta)
        theta_dot = q * math.cos(phi) - r * math.sin(phi)
        psi_dot = (q * math.sin(phi) + r * math.cos(phi)) / cos_t
        roll_g = roll + math.degrees(phi_dot) * dt
        pitch_g = pitch + math.degrees(theta_dot) * dt
        yaw_g = yaw + math.degrees(psi_dot) * dt

        alpha = self.tau / (self.tau + dt)
        g_norm = math.sqrt(s.ax ** 2 + s.ay ** 2 + s.az ** 2)
        trusted = abs(g_norm - 1.0) <= self.g_tol
        if trusted:
            roll_a, pitch_a = accel_angles(s.ax, s.ay, s.az)
            # açı farkını sarmalı al: 179° ile -179° arası 2° fark
            roll = roll_g + (1 - alpha) * _wrap180(roll_a - roll_g)
            pitch = pitch_g + (1 - alpha) * (pitch_a - pitch_g)
        else:
            roll, pitch = roll_g, pitch_g
        roll = _wrap180(roll)
        pitch = max(-90.0, min(90.0, pitch))

        if s.mx is not None:
            heading = tilt_compensated_heading(s.mx, s.my, s.mz, roll, pitch)
            yaw = yaw_g + (1 - alpha) * _wrap180(heading - yaw_g)
            src = "mag"
        else:
            yaw, src = yaw_g, "gyro"
        yaw %= 360.0

        self._state = (s.t, roll, pitch, yaw)
        return Orientation(s.t, roll, pitch, yaw, src, trusted, tilt_from(roll, pitch))

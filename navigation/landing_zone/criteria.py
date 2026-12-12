"""Kriter başına 0-100 skor ve SAFE / RISKY / UNSAFE etiketi.

Eşikler "Güvenli İniş Bölgesi Kriterleri — İlk Teknik Liste" (23 Kasım) raporundan, yeni
kamerasız mimariye (Halime'nin Flatness/Obstacle/Slope/FreeArea çıktısı) uyarlandı.
Hepsi İLK ÖNERİDİR; saha testinde güncellenecek. Değiştirmek için sadece THRESHOLDS.
"""
from dataclasses import dataclass

SAFE, RISKY, UNSAFE = "SAFE", "RISKY", "UNSAFE"
_ORDER = {SAFE: 0, RISKY: 1, UNSAFE: 2}
UNKNOWN_SCORE = 50.0


@dataclass(frozen=True)
class Thresholds:
    # Düzlük 0-1 (Halime). Rapordaki 10 / 20 cm pürüzlülüğe karşılık gelecek şekilde
    # Halime ile birlikte kalibre edilmeli.
    flatness_safe: float = 0.80
    flatness_unsafe: float = 0.50
    # Eğim (derece)
    slope_safe_deg: float = 5.0
    slope_unsafe_deg: float = 10.0
    # Engel yüksekliği (m), sadece Halime yükseklik verirse
    obstacle_safe_m: float = 0.10
    obstacle_unsafe_m: float = 0.30
    # Engelsiz yarıçap (m): paraşüt + GNSS %95 hatası + sürüklenme
    area_safe_m: float = 10.0
    area_unsafe_m: float = 5.0
    # Sensör güvenilirliği (0-100)
    confidence_safe: float = 70.0
    confidence_unsafe: float = 40.0


THRESHOLDS = Thresholds()
FREE_AREA_SCORES = {"HIGH": (100.0, SAFE), "MEDIUM": (60.0, RISKY), "LOW": (0.0, UNSAFE)}


def worst(*labels):
    return max(labels, key=_ORDER.__getitem__)


def _clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


def flatness(value, t=THRESHOLDS):
    if value is None:
        return UNKNOWN_SCORE, RISKY
    v = max(0.0, min(1.0, value))
    label = SAFE if v >= t.flatness_safe else RISKY if v >= t.flatness_unsafe else UNSAFE
    return v * 100.0, label


def slope(slope_deg, t=THRESHOLDS):
    if slope_deg is None:
        return UNKNOWN_SCORE, RISKY
    s = abs(slope_deg)
    if s > t.slope_unsafe_deg:
        return 0.0, UNSAFE
    score = _clamp(100.0 * (1.0 - s / t.slope_unsafe_deg))
    return score, (SAFE if s <= t.slope_safe_deg else RISKY)


def obstacle_free(obstacle, height_m=None, t=THRESHOLDS):
    """Engel YES -> UNSAFE (veto). Yükseklik verildiyse kademeli: 10-30 cm RISKY."""
    if height_m is not None:
        if height_m <= t.obstacle_safe_m:
            return 100.0, SAFE
        if height_m <= t.obstacle_unsafe_m:
            span = t.obstacle_unsafe_m - t.obstacle_safe_m
            return _clamp(100.0 * (t.obstacle_unsafe_m - height_m) / span), RISKY
        return 0.0, UNSAFE
    if obstacle is None:
        return UNKNOWN_SCORE, RISKY
    return (0.0, UNSAFE) if obstacle else (100.0, SAFE)


def free_area(value, t=THRESHOLDS):
    """HIGH / MEDIUM / LOW ya da engelsiz yarıçap (m)."""
    if value is None:
        return UNKNOWN_SCORE, RISKY
    if isinstance(value, str):
        return FREE_AREA_SCORES.get(value.upper(), (UNKNOWN_SCORE, RISKY))
    if value < t.area_unsafe_m:
        return 0.0, UNSAFE
    span = t.area_safe_m - t.area_unsafe_m
    score = _clamp(100.0 * (value - t.area_unsafe_m) / span)
    return score, (SAFE if value >= t.area_safe_m else RISKY)


def confidence(value, t=THRESHOLDS):
    if value is None:
        return UNKNOWN_SCORE, RISKY
    v = _clamp(value)
    label = SAFE if v >= t.confidence_safe else RISKY if v >= t.confidence_unsafe else UNSAFE
    return v, label

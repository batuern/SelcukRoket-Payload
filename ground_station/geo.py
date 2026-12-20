"""Konum hesapları: mesafe, yön, harita koordinatı. İnternet ve harita servisi gerekmez."""
import json
import math
import os

EARTH_M = 6371000.0            # ortalama dünya yarıçapı
DIRECTIONS = ["K", "KD", "D", "GD", "G", "GB", "B", "KB"]
MIN_STEP_M = 2.0               # iz çizerken bundan az kıpırdama GPS oynamasıdır, yeni nokta eklenmez


def distance_m(a, b):
    """İki (enlem, boylam) arası kuş uçuşu mesafe (haversine formülü)."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_M * math.asin(math.sqrt(h))


def bearing_deg(a, b):
    """a'dan b'ye bakış yönü: 0 kuzey, 90 doğu (GERÇEK kuzey, pusulanın manyetik kuzeyi birkaç derece farklı)."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    x = math.sin(lon2 - lon1) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return math.degrees(math.atan2(x, y)) % 360


def direction(bearing):
    return DIRECTIONS[round(bearing / 45) % 8]


def to_xy(origin, point):
    """(doğu m, kuzey m). Dünya düz kabul edilir: birkaç on km'lik alanda hata önemsiz."""
    lat0, lon0 = origin
    return (math.radians(point[1] - lon0) * EARTH_M * math.cos(math.radians(lat0)),
            math.radians(point[0] - lat0) * EARTH_M)


def describe(origin, point):
    """'1250 m, yön 045° (KD)'"""
    meters = distance_m(origin, point)
    if meters < 1:
        return "aynı yerde"
    bearing = bearing_deg(origin, point)
    text = f"{meters:.0f} m" if meters < 10000 else f"{meters / 1000:.1f} km"
    return f"{text}, yön {round(bearing) % 360:03d}° ({direction(bearing)})"


def parse_position(text):
    """'38.0247, 32.5069' -> (38.0247, 32.5069). Anlaşılmıyorsa ValueError."""
    parts = text.replace(";", ",").split(",")
    if len(parts) != 2:
        raise ValueError("enlem, boylam şeklinde yaz: 38.0247, 32.5069 (ondalık için nokta)")
    try:
        lat, lon = float(parts[0]), float(parts[1])
    except ValueError:
        raise ValueError("sayı anlaşılmadı, örnek: 38.0247, 32.5069") from None
    if not (abs(lat) <= 90 and abs(lon) <= 180):         # nan da buraya düşer
        raise ValueError("enlem -90..90, boylam -180..180 arasında olmalı")
    return lat, lon


def _station_file(log_dir):
    return os.path.join(log_dir, "yer_istasyonu.json")


def save_station(log_dir, position):
    os.makedirs(log_dir, exist_ok=True)
    with open(_station_file(log_dir), "w", encoding="utf-8") as f:
        json.dump({"lat": position[0], "lon": position[1]}, f)


def load_station(log_dir):
    """Daha önce girilen yer istasyonu konumu. Yoksa ya da dosya bozuksa None."""
    try:
        with open(_station_file(log_dir), encoding="utf-8") as f:
            data = json.load(f)
        return parse_position(f"{data['lat']}, {data['lon']}")
    except (OSError, ValueError, KeyError, TypeError):
        return None


class Track:
    """Bir kaynağın izi. Konum geçersizken ya da veri kesilince iz kopar (None eklenir)."""

    def __init__(self):
        self.points = []                                 # (enlem, boylam) ya da None
        self._last = None                                # ize eklenen son nokta

    def add(self, row, gap=False):
        valid = row["valid_fix"] and row["lat"] is not None and row["lon"] is not None
        if (gap or not valid) and self.points and self.points[-1] is not None:
            self.points.append(None)
        if not valid:
            return
        point = (row["lat"], row["lon"])
        if self._last is None or self.points[-1] is None or distance_m(self._last, point) >= MIN_STEP_M:
            self.points.append(point)
            self._last = point

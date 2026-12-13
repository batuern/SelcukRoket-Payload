"""NMEA 0183 ayrıştırma ve GNSS veri doğrulama.

Desteklenen cümleler (u-blox NEO-M8/M9 gibi alıcıların varsayılan çıktısı):
    GGA  konum, irtifa (deniz seviyesi), fix kalitesi, uydu sayısı, HDOP
    RMC  durum (A geçerli / V geçersiz), yer hızı, rota, tarih
Talker önekinden bağımsız: GP (GPS), GN (karma), GL, GA, BD hepsi kabul edilir.

Kural: Geçersiz ya da bilinmeyen değer None olur; 0 ile doldurulmaz. "0.0, 0.0" konum,
fix yokken bazı alıcıların gönderdiği sahte değerdir ve geçersiz sayılır.
"""
import math
from dataclasses import dataclass, field

KNOTS_TO_MPS = 0.514444
EARTH_R_M = 6371000.0

# Doğrulama eşikleri (ilk öneri; saha testinde güncellenecek)
MIN_SATELLITES = 6          # 4 matematiksel alt sınır; 6 altında konum güvenilmez
MAX_HDOP = 5.0              # 1 çok iyi, 2-5 kabul, > 5 zayıf
MAX_SPEED_MPS = 100.0       # ardışık iki fix arası bundan hızlı sıçrama = hatalı konum
MAX_AGE_S = 2.0             # bundan eski fix kullanılmaz

FIX_QUALITY = {0: "yok", 1: "GPS", 2: "DGPS", 4: "RTK fixed", 5: "RTK float", 6: "tahmini"}


def checksum_ok(sentence):
    """'$GNGGA,...*5B' -> XOR sağlaması doğru mu."""
    s = sentence.strip()
    if not s.startswith("$") or "*" not in s:
        return False
    body, _, given = s[1:].partition("*")
    calc = 0
    for ch in body:
        calc ^= ord(ch)
    try:
        return calc == int(given[:2], 16)
    except ValueError:
        return False


def with_checksum(body):
    """Test / simülasyon için: '$' ve '*hh' ekler."""
    calc = 0
    for ch in body:
        calc ^= ord(ch)
    return f"${body}*{calc:02X}"


def _latlon(value, hemi, deg_digits):
    if not value or not hemi:
        return None
    try:
        deg = float(value[:deg_digits])
        minutes = float(value[deg_digits:])
    except ValueError:
        return None
    out = deg + minutes / 60.0
    return -out if hemi in ("S", "W") else out


def _float(x):
    try:
        return float(x) if x != "" else None
    except ValueError:
        return None


def _int(x):
    try:
        return int(x) if x != "" else None
    except ValueError:
        return None


def parse(sentence):
    """Tek NMEA cümlesi -> dict ya da None (bilinmeyen tip / bozuk sağlama)."""
    if not checksum_ok(sentence):
        return None
    fields = sentence.strip()[1:].split("*")[0].split(",")
    kind = fields[0][2:]
    if kind == "GGA" and len(fields) >= 10:
        return {
            "kind": "GGA",
            "utc": fields[1] or None,
            "latitude": _latlon(fields[2], fields[3], 2),
            "longitude": _latlon(fields[4], fields[5], 3),
            "fix_quality": _int(fields[6]) or 0,
            "num_sv": _int(fields[7]),
            "hdop": _float(fields[8]),
            "altitude": _float(fields[9]),
        }
    if kind == "RMC" and len(fields) >= 10:
        knots = _float(fields[7])
        return {
            "kind": "RMC",
            "utc": fields[1] or None,
            "status_ok": fields[2] == "A",
            "latitude": _latlon(fields[3], fields[4], 2),
            "longitude": _latlon(fields[5], fields[6], 3),
            "speed_mps": knots * KNOTS_TO_MPS if knots is not None else None,
            "course_deg": _float(fields[8]),
            "date": fields[9] or None,
        }
    return None


def distance_m(lat1, lon1, lat2, lon2):
    """İki nokta arası yer yüzeyi mesafesi (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R_M * math.asin(math.sqrt(a))


def offset_m(lat0, lon0, lat, lon):
    """(lat0, lon0)'a göre doğu, kuzey (m). Birkaç km içinde yeterince doğru."""
    east = math.radians(lon - lon0) * EARTH_R_M * math.cos(math.radians(lat0))
    north = math.radians(lat - lat0) * EARTH_R_M
    return east, north


@dataclass
class GnssFix:
    t: float                              # alındığı an (monoton saat, s)
    utc: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    altitude: float | None = None         # m, deniz seviyesine göre
    fix_quality: int = 0
    num_sv: int | None = None
    hdop: float | None = None
    speed_mps: float | None = None
    course_deg: float | None = None
    valid: bool = False
    reasons: list = field(default_factory=list)   # geçersizse nedenleri


class GnssValidator:
    """Ardışık fix'leri doğrular. Sıçrama kontrolü için son GEÇERLİ fix'i hatırlar."""

    def __init__(self, min_sv=MIN_SATELLITES, max_hdop=MAX_HDOP, max_speed=MAX_SPEED_MPS):
        self.min_sv, self.max_hdop, self.max_speed = min_sv, max_hdop, max_speed
        self.last_valid = None

    def check(self, fix):
        r = []
        if fix.fix_quality == 0:
            r.append("fix yok")
        if fix.latitude is None or fix.longitude is None:
            r.append("konum yok")
        elif not (-90 <= fix.latitude <= 90 and -180 <= fix.longitude <= 180):
            r.append("aralık dışı")
        elif abs(fix.latitude) < 1e-6 and abs(fix.longitude) < 1e-6:
            r.append("0,0 konum")
        if fix.num_sv is not None and fix.num_sv < self.min_sv:
            r.append(f"az uydu ({fix.num_sv})")
        if fix.hdop is not None and fix.hdop > self.max_hdop:
            r.append(f"HDOP yüksek ({fix.hdop})")
        if not r and self.last_valid is not None:
            dt = fix.t - self.last_valid.t
            d = distance_m(self.last_valid.latitude, self.last_valid.longitude,
                           fix.latitude, fix.longitude)
            if dt > 0 and d / dt > self.max_speed:
                r.append(f"sıçrama ({d:.0f} m / {dt:.1f} s)")
        fix.reasons = r
        fix.valid = not r
        if fix.valid:
            self.last_valid = fix
        return fix


class NmeaStream:
    """Satır satır NMEA alır, aynı UTC epoch'una ait GGA + RMC'yi tek GnssFix'te birleştirir.
    GGA geldiğinde (konum + kalite) fix tamamlanmış sayılır ve doğrulanıp döndürülür."""

    def __init__(self, validator=None):
        self.validator = validator or GnssValidator()
        self._rmc = None
        self.bad_checksum = 0

    def feed(self, line, t):
        line = line.strip()
        if not line.startswith("$"):
            return None
        msg = parse(line)
        if msg is None:
            if not checksum_ok(line):
                self.bad_checksum += 1
            return None
        if msg["kind"] == "RMC":
            self._rmc = msg
            return None
        fix = GnssFix(t=t, utc=msg["utc"], latitude=msg["latitude"], longitude=msg["longitude"],
                      altitude=msg["altitude"], fix_quality=msg["fix_quality"],
                      num_sv=msg["num_sv"], hdop=msg["hdop"])
        rmc, self._rmc = self._rmc, None
        if rmc and rmc["utc"] == msg["utc"]:
            fix.speed_mps, fix.course_deg = rmc["speed_mps"], rmc["course_deg"]
            if not rmc["status_ok"]:
                fix.fix_quality = 0              # RMC "V": alıcı konumu geçersiz sayıyor
        return self.validator.check(fix)

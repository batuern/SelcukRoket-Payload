"""LiDAR arazi analizi (Halime) + IMU / GNSS (NavData) -> koordinatlı BEST LANDING ZONE.

Notion görevi "LiDAR arazi analizi + IMU / GNSS birleştirme":
- Halime'nin zone bazlı arazi analizini algoritmaya bağla       -> rank_zones()
- IMU güven koşulunu ekle (aşırı açıda kararı askıya al)        -> imu_gate()
- Seçilen bölgeyi GNSS ile koordinatlandır                       -> zone_coordinates()
- Sonucu (LandingResult) Batu'nun paket formatında ver            -> LandingResult.to_packet_fields(),
                                                                     packets.landing_zone_payload() (0x04),
                                                                     packets.science_bytes() (telsiz, 17 bayt)

Karar ASKIYA ALINDIĞINDA (status SUSPENDED) en iyi bölge gönderilmez ama son geçerli karar
`last_valid` olarak tutulur: kısa bir sarsıntı yüzünden yer istasyonu boş kalmasın.

GÜVENLİ BÖLGE YOKSA (status NO_SAFE_ZONE) yine de "en az riskli" gözlenmiş bölge, skoru 0 ve
etiketi UNSAFE olarak, koordinatıyla gönderilir (Batu ile PR #11'de kararlaştırıldı). Etiket
UNSAFE olduğu için yer istasyonunda yanlış "SAFE" görünme riski yoktur. En az riskli = önce
engel vetosu olmayan, sonra en az kriterde UNSAFE olan, sonra formül skoru en yüksek bölge.
"""
import math
from dataclasses import dataclass, field

from navigation.gnss.nmea import EARTH_R_M
from navigation.landing_zone import criteria as c
from navigation.landing_zone.score import observed, rank_zones, status_code

# IMU güven koşulu (ilk öneri)
# Not: terrain_lidar.MAX_TILT_DEG = 20° BİLEREK daha sıkıdır. O eşik tek tek LiDAR ölçümlerini
# eler (çok yatık ışın zemine eğik çarpar, mesafe ve konum hatası büyür); buradaki 25° ise
# iniş KARARININ tamamını askıya alır. Önce kötü ölçümler atılır, salınım daha da büyürse
# karar hiç verilmez.
MAX_TILT_DEG = 25.0          # görev yükü bundan fazla eğikse LiDAR ışını zemini çok yatık görür
MAX_TILT_RATE_DPS = 60.0     # hızlı salınımda (açılma şoku, dönme) ölçümler tutarsız
MAX_GNSS_AGE_S = 2.0

SUSPENDED = "SUSPENDED"      # karar askıda (IMU / GNSS güvenilmez)
NO_SAFE_ZONE = "NO_SAFE_ZONE"
OK = "OK"


def zone_coordinates(lat, lon, east_m, north_m):
    """Görev yükü konumu + bölgenin doğu/kuzey ofseti -> bölgenin enlem/boylamı."""
    dlat = math.degrees(north_m / EARTH_R_M)
    dlon = math.degrees(east_m / (EARTH_R_M * math.cos(math.radians(lat))))
    return lat + dlat, lon + dlon


def imu_gate(nav, tilt_rate_dps=None, max_tilt=MAX_TILT_DEG, max_rate=MAX_TILT_RATE_DPS):
    """Dönüş: (geçti mi, nedenler). Açı bilinmiyorsa geçmez."""
    reasons = []
    if nav is None or nav.roll is None or nav.pitch is None:
        reasons.append("IMU yok")
    else:
        cr = math.cos(math.radians(nav.roll)) * math.cos(math.radians(nav.pitch))
        tilt = math.degrees(math.acos(max(-1.0, min(1.0, cr))))
        if tilt > max_tilt:
            reasons.append(f"aşırı açı ({tilt:.0f}°)")
    if tilt_rate_dps is not None and abs(tilt_rate_dps) > max_rate:
        reasons.append(f"hızlı salınım ({tilt_rate_dps:.0f}°/s)")
    return not reasons, reasons


@dataclass
class LandingResult:
    timestamp: float
    status: str                           # OK / NO_SAFE_ZONE / SUSPENDED
    zone: str | None = None
    score: float | None = None            # 0-100
    label: str | None = None              # SAFE / RISKY / UNSAFE
    latitude: float | None = None         # seçilen bölgenin koordinatı
    longitude: float | None = None
    coordinate_source: str | None = None  # "zone" (ofsetten) | "payload" (görev yükü konumu)
    reasons: list = field(default_factory=list)
    ranking: list = field(default_factory=list)   # [(zone, score, label)]

    def to_packet_fields(self):
        """Batu'nun protokolüne giden alanlar (u8 / i32). Mevcut v0.2'de sadece LZ_SCORE var;
        diğerleri öneri (README "Protokol önerisi").

        | Durum         | lz_score | lz_status       | lz_zone       |
        |---------------|----------|-----------------|---------------|
        | OK            | 0-100    | 1/2/3           | ASCII 'A'-'I'                     |
        | NO_SAFE_ZONE  | 0        | 3 (UNSAFE)      | en az riskli bölge (yoksa 0)      |
        | SUSPENDED     | 0xFF     | 0 (bilinmiyor)  | 0                                 |
        """
        has = self.status == OK and self.score is not None
        fallback = self.status == NO_SAFE_ZONE and self.zone is not None
        if self.status == NO_SAFE_ZONE:
            score, status = 0, status_code(c.UNSAFE)
        elif has:
            score, status = round(self.score), status_code(self.label)
        else:
            score, status = 0xFF, 0
        send = has or fallback
        return {
            "lz_score": score,
            "lz_status": status,
            "lz_zone": ord(self.zone[0]) if send and self.zone else 0,
            "lz_lat_e7": round(self.latitude * 1e7) if send and self.latitude is not None else None,
            "lz_lon_e7": round(self.longitude * 1e7) if send and self.longitude is not None else None,
        }

    def gcs_fields(self):
        """Sümeyra'nın decode.py'sinin beklediği anahtarlar (landing_score, landing_status,
        landing_zone). Değer yoksa anahtar KONMAZ (GCS kuralı: eksik = NO DATA)."""
        f = self.to_packet_fields()
        out = {}
        if f["lz_score"] != 0xFF:
            out["landing_score"] = f["lz_score"]
        if f["lz_status"]:
            out["landing_status"] = {1: c.SAFE, 2: c.RISKY, 3: c.UNSAFE}[f["lz_status"]]
        if f["lz_zone"]:
            out["landing_zone"] = chr(f["lz_zone"])
        return out

    def format(self):
        if self.status == SUSPENDED or (self.status == NO_SAFE_ZONE and self.zone is None):
            head = ("Karar askıda: " if self.status == SUSPENDED else "Güvenli bölge yok: ")
            return head + ", ".join(self.reasons)
        if self.status == NO_SAFE_ZONE:
            lines = ["GÜVENLİ BÖLGE YOK - en az riskli bölge", f"Zone:      {self.zone} (UNSAFE)"]
            if self.latitude is not None:
                lines += [f"Latitude:  {self.latitude:.6f}", f"Longitude: {self.longitude:.6f}"]
            lines.append("Not:       " + ", ".join(self.reasons))
            return "\n".join(lines)
        lines = ["BEST LANDING ZONE", f"Zone:      {self.zone}"]
        if self.latitude is not None:
            lines += [f"Latitude:  {self.latitude:.6f}", f"Longitude: {self.longitude:.6f}"]
        else:
            lines.append("Konum:     bilinmiyor (GNSS yok)")
        lines.append(f"Score:     {self.score:.0f}/100 ({self.label})")
        if self.reasons:
            lines.append("Not:       " + ", ".join(self.reasons))
        return "\n".join(lines)


class LandingDecider:
    def __init__(self, max_tilt=MAX_TILT_DEG, max_rate=MAX_TILT_RATE_DPS, max_gnss_age=MAX_GNSS_AGE_S):
        self.max_tilt, self.max_rate, self.max_gnss_age = max_tilt, max_rate, max_gnss_age
        self.last_valid = None

    def decide(self, terrains, nav, tilt_rate_dps=None, t=None):
        ts = t if t is not None else (nav.timestamp if nav else 0.0)
        ok, reasons = imu_gate(nav, tilt_rate_dps, self.max_tilt, self.max_rate)
        if not ok:
            return LandingResult(ts, SUSPENDED, reasons=reasons)

        best, results = rank_zones(terrains)
        ranking = [(r.zone, r.score, r.label) for r in results]
        if best is None:
            fb = least_risky(results)
            if fb is None:
                return LandingResult(ts, NO_SAFE_ZONE, reasons=["gözlenmiş bölge yok"], ranking=ranking)
            res = LandingResult(ts, NO_SAFE_ZONE, fb.zone, 0.0, c.UNSAFE, ranking=ranking,
                                reasons=["tüm bölgeler UNSAFE",
                                         f"en az riskli: {fb.zone} (veto: {', '.join(fb.vetoed_by)}; "
                                         f"formül {fb.raw_score:.0f})"])
            self._locate(res, fb, nav)
            return res

        res = LandingResult(ts, OK, best.zone, best.score, best.label, ranking=ranking)
        if not self._locate(res, best, nav):
            res.label = c.worst(res.label, c.RISKY)
        self.last_valid = res
        return res

    def _locate(self, res, zs, nav):
        """Bölge koordinatını doldurur. Dönüş: GNSS kullanılabildi mi."""
        gnss_ok = nav.gnss_fix and nav.latitude is not None and (
            nav.gnss_age_s is None or nav.gnss_age_s <= self.max_gnss_age)
        if not gnss_ok:
            res.reasons.append("GNSS yok: koordinat verilemiyor")
            return False
        if zs.terrain.east_m is not None and zs.terrain.north_m is not None:
            res.latitude, res.longitude = zone_coordinates(
                nav.latitude, nav.longitude, zs.terrain.east_m, zs.terrain.north_m)
            res.coordinate_source = "zone"
        else:
            res.latitude, res.longitude = nav.latitude, nav.longitude
            res.coordinate_source = "payload"
            res.reasons.append("bölge ofseti yok: görev yükü konumu kullanıldı")
        return True


def least_risky(results):
    """Hiç güvenli bölge yokken gönderilecek bölge: önce engel vetosu OLMAYAN, sonra en az
    kriterde UNSAFE olan, sonra formül skoru en yüksek. Gözlenmemiş bölge seçilmez."""
    cand = [r for r in results if observed(r.terrain)]
    if not cand:
        return None
    return min(cand, key=lambda r: ("obstacle_free" in r.vetoed_by, len(r.vetoed_by), -r.raw_score))

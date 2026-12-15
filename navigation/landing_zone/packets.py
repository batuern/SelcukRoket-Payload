"""LandingResult -> paket baytları.

Notion görevi "LiDAR arazi analizi + IMU / GNSS birleştirme", son madde: "Sonucu (LandingResult)
Batu'nun paket formatında ver".

İki çıktı var:
1. `landing_zone_payload()`: Batu'nun protokolündeki (v0.3, `common/protocol/packet.py`) 0x04 LANDING_ZONE
   paketinin yükü (11 bayt). Bu protokol dahili / simülatör çerçevesidir (STM32 içi, UART).
2. `science_bytes()` / `parse_science_bytes()`: telsizdeki 37 baytlık görev yükü paketinin 17 baytlık
   bilimsel veri kısmı (öneri, `navigation/BILIMSEL_VERI_PAKETI.md`). Ortak 20 bayt (kimlik, sayaç,
   zaman, GPS, basınç irtifası, batarya) Aviyonik'in paketinde.

Bu Python kodu referanstır. Uçuş kodu STM32F405'te C ile yazılacak; buradaki testler C sürümü için
test vektörü olarak kullanılabilir (aynı girdi -> aynı 17 bayt).
"""
import struct
from dataclasses import dataclass

from common.protocol.packet import landing_zone as _lz_payload
from navigation.landing_zone.fusion import NO_SAFE_ZONE, SUSPENDED

SCIENCE_FMT = "<BBBiiBBBHB"
SCIENCE_LEN = 17
NO_SCORE = 0xFF
LIDAR_NONE = 0xFFFF
LIDAR_OUT_OF_RANGE = 0xFFFE
LIDAR_MAX_M = 200.0            # SF30/D

# bayt 1 (bayraklar)
F_IMU_OK, F_GNSS_OK, F_LIDAR_OK = 1 << 2, 1 << 3, 1 << 4
F_SUSPENDED, F_TOUCHDOWN, F_RELEASED = 1 << 5, 1 << 6, 1 << 7

assert struct.calcsize(SCIENCE_FMT) == SCIENCE_LEN


def landing_zone_payload(result):
    """0x04 LANDING_ZONE yükü (11 bayt). Karar yoksa bölge 0, koordinat 0, skor 0, durum 0."""
    f = result.to_packet_fields()
    if not f["lz_zone"] or f["lz_lat_e7"] is None:
        return _lz_payload(0, 0.0, 0.0, 0, f["lz_status"])
    return _lz_payload(f["lz_zone"], f["lz_lat_e7"] / 1e7, f["lz_lon_e7"] / 1e7,
                       0 if f["lz_score"] == NO_SCORE else f["lz_score"], f["lz_status"])


@dataclass
class SensorState:
    imu_ok: bool = True
    gnss_ok: bool = True
    lidar_ok: bool = True
    lidar_m: float | None = None          # son LiDAR ölçümü; None = ölçüm yok
    lidar_out_of_range: bool = False
    touchdown: bool = False               # yere değme tespit edildi
    released: bool = False                # paraşüt bırakıldı
    decision_age_s: float = 0.0           # son kararın yaşı
    zones_observed: int = 0               # ölçüm düşmüş bölge sayısı (0-9)


def _u8(x, lo=0, hi=255):
    return max(lo, min(hi, int(round(x))))


def science_bytes(result, sensors: SensorState, terrain=None):
    """17 baytlık bilimsel veri. terrain: seçilen bölgenin TerrainResult'ı (yoksa None).

    | Bayt  | Alan            | Kodlama                                                            |
    |-------|-----------------|--------------------------------------------------------------------|
    | 0     | skor            | 0-100; karar yoksa 255                                             |
    | 1     | bayraklar       | bit0-1 etiket (0 bilinmiyor/1 SAFE/2 RISKY/3 UNSAFE), bit2 IMU_OK, |
    |       |                 | bit3 GNSS_OK, bit4 LIDAR_OK, bit5 askıda, bit6 yere değdi, bit7 bırakıldı |
    | 2     | bölge           | ASCII 'A'-'I'; yoksa 0                                             |
    | 3-6   | enlem           | i32, derece x 1e7                                                  |
    | 7-10  | boylam          | i32, derece x 1e7                                                  |
    | 11    | düzlük          | 0-100; yoksa 255                                                   |
    | 12    | eğim            | 0.25° adım (0-63.5°); yoksa 255                                    |
    | 13    | engel/kapsama   | bit7 engel var; bit0-6 bölgenin sensör güveni/kapsaması % (0-100); yoksa 0x7F |
    | 14-15 | LiDAR mesafesi  | u16 cm; 0xFFFF ölçüm yok, 0xFFFE menzil dışı                       |
    | 16    | bölge/yaş       | üst 4 bit gözlenen bölge sayısı; alt 4 bit kararın yaşı (0.2 s, 15 = 3 s+) |
    """
    f = result.to_packet_fields()
    flags = f["lz_status"] & 0x03
    flags |= F_IMU_OK if sensors.imu_ok else 0
    flags |= F_GNSS_OK if sensors.gnss_ok else 0
    flags |= F_LIDAR_OK if sensors.lidar_ok else 0
    flags |= F_SUSPENDED if result.status == SUSPENDED else 0
    flags |= F_TOUCHDOWN if sensors.touchdown else 0
    flags |= F_RELEASED if sensors.released else 0

    lat = f["lz_lat_e7"] or 0
    lon = f["lz_lon_e7"] or 0
    flat = slope = NO_SCORE
    obs_cov = 0x7F
    if terrain is not None:
        if terrain.flatness is not None:
            flat = _u8(terrain.flatness * 100, 0, 100)
        if terrain.slope_deg is not None:
            slope = _u8(terrain.slope_deg / 0.25, 0, 254)
        cov = 0x7F if terrain.sensor_confidence is None else _u8(terrain.sensor_confidence, 0, 100)
        obs_cov = (0x80 if terrain.obstacle else 0) | cov

    if sensors.lidar_out_of_range:
        lid = LIDAR_OUT_OF_RANGE
    elif sensors.lidar_m is None:
        lid = LIDAR_NONE
    else:
        lid = min(int(round(sensors.lidar_m * 100)), LIDAR_OUT_OF_RANGE - 1)

    age = min(15, int(sensors.decision_age_s / 0.2))
    zones_age = (min(9, sensors.zones_observed) << 4) | age
    return struct.pack(SCIENCE_FMT, f["lz_score"], flags, f["lz_zone"], lat, lon, flat, slope, obs_cov,
                       lid, zones_age)


def parse_science_bytes(b: bytes) -> dict:
    """Yer istasyonu tarafı için çözücü (Sümeyra'nın decoder'ına örnek)."""
    if len(b) != SCIENCE_LEN:
        raise ValueError(f"bilimsel veri {SCIENCE_LEN} bayt olmalı, {len(b)} geldi")
    score, flags, zone, lat, lon, flat, slope, obs_cov, lid, zones_age = struct.unpack(SCIENCE_FMT, b)
    label = {0: None, 1: "SAFE", 2: "RISKY", 3: "UNSAFE"}[flags & 0x03]
    return {
        "score": None if score == NO_SCORE else score,
        "label": label,
        "imu_ok": bool(flags & F_IMU_OK), "gnss_ok": bool(flags & F_GNSS_OK), "lidar_ok": bool(flags & F_LIDAR_OK),
        "suspended": bool(flags & F_SUSPENDED), "touchdown": bool(flags & F_TOUCHDOWN),
        "released": bool(flags & F_RELEASED),
        "zone": chr(zone) if zone else None,
        "lat": lat / 1e7 if zone else None, "lon": lon / 1e7 if zone else None,
        "flatness": None if flat == NO_SCORE else flat / 100,
        "slope_deg": None if slope == NO_SCORE else slope * 0.25,
        "obstacle": bool(obs_cov & 0x80),
        "coverage": None if (obs_cov & 0x7F) == 0x7F else obs_cov & 0x7F,
        "lidar_m": None if lid in (LIDAR_NONE, LIDAR_OUT_OF_RANGE) else lid / 100,
        "lidar_out_of_range": lid == LIDAR_OUT_OF_RANGE,
        "zones_observed": zones_age >> 4,
        "decision_age_s": (zones_age & 0x0F) * 0.2,
    }


__all__ = ["landing_zone_payload", "science_bytes", "parse_science_bytes", "SensorState", "SCIENCE_LEN",
           "NO_SAFE_ZONE"]

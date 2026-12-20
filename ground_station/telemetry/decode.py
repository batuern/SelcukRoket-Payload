"""Çerçeve (45 bayt) -> sözlük. Ham tam sayılar burada gerçek birime çevrilir.

Geçersiz değer sözlüğe None olarak girer: ekranda VERİ YOK, CSV'de boş. 0 ya da eski değer yazılmaz.
"""
import struct

from ground_station import contract as c


class FrameError(ValueError):
    """CRC'si doğru ama kabul edilmeyen çerçeve. code event log'a yazılır."""

    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def decode_frame(raw):
    _, _, channel, packet, rssi, snr, _ = struct.unpack(c.FRAME_FMT, raw)
    source = c.CHANNELS.get(channel)
    if source is None:
        raise FrameError("UNKNOWN_CHANNEL", f"bilinmeyen kanal 0x{channel:02X}")
    if packet[0] != c.SOURCE_IDS[source]:
        raise FrameError("BAD_SOURCE", f"{source} kanalında kimlik 0x{packet[0]:02X}, "
                                       f"beklenen 0x{c.SOURCE_IDS[source]:02X}")
    data = decode_payload(packet) if source == c.PAYLOAD else decode_oukb(packet)
    return {"source": source, "channel": channel, "source_id": packet[0],
            "rssi_dbm": rssi, "snr_db": snr * c.SNR_SCALE, **data}


def decode_payload(packet):
    """Görev yükü paketi."""
    (_, counter, ticks, status, lat, lon, gps_alt, sat_fix, baro, batt,
     science) = struct.unpack(c.PAYLOAD_FMT, packet)
    if status & (1 << 4):
        mode = c.INIS
    elif status & (1 << 1):
        mode = c.UCUS
    else:
        mode = c.RAMPA
    return {
        "counter": counter, "ticks": ticks, "status": status, "mode": mode,
        **_gps(lat, lon, gps_alt, sat_fix, gps_flag=bool(status & 1)),
        "baro_alt_m": round(baro * c.PAYLOAD_BARO_SCALE, 1),
        "batt_v": round(batt * c.BATT_SCALE, 1),
        "science_hex": science.hex(),          # içeriği belirlenmedi: ham saklanır
        "saturated": _saturated([("baro_alt_m", baro, "h")]),
    }


def decode_oukb(packet):
    """Ö-UKB paketi."""
    (_, counter, ticks, status, baro, vspeed, pressure, ax, ay, az, rx, ry, rz, lat, lon,
     gps_alt, sat_fix, batt) = struct.unpack(c.OUKB_FMT, packet)
    return {
        "counter": counter, "ticks": ticks, "status": status,
        # Pakette "yere indi" biti yok: Ö-UKB inişten sonra da UÇUŞ görünür (bilinen eksik)
        "mode": c.UCUS if status & 1 else c.RAMPA,
        "baro_alt_m": round(baro * c.OUKB_BARO_SCALE, 1),
        "vspeed_ms": round(vspeed * c.VSPEED_SCALE, 1),
        "pressure_hpa": round(pressure * c.PRESSURE_SCALE, 2),
        "acc_x_g": round(ax * c.ACC_SCALE, 2), "acc_y_g": round(ay * c.ACC_SCALE, 2),
        "acc_z_g": round(az * c.ACC_SCALE, 2),
        "ang_x_deg": round(rx * c.ANGLE_SCALE, 2), "ang_y_deg": round(ry * c.ANGLE_SCALE, 2),
        "ang_z_deg": round(rz * c.ANGLE_SCALE, 2),
        **_gps(lat, lon, gps_alt, sat_fix),
        "batt_v": round(batt * c.BATT_SCALE, 1),
        "saturated": _saturated([
            ("baro_alt_m", baro, "H"), ("vspeed_ms", vspeed, "h"), ("pressure_hpa", pressure, "H"),
            ("acc_x_g", ax, "h"), ("acc_y_g", ay, "h"), ("acc_z_g", az, "h"),
            ("ang_x_deg", rx, "h"), ("ang_y_deg", ry, "h"), ("ang_z_deg", rz, "h")]),
    }


def _gps(lat, lon, alt, sat_fix, gps_flag=True):
    """Uydu+fix baytı: alt 6 bit uydu sayısı, üst 2 bit fix (0 yok, 1 2D, 2 3D).
    Konum geçersizse enlem/boylam None. 2D fix'te irtifa güvenilmez, o da None."""
    sats, fix = sat_fix & 0x3F, sat_fix >> 6
    lat_deg, lon_deg = round(lat * c.LATLON_SCALE, 7), round(lon * c.LATLON_SCALE, 7)
    valid = (fix in (1, 2) and gps_flag and abs(lat_deg) <= 90 and abs(lon_deg) <= 180
             and (lat, lon) != (0, 0))         # 0,0 = modülün doldurmadığı alan, gerçek konum değil
    return {"valid_fix": valid, "fix": fix, "sats": sats,
            "lat": lat_deg if valid else None, "lon": lon_deg if valid else None,
            "gps_alt_m": round(alt * c.GPS_ALT_SCALE, 1) if valid and fix == 2 else None}


def _saturated(fields):
    """Tipin sınırına yapışmış alanlar (sensör hatası ya da taşma şüphesi)."""
    limits = {"h": (-32768, 32767), "H": (65535,)}     # uint16'da 0 normal bir değer olabilir
    return [name for name, value, kind in fields if value in limits[kind]]

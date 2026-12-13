"""Referans encoder/decoder - paket formati icin bkz. README.md.

Calistirma:  python packet.py        -> examples.md dosyasini yeniden uretir
"""
import struct
from pathlib import Path

SYNC = b"\xAA\x55"
END = 0xBB
HEADER_FMT = "<BBHI"  # LEN, TYPE, SEQ, T_MS  (little-endian)
HEADER_SIZE = struct.calcsize(HEADER_FMT)  # 8

TYPE_TELEMETRY, TYPE_HEARTBEAT, TYPE_EVENT = 0x01, 0x02, 0x03
TYPE_LANDING_ZONE = 0x04
TYPE_CMD, TYPE_ACK = 0x10, 0x11

# state u8, lat i32, lon i32, alt i32, ax ay az i16, gx gy gz i16,
# roll pitch yaw i16, lidar u16, lz_score u8, batt u16, flags u8,
# lz_zone u8, flatness u8, slope u16, obstacle u8
TELEMETRY_FMT = "<BiiihhhhhhhhhHBHBBBHB"
# LANDING_ZONE: zone u8, lat i32, lon i32, score u8, status u8
LANDING_ZONE_FMT = "<BiiBB"
INVALID_U16, INVALID_U8 = 0xFFFF, 0xFF
LIDAR_OUT_OF_RANGE = 0xFFFE      # LIDAR: 0xFFFF = ariza/olcum yok, 0xFFFE = menzil disi
FLAG_GNSS_OK, FLAG_IMU_OK = 0x01, 0x02
LZ_STATUS_SHIFT = 2              # FLAGS bit2-3: 0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE


def crc16_ccitt_false(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def encode(ptype: int, seq: int, t_ms: int, payload: bytes) -> bytes:
    body = struct.pack(HEADER_FMT, len(payload), ptype, seq & 0xFFFF, t_ms) + payload
    return SYNC + body + struct.pack("<H", crc16_ccitt_false(body)) + bytes([END])


def decode(raw: bytes) -> dict:
    if raw[:2] != SYNC or raw[-1] != END:
        raise ValueError("sync/end hatali")
    body, crc = raw[2:-3], struct.unpack("<H", raw[-3:-1])[0]
    if crc16_ccitt_false(body) != crc:
        raise ValueError("CRC hatali")
    length, ptype, seq, t_ms = struct.unpack(HEADER_FMT, body[:HEADER_SIZE])
    payload = body[HEADER_SIZE:]
    if len(payload) != length:
        raise ValueError("LEN hatali")
    return {"type": ptype, "seq": seq, "t_ms": t_ms, "payload": payload}


def telemetry(state, lat, lon, alt_m, acc_g, gyro_dps, rpy_deg, lidar_cm, lz, batt_mv, flags=0,
              lz_zone=0, flatness=INVALID_U8, slope_deg=None, obstacle=INVALID_U8):
    return struct.pack(
        TELEMETRY_FMT, state,
        round(lat * 1e7), round(lon * 1e7), round(alt_m * 100),
        *(round(v * 1000) for v in acc_g),
        *(round(v * 10) for v in gyro_dps),
        *(round(v * 100) for v in rpy_deg),
        lidar_cm, lz, batt_mv, flags,
        lz_zone, flatness, INVALID_U16 if slope_deg is None else round(slope_deg * 100), obstacle,
    )


def landing_zone(zone, lat, lon, score, status):
    """0x04 LANDING_ZONE payload (LEN=11). zone: 'A'-'I' harfi ya da 0 (bolge yok)."""
    z = ord(zone) if isinstance(zone, str) else zone
    return struct.pack(LANDING_ZONE_FMT, z, round(lat * 1e7), round(lon * 1e7), score, status)


def _row(title, pkt, note):
    hx = " ".join(f"{b:02X}" for b in pkt)
    return f"### {title}\n{note}\n\n`{len(pkt)} bayt`\n```\n{hx}\n```\n"


def build_examples():
    ex = []
    ex.append(("1. TELEMETRY - IDLE (rampada, GNSS ve IMU gecerli, LiDAR gecersiz)",
               encode(TYPE_TELEMETRY, 100, 10_000, telemetry(0, 38.0247, 32.5069, 1020.0, (0.001, -0.002, 1.0), (0, 0, 0), (0.5, -1.0, 90.0), INVALID_U16, INVALID_U8, 8200, 0x03)),
               "state=IDLE lat=38.0247 lon=32.5069 alt=1020.00 m az=1.000 g yaw=90.00 flags=GNSS_OK|IMU_OK"))
    ex.append(("2. TELEMETRY - ASCENT (LiDAR menzil disi)",
               encode(TYPE_TELEMETRY, 2450, 245_000, telemetry(2, 38.0251, 32.5072, 2500.0, (0.1, 0.0, 4.5), (2.5, -1.0, 0.0), (1.0, 2.0, 91.0), LIDAR_OUT_OF_RANGE, INVALID_U8, 8100, 0x03)),
               "state=ASCENT alt=2500.00 m az=4.500 g lidar=0xFFFE (menzil disi) flags=GNSS_OK|IMU_OK"))
    ex.append(("3. TELEMETRY - DESCENT, Landing Zone skoru hesapli",
               encode(TYPE_TELEMETRY, 5810, 581_000, telemetry(4, 38.0262, 32.5090, 450.0, (0.0, 0.0, 1.0), (0, 0, 0.5), (-2.0, 1.5, 120.0), 450, 87, 7900, 0x07,
                                                              lz_zone=ord('E'), flatness=92, slope_deg=4.2, obstacle=0)),
               "state=DESCENT alt=450.00 m lidar=450 cm lz_score=87 flags=GNSS_OK|IMU_OK|LZ_STATUS=SAFE zone=E flatness=92 slope=4.20 deg obstacle=0"))
    ex.append(("4. TELEMETRY - LANDED, GNSS kaybi (lat/lon son bilinen deger)",
               encode(TYPE_TELEMETRY, 6900, 690_000, telemetry(5, 38.0270, 32.5101, 1018.5, (0.0, 0.0, 1.0), (0, 0, 0), (0.0, 0.0, 120.0), 20, 90, 7700, 0x06,
                                                              lz_zone=ord('E'), flatness=95, slope_deg=3.0, obstacle=0)),
               "state=LANDED alt=1018.50 m lidar=20 cm lz_score=90 flags=IMU_OK|LZ_STATUS=SAFE (GNSS_OK=0) zone=E flatness=95 slope=3.00 deg obstacle=0"))
    ex.append(("5. HEARTBEAT (state=ARMED, hata maskesi=0)",
               encode(TYPE_HEARTBEAT, 12, 12_000, struct.pack("<BH", 1, 0)), "state=ARMED errors=0x0000"))
    ex.append(("6. EVENT - APOGEE (event=0x03, arg=irtifa/10 m)",
               encode(TYPE_EVENT, 3011, 301_100, struct.pack("<BH", 0x03, 300)), "event=APOGEE arg=300 -> 3000 m"))
    ex.append(("7. CMD - ARM (yer istasyonu -> payload)",
               encode(TYPE_CMD, 1, 5_000, struct.pack("<BH", 0x01, 0)), "cmd=ARM arg=0"))
    ex.append(("8. ACK - ARM kabul edildi (payload -> yer istasyonu)",
               encode(TYPE_ACK, 13, 5_020, struct.pack("<BB", 0x01, 0)), "cmd=ARM status=OK(0)"))
    ex.append(("9. LANDING_ZONE - secilen bolge (1 Hz, payload -> yer istasyonu)",
               encode(TYPE_LANDING_ZONE, 5811, 581_100, landing_zone('E', 38.02621, 32.50905, 87, 1)),
               "zone=E lat=38.02621 lon=32.50905 score=87 status=SAFE(1)"))
    bad = bytearray(encode(TYPE_HEARTBEAT, 14, 14_000, struct.pack("<BH", 1, 0)))
    bad[10] ^= 0x01  # payload'da 1 bit bozuldu
    ex.append(("10. GECERSIZ - bozuk CRC (decode reddetmeli)", bytes(bad), "HEARTBEAT paketinin payload'ındaki STATE baytının bir biti bozuk; alici paketi atar ve crc_err sayacini artirir."))
    return ex


def main():
    out = ["# Ornek paketler (otomatik uretildi - `python packet.py`)\n",
           "Tum degerler hex, little-endian. Uretici: `packet.py`.\n"]
    for title, pkt, note in build_examples():
        if not title.startswith("10."):
            assert decode(pkt)["seq"] >= 0
        else:
            try:
                decode(pkt); raise SystemExit("bozuk paket kabul edildi")
            except ValueError:
                pass
        out.append(_row(title, pkt, note))
    assert struct.calcsize(TELEMETRY_FMT) == 42
    assert struct.calcsize(LANDING_ZONE_FMT) == 11
    assert crc16_ccitt_false(b"123456789") == 0x29B1
    Path(__file__).with_name("examples.md").write_text("\n".join(out), encoding="utf-8")
    print("examples.md yazildi")


if __name__ == "__main__":
    main()

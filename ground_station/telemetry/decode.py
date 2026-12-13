"""CRC'si doğrulanmış çerçeve -> sözlük. Format değişirse GCS'de SADECE bu klasör değişir.

Kural: geçersiz ya da bilinmeyen değer sözlüğe KONMAZ. 0 ile veya önceki değerle doldurulmaz.
"""
import struct

from common.protocol import packet as proto

STATES = {0: "IDLE", 1: "ARMED", 2: "ASCENT", 3: "APOGEE", 4: "DESCENT", 5: "LANDED"}
EVENTS = {1: "ARMED", 2: "LAUNCH", 3: "APOGEE", 4: "DEPLOY", 5: "LANDED"}
COMMANDS = {1: "ARM", 2: "DISARM", 3: "RESET_COUNTERS"}
ACK_STATUS = {0: "OK", 1: "geçersiz", 2: "reddedildi"}
TYPE_NAMES = {proto.TYPE_TELEMETRY: "TELEMETRY", proto.TYPE_HEARTBEAT: "HEARTBEAT",
              proto.TYPE_EVENT: "EVENT", proto.TYPE_LANDING_ZONE: "LANDING_ZONE",
              proto.TYPE_CMD: "CMD", proto.TYPE_ACK: "ACK"}
FLAG_GNSS_OK, FLAG_IMU_OK = proto.FLAG_GNSS_OK, proto.FLAG_IMU_OK
LZ_STATUS = {1: "SAFE", 2: "RISKY", 3: "UNSAFE"}     # 0 = bilinmiyor: alan boş kalır
ZONE_LETTERS = "ABCDEFGHI"                           # 3x3 ızgara, E = görev yükünün altı
# Protokol v0.3: kamera yok (v0.2); IMU_OK, LZ_STATUS, LZ_ZONE, FLATNESS, SLOPE, OBSTACLE eklendi.


def decode_frame(raw):
    """Dönüş: {"type", "seq", "payload_ms", ...alanlar}. Paket bozuksa ValueError.
    "range_errors": aralık dışı olduğu için atılan alanların listesi."""
    frame = proto.decode(raw)
    ptype, payload = frame["type"], frame["payload"]
    data = {"type": TYPE_NAMES.get(ptype, f"0x{ptype:02X}"),
            "seq": frame["seq"], "payload_ms": frame["t_ms"], "range_errors": []}
    try:
        if ptype == proto.TYPE_TELEMETRY:
            _telemetry(payload, data)
        elif ptype == proto.TYPE_HEARTBEAT:
            state, data["errors"] = struct.unpack("<BH", payload)
            data["state"] = STATES.get(state, f"? {state}")
        elif ptype == proto.TYPE_LANDING_ZONE:
            _landing_zone(payload, data)
        elif ptype == proto.TYPE_EVENT:
            event, data["arg"] = struct.unpack("<BH", payload)
            data["event"] = EVENTS.get(event, f"? {event}")
        elif ptype == proto.TYPE_CMD:
            cmd, data["arg"] = struct.unpack("<BH", payload)
            data["cmd"] = COMMANDS.get(cmd, f"? {cmd}")
        elif ptype == proto.TYPE_ACK:
            cmd, status = struct.unpack("<BB", payload)
            data["cmd"] = COMMANDS.get(cmd, f"? {cmd}")
            data["ack"] = ACK_STATUS.get(status, f"? {status}")
    except struct.error as e:
        raise ValueError(f"payload uzunluğu hatalı: {e}") from e
    return data


def _telemetry(payload, data):
    (state, lat, lon, alt, ax, ay, az, gx, gy, gz, roll, pitch, yaw,
     lidar, score, batt, flags, zone, flatness, slope, obstacle) = struct.unpack(proto.TELEMETRY_FMT, payload)
    data.update({
        "state": STATES.get(state, f"? {state}"),
        "altitude": alt / 100,                                           # cm -> m
        "batt_v": batt / 1000,                                           # mV -> V
        "flags": flags,
    })
    if flags & FLAG_IMU_OK:              # 0 ise IMU değerleri geçersiz: sözlüğe konmaz (IMU ERROR)
        data.update({
            "acc_x": ax / 1000, "acc_y": ay / 1000, "acc_z": az / 1000,      # mg -> g
            "gyr_x": gx / 10, "gyr_y": gy / 10, "gyr_z": gz / 10,            # derece/s
            "roll": roll / 100, "pitch": pitch / 100, "yaw": yaw / 100,      # derece
        })
    if flags & FLAG_GNSS_OK:             # 0 ise paketteki konum ESKİ değer: kullanılmaz
        lat, lon = lat / 1e7, lon / 1e7
        if abs(lat) <= 90 and abs(lon) <= 180:
            data["latitude"], data["longitude"] = lat, lon
        else:
            data["range_errors"].append("GNSS")
    if lidar == proto.LIDAR_OUT_OF_RANGE:    # menzil dışı (yüksekte normal): arıza değil
        data["lidar_out_of_range"] = True
    elif lidar != proto.INVALID_U16:
        data["lidar_distance"] = lidar / 100                             # cm -> m
    if score != proto.INVALID_U8:
        if score <= 100:
            data["landing_score"] = score
        else:
            data["range_errors"].append("LZ_SCORE")
    # Durum, görev yükünün hesapladığı değerdir: GCS eşikten kendisi türetmez (yanlış "SAFE" riski).
    status = LZ_STATUS.get((flags >> proto.LZ_STATUS_SHIFT) & 0b11)
    if status:
        data["landing_status"] = status
    if zone:
        if chr(zone) in ZONE_LETTERS:
            data["landing_zone"] = chr(zone)
        else:
            data["range_errors"].append("LZ_ZONE")
    if flatness != proto.INVALID_U8:
        if flatness <= 100:
            data["flatness"] = flatness
        else:
            data["range_errors"].append("FLATNESS")
    if slope != proto.INVALID_U16:
        if slope <= 9000:
            data["slope"] = slope / 100                                  # derece
        else:
            data["range_errors"].append("SLOPE")
    if obstacle != proto.INVALID_U8:
        if obstacle in (0, 1):
            data["obstacle"] = "YES" if obstacle else "NO"
        else:
            data["range_errors"].append("OBSTACLE")

    # Bu paketteki sensör durumu (telemetry CSV'deki *_status kolonları). Arayüzdeki OK/ERROR
    # göstergesi ayrıca "son veri ne kadar eski" diye bakar (gcs_app.py).
    data["lidar_status"] = ("OK" if "lidar_distance" in data else
                            "OUT_OF_RANGE" if data.get("lidar_out_of_range") else "ERROR")
    data["gnss_status"] = "OK" if "latitude" in data else "ERROR"
    data["imu_status"] = "OK" if flags & FLAG_IMU_OK else "ERROR"
    data["comm_status"] = "OK"      # bu satır yere ulaşmış bir paket. Kesinti event log'da (COMM_LOST)


def _landing_zone(payload, data):
    """0x04 LANDING_ZONE: seçilen bölge ve koordinatı (1 Hz)."""
    zone, lat, lon, score, status = struct.unpack(proto.LANDING_ZONE_FMT, payload)
    if zone and chr(zone) in ZONE_LETTERS:
        data["landing_zone"] = chr(zone)
        lat, lon = lat / 1e7, lon / 1e7
        if abs(lat) <= 90 and abs(lon) <= 180:
            data["lz_latitude"], data["lz_longitude"] = lat, lon
        else:
            data["range_errors"].append("LZ_COORD")
    elif zone:
        data["range_errors"].append("LZ_ZONE")
    if score != proto.INVALID_U8:
        if score <= 100:
            data["landing_score"] = score
        else:
            data["range_errors"].append("LZ_SCORE")
    if LZ_STATUS.get(status):
        data["landing_status"] = LZ_STATUS[status]

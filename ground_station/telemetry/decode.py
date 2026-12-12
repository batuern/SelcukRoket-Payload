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
              proto.TYPE_EVENT: "EVENT", proto.TYPE_CMD: "CMD", proto.TYPE_ACK: "ACK"}
FLAG_GNSS_OK = 0x01
# Kamera mimariden çıkarıldı: protokoldeki FRAME alanı ve CAM_OK biti (bit1) okunmaz.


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
     lidar, _frame, score, batt, flags) = struct.unpack(proto.TELEMETRY_FMT, payload)
    data.update({
        "state": STATES.get(state, f"? {state}"),
        "altitude": alt / 100,                                           # cm -> m
        "acc_x": ax / 1000, "acc_y": ay / 1000, "acc_z": az / 1000,      # mg -> g
        "gyr_x": gx / 10, "gyr_y": gy / 10, "gyr_z": gz / 10,            # derece/s
        "roll": roll / 100, "pitch": pitch / 100, "yaw": yaw / 100,      # derece
        "batt_v": batt / 1000,                                           # mV -> V
        "flags": flags,
    })
    if flags & FLAG_GNSS_OK:             # 0 ise paketteki konum ESKİ değer: kullanılmaz
        lat, lon = lat / 1e7, lon / 1e7
        if abs(lat) <= 90 and abs(lon) <= 180:
            data["latitude"], data["longitude"] = lat, lon
        else:
            data["range_errors"].append("GNSS")
    if lidar != proto.INVALID_U16:
        data["lidar_distance"] = lidar / 100                             # cm -> m
    if score != proto.INVALID_U8:
        if score <= 100:
            data["landing_score"] = score
        else:
            data["range_errors"].append("LZ_SCORE")
    # landing_status (SAFE/RISKY/UNSAFE) v0.1'de yok. Eşik UYDURULMAZ: yanlış "SAFE"
    # göstermektense boş bırakılır. Protokole eklenince burada çözülecek.
    # flatness, slope, obstacle (Halime) ve landing_zone (Elif) da v0.1'de yok: aynı şekilde boş.

    # Bu paketteki sensör durumu (telemetry CSV'deki *_status kolonları). Arayüzdeki OK/ERROR
    # göstergesi ayrıca "son veri ne kadar eski" diye bakar (gcs_app.py).
    data["lidar_status"] = "OK" if "lidar_distance" in data else "ERROR"
    data["gnss_status"] = "OK" if "latitude" in data else "ERROR"
    data["imu_status"] = "OK"       # v0.1'de IMU için geçersiz değer/bayrak yok: paket geldiyse OK
    data["comm_status"] = "OK"      # bu satır yere ulaşmış bir paket. Kesinti event log'da (COMM_LOST)

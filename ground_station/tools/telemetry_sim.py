"""Sahte görev yükü: common/protocol formatında GERÇEK binary paket üretir (donanım gerekmez).

    python -m ground_station.tools.telemetry_sim --hatali            # TCP: socket://127.0.0.1:50007
    python -m ground_station.tools.telemetry_sim --hatali --loop     # bitince baştan başlar
    python -m ground_station.tools.telemetry_sim --hz 3              # düşük hız: COMM_LATENCY
    python -m ground_station.tools.telemetry_sim --hz 1              # 2 Hz altı: COMM_LOST
    python -m ground_station.tools.telemetry_sim --port COM5         # seri porttan gönder

Uçuş (10 Hz'de): 0-2 sn IDLE, 2-4 ARMED, 4-9 ASCENT, 9-10 APOGEE, sonra DESCENT, LANDED.
İniş skoru sadece DESCENT ve LANDED'da üretilir.

--hatali senaryoları:
    6-9 sn    LiDAR menzil dışı (0xFFFE, yüksekte normal: arıza değil)
    12-15 sn  LiDAR verisi yok (0xFFFF)
    16-18 sn  IMU hatası (IMU_OK=0)
    20-23 sn  GNSS kaybı (GNSS_OK=0, konum eski değerde kalır)
    26-28 sn  iniş skoru düşer
    30-33 sn  tam sessizlik
    35 sn     5 paket kaybolur
    her 6 sn  bozuk veri (sırayla: CRC hatası, yarım paket, çöp bayt)
"""
import argparse
import random
import socket
import struct
import time

from common.protocol import packet as proto

IDLE, ARMED, ASCENT, APOGEE, DESCENT, LANDED = range(6)
EVENT_OF_STATE = {ARMED: 0x01, ASCENT: 0x02, APOGEE: 0x03, DESCENT: 0x04, LANDED: 0x05}
GROUND_M, TOP_M = 1000.0, 1500.0         # deniz seviyesine göre
LANDED_STEPS = 50                        # indikten sonra 5 sn daha gönder

def steps(hatali, rng=random):
    """Her adımda (0,1 sn) gönderilecek parçaların listesini ve ek sessizliği (adım) üretir."""
    seq = 0
    alt, lat, lon = GROUND_M, 38.0247, 32.5069
    state, landed = IDLE, 0
    i = 0

    def frame_bytes(ptype, payload):
        nonlocal seq
        raw = proto.encode(ptype, seq, i * 100, payload)
        seq = (seq + 1) & 0xFFFF
        return raw

    while landed < LANDED_STEPS:
        previous = state
        if i < 20:
            state = IDLE
        elif i < 40:
            state = ARMED
        elif i < 90:
            state, alt = ASCENT, min(TOP_M, alt + (TOP_M - GROUND_M) / 50)
        elif i < 100:
            state = APOGEE
        elif alt > GROUND_M:
            state, alt = DESCENT, max(GROUND_M, alt - rng.uniform(1.0, 1.4))
        else:
            state = LANDED
            landed += 1

        out = []
        if state != previous:
            arg = round(alt / 10) if state == APOGEE else 0
            out.append(frame_bytes(proto.TYPE_EVENT, struct.pack("<BH", EVENT_OF_STATE[state], arg)))

        gnss_ok = not (hatali and 200 <= i < 230)
        if gnss_ok:                                           # kayıpta konum eski değerde kalır
            lat += rng.uniform(-2e-6, 5e-6)
            lon += rng.uniform(-2e-6, 5e-6)
        height = alt - GROUND_M
        lidar = min(65000, max(0, round((height + rng.gauss(0, 0.3)) * 100)))
        if hatali and 60 <= i < 90:
            lidar = proto.LIDAR_OUT_OF_RANGE
        if hatali and 120 <= i < 150:
            lidar = proto.INVALID_U16
        imu_ok = not (hatali and 160 <= i < 180)
        score = proto.INVALID_U8
        if state in (DESCENT, LANDED):
            score = round(min(100, max(0, 88 + rng.gauss(0, 3))))
            if hatali and 260 <= i < 280:
                score = round(70 - (i - 260) * 2)
        landing = score != proto.INVALID_U8
        status = 0 if not landing else 1 if score >= 75 else 2 if score >= 40 else 3
        flags = ((proto.FLAG_GNSS_OK if gnss_ok else 0) | (proto.FLAG_IMU_OK if imu_ok else 0)
                 | (status << proto.LZ_STATUS_SHIFT))
        zone, flatness, slope, obstacle = ((ord("E"), round(min(100, score + 4)), 4.0, 0) if landing
                                           else (0, proto.INVALID_U8, None, proto.INVALID_U8))
        telemetry = frame_bytes(proto.TYPE_TELEMETRY, proto.telemetry(
            state, lat, lon, alt, (rng.gauss(0, .02), rng.gauss(0, .02), 1.0),
            (rng.gauss(0, 1), rng.gauss(0, 1), 0), (rng.gauss(0, 3), rng.gauss(0, 3), 120.0),
            lidar, score, round(8200 - i), flags,
            lz_zone=zone, flatness=flatness, slope_deg=slope, obstacle=obstacle))
        out.append(telemetry)
        if i % 10 == 0:                                       # 1 Hz
            out.append(frame_bytes(proto.TYPE_HEARTBEAT, struct.pack("<BH", state, 0)))
            if landing:                                       # 1 Hz LANDING_ZONE (v0.3)
                out.append(frame_bytes(proto.TYPE_LANDING_ZONE,
                                       proto.landing_zone("E", lat, lon, score, status)))

        if hatali and i and i % 60 == 0:                      # bozuk veri
            kind = i // 60 % 3
            k = out.index(telemetry)
            if kind == 0:
                broken = bytearray(telemetry)
                broken[20] ^= 0x10
                out[k] = bytes(broken)                        # CRC tutmaz
            elif kind == 1:
                out[k] = telemetry[:25]                       # yarım paket
            else:
                out.insert(k, b"\x00\xff\xaa garbage")        # araya çöp girer, paket sağlam
        if hatali and 350 <= i < 355:
            out = []                                          # üretildi ama yere ulaşmadı
        yield out, (30 if hatali and i == 300 else 0)
        i += 1


def stream(send, hatali, loop, period):
    while True:
        next_t = time.monotonic()
        for out, silence in steps(hatali):
            for raw in out:
                send(raw)
            # sleep(period) yerine hedef zamana bekle: Windows'ta hız kaymasın
            next_t += period * (1 + silence)
            time.sleep(max(0, next_t - time.monotonic()))
        print("Görev yükü yere indi.")
        if not loop:
            return


def main():
    ap = argparse.ArgumentParser(description="Sahte görev yükü")
    ap.add_argument("--port", help="seri port (COM5 vb.); verilmezse TCP sunucu açar")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--tcp-port", type=int, default=50007)
    ap.add_argument("--hatali", action="store_true", help="hata senaryolarını oynat")
    ap.add_argument("--loop", action="store_true", help="bitince baştan başla")
    ap.add_argument("--hz", type=float, default=10, help="telemetri hızı")
    args = ap.parse_args()
    options = (args.hatali, args.loop, 1 / args.hz)

    if args.port:
        import serial
        with serial.Serial(args.port, args.baud) as ser:
            stream(ser.write, *options)
        return

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", args.tcp_port))
    srv.listen(1)
    while True:
        print(f"Bekleniyor: socket://127.0.0.1:{args.tcp_port}")
        conn, _ = srv.accept()
        print("Ground Station bağlandı.")
        try:
            stream(conn.sendall, *options)
            if not args.loop:
                return
        except OSError:
            print("Ground Station bağlantıyı kesti.")
        finally:
            conn.close()


if __name__ == "__main__":
    main()

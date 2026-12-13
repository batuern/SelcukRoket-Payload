"""Sahte görev yükü: common/protocol formatında GERÇEK binary paket üretir (donanım gerekmez).

    python -m ground_station.tools.telemetry_sim --hatali            # TCP: socket://127.0.0.1:50007
    python -m ground_station.tools.telemetry_sim --hatali --loop     # bitince baştan başlar
    python -m ground_station.tools.telemetry_sim --hz 3              # uçuşta düşük hız: COMM_LATENCY
    python -m ground_station.tools.telemetry_sim --hz 1              # uçuşta 2 Hz altı: COMM_LOST
    python -m ground_station.tools.telemetry_sim --rampa-hz 0.2      # rampa beklemesi uzayınca
    python -m ground_station.tools.telemetry_sim --inis-hizi 40      # hızlı iniş: deneme kısa sürsün
    python -m ground_station.tools.telemetry_sim --port COM5         # seri porttan gönder

Hız (Aviyonik telsiz raporu, 10 Ara): rampada (IDLE/ARMED) 0.5 Hz, uçuşta 5 Hz.
Uçuş: 0-20 sn IDLE, 20-30 sn ARMED, 30. sn kalkış. 30 sn tırmanış, apogee 7000 m (yerden).
Apogee'de ayrılma, 2 sn serbest düşüş (APOGEE), sonra paraşütle DESCENT (15 m/s), LANDED.
15 m/s'de iniş ~8 dk sürer: tüm uçuş ~9 dk. LiDAR 200 m'nin üstünde menzil dışı (0xFFFE).
İniş skoru ve LANDING_ZONE sadece DESCENT ve LANDED'da üretilir.

--hatali senaryoları (K = kalkıştan sonraki saniye; kalkış sim'in 30. saniyesi):
    rampa 8. sn  10 sn sessizlik (rampada COMM_LOST, 5 sn eşik)
    K+10-13      LiDAR arızası (0xFFFF)
    K+16-18      IMU hatası (IMU_OK=0)
    K+20-23      GNSS kaybı (GNSS_OK=0, konum eski değerde kalır)
    K+26         3 sn tam sessizlik (uçuşta COMM_LOST)
    K+37         5 paket kaybolur
    K+40-44      iniş skoru düşer
    uçuşta her 6 sn  bozuk veri (sırayla: CRC hatası, yarım paket, çöp bayt)
"""
import argparse
import random
import socket
import struct
import time

from common.protocol import packet as proto

IDLE, ARMED, ASCENT, APOGEE, DESCENT, LANDED = range(6)
EVENT_OF_STATE = {ARMED: 0x01, ASCENT: 0x02, APOGEE: 0x03, DESCENT: 0x04, LANDED: 0x05}
GROUND_M = 1000.0        # rampanın deniz seviyesine göre irtifası
APOGEE_M = 7000.0        # yerden apogee (Mekanik'in paraşüt hesabı, 13 Ara)
IDLE_S, ARMED_S = 20.0, 10.0   # rampa beklemesi (gerçekte 120 dk'ya kadar, sim'de kısa)
LAUNCH_S = IDLE_S + ARMED_S    # kalkış anı (sim saati)
ASCENT_S = 30.0          # kalkıştan apogee'ye
FREE_FALL_S = 2.0        # apogee'de ayrılma, paraşüt açılana kadar serbest düşüş
DESCENT_MS = 15.0        # paraşütle iniş hızı. Şartname aralığı 9-20 m/s (Elif #13), kesin değer Mekanik'ten
LIDAR_MAX_M = 200.0      # LiDAR en yüksek menzili. Varsayım (SF30/D), Halime ile doğrulanacak
LANDED_S = 5.0           # indikten sonra bu kadar daha gönder
RAMP_HZ, FLIGHT_HZ = 0.5, 5.0  # Aviyonik telsiz raporu: rampada 0.5 Hz, uçuşta 5 Hz


def steps(hatali, rng=random, flight_hz=FLIGHT_HZ, ramp_hz=RAMP_HZ, descent_ms=DESCENT_MS):
    """Her adımda gönderilecek parçaları ve bir sonraki adıma kadar beklenecek süreyi (sn) üretir.
    Rampada (IDLE/ARMED) ramp_hz, uçuşta flight_hz hızında adım atılır."""
    seq = 0
    t = 0.0                                  # sim saati (sn). Paketteki T_MS buradan
    alt, lat, lon = GROUND_M, 38.0247, 32.5069
    state, landed_at = IDLE, None
    dt = 1 / ramp_hz                         # bu adımla bir sonraki arası (sn)
    last_second = None                       # 1 Hz paketler (HEARTBEAT, LANDING_ZONE) için
    last_broken = 0                          # en son hangi 6 sn diliminde bozuk veri gönderildi
    lost_left = None                         # --hatali: kaybolacak paket sayısı (bir kez)
    silenced = set()                         # --hatali: yapılmış sessizlikler (her biri bir kez)

    def frame_bytes(ptype, payload):
        nonlocal seq
        raw = proto.encode(ptype, seq, round(t * 1000), payload)
        seq = (seq + 1) & 0xFFFF
        return raw

    while landed_at is None or t - landed_at < LANDED_S:
        previous = state
        k = t - LAUNCH_S                     # kalkıştan beri geçen süre (rampada negatif)
        if t < IDLE_S:
            state = IDLE
        elif k < 0:
            state = ARMED
        elif k < ASCENT_S:                   # yavaşlayarak tırmanır, apogee'de hız 0
            state = ASCENT
            alt = GROUND_M + APOGEE_M * (1 - (1 - k / ASCENT_S) ** 2)
        elif k < ASCENT_S + FREE_FALL_S:     # ayrılma + serbest düşüş: h = g t² / 2
            state = APOGEE
            alt = GROUND_M + APOGEE_M - 9.81 * (k - ASCENT_S) ** 2 / 2
        elif alt > GROUND_M:                 # paraşüt açık
            state = DESCENT
            alt = max(GROUND_M, alt - descent_ms * dt * rng.uniform(0.9, 1.1))
        else:
            state = LANDED
            if landed_at is None:
                landed_at = t
        dt = 1 / (ramp_hz if state in (IDLE, ARMED) else flight_hz)

        out = []
        if state != previous:
            arg = round(alt / 10) if state == APOGEE else 0
            out.append(frame_bytes(proto.TYPE_EVENT, struct.pack("<BH", EVENT_OF_STATE[state], arg)))

        gnss_ok = not (hatali and 20 <= k < 23)
        if gnss_ok:                                           # kayıpta konum eski değerde kalır
            lat += rng.uniform(-2e-5, 5e-5) * dt
            lon += rng.uniform(-2e-5, 5e-5) * dt
        height = alt - GROUND_M
        if height > LIDAR_MAX_M:                              # yüksekte normal: arıza değil
            lidar = proto.LIDAR_OUT_OF_RANGE
        else:
            lidar = min(65000, max(0, round((height + rng.gauss(0, 0.3)) * 100)))
        if hatali and 10 <= k < 13:
            lidar = proto.INVALID_U16                         # LiDAR arızası
        imu_ok = not (hatali and 16 <= k < 18)
        score = proto.INVALID_U8
        if state in (DESCENT, LANDED):
            score = round(min(100, max(0, 88 + rng.gauss(0, 3))))
            if hatali and 40 <= k < 44:
                score = round(70 - (k - 40) * 10)
        landing = score != proto.INVALID_U8
        status = 0 if not landing else 1 if score >= 75 else 2 if score >= 40 else 3
        flags = ((proto.FLAG_GNSS_OK if gnss_ok else 0) | (proto.FLAG_IMU_OK if imu_ok else 0)
                 | (status << proto.LZ_STATUS_SHIFT))
        zone, flatness, slope, obstacle = ((ord("E"), round(min(100, score + 4)), 4.0, 0) if landing
                                           else (0, proto.INVALID_U8, None, proto.INVALID_U8))
        telemetry = frame_bytes(proto.TYPE_TELEMETRY, proto.telemetry(
            state, lat, lon, alt, (rng.gauss(0, .02), rng.gauss(0, .02), 1.0),
            (rng.gauss(0, 1), rng.gauss(0, 1), 0), (rng.gauss(0, 3), rng.gauss(0, 3), 120.0),
            lidar, score, round(8200 - 2 * t), flags,
            lz_zone=zone, flatness=flatness, slope_deg=slope, obstacle=obstacle))
        out.append(telemetry)
        if int(t) != last_second:                             # 1 Hz (rampada her pakette)
            last_second = int(t)
            out.append(frame_bytes(proto.TYPE_HEARTBEAT, struct.pack("<BH", state, 0)))
            if landing:                                       # 1 Hz LANDING_ZONE (v0.3)
                out.append(frame_bytes(proto.TYPE_LANDING_ZONE,
                                       proto.landing_zone("E", lat, lon, score, status)))

        if hatali and k >= 6 and int(k // 6) != last_broken:  # uçuşta her 6 sn bozuk veri
            last_broken = int(k // 6)
            kind = last_broken % 3
            j = out.index(telemetry)
            if kind == 0:
                broken = bytearray(telemetry)
                broken[20] ^= 0x10
                out[j] = bytes(broken)                        # CRC tutmaz
            elif kind == 1:
                out[j] = telemetry[:25]                       # yarım paket
            else:
                out.insert(j, b"\x00\xff\xaa garbage")        # araya çöp girer, paket sağlam
        if hatali and k >= 37 and lost_left is None:
            lost_left = 5
        if lost_left:
            out = []                                          # paket üretildi ama yere ulaşmadı
            lost_left -= 1
        silence = 0.0                                         # bu adımdan sonra ek sessizlik (sn)
        if hatali and t >= 8 and "rampa" not in silenced:
            silenced.add("rampa")
            silence = 8.0                                     # rampada 2 + 8 = 10 sn paket yok
        if hatali and k >= 26 and "uçuş" not in silenced:
            silenced.add("uçuş")
            silence = 3.0                                     # uçuşta 3 sn paket yok
        yield out, dt + silence
        t += dt + silence


def stream(send, hatali, loop, rates):
    while True:
        next_t = time.monotonic()
        for out, wait in steps(hatali, **rates):
            for raw in out:
                send(raw)
            # sleep(wait) yerine hedef zamana bekle: Windows'ta hız kaymasın
            next_t += wait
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
    ap.add_argument("--hz", type=float, default=FLIGHT_HZ, help="uçuşta telemetri hızı")
    ap.add_argument("--rampa-hz", type=float, default=RAMP_HZ, help="rampada (IDLE/ARMED) telemetri hızı")
    ap.add_argument("--inis-hizi", type=float, default=DESCENT_MS, help="paraşütle iniş hızı (m/s)")
    args = ap.parse_args()
    rates = dict(flight_hz=args.hz, ramp_hz=args.rampa_hz, descent_ms=args.inis_hizi)
    options = (args.hatali, args.loop, rates)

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

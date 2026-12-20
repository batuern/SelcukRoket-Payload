"""Sahte alıcı: iki kaynağın 45 baytlık seri çerçevelerini üretir (donanım gerekmez).

    python -m ground_station.tools.telemetry_sim                  # normal uçuş, socket://127.0.0.1:50007
    python -m ground_station.tools.telemetry_sim --hatali         # hata senaryoları
    python -m ground_station.tools.telemetry_sim --iki-port       # Ö-UKB 50007, görev yükü 50008
    python -m ground_station.tools.telemetry_sim --gy-hz 3        # görev yükü uçuşta yavaş: RATE_LOW
    python -m ground_station.tools.telemetry_sim --rampa-hz 0.2   # rampada en yavaş hız

Uçuş (sn): 0-30 rampa, 30 kalkış, 60 apogee + ayrılma, 62 paraşüt, 122 iniş, 152 son.
Hızlar: rampa ve iniş sonrası 0.5 Hz, uçuşta Ö-UKB 10 Hz, görev yükü 5 Hz.
Sayılar (konum, iniş süresi, batarya) sadece ekranı denemek için, gerçek uçuş hesabı değil.

--hatali senaryoları (sn):
    8-20    rampada görev yükü susar (LINK_LOST, 6 sn eşik)
    38      bozuk CRC         42  yanlış uzunluk    46  yarım çerçeve
    50      bilinmeyen kanal  54  yanlış kimlik     58  araya çöp bayt
    66-69   uçuşta görev yükü susar (Ö-UKB etkilenmemeli)
    75      görev yükünden 5 paket kaybolur
    80-86   görev yükü GPS fix kaybı
    90'dan sonra görev yükü bataryası düşük
    Ayrıca görev yükünün saati 65000'den başlar: 53.6. saniyede taşar (TIME_WRAP)
"""
import argparse
import random
import socket
import struct
import time

from ground_station import contract as c

LAUNCH, APOGEE, CHUTE, LANDING, END = 30.0, 60.0, 62.0, 122.0, 152.0
APOGEE_M = 7000.0
PAD_LAT, PAD_LON, PAD_M = 38.0247, 32.5069, 1000.0     # uydurma rampa konumu


def frame(channel, packet, rssi=-90, snr_db=8.0):
    """37 baytlık paketi alıcı MCU'nun yaptığı gibi seri çerçeveye koyar."""
    body = struct.pack("<BB37sbb", c.FRAME_LEN, channel, packet, rssi, round(snr_db / c.SNR_SCALE))
    return c.SYNC + body + struct.pack("<H", c.crc16_ccitt_false(body))


def payload_packet(counter=0, ticks=0, status=0b00100001, lat=PAD_LAT, lon=PAD_LON, gps_alt=PAD_M,
                   sats=12, fix=2, baro=0.0, batt=12.0, science=bytes(17), source_id=None):
    return struct.pack(c.PAYLOAD_FMT, c.SOURCE_IDS[c.PAYLOAD] if source_id is None else source_id,
                       counter % 65536, ticks % 65536, status,
                       round(lat / c.LATLON_SCALE), round(lon / c.LATLON_SCALE),
                       round(gps_alt / c.GPS_ALT_SCALE), sats | fix << 6,
                       round(baro / c.PAYLOAD_BARO_SCALE), round(batt / c.BATT_SCALE), science)


def oukb_packet(counter=0, ticks=0, status=0, baro=PAD_M, vspeed=0.0, pressure=900.0, acc=(0, 0, 1),
                ang=(0, 0, 0), lat=PAD_LAT, lon=PAD_LON, gps_alt=PAD_M, sats=12, fix=2, batt=11.7):
    return struct.pack(c.OUKB_FMT, c.SOURCE_IDS[c.OUKB], counter % 65536, ticks % 65536, status,
                       round(baro / c.OUKB_BARO_SCALE), round(vspeed / c.VSPEED_SCALE),
                       round(pressure / c.PRESSURE_SCALE), *(round(a / c.ACC_SCALE) for a in acc),
                       *(round(a / c.ANGLE_SCALE) for a in ang),
                       round(lat / c.LATLON_SCALE), round(lon / c.LATLON_SCALE),
                       round(gps_alt / c.GPS_ALT_SCALE), sats | fix << 6, round(batt / c.BATT_SCALE))


def flight(t):
    """t anında (yerden irtifa m, dikey hız m/s)."""
    if t < LAUNCH or t >= LANDING:
        return 0.0, 0.0
    if t < APOGEE:                                     # yavaşlayarak tırmanır, apogee'de hız 0
        left = 1 - (t - LAUNCH) / (APOGEE - LAUNCH)
        return APOGEE_M * (1 - left ** 2), 2 * APOGEE_M * left / (APOGEE - LAUNCH)
    if t < CHUTE:
        return APOGEE_M - 9.81 * (t - APOGEE) ** 2 / 2, -9.81 * (t - APOGEE)
    start = APOGEE_M - 9.81 * (CHUTE - APOGEE) ** 2 / 2
    speed = start / (LANDING - CHUTE)
    return start - speed * (t - CHUTE), -speed


def position(t, east_drift):
    """Ayrılmaya kadar iki araç birlikte, sonra her biri kendi rüzgarıyla (east_drift) sürüklenir. İnince durur."""
    together = min(max(t - LAUNCH, 0), APOGEE - LAUNCH)
    apart = min(max(t - APOGEE, 0), LANDING - APOGEE)
    return PAD_LAT + 3e-5 * (together + apart), PAD_LON + 2e-5 * together + east_drift * apart


def status_bits(t, starts):
    """starts: (bit, kaçıncı saniyede 1 olur) listesi."""
    return sum(1 << bit for bit, start in starts if t >= start)


def oukb_frame(t, i, rng):
    alt, speed = flight(t)
    lat, lon = position(t, 1e-5)
    status = status_bits(t, ((0, LAUNCH), (1, LAUNCH + 5), (2, LAUNCH + 8), (4, APOGEE), (5, APOGEE),
                             (6, 115), (7, 115)))
    packet = oukb_packet(i, round(t * 10), status, PAD_M + alt, speed,
                         900 * (1 - alt / 44330) ** 5.255, (rng.gauss(0, .05), rng.gauss(0, .05), 1.0),
                         (rng.gauss(0, 2), rng.gauss(0, 2), 45.0), lat, lon, PAD_M + alt)
    return frame(0x01, packet, rng.randint(-95, -85), rng.uniform(6, 10))


def payload_frame(t, i, rng, hatali):
    alt, _ = flight(t)
    lat, lon = position(t, 6e-5)
    status = status_bits(t, ((0, 0), (5, 0), (1, LAUNCH), (2, APOGEE), (3, CHUTE), (4, LANDING), (6, APOGEE)))
    sats, fix, batt, first_tick = 12, 2, 12.0 - t / 300, 0
    if hatali:
        first_tick = 65000
        if 80 <= t < 86:
            status &= ~1
            sats, fix = 3, 0
        if t >= 90:
            status |= 1 << 7
            batt = 10.2
    packet = payload_packet(i, first_tick + round(t * 10), status, lat, lon, PAD_M + alt, sats, fix,
                            alt + rng.gauss(0, 1), batt, i.to_bytes(4, "little") + bytes(13))
    return frame(0x02, packet, rng.randint(-105, -95), rng.uniform(2, 6))


def broken_frames():
    """(saniye, baytlar): --hatali'de bir kez gönderilen bozuk veriler."""
    good = frame(0x02, payload_packet())
    crc, length = bytearray(good), bytearray(good)
    crc[20] ^= 0x10
    length[2] = 39
    return [(38, bytes(crc)), (42, bytes(length)), (46, good[:25]), (50, frame(0x07, payload_packet())),
            (54, frame(0x02, payload_packet(source_id=0x55))), (58, b"\x00\xff\xaa garbage")]


def stream_events(hatali=False, rng=None, oukb_hz=10.0, gy_hz=5.0, rampa_hz=0.5):
    """Zaman sırasıyla (saniye, kaynak, baytlar) üretir."""
    rng = rng or random.Random()
    broken = broken_frames() if hatali else []
    flight_hz = {c.OUKB: oukb_hz, c.PAYLOAD: gy_hz}
    offset = {c.OUKB: 0.0, c.PAYLOAD: 0.05}            # iki kaynak aynı anda göndermesin
    next_t = dict(offset)
    count = {c.OUKB: 0, c.PAYLOAD: 0}
    dropped = 0
    while True:
        source = min(next_t, key=next_t.get)
        t, i = next_t[source], count[source]
        if t >= END:
            return
        while broken and broken[0][0] <= t:
            yield t, c.PAYLOAD, broken.pop(0)[1]
        count[source] += 1                             # susarken de sayaç artar: paketler havada kayboldu
        if source == c.OUKB:
            yield t, source, oukb_frame(t, i, rng)
        elif hatali and (8 <= t < 20 or 66 <= t < 69):
            pass
        elif hatali and t >= 75 and dropped < 5:
            dropped += 1
        else:
            yield t, source, payload_frame(t, i, rng, hatali)
        next_t[source] = t + 1 / (flight_hz[source] if LAUNCH <= t < LANDING else rampa_hz)
        if t < LAUNCH < next_t[source]:                # kalkışta beklemeden uçuş hızına geç
            next_t[source] = LAUNCH + offset[source]


def play(send, **options):
    """Çerçeveleri gerçek zamanında gönderir. Hedef zamana beklenir ki hız kaymasın."""
    start = time.monotonic()
    for t, source, raw in stream_events(**options):
        time.sleep(max(0, start + t - time.monotonic()))
        send(source, raw)


def accept_all(tcp_ports):
    servers = []
    for port in tcp_ports:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", port))
        server.listen(1)
        servers.append(server)
    print("GCS bekleniyor:", ", ".join(f"socket://127.0.0.1:{p}" for p in tcp_ports))
    conns = []
    for server in servers:
        conns.append(server.accept()[0])
        server.close()
    time.sleep(0.5)                                    # pyserial açılışta giriş tamponunu temizliyor
    return conns


def main():
    ap = argparse.ArgumentParser(description="Sahte alıcı (Ö-UKB + görev yükü)")
    ap.add_argument("--hatali", action="store_true", help="hata senaryolarını oynat")
    ap.add_argument("--iki-port", action="store_true", help="iki kaynağı ayrı portlardan gönder")
    ap.add_argument("--loop", action="store_true", help="bitince baştan başla")
    ap.add_argument("--oukb-hz", type=float, default=10.0)
    ap.add_argument("--gy-hz", type=float, default=5.0)
    ap.add_argument("--rampa-hz", type=float, default=0.5)
    ap.add_argument("--tcp-port", type=int, default=50007)
    args = ap.parse_args()
    tcp_ports = [args.tcp_port, args.tcp_port + 1] if args.iki_port else [args.tcp_port]
    while True:
        conns = accept_all(tcp_ports)
        print("GCS bağlandı.")
        target = {c.OUKB: conns[0], c.PAYLOAD: conns[-1]}
        try:
            play(lambda source, raw: target[source].sendall(raw), hatali=args.hatali,
                 oukb_hz=args.oukb_hz, gy_hz=args.gy_hz, rampa_hz=args.rampa_hz)
            print("Uçuş bitti.")
        except OSError:
            print("GCS bağlantıyı kesti.")
        for conn in conns:
            conn.close()
        if not args.loop:
            return


if __name__ == "__main__":
    main()

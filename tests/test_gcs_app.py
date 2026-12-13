"""Arayüz + okuma thread'i, TCP üzerinden gerçek paketlerle. PySide6/pyserial yoksa atlanır.

Plandaki hata testlerinin (Gün 11-12) simülasyonla yapılabilen kısmı burada otomatik:
LiDAR kaybı, GNSS kaybı ve geri gelmesi, haberleşme kopması, geçersiz paket, düşük hız.
"""
import csv
import os
import socket
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication

    from common.protocol import packet as proto
    from ground_station.gui import gcs_app
    from ground_station.gui.gcs_app import GREEN, NO_DATA, ORANGE, RED, YELLOW
    app = QApplication.instance() or QApplication([])
    MISSING = ""
except ImportError as e:          # PySide6/pyserial kurulu değil
    MISSING = str(e)

pytestmark = pytest.mark.skipif(bool(MISSING), reason=f"eksik: {MISSING}")


def telem(seq, state=4, t_ms=None, **kw):
    base = dict(lat=38.0, lon=32.5, alt_m=450.0, acc_g=(0, 0, 1), gyro_dps=(0, 0, 0),
                rpy_deg=(1.5, -2.0, 120.0), lidar_cm=450, lz=87, batt_mv=7900, flags=3)
    payload = proto.telemetry(state, **{**base, **kw})
    return proto.encode(proto.TYPE_TELEMETRY, seq, seq * 100 if t_ms is None else t_ms, payload)


def wait(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def station(tmp_path):
    """station(*bağlantı_fonksiyonları): her fonksiyon bir TCP bağlantısını oynatır."""
    windows = []

    def start(*plays):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)

        def serve():
            for play in plays:
                conn, _ = srv.accept()
                time.sleep(0.3)            # pyserial açılışta giriş tamponunu temizliyor
                try:
                    play(conn)
                except OSError:
                    pass
                conn.close()
        threading.Thread(target=serve, daemon=True).start()
        w = gcs_app.GroundStation(f"socket://127.0.0.1:{srv.getsockname()[1]}", 115200, str(tmp_path))
        windows.append(w)
        w.toggle_connection()
        return w
    yield start
    for w in windows:
        w.close()


def send(packets, period=0.1, hold=0.0):
    def play(conn):
        for raw in packets:
            conn.sendall(raw)
            time.sleep(period)
        time.sleep(hold)
    return play


def events(w):
    """Ekrandaki olay listesi (metin)."""
    return "\n".join(w.events.item(i).text() for i in range(w.events.count()))


def logged(path):
    """Event log dosyası: [(level, source, event), ...]. Her satır flush edildiği için oturum
    açıkken de okunabilir."""
    with open(path, encoding="utf-8", newline="") as f:
        return [(r["level"], r["source"], r["event"]) for r in csv.DictReader(f)]


def status(w, name):
    return w.panels[name].status.text()


def value(w, group, key):
    return w.panels[group].labels[key][0].text()


def indicator(w, name):
    return w.indicators[name].text()


def test_normal_flow_shows_all_groups_and_records(station):
    w = station(send([telem(i) for i in range(100)]))
    wait(3)
    assert [indicator(w, n) for n in w.sensors] == [f"{n}  OK" for n in w.sensors]
    assert all(status(w, n) == "OK" for n in ("GNSS", "IMU", "LIDAR", "LANDING"))
    assert value(w, "IMU", "yaw") == "+120.0°" and value(w, "LIDAR", "lidar_distance") == "4.50 m"
    assert value(w, "GNSS", "latitude") == "38.000000" and value(w, "SYSTEM", "state") == "DESCENT"
    for group, key in [("LIDAR", "flatness"), ("LIDAR", "slope"), ("LIDAR", "obstacle"),
                       ("LANDING", "landing_zone"), ("LANDING", "landing_status")]:
        assert value(w, group, key) == NO_DATA                     # protokol v0.1'de yok
    assert w.rate_label.text().endswith("Hz") and "ms önce" in w.age_label.text()
    assert "DÜŞÜK" not in w.link_label.text()

    session, reader = w.session, w.reader
    w.toggle_connection()
    with open(session.telemetry_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == reader.valid > 20 and reader.invalid == reader.lost == 0
    assert all(r["timestamp"] and r["landing_score"] == "87" and r["lidar_distance"] == "4.5"
               and r["lidar_status"] == r["gnss_status"] == r["comm_status"] == "OK"
               and r["flatness"] == "" for r in rows)
    log = logged(session.events_path)
    assert log[0] == ("INFO", "APP", "SESSION_START") and log[-1] == ("INFO", "APP", "SESSION_END")
    assert ("INFO", "COMM", "CONNECTED") in log and ("INFO", "PAYLOAD", "STATE_CHANGE") in log
    assert not [e for e in log if e[0] != "INFO"]                   # normal akışta hata yok


def test_lidar_dead_from_start_and_gnss_lost(station):
    packets = [telem(i, lidar_cm=proto.INVALID_U16, flags=3 if i < 10 else 2) for i in range(100)]
    w = station(send(packets))
    wait(5)
    assert indicator(w, "LIDAR") == "LIDAR ERROR" and indicator(w, "GNSS") == "GNSS LOST"
    assert indicator(w, "IMU") == "IMU  OK" and indicator(w, "COMM") == "COMM  OK"
    assert status(w, "LIDAR") == "LIDAR ERROR  (hiç veri yok)"
    assert value(w, "LIDAR", "lidar_distance") == NO_DATA and value(w, "GNSS", "latitude") == NO_DATA
    assert value(w, "GNSS", "altitude") == "450.0 m"               # irtifa gelmeye devam ediyor
    assert w.fix_label.text().startswith("38.000000, 32.500000")   # son geçerli konum kaybolmaz
    log = logged(w.session.events_path)
    assert log.count(("ERROR", "LIDAR", "LIDAR_LOST")) == 1        # her pakette tekrar yazılmaz
    assert log.count(("ERROR", "GNSS", "GNSS_LOST")) == 1
    assert "LIDAR  LIDAR_LOST  bağlandıktan beri hiç veri yok" in events(w)


def test_lidar_lost_mid_flight_and_back(station):
    """Senaryo 1 + 8: LiDAR uçuş ortasında kopar (0xFFFF), sonra geri gelir. OK'a dönmek için
    veri RECOVER_S (1 sn) kesintisiz gelmeli."""
    packets = [telem(i, lidar_cm=proto.INVALID_U16 if 10 <= i < 25 else 450) for i in range(70)]
    w = station(send(packets))
    wait(4, lambda: indicator(w, "LIDAR") == "LIDAR ERROR")
    assert indicator(w, "LIDAR") == "LIDAR ERROR" and RED in w.indicators["LIDAR"].styleSheet()
    assert value(w, "LIDAR", "lidar_distance") == NO_DATA
    wait(6, lambda: ("INFO", "LIDAR", "LIDAR_OK") in logged(w.session.events_path))
    log = logged(w.session.events_path)
    assert log.count(("ERROR", "LIDAR", "LIDAR_LOST")) == 1
    assert log.index(("ERROR", "LIDAR", "LIDAR_LOST")) < log.index(("INFO", "LIDAR", "LIDAR_OK"))
    assert indicator(w, "LIDAR") == "LIDAR  OK" and "sn kesinti" in events(w)


def test_comm_lost_shows_big_warning_and_last_fix_with_time(station):
    """Senaryo 5 (Alparslan'ın notu): telsiz koparsa üstte büyük uyarı, GNSS kutusunda son
    geçerli konum SAATİYLE kalır ve turuncu olur (konum eski). Kurtarma ekibi buraya gider."""
    w = station(send([telem(i, lat=38.123456, lon=32.654321) for i in range(15)], hold=6))
    wait(5, lambda: indicator(w, "COMM") == "COMM ERROR")
    assert indicator(w, "COMM") == "COMM ERROR" and RED in w.indicators["COMM"].styleSheet()
    assert w.link_label.text() == "BAĞLI — VERİ GELMİYOR"              # port açık, paket yok
    fix = w.fix_label.text()
    assert fix.startswith("38.123456, 32.654321\n") and "önce" in fix   # saat + ne kadar önce
    assert ORANGE in w.fix_label.styleSheet()
    assert value(w, "GNSS", "latitude") == NO_DATA                      # canlı değer gibi gösterilmez
    assert ("ERROR", "COMM", "COMM_LOST") in logged(w.session.events_path)


def test_lidar_out_of_range_is_yellow_not_error(station):
    """Senaryo 2: 0xFFFE = zemin menzil dışında (yüksekte normal). Arıza değil: sarı, LIDAR_LOST yok."""
    packets = [telem(i, lidar_cm=proto.LIDAR_OUT_OF_RANGE if i < 30 else 450) for i in range(60)]
    w = station(send(packets))
    wait(4, lambda: "LIDAR_OUT_OF_RANGE" in events(w))
    wait(0.5)
    assert indicator(w, "LIDAR") == "LIDAR OUT OF RANGE" and YELLOW in w.indicators["LIDAR"].styleSheet()
    assert value(w, "LIDAR", "lidar_distance") == "OUT OF RANGE"
    assert status(w, "LIDAR") == "OUT OF RANGE (arıza değil)"
    wait(5, lambda: "LIDAR_IN_RANGE" in events(w))
    wait(0.3)
    assert indicator(w, "LIDAR") == "LIDAR  OK" and value(w, "LIDAR", "lidar_distance") == "4.50 m"
    log = logged(w.session.events_path)
    assert log.count(("INFO", "LIDAR", "LIDAR_OUT_OF_RANGE")) == 1    # her pakette tekrar yazılmaz
    assert ("INFO", "LIDAR", "LIDAR_IN_RANGE") in log
    assert not [e for e in log if e[1] == "LIDAR" and e[0] != "INFO"]   # LIDAR_LOST yok


def test_lidar_out_of_range_then_broken_is_error(station):
    """Menzil dışından sonra sensör koparsa (0xFFFF) sarı kalmamalı: LIDAR ERROR."""
    packets = [telem(i, lidar_cm=proto.LIDAR_OUT_OF_RANGE if i < 15 else proto.INVALID_U16)
               for i in range(70)]
    w = station(send(packets))
    wait(6, lambda: indicator(w, "LIDAR") == "LIDAR ERROR")
    assert indicator(w, "LIDAR") == "LIDAR ERROR"
    assert value(w, "LIDAR", "lidar_distance") == NO_DATA
    assert ("ERROR", "LIDAR", "LIDAR_LOST") in logged(w.session.events_path)
    assert "LIDAR_IN_RANGE" not in events(w)


def test_imu_not_ok_flag_shows_imu_error_and_recovers(station):
    """Senaryo 4: IMU_OK=0 (flags bit1). decode roll/pitch/yaw koymaz: zaman aşımı sonra IMU ERROR.
    GNSS etkilenmemeli. CSV'de IMU alanları BOŞ olmalı (önceki değerle doldurulmaz)."""
    packets = [telem(i, flags=1 if 10 <= i < 25 else 3) for i in range(70)]
    w = station(send(packets))
    wait(4, lambda: indicator(w, "IMU") == "IMU ERROR")
    assert indicator(w, "IMU") == "IMU ERROR" and indicator(w, "GNSS") == "GNSS  OK"
    assert value(w, "IMU", "roll") == NO_DATA and value(w, "IMU", "yaw") == NO_DATA
    wait(6, lambda: ("INFO", "IMU", "IMU_OK") in logged(w.session.events_path))
    assert indicator(w, "IMU") == "IMU  OK" and value(w, "IMU", "yaw") == "+120.0°"
    log = logged(w.session.events_path)
    assert log.count(("ERROR", "IMU", "IMU_ERROR")) == 1
    assert log.index(("ERROR", "IMU", "IMU_ERROR")) < log.index(("INFO", "IMU", "IMU_OK"))

    session = w.session
    w.toggle_connection()
    with open(session.telemetry_path, encoding="utf-8", newline="") as f:
        bad = [r for r in csv.DictReader(f) if r["imu_status"] == "ERROR"]
    assert len(bad) == 15 and all(r["roll"] == r["yaw"] == "" for r in bad)


def test_landing_zone_packet_shown_logged_and_not_counted_in_rate(station):
    """0x04 LANDING_ZONE (1 Hz): koordinat ekranda ve CSV'de (kendi satırında). Hz sadece
    TELEMETRY'yi sayar. Paket 3 sn gelmezse koordinat NO DATA, yaşı kırmızı."""
    def lz(seq):
        payload = proto.landing_zone("E", 38.0011, 32.5022, 80, 1)
        return proto.encode(proto.TYPE_LANDING_ZONE, seq, seq * 100, payload)

    packets, seq = [], 0
    for i in range(80):                         # 8 sn, 10 Hz. LZ ilk 3 sn'de saniyede bir
        raw = telem(seq)
        seq += 1
        if i % 10 == 0 and i < 30:
            raw += lz(seq)                      # aynı anda gelir: TELEMETRY aralığını bozmasın
            seq += 1
        packets.append(raw)
    w = station(send(packets))
    wait(2.5)
    assert (w.lz_lat_label.text(), w.lz_lon_label.text()) == ("38.001100", "32.502200")
    assert w.lz_age_label.text().startswith("Bölge E, ")
    assert 8 <= float(w.rate_label.text().split()[0]) <= 11   # LZ ile şişmiyor (~10 Hz)
    wait(4)                                     # son LZ ~2 sn'de geldi: şimdi 3 sn'den eski
    assert w.lz_lat_label.text() == NO_DATA and RED in w.lz_age_label.styleSheet()
    assert w.reader.lost == 0                   # LZ'nin seq'i de sayılıyor, kayıp sanılmıyor

    session = w.session
    w.toggle_connection()
    with open(session.telemetry_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    lz_rows = [r for r in rows if r["type"] == "LANDING_ZONE"]
    assert len(lz_rows) == 3
    assert all(r["lz_latitude"] == "38.0011" and r["lz_longitude"] == "32.5022"
               and r["landing_zone"] == "E" and r["latitude"] == "" for r in lz_rows)
    assert all(r["lz_latitude"] == "" for r in rows if r["type"] == "TELEMETRY")   # kopyalanmaz


def test_gnss_lost_and_back_logs_both_transitions(station):
    packets = [telem(i, flags=2 if 10 <= i < 25 else 3) for i in range(70)]
    w = station(send(packets))
    wait(6, lambda: ("INFO", "GNSS", "GNSS_OK") in logged(w.session.events_path))
    log = logged(w.session.events_path)
    assert log.index(("ERROR", "GNSS", "GNSS_LOST")) < log.index(("INFO", "GNSS", "GNSS_OK"))
    assert log.count(("ERROR", "GNSS", "GNSS_LOST")) == 1
    assert indicator(w, "GNSS") == "GNSS  OK" and "kesinti" in events(w)


def test_corrupt_and_lost_packets(station):
    broken = bytearray(telem(5))
    broken[20] ^= 1
    packets = [telem(i) for i in range(5)] + [bytes(broken)] + [telem(6), telem(10)]
    w = station(send(packets, 0.05, 5))
    wait(3, lambda: w.reader.lost == 4)
    wait(0.3)                          # olaylar arayüz kuyruğundan geçsin
    assert (w.reader.valid, w.reader.invalid, w.reader.lost) == (7, 1, 4)
    assert "CRC hatalı" in events(w) and "3 paket kayıp" in events(w)
    log = logged(w.session.events_path)
    assert ("ERROR", "PARSER", "INVALID_PACKET") in log and ("WARNING", "COMM", "PACKET_LOSS") in log


def test_seq_wrap_is_not_loss_and_reboot_is_reported(station):
    packets = [telem(65534, t_ms=100), telem(65535, t_ms=200), telem(0, t_ms=300),
               telem(5000, t_ms=10), telem(5001, t_ms=20)]
    w = station(send(packets, 0.05, 5))
    wait(3, lambda: w.reader.valid == 5)
    wait(0.3)
    assert w.reader.lost == 0 and "PAYLOAD_RESTART" in events(w)


def test_landing_score_not_expected_before_descent(station):
    w = station(send([telem(i, state=0, lz=proto.INVALID_U8) for i in range(45)]
                     + [telem(i, state=4, lz=80) for i in range(45, 100)]))
    wait(4)
    assert status(w, "LANDING") == "İNİŞTE HESAPLANACAK" and "LANDING_LOST" not in events(w)
    assert value(w, "LANDING", "landing_score") == NO_DATA
    wait(4, lambda: status(w, "LANDING") == "OK")
    assert status(w, "LANDING") == "OK" and value(w, "LANDING", "landing_score") == "80 / 100"


def test_silence_then_reconnect(station):
    w = station(send([telem(i) for i in range(10)] + [telem(10)[:20]]),
                send([telem(i) for i in range(11, 99)]))
    wait(3, lambda: not w.linked and w.reader.valid > 5)
    wait(1.3)
    assert "BAĞLANTI YOK" in w.link_label.text() and indicator(w, "COMM") == "COMM ERROR"
    assert indicator(w, "GNSS") == "GNSS LOST" and value(w, "IMU", "roll") == NO_DATA
    assert "yarım paket" in events(w)
    wait(6, lambda: indicator(w, "COMM") == "COMM  OK")
    assert indicator(w, "COMM") == "COMM  OK" and w.reader.lost == 1
    log = logged(w.session.events_path)
    assert ("ERROR", "COMM", "DISCONNECTED") in log
    assert log.index(("ERROR", "COMM", "COMM_LOST")) < log.index(("INFO", "COMM", "COMM_OK"))
    assert "GNSS_LOST  600 ms'den uzun süredir veri yok (UÇUŞ) (iletişim de yok)" in events(w)


def test_no_packets_at_all(station):
    w = station(lambda conn: time.sleep(8))
    wait(4.5)
    assert "VERİ GELMİYOR" in w.link_label.text()
    assert [indicator(w, n) for n in w.sensors] == [w.sensors[n].error_text for n in w.sensors]
    assert all("hiç veri yok" in status(w, n) for n in ("GNSS", "IMU", "LIDAR", "LANDING"))
    assert value(w, "SYSTEM", "state") == NO_DATA and w.age_label.text() == NO_DATA


def test_low_rate_is_logged_as_comm_latency(station):
    """Senaryo 6: gönderim yavaşlar (3 Hz < 5 Hz). Veri geliyor ama yavaş: COMM ERROR değil."""
    w = station(send([telem(i) for i in range(30)], period=1 / 3))
    wait(8, lambda: "COMM_LATENCY" in events(w))
    assert ("WARNING", "COMM", "COMM_LATENCY") in logged(w.session.events_path)
    assert "DÜŞÜK HIZ" in w.link_label.text() and RED in w.rate_label.styleSheet()
    assert "COMM_LOST" not in events(w)


def test_exactly_five_hz_with_jitter_is_not_low_rate(station):
    """Telsiz uçuşta tam 5 Hz gönderiyor (şartname sınırı). Geliş zamanı ±40 ms oynasa da ekranda
    "DÜŞÜK HIZ" yanıp sönmemeli. (Eski 1 sn'lik sayımda A6 uçtan uca testinde %15 oranında görülüyordu.)"""
    import random
    rng = random.Random(3)

    def play(conn):
        start = time.monotonic()
        for i in range(45):                      # 9 sn
            time.sleep(max(0, start + i * 0.2 + rng.uniform(-0.04, 0.04) - time.monotonic()))
            conn.sendall(telem(i, state=4))
        time.sleep(1)
    w = station(play)
    wait(4)                                      # bağlantı + ilk 3 sn'lik pencere dolsun
    low, end = 0, time.monotonic() + 4
    while time.monotonic() < end:
        wait(0.05)
        low += "DÜŞÜK HIZ" in w.link_label.text()
    assert low == 0 and "COMM_LATENCY" not in events(w)
    assert 4.8 <= float(w.rate_label.text().split()[0]) <= 5.2


def test_short_outage_does_not_cause_fake_low_rate(station):
    """5 Hz'te 1.4 sn kesinti: COMM_LOST/COMM_OK yazılır, ama veri dönünce hız düşük SAYILMAZ
    (kesinti öncesi paketler hız hesabına girmez)."""
    packets = [telem(i, state=4) for i in range(60)]

    def play(conn):                              # aynı bağlantıda: 4 sn veri, 1.4 sn sessizlik, 8 sn veri
        send(packets[:20], period=0.2, hold=1.2)(conn)
        send(packets[20:], period=0.2, hold=1)(conn)
    w = station(play)
    wait(16, lambda: w.reader.valid >= 60)
    log = logged(w.session.events_path)
    assert ("ERROR", "COMM", "COMM_LOST") in log and ("INFO", "COMM", "COMM_OK") in log
    assert ("WARNING", "COMM", "COMM_LATENCY") not in log


def test_disconnect_at_low_rate_does_not_log_fake_losses(station):
    """Kes'e basınca okuma thread'i beklenirken veri gelmez. 3 Hz'te bu sahte COMM_LOST,
    LIDAR_LOST... yazdırıyordu (simülatörle görüldü). Kapanışta sadece SESSION_END olmalı."""
    w = station(send([telem(i) for i in range(40)], period=1 / 3))
    wait(4)
    session = w.session
    w.toggle_connection()
    log = logged(session.events_path)
    assert log[-1] == ("INFO", "APP", "SESSION_END")
    assert not [e for e in log if e[0] == "ERROR"]


def test_very_slow_data_does_not_flood_the_log(station):
    """Uçuşta 1 Hz: her paket 600 ms taze, 400 ms bayat. Gösterge yanıp sönmemeli, log dolmamalı."""
    w = station(send([telem(i) for i in range(8)], period=1.0))
    wait(7)
    log = logged(w.session.events_path)
    assert log.count(("ERROR", "COMM", "COMM_LOST")) == 1 and ("INFO", "COMM", "COMM_OK") not in log
    assert indicator(w, "COMM") == "COMM ERROR"


def test_ramp_slow_data_is_normal_not_error(station):
    """A5: rampada (IDLE/ARMED) görev yükü 0.5 Hz gönderir (Aviyonik raporu). 2 sn'de bir paket
    normal: ERROR yok, 5 Hz uyarısı yok, Hz kırmızı değil."""
    w = station(send([telem(i, state=1) for i in range(6)], period=2.0))
    wait(9)
    log = logged(w.session.events_path)
    assert ("INFO", "APP", "TIMEOUT_MODE") in log and "RAMPA: zaman aşımı 5 sn" in events(w)
    assert not [e for e in log if e[0] in ("ERROR", "WARNING")]
    assert indicator(w, "COMM") == "COMM  OK" and indicator(w, "GNSS") == "GNSS  OK"
    assert "RAMPA" in w.link_label.text() and RED not in w.rate_label.styleSheet()


def test_ramp_silence_is_error_after_ramp_timeout(station):
    """Rampada da kesinti yakalanmalı, ama 5 sn sonra (0.6 sn değil)."""
    w = station(send([telem(i, state=1) for i in range(2)], period=2.0, hold=8))
    wait(3, lambda: w.reader.valid == 2)
    last = time.monotonic()                    # son paket aşağı yukarı şimdi geldi
    wait(3.5)
    assert "COMM_LOST" not in events(w)        # 3.5 sn sessizlik rampada normal
    wait(3, lambda: "COMM_LOST" in events(w))
    assert "COMM_LOST" in events(w) and time.monotonic() - last >= 4.5
    assert "5 sn'den uzun süredir veri yok (RAMPA)" in events(w)


def test_ramp_to_flight_switches_to_strict_timeout(station):
    """Kalkışta (ARMED -> ASCENT) eşik 0.6 sn'ye iner: uçuşta kesinti hemen görünmeli."""
    packets = [telem(i, state=1) for i in range(2)] + [telem(i, state=2) for i in range(2, 22)]
    w = station(send(packets, period=0.1, hold=5))
    wait(4, lambda: w.reader.valid == 22)
    stop = time.monotonic()
    wait(2, lambda: "COMM_LOST" in events(w))
    assert "COMM_LOST" in events(w) and time.monotonic() - stop < 1.2
    assert "UÇUŞ: zaman aşımı 600 ms" in events(w) and "RAMPA: zaman aşımı" in events(w)


def test_v03_fields_are_shown_with_units_and_colors(station):
    """v0.3 alanları decode.py'nin ürettiği tiplerle: flatness %, slope derece, obstacle YES/NO.
    (Paket TCP'den değil doğrudan verilir.)"""
    w = station(lambda conn: time.sleep(5))
    wait(0.5)
    data = {"seq": 1, "state": "DESCENT", "lidar_distance": 3.5, "flatness": 93, "slope": 4.25,
            "obstacle": "NO", "landing_zone": "E", "landing_score": 72, "landing_status": "RISKY"}
    w.on_packet(data)
    assert (value(w, "LIDAR", "flatness"), value(w, "LIDAR", "slope"), value(w, "LIDAR", "obstacle"),
            value(w, "LANDING", "landing_zone")) == ("93 %", "4.2°", "NO", "E")
    obstacle = w.panels["LIDAR"].labels["obstacle"][0]
    assert RED not in obstacle.styleSheet()                     # engel yok: düz yazı
    w.on_packet({**data, "obstacle": "YES"})
    assert obstacle.text() == "YES" and RED in obstacle.styleSheet()
    label = w.panels["LANDING"].labels["landing_status"][0]
    for status_text, color in [("RISKY", YELLOW), ("UNSAFE", RED), ("SAFE", GREEN)]:
        w.on_packet({**data, "landing_status": status_text})
        assert label.text() == status_text and color in label.styleSheet()
    wait(0.8)
    assert value(w, "LIDAR", "flatness") == NO_DATA and label.text() == NO_DATA   # bayatladı


def test_last_fix_survives_disconnect_and_new_session(station):
    w = station(send([telem(i, lat=38.123456) for i in range(10)], hold=5))
    wait(1.5)
    w.toggle_connection()                                  # Kes
    assert value(w, "GNSS", "latitude") == NO_DATA
    assert w.fix_label.text().startswith("38.123456")      # kurtarma ekibi için ekranda kalır
    assert indicator(w, "GNSS") == "GNSS  —" and status(w, "GNSS") == "BAĞLI DEĞİL"
    w.toggle_connection()                                  # yeni oturum (port artık dinlemiyor)
    wait(0.3)
    assert w.fix_label.text().startswith("38.123456")


def test_noise_does_not_flood_events(station):
    def noise(conn):
        while True:
            conn.sendall(b"\xaa\x13\x77" * 50)
            time.sleep(0.005)
    w = station(noise)
    wait(3)
    assert w.reader.invalid > 10
    assert events(w).count("INVALID_PACKET") <= 4


@pytest.mark.parametrize("error", [OSError("x"), PermissionError("x"), TypeError("x")])
def test_reader_thread_survives_unexpected_errors(tmp_path, monkeypatch, error):
    class Port:
        in_waiting = 0

        def read(self, n):
            time.sleep(0.05)
            raise error

        def close(self):
            raise error
    monkeypatch.setattr(gcs_app.serial, "serial_for_url", lambda *a, **k: Port())
    w = gcs_app.GroundStation("COM5", 115200, str(tmp_path))
    w.toggle_connection()
    wait(0.5)
    assert w.reader.isRunning() and type(error).__name__ in events(w)
    w.close()

"""Arayüz + okuma thread'i, TCP üzerinden gerçek paketlerle. PySide6/pyserial yoksa atlanır."""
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
    app = QApplication.instance() or QApplication([])
    MISSING = ""
except ImportError as e:          # CI'da PySide6/pyserial kurulu değil
    MISSING = str(e)

pytestmark = pytest.mark.skipif(bool(MISSING), reason=f"eksik: {MISSING}")


def telem(seq, state=4, t_ms=None, **kw):
    base = dict(lat=38.0, lon=32.5, alt_m=450.0, acc_g=(0, 0, 1), gyro_dps=(0, 0, 0),
                rpy_deg=(0, 0, 0), lidar_cm=450, frame=0, lz=87, batt_mv=7900, flags=1)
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
    return "\n".join(w.events.item(i).text() for i in range(w.events.count()))


def state(w, name):
    return w.panels[name].state.text()


def test_normal_flow_shows_and_records(station):
    w = station(send([telem(i) for i in range(100)]))
    wait(3)
    assert all(state(w, n) == "OK" for n in w.panels)
    assert "Hz" in w.link_label.text() and "DÜŞÜK" not in w.link_label.text()
    assert w.panels["LANDING"].labels["landing_status"][0].text() == "—"   # protokolde yok
    directory, reader = w.session.dir, w.reader
    w.toggle_connection()
    with open(os.path.join(directory, "telemetry.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == reader.valid > 20 and reader.invalid == reader.lost == 0
    assert all(r["timestamp"] and r["landing_score"] == "87" for r in rows)


def test_lidar_dead_from_start_and_gnss_lost(station):
    packets = [telem(i, lidar_cm=proto.INVALID_U16, flags=1 if i < 10 else 0) for i in range(100)]
    w = station(send(packets))
    wait(5)
    assert state(w, "LIDAR").startswith("LIDAR ERROR") and state(w, "GNSS").startswith("GNSS LOST")
    assert state(w, "IMU") == "OK"
    assert "LIDAR ERROR (bağlandıktan beri" in events(w) and "GNSS LOST" in events(w)


def test_corrupt_and_lost_packets(station):
    broken = bytearray(telem(5))
    broken[20] ^= 1
    packets = [telem(i) for i in range(5)] + [bytes(broken)] + [telem(6), telem(10)]
    w = station(send(packets, 0.05, 5))
    wait(3, lambda: w.reader.lost == 4)
    wait(0.3)                          # olaylar arayüz kuyruğundan geçsin
    assert (w.reader.valid, w.reader.invalid, w.reader.lost) == (7, 1, 4)
    assert "CRC hatalı" in events(w) and "PAKET KAYBI: 3" in events(w)


def test_seq_wrap_is_not_loss_and_reboot_is_reported(station):
    packets = [telem(65534, t_ms=100), telem(65535, t_ms=200), telem(0, t_ms=300),
               telem(5000, t_ms=10), telem(5001, t_ms=20)]
    w = station(send(packets, 0.05, 5))
    wait(3, lambda: w.reader.valid == 5)
    wait(0.3)
    assert w.reader.lost == 0 and "yeniden başlamış" in events(w)


def test_landing_score_not_expected_before_descent(station):
    w = station(send([telem(i, state=0, lz=proto.INVALID_U8) for i in range(45)]
                     + [telem(i, state=4, lz=80) for i in range(45, 100)]))
    wait(4)
    assert state(w, "LANDING") == "İNİŞTE HESAPLANACAK" and "LANDING VERİSİ YOK" not in events(w)
    wait(4, lambda: state(w, "LANDING") == "OK")
    assert state(w, "LANDING") == "OK"


def test_silence_then_reconnect(station):
    w = station(send([telem(i) for i in range(10)] + [telem(10)[:20]]),
                send([telem(i) for i in range(11, 99)]))
    wait(3, lambda: not w.linked and w.reader.valid > 5)
    wait(1.3)
    assert "BAĞLANTI YOK" in w.link_label.text() and state(w, "GNSS").startswith("GNSS LOST")
    assert "yarım paket" in events(w)
    wait(6, lambda: state(w, "GNSS") == "OK")
    assert state(w, "GNSS") == "OK" and w.reader.lost == 1


def test_no_packets_at_all(station):
    w = station(lambda conn: time.sleep(8))
    wait(4.5)
    assert "VERİ GELMİYOR" in w.link_label.text()
    assert all("hiç veri yok" in state(w, n) for n in w.panels)


def test_noise_does_not_flood_events(station):
    def noise(conn):
        while True:
            conn.sendall(b"\xaa\x13\x77" * 50)
            time.sleep(0.005)
    w = station(noise)
    wait(3)
    assert w.reader.invalid > 10
    assert events(w).count("Geçersiz paket") <= 4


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

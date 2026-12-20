"""Ekran + gerçek okuma thread'i, TCP üzerinden gerçek çerçevelerle. PySide6/pyserial yoksa atlanır."""
import os
import socket
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("serial")
pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtWidgets import QApplication

from ground_station import contract as c
from ground_station import serial_reader
from ground_station import station as st
from ground_station.gui.gcs_app import GroundStation
from ground_station.gui.style import OLD_INK
from ground_station.tools.telemetry_sim import frame, oukb_packet, payload_packet

app = QApplication.instance() or QApplication([])
FLIGHT = 0b00100011


def wait(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.01)


class Sender:
    """TCP'den Ö-UKB 10 Hz, görev yükü 5 Hz gönderir. mute içindeki kaynak susar."""

    def __init__(self, sources=(c.OUKB, c.PAYLOAD)):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.url = f"socket://127.0.0.1:{self.server.getsockname()[1]}"
        self.sources, self.mute, self.drop = sources, set(), False
        self.payload = {}
        self.received = b""                        # GCS'den gelen baytlar: hep boş kalmalı
        self.running = True
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        i = 0
        while self.running:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            conn.setblocking(False)
            time.sleep(0.3)                        # pyserial açılışta giriş tamponunu temizliyor
            try:
                while self.running and not self.drop:
                    if c.OUKB in self.sources and c.OUKB not in self.mute:
                        conn.sendall(frame(0x01, oukb_packet(counter=i, ticks=i, status=1)))
                    if i % 2 == 0 and c.PAYLOAD in self.sources and c.PAYLOAD not in self.mute:
                        conn.sendall(frame(0x02, payload_packet(counter=i // 2, ticks=i, status=FLIGHT, **self.payload)))
                    i += 1
                    time.sleep(0.1)
                    try:
                        self.received += conn.recv(100)
                    except BlockingIOError:
                        pass
            except OSError:
                pass
            conn.close()
            self.drop = False

    def close(self):
        self.running = False
        self.server.close()


@pytest.fixture
def start(tmp_path, monkeypatch):
    monkeypatch.setattr(serial_reader, "RECONNECT_S", 0.3)
    opened = []

    def run(*senders):
        window = GroundStation(",".join(s.url for s in senders), str(tmp_path))
        opened.extend([window, *senders])
        window.toggle_connection()
        wait(5, lambda: all(badge(window, s).startswith(st.LIVE) for sender in senders for s in sender.sources))
        return window
    yield run
    for item in opened:
        item.close()


def badge(window, source):
    return window.panels[source].badge.text()


def text(window, source, key):
    return window.panels[source].labels[key].text()


def shown_events(window):
    return "\n".join(window.events.item(i).text() for i in range(window.events.count()))


def test_muted_source_goes_stale_alone(start):
    sender = Sender()
    w = start(sender)
    assert badge(w, c.OUKB) == badge(w, c.PAYLOAD) == st.LIVE
    sender.mute.add(c.PAYLOAD)
    wait(2)
    assert badge(w, c.PAYLOAD).startswith(st.STALE) and badge(w, c.OUKB) == st.LIVE
    assert text(w, c.PAYLOAD, "batt_v") == "12.0 V"                  # eski değer duruyor ama gri
    assert OLD_INK in w.panels[c.PAYLOAD].labels["batt_v"].styleSheet()
    assert "PAYLOAD  LINK_LOST" in shown_events(w) and "OUKB  LINK_LOST" not in shown_events(w)


def test_two_ports(start):
    first, second = Sender((c.OUKB,)), Sender((c.PAYLOAD,))
    w = start(first, second)
    assert badge(w, c.OUKB) == badge(w, c.PAYLOAD) == st.LIVE
    second.close()
    wait(3, lambda: badge(w, c.PAYLOAD) == st.FAULT)
    assert badge(w, c.PAYLOAD) == st.FAULT and badge(w, c.OUKB) == st.LIVE


def test_reconnects_after_drop(start):
    sender = Sender()
    w = start(sender)
    sender.drop = True
    wait(5, lambda: "PORT_LOST" in shown_events(w))
    wait(6, lambda: badge(w, c.PAYLOAD) == st.LIVE)
    assert badge(w, c.PAYLOAD) == st.LIVE and shown_events(w).count("PORT_OK") == 2


def test_frozen_screen_does_not_create_fake_link_loss(start):
    w = start(Sender())
    before = w.station.trackers[c.PAYLOAD].packets
    time.sleep(2.5)                                                  # arayüz thread'i donmuş gibi
    assert w.station.trackers[c.PAYLOAD].packets > before + 8        # kayıt sürdü
    wait(0.5)
    assert "LINK_LOST" not in shown_events(w) and badge(w, c.PAYLOAD) == st.LIVE


def test_gps_loss_and_missing_fields_on_screen(start):
    sender = Sender()
    w = start(sender)
    assert text(w, c.PAYLOAD, "temperature") == text(w, c.PAYLOAD, "pressure") == "pakette yok"
    sender.payload = dict(fix=0)
    wait(2, lambda: text(w, c.PAYLOAD, "position") == "GEÇERSİZ")
    assert text(w, c.PAYLOAD, "position") == "GEÇERSİZ"
    assert "38.024700, 32.506900" in w.panels[c.PAYLOAD].fix_label.text()


def test_never_sends_anything(start):
    sender = Sender()
    w = start(sender)
    wait(1)
    w.toggle_connection()
    assert sender.received == b""


def test_disconnect_writes_no_fake_loss_and_keeps_position(start):
    w = start(Sender())
    w.toggle_connection()
    wait(0.3)
    assert "LINK_LOST" not in shown_events(w) and "SESSION_END" in shown_events(w)
    assert badge(w, c.PAYLOAD) == st.OFF and "38.0247" in w.panels[c.PAYLOAD].fix_label.text()


def test_unopenable_port_and_log_dir(tmp_path):
    w = GroundStation("socket://127.0.0.1:1", str(tmp_path / "logs"))
    w.toggle_connection()
    wait(5, lambda: badge(w, c.OUKB) == st.FAULT)
    assert badge(w, c.OUKB) == st.FAULT and "PORT_OPEN_FAILED" in shown_events(w)
    w.close()
    (tmp_path / "dosya").write_text("")
    w = GroundStation("COM99", str(tmp_path / "dosya"))
    w.toggle_connection()
    assert w.station is None and "AÇILAMADI" in w.statusBar().currentMessage()
    w.close()


def test_open_recording_while_live(start):
    w = start(Sender())
    directory = w.station.session.dir
    w.toggle_connection()
    with open(os.path.join(directory, "payload.csv"), "ab") as f:
        f.write(b"cop\r\n")
    w.toggle_connection()
    wait(5, lambda: badge(w, c.PAYLOAD) == st.LIVE)
    w.open_recording(directory)
    wait(5, lambda: bool(w.log_windows))
    table = w.log_windows[0].problems
    assert [table.item(0, i).text() for i in (1, 3)] == ["payload.csv", "BAD_LINE"]
    wait(1)
    assert "LOG_READ_ERROR" in shown_events(w) and "LINK_LOST" not in shown_events(w)
    assert badge(w, c.PAYLOAD) == st.LIVE and w.open_btn.isEnabled()


def test_live_charts(start):
    w = start(Sender())
    w.show()
    w.tabs.setCurrentIndex(1)
    wait(5, lambda: len(w.charts.rows[c.PAYLOAD]) > 8)
    times, _ = w.charts.curves[c.PAYLOAD, "baro_alt_m"].getOriginalDataset()
    assert len(times) > 8 and len(w.charts.rows[c.OUKB]) > len(w.charts.rows[c.PAYLOAD])
    assert "LINK_LOST" not in shown_events(w)
    w.toggle_connection()
    w.toggle_connection()                                            # yeni oturumda eski grafik kalmaz
    assert not any(w.rows.values())

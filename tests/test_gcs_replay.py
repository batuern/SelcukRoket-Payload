"""Tekrar oynatma canlıyla aynı sonucu veriyor mu, ve kayıt sıklığı raporu."""
import os
import random
import time

import pytest

from ground_station import contract as c
from ground_station import station as st
from ground_station.replay import ReplayReader, prepare
from ground_station.session_logging.log_reader import read_recording
from ground_station.session_logging.rate_report import measure, phases, report, verdict
from ground_station.tools.telemetry_sim import frame, payload_packet, stream_events


@pytest.fixture(scope="module")
def flight(tmp_path_factory):
    """Bütün hata senaryoları + port kopması + sonda sessizlik olan kayıt."""
    now = [0.0]

    class Clock:
        now = staticmethod(lambda: now_value())
        iso = staticmethod(lambda: f"2026-12-20T12:{int(now_value()) // 60:02d}:{now_value() % 60:06.3f}")

    def now_value():
        return now[0]

    def run(until):
        while now[0] + 0.1 < until:
            now[0] += 0.1
            station.tick()
        now[0] = max(now[0], until)

    station = st.Station(["A"], str(tmp_path_factory.mktemp("canli")), clock=Clock)
    station.port_up("A")
    dropped = False
    for t, _, raw in stream_events(hatali=True, rng=random.Random(3)):
        run(round(t + 0.5, 3))
        if t >= 100 and not dropped:
            dropped = True
            station.feed("A", frame(0x02, payload_packet())[:20])      # yarım çerçeve, sonra kablo çıktı
            station.port_down("A", "SerialException: kablo")
            run(now[0] + 2)
            station.port_up("A")
        station.feed("A", raw)
        station.tick()
    run(now[0] + 20)
    station.close("bitti")
    return read_recording(station.session.dir)


def replay(recording, root, speed=100000.0):
    ports, items, clock = prepare(recording)
    station = st.Station(ports, str(root), clock=clock)
    reader = ReplayReader(station, items, clock, speed)
    return station, reader


def live_events(recording):
    """APP olayları hariç: onlar kaydı yapan programı anlatır, uçuşu değil."""
    return [(e["level"], e["source"], e["event"], e["detail"]) for e in recording.events if e["source"] != "APP"]


def test_replay_equals_live(flight, tmp_path):
    station, reader = replay(flight, tmp_path)
    reader.run()
    assert reader.finished and reader.error is None
    station.close("bitti")
    again = read_recording(station.session.dir)
    for source in flight.rows:
        for a, b in zip(again.rows[source], flight.rows[source], strict=True):
            assert a == b, {k: (a[k], b[k]) for k in a if a[k] != b[k]}
    assert again.rows == flight.rows                               # her paketin her alanı
    assert [(f["pc_mono_s"], f["result"], f["raw"]) for f in again.frames] == \
           [(f["pc_mono_s"], f["result"], f["raw"]) for f in flight.frames]
    assert live_events(again) == live_events(flight)
    names = {e["event"] for e in again.events}
    assert {"PORT_LOST", "LINK_LOST", "LINK_OK", "TIME_WRAP", "CRC_ERROR", "GPS_INVALID", "BATT_LOW"} <= names


def test_replay_continues_into_the_silence_at_the_end(flight, tmp_path):
    station, reader = replay(flight, tmp_path)
    reader.run()
    info = station.snapshot()["sources"][c.PAYLOAD]
    assert info["state"] == st.STALE and info["age"] > 15
    station.close("bitti")


@pytest.mark.parametrize("speed", [1.0, 5.0])
def test_speed_pause_and_step(flight, tmp_path, speed):
    station, reader = replay(flight, tmp_path, speed)
    began = time.monotonic()
    reader.start()
    time.sleep(1.0)
    played, real = reader.clock.t, time.monotonic() - began
    assert played == pytest.approx(real * speed, abs=0.1 * speed)

    reader.paused = True
    time.sleep(0.1)
    frozen = station.snapshot()
    time.sleep(0.4)
    assert station.snapshot()["elapsed"] == frozen["elapsed"]      # duraklatınca veri eskimez

    def packets():
        return sum(s["packets"] for s in station.snapshot()["sources"].values())
    before = packets()
    for i in range(1, 4):
        reader.step()
        time.sleep(0.1)
        assert packets() == before + i
    reader.stop()
    reader.join(2)
    assert not reader.is_alive()
    station.close("bitti")


def test_recording_without_raw_frames_cannot_be_replayed(flight):
    class Empty:
        frames = []
    with pytest.raises(ValueError, match="ham kayıt"):
        prepare(Empty)


def test_damaged_recording_is_replayed_as_far_as_possible(flight, tmp_path):
    with open(os.path.join(flight.dir, "raw_frames.hex"), "rb") as f:
        lines = f.read().split(b"\r\n")
    lines[20] = lines[20][:30]
    lines[30] = b"," + lines[30].split(b",", 1)[1]                 # saati silinmiş satır
    lines[40], lines[41] = lines[41], lines[40]                    # zaman geri gidiyor
    (tmp_path / "bozuk").mkdir()
    (tmp_path / "bozuk" / "raw_frames.hex").write_bytes(b"\r\n".join(lines))
    damaged = read_recording(str(tmp_path / "bozuk"))
    station, reader = replay(damaged, tmp_path)                    # olay dosyası da yok
    reader.run()
    assert reader.finished and reader.error is None
    assert station.trackers[c.OUKB].packets > 500
    station.close("bitti")


# ---- ekran
def test_replay_on_screen_stays_apart_from_live(flight, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("serial")
    pytest.importorskip("pyqtgraph")
    widgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    app = widgets.QApplication.instance() or widgets.QApplication([])
    from ground_station.gui.gcs_app import GroundStation
    window = GroundStation("COM_YOK", str(tmp_path / "logs"))
    try:
        window.start_replay(flight, speed=100000.0)
        window.readers[0].join(20)
        window.toggle_judge()
        window.refresh()
        app.processEvents()
        assert "CANLI DEĞİL" in window.replay_label.text() and "kayıt bitti" in window.replay_label.text()
        assert "TEKRAR OYNATMA" in window.judge.notice.text()
        assert not window.replay_bar.isHidden() and window.tracks[c.PAYLOAD].points
        folder = window.replay_dir.name
        window.toggle_connection()                                 # Oynatmayı Bitir
        assert window.station is None and window.replay is None and window.replay_bar.isHidden()
        assert window.last_fixes == {}                             # eski konum canlı oturuma taşınmaz
        assert not window.tracks[c.PAYLOAD].points
        assert not os.path.exists(folder) and not (tmp_path / "logs").exists()
    finally:
        window.close()


# ---- kayıt sıklığı raporu
def test_rate_measurement():
    def row(t, mode=c.UCUS, lost=0):
        return {"pc_mono_s": t, "mode": mode, "lost_since_prev": lost}
    times = [i / 5 for i in range(50)] + [12 + i / 5 for i in range(50)]       # arada 2.2 sn boşluk
    rows = [row(t, lost=10 if t == 12 else 0) for t in times]
    m = measure(rows)
    assert m["gap"] == pytest.approx(2.2) and m["lost"] == 10
    assert m["loss_percent"] == pytest.approx(100 * 10 / 110)
    assert m["rate"] == pytest.approx(99 / 21.8)
    assert 2.6 <= m["lowest"] <= 3.2
    groups = phases([row(0, c.RAMPA), row(2, c.RAMPA), row(3.5)])
    assert [mode for mode, _ in groups] == [c.RAMPA, c.UCUS]
    assert measure(groups[0][1], groups[1][1][0])["gap"] == 2
    assert measure(groups[1][1])["rate"] is None                   # tek paketten hız çıkmaz


def test_rate_verdict():
    assert [verdict(c.PAYLOAD, c.UCUS, r) for r in (5.0, 4.9, 3.0)] == ["sağlıyor", "SINIRDA", "SAĞLAMIYOR"]
    assert verdict(c.PAYLOAD, c.RAMPA, 0.5) == "" and verdict(c.OUKB, c.UCUS, 1.0) == ""


def test_report_of_a_flight(flight):
    text = report(flight)
    assert text.count(f"| {c.PAYLOAD} |") == 3 and "SINIRDA" in text or "SAĞLAMIYOR" in text

"""Konum hesapları, harita ve hakem ekranı (Görev 5)."""
import os
import random
import time

import pytest

from ground_station import contract as c
from ground_station import geo
from ground_station import station as st
from ground_station.tools.telemetry_sim import frame, oukb_packet, payload_packet, stream_events

PAD = (38.0247, 32.5069)


# ---- hesaplar
def test_distance_and_bearing_known_values():
    assert geo.distance_m((0, 0), (0, 1)) == pytest.approx(111195, abs=1)      # ekvatorda 1 derece
    assert geo.distance_m((41.0082, 28.9784), (39.9334, 32.8597)) == pytest.approx(349_400, rel=0.01)   # İstanbul-Ankara
    assert geo.distance_m(PAD, PAD) == 0
    for target, expected, name in (((1, 0), 0, "K"), ((0, 1), 90, "D"), ((-1, 0), 180, "G"), ((0, -1), 270, "B")):
        assert geo.bearing_deg((0, 0), target) == pytest.approx(expected)
        assert geo.direction(expected) == name
    assert geo.direction(359) == "K" and geo.direction(46) == "KD"


def test_map_plane_agrees_with_distance():
    for target in ((38.06, 32.55), (37.99, 32.47), (38.1, 32.5069)):
        x, y = geo.to_xy(PAD, target)
        assert (x * x + y * y) ** 0.5 == pytest.approx(geo.distance_m(PAD, target), rel=0.001)
        assert (x > 0) == (target[1] > PAD[1]) or target[1] == PAD[1]
        assert (y > 0) == (target[0] > PAD[0])


@pytest.mark.parametrize("text", ["", "38.0247", "38,0247, 32,5069", "a, b", "95, 32", "38, 190", "nan, 32"])
def test_bad_position_text(text):
    with pytest.raises(ValueError):
        geo.parse_position(text)


def test_station_position_is_remembered(tmp_path):
    folder = str(tmp_path / "logs")
    assert geo.load_station(folder) is None
    geo.save_station(folder, PAD)
    assert geo.load_station(folder) == PAD
    (tmp_path / "logs" / "yer_istasyonu.json").write_text("{bozuk")
    assert geo.load_station(folder) is None


def fix(lat, lon=32.5, valid=True):
    return {"valid_fix": valid, "lat": lat if valid else None, "lon": lon if valid else None}


def test_track_breaks_where_position_is_missing():
    track = geo.Track()
    for row in (fix(38.0), fix(38.000001), fix(38.001), fix(0, valid=False), fix(0, valid=False), fix(38.002)):
        track.add(row)
    track.add(fix(38.003), gap=True)
    assert track.points == [(38.0, 32.5), (38.001, 32.5), None, (38.002, 32.5), None, (38.003, 32.5)]


# ---- ekran
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def window(tmp_path):
    pytest.importorskip("pyqtgraph")
    widgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    app = widgets.QApplication.instance() or widgets.QApplication([])
    from ground_station.gui.gcs_app import GroundStation
    w = GroundStation("socket://127.0.0.1:1", str(tmp_path))
    yield w
    w.close()
    app.processEvents()


def attach(window, tmp_path, seconds, **options):
    """Uçuşun ilk `seconds` saniyesini şimdi bitmiş gibi oynatıp ekrana bağlar (port açmadan)."""
    port = window.port_edit.text()
    end = time.monotonic()
    start = end - seconds

    class Frozen(st.PcClock):                          # saat durur: bilgisayar yavaşsa veri test sırasında eskimesin
        now = staticmethod(lambda: end)
    station = st.Station([port], str(tmp_path), now=start, clock=Frozen)
    station.port_up(port)
    for t, _, raw in stream_events(rng=random.Random(1), **options):
        if t > seconds:
            break
        station.feed(port, raw, now=start + t)
        station.tick(start + t)
    window.station = station
    window.refresh()
    window.refresh_charts()
    return station


def test_lost_fix_is_not_shown_as_live(window, tmp_path):
    window.map.station = PAD
    attach(window, tmp_path, 84, hatali=True)                 # görev yükünün GPS'i 80. saniyeden beri yok
    window.map.update_map(window.infos(), window.tracks)
    payload, oukb = window.map.cards[c.PAYLOAD], window.map.cards[c.OUKB]
    assert "SON GEÇERLİ KONUM" in payload.age.text() and "CANLI" in payload.badge.text()
    assert oukb.age.text() == "Canlı konum"
    assert "SON KONUM" in window.map.texts[c.PAYLOAD].toPlainText()
    assert window.map.markers[c.PAYLOAD].opts["symbol"] == "x" and window.map.markers[c.OUKB].opts["symbol"] == "o"
    assert "yön 0" in payload.where.text() and "(KD)" in payload.where.text()      # simülatör kuzeydoğuya uçuyor
    assert None in window.tracks[c.PAYLOAD].points and None not in window.tracks[c.OUKB].points


def test_copy_position(window, tmp_path):
    from PySide6.QtWidgets import QApplication
    attach(window, tmp_path, 10)
    window.map.update_map(window.infos(), window.tracks)
    window.map.cards[c.PAYLOAD].copy()
    assert geo.parse_position(QApplication.clipboard().text()) == PAD


def test_station_entry(window, tmp_path):
    window.map.station_edit.setText("38,0247 32,5")
    window.map.set_station_from_text()
    assert "Kaydedilmedi" in window.map.message.text() and window.map.station is None
    window.map.station_edit.setText("38.0247, 32.5069")
    window.map.set_station_from_text()
    assert window.map.station == PAD == geo.load_station(str(tmp_path))


def test_position_survives_disconnect(window, tmp_path):
    attach(window, tmp_path, 40)
    window.stop_session("test")
    window.map.update_map(window.infos(), window.tracks)
    window.toggle_judge()
    window.refresh()
    assert "SON GEÇERLİ KONUM" in window.map.cards[c.PAYLOAD].age.text()
    panel = window.judge.panels[c.PAYLOAD]
    assert panel.badge.text() == st.OFF and "38.02" in panel.position.text()


def test_judge_window_shows_same_data_without_controls(window, tmp_path):
    from PySide6.QtWidgets import QAbstractButton, QLineEdit
    attach(window, tmp_path, 84, hatali=True)
    window.toggle_judge()
    window.refresh()
    judge = window.judge
    assert judge.isVisible() and "Kapat" in window.judge_btn.text()
    assert "SON GEÇERLİ KONUM" in judge.panels[c.PAYLOAD].position_title.text()
    assert "canlı" in judge.panels[c.OUKB].position_title.text()
    assert not judge.findChildren(QAbstractButton) and not judge.findChildren(QLineEdit)
    assert judge.notice.isVisible()                            # socket:// portu: simülatör uyarısı
    window.toggle_judge()
    assert not judge.isVisible() and "Kapat" not in window.judge_btn.text()


def test_judge_window_never_covers_the_operator_screen(window):
    from PySide6.QtWidgets import QApplication

    class OtherScreen:
        def geometry(self):
            return main.geometry().translated(main.geometry().width(), 0)
    main = QApplication.primaryScreen()
    window.toggle_judge()
    judge = window.judge
    assert not judge.isFullScreen()                            # tek monitör: normal pencere
    assert judge.open_on(main, [main, OtherScreen()]) and judge.isFullScreen()
    judge._screen_removed(None)                                # monitör kablosu çıktı
    assert not judge.isFullScreen() and judge.isVisible()


def test_map_without_any_data(window):
    window.map.update_map(window.infos(), window.tracks)
    assert "Hiç geçerli konum gelmedi" in window.map.cards[c.OUKB].age.text()


def test_far_target_warns_about_station_position(window, tmp_path):
    window.map.station = (41.0, 29.0)
    attach(window, tmp_path, 5)
    window.map.update_map(window.infos(), window.tracks)
    assert "doğru mu" in window.map.cards[c.PAYLOAD].where.text()


def test_recording_has_a_map(window, tmp_path):
    from ground_station.gui.log_window import LogWindow
    from ground_station.session_logging.log_reader import read_recording
    station = st.Station(["A"], str(tmp_path), now=0.0)
    for i in range(20):
        station.feed("A", frame(0x02, payload_packet(i, i * 2, 0b100011, lat=38 + i / 1000, fix=0 if i > 15 else 2)), now=i / 5)
        station.feed("A", frame(0x01, oukb_packet(i, i * 2, fix=0)), now=i / 5)
    station.close("bitti")
    w = LogWindow(read_recording(station.session.dir), station=PAD)
    card = w.map.cards[c.PAYLOAD]
    assert card.position.text().startswith("38.015") and "SON GEÇERLİ KONUM" in card.age.text()
    assert "Hiç geçerli konum" in w.map.cards[c.OUKB].age.text()
    w.close()

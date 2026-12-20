"""Grafik serileri, CSV dışa aktarma ve grafik ekranı (Görev 4)."""
import math
import os
import random

import pytest

from ground_station import contract as c
from ground_station import station as st
from ground_station.session_logging import series
from ground_station.session_logging.log_reader import read_recording
from ground_station.session_logging.series import export_csv, lonely_points, rate_series, value_series
from ground_station.tools.telemetry_sim import stream_events


@pytest.fixture(scope="module")
def flight(tmp_path_factory):
    """Hatalı uçuşun kaydı. Dönüş: (Recording, canlı ekrana giden satırlar)."""
    station = st.Station(["COM3"], str(tmp_path_factory.mktemp("logs")), now=0.0)
    live = {source: [] for source in st.SOURCES}
    for t, _, raw in stream_events(hatali=True, rng=random.Random(1)):
        station.feed("COM3", raw, now=t)
        station.tick(t)
        for source, rows in station.take_rows().items():
            live[source] += rows
    station.close("bitti")
    return read_recording(station.session.dir), live


def row(t, mode=c.UCUS, lost=0, **values):
    return {"pc_mono_s": t, "mode": mode, "lost_since_prev": lost, **values}


def clean(values):
    return [None if math.isnan(v) else v for v in values]


def test_live_rows_equal_recorded_rows(flight):
    rec, live = flight
    for source in st.SOURCES:
        assert len(live[source]) == len(rec.rows[source]) > 400
        for a, b in zip(live[source], rec.rows[source]):
            assert {k: v for k, v in b.items() if k != "pc_mono_s"} == {k: a[k] for k in b if k != "pc_mono_s"}
            assert a["pc_mono_s"] == pytest.approx(b["pc_mono_s"], abs=0.001)


def test_missing_value_and_gap_break_the_line():
    rows = [row(0, v=1), row(0.2, v=None), row(0.4, v=3), row(3.4, lost=14, v=4)]
    times, values = value_series(rows, "v")
    assert clean(values) == [1, None, 3, None, 4] and times == [0, 0.2, 0.4, 0.4, 3.4]


@pytest.mark.parametrize("mode,period", [(c.RAMPA, 5), (c.UCUS, 2)])     # 2: Ö-UKB indi ama hâlâ UÇUŞ görünüyor
def test_slow_sender_is_not_a_gap(mode, period):
    rows = [row(i * period, mode, v=i) for i in range(4)]
    assert value_series(rows, "v")[1] == [0, 1, 2, 3]


def test_pad_outage_is_a_gap():
    rows = [row(0, c.RAMPA, v=1), row(12, c.RAMPA, lost=5, v=2)]
    assert clean(value_series(rows, "v")[1]) == [1, None, 2]


def test_lonely_points_are_not_lost():
    rows = [row(0, v=1), row(3, lost=14, v=2), row(6, lost=14, v=3), row(6.2, v=4)]
    assert lonely_points(*value_series(rows, "v")) == ([0, 3], [1, 2])
    assert lonely_points([], []) == ([], [])


def test_rate_series():
    rows = [row(i * 2, c.RAMPA) for i in range(10)] + [row(20 + i / 5) for i in range(50)]
    rates = clean(rate_series(rows)[1])
    assert rates[9] == pytest.approx(0.5) and rates[10] is None       # mod değişince baştan ölçülür
    assert rates[12:] == pytest.approx([5] * 48)


@pytest.mark.parametrize("source", st.SOURCES)
def test_export_can_be_read_back(flight, tmp_path, source):
    rec, _ = flight
    path = str(tmp_path / "parca.csv")
    expected = [r for r in rec.rows[source] if 40 <= r["pc_mono_s"] <= 90]
    assert export_csv(path, source, rec.rows[source], 40, 90) == len(expected) > 200
    again = read_recording(path)
    assert again.problems == [] and again.rows[source] == expected
    second = str(tmp_path / "ikinci.csv")
    export_csv(second, source, again.rows[source])                    # tekrar dışa aktarınca da aynı dosya
    assert open(path, "rb").read() == open(second, "rb").read()


def test_failed_export_keeps_the_old_file(flight, tmp_path, monkeypatch):
    path = tmp_path / "eski.csv"
    path.write_text("eski")

    def broken(row):
        raise OSError("disk dolu")
    monkeypatch.setattr(series, "csv_row", broken)
    with pytest.raises(OSError):
        export_csv(str(path), c.PAYLOAD, flight[0].rows[c.PAYLOAD])
    assert path.read_text() == "eski" and os.listdir(tmp_path) == ["eski.csv"]


def test_unknown_single_file(tmp_path):
    path = tmp_path / "baska.csv"
    path.write_text("a,b\n1,2\n")
    assert [p.code for p in read_recording(str(path)).problems] == ["UNKNOWN_FILE"]


# ---------------------------------------------------------------- ekran
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt():
    pytest.importorskip("pyqtgraph")
    widgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    return widgets.QApplication.instance() or widgets.QApplication([])


def test_chart_values_on_hover(qt, flight):
    from ground_station.gui.charts import Charts
    charts = Charts()
    charts.set_rows(flight[0].rows)
    charts.show_values_at(83)                                         # görev yükü GPS'i 80-86 sn arası yok
    assert "GPS irt. yok" in charts.readout.text() and "dikey hız" in charts.readout.text()
    charts.show_values_at(-5)
    assert "veri yok" in charts.readout.text()
    charts.set_rows({c.OUKB: [], c.PAYLOAD: []})                      # boş kayıt çökertmez
    charts.close()


def test_log_window_exports_chosen_range(qt, flight, tmp_path):
    from ground_station.gui.log_window import LogWindow
    rec = flight[0]
    window = LogWindow(rec)
    window.source.setCurrentIndex(window.source.findData(c.PAYLOAD))
    window.start.setValue(60)
    window.end.setValue(70)
    path = str(tmp_path / "x.csv")
    window.export_to(path)
    rows = read_recording(path).rows[c.PAYLOAD]
    assert rows and all(60 <= r["pc_mono_s"] <= 70 for r in rows) and str(len(rows)) in window.export_result.text()
    window.export_to(os.path.join(rec.dir, "payload.csv"))            # oturumun kendi dosyası ezilmez
    assert "orijinal" in window.export_result.text()
    assert read_recording(rec.dir).problems == []
    window.start.setValue(1000)
    window.export_to(str(tmp_path / "bos.csv"))
    assert not (tmp_path / "bos.csv").exists()
    window.close()

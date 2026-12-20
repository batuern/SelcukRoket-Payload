"""Geçmiş kayıt penceresi: özet, dosya sorunları, grafikler, CSV dışa aktarma. Canlı ekrandan bağımsızdır."""
import math
import os
from collections import Counter

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from ground_station import geo
from ground_station import station as st
from ground_station.gui.charts import NAMES, Charts
from ground_station.gui.map_view import MapView
from ground_station.session_logging.log_reader import read_recording, summary
from ground_station.session_logging.series import export_csv, is_gap
from ground_station.session_logging.session_log import CSV_NAMES

COLORS = {"ERROR": "#c62828", "WARNING": "#ef6c00"}


class LoadThread(QThread):
    """Uzun kayıt okunurken canlı ekran donmasın diye ayrı thread."""
    loaded = Signal(object)                # Recording
    failed = Signal(str)

    def __init__(self, directory):
        super().__init__()
        self.directory = directory

    def run(self):
        try:
            self.loaded.emit(read_recording(self.directory))
        except Exception as e:             # beklenmeyen hata programı kapatmasın, ekranda görünsün
            self.failed.emit(f"{type(e).__name__}: {e}")


def make_table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    table.horizontalHeader().setStretchLastSection(True)
    return table


def add_row(table, values, color=None):
    row = table.rowCount()
    table.insertRow(row)
    for column, value in enumerate(values):
        item = QTableWidgetItem("" if value is None else str(value))
        if color:
            item.setForeground(QColor(color))
        table.setItem(row, column, item)


class LogWindow(QWidget):
    def __init__(self, recording, station=None):
        """station: yer istasyonunun konumu (haritada mesafe için) ya da None."""
        super().__init__()
        self.recording = rec = recording
        self.setWindowTitle(f"Kayıt: {rec.path}")
        self.resize(1200, 800)

        closed = rec.meta.get("end", "?")
        info = QLabel(f"Kayıt: {rec.path}\nFormat: {rec.meta.get('format', 'bilinmiyor')}\n"
                      f"Sözleşme: {rec.meta.get('contract_status', 'bilinmiyor')}\n"
                      f"Başlangıç: {rec.meta.get('start', '?')}    Bitiş: {closed}")
        info.setWordWrap(True)

        self.sources = make_table(["Kaynak", "Paket", "Kayıp", "Süre (sn)", "Ortalama Hz", "İlk paket", "Son paket"])
        self.sources.setMaximumHeight(110)
        for source in CSV_NAMES:
            s = summary(rec, source)
            add_row(self.sources, [source, s["packets"], s["lost"],
                                   None if s["duration"] is None else f"{s['duration']:.1f}",
                                   None if s["rate"] is None else f"{s['rate']:.2f}", s["first"], s["last"]])
        bad = Counter(f["result"] for f in rec.frames if f["result"] != "OK")
        rejected = QLabel("Uçuşta reddedilen veri: " + (", ".join(f"{k}: {n}" for k, n in bad.items()) or "yok"))

        errors = sum(p.level == "ERROR" for p in rec.problems)
        self.result = QLabel("Dosyalar sağlam" if not rec.problems else
                             f"{errors} hata, {len(rec.problems) - errors} uyarı: okunabilen kısım kullanılıyor")
        color = COLORS["ERROR"] if errors else COLORS["WARNING"] if rec.problems else "#2e7d32"
        self.result.setStyleSheet(f"background: {color}; color: white; padding: 5px; font-weight: bold;")
        self.problems = make_table(["Seviye", "Dosya", "Satır", "Kod", "Açıklama"])
        for p in rec.problems:
            add_row(self.problems, [p.level, p.file, p.line, p.code, p.detail], COLORS[p.level])

        overview = QWidget()
        layout = QVBoxLayout(overview)
        for widget in (info, self.sources, rejected, self.result, self.problems):
            layout.addWidget(widget)

        self.charts = Charts()
        self.charts.set_rows(rec.rows)
        times = [rows[i]["pc_mono_s"] for rows in rec.rows.values() if rows for i in (0, -1)]
        self.full_range = (min(times), max(times)) if times else (0, 1)
        self.charts.show_range(*self.full_range)

        self.map = MapView(station)
        self.map.update_map(*self._positions())

        tabs = QTabWidget()
        tabs.addTab(overview, "Özet ve dosya sorunları")
        tabs.addTab(self.charts, "Grafikler")
        tabs.addTab(self.map, "Harita")
        root = QVBoxLayout(self)
        root.addWidget(tabs)
        root.addLayout(self._export_bar())

    def _positions(self):
        """Haritanın istediği biçimde iz ve son geçerli konum. Yaş, kaydın SONUNA göredir."""
        infos, tracks = {}, {}
        for source, rows in self.recording.rows.items():
            track, fix, previous = geo.Track(), None, None
            for row in rows:
                track.add(row, previous is not None and is_gap(previous, row))
                if row["valid_fix"] and row["lat"] is not None and row["lon"] is not None:
                    fix = (row["lat"], row["lon"], row["gps_alt_m"], row["pc_time_iso"] or "", row["pc_mono_s"])
                previous = row
            tracks[source] = track
            infos[source] = {"state": st.RECORDED, "data": None, "fresh": False, "returning": False, "age": None,
                             "last_fix": fix, "fix_age": None if fix is None else self.full_range[1] - fix[4]}
        return infos, tracks

    # ---- CSV dışa aktarma
    def _export_bar(self):
        self.source = QComboBox()
        for source in CSV_NAMES:
            self.source.addItem(NAMES[source], source)
        self.start, self.end = QDoubleSpinBox(), QDoubleSpinBox()
        for box in (self.start, self.end):
            box.setRange(0, 1_000_000)
            box.setDecimals(1)
            box.setSuffix(" sn")
        self._set_times(*self.full_range)
        visible = QPushButton("Grafikte görünen aralık")
        visible.clicked.connect(lambda: self._set_times(*self.charts.visible_range()))
        everything = QPushButton("Tamamı")
        everything.clicked.connect(lambda: self._set_times(*self.full_range))
        save = QPushButton("CSV dışa aktar")
        save.clicked.connect(self._choose_export_path)
        self.export_result = QLabel()
        bar = QHBoxLayout()
        for widget in (self.source, QLabel("Başlangıç"), self.start, QLabel("Bitiş"), self.end,
                       visible, everything, save):
            bar.addWidget(widget)
        bar.addWidget(self.export_result, 1)
        return bar

    def _set_times(self, start, end):
        self.start.setValue(math.floor(start * 10) / 10)          # dışa doğru yuvarla: uçtaki paket düşmesin
        self.end.setValue(math.ceil(end * 10) / 10)

    def _choose_export_path(self):
        name = f"{self.source.currentData().lower()}_{self.start.value():.0f}-{self.end.value():.0f}sn.csv"
        path, _ = QFileDialog.getSaveFileName(self, "CSV dışa aktar", name, "CSV (*.csv)")
        if path:
            self.export_to(path)

    def export_to(self, path):
        source, start, end = self.source.currentData(), self.start.value(), self.end.value()
        target = os.path.realpath(path)
        if os.path.exists(os.path.join(os.path.dirname(target), "raw_frames.hex")):
            self.export_result.setText("Oturum klasörüne yazılmaz (orijinal kayıt bozulmasın), başka klasör seç")
            return
        if not any(start <= row["pc_mono_s"] <= end for row in self.recording.rows[source]):
            self.export_result.setText("Bu aralıkta paket yok, dosya yazılmadı")
            return
        try:
            count = export_csv(path, source, self.recording.rows[source], start, end)
        except OSError as e:
            self.export_result.setText(f"YAZILAMADI: {e}")
            return
        self.export_result.setText(f"{count} satır yazıldı: {os.path.basename(path)}")

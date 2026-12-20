"""Geçmiş kayıt penceresi: oturum özeti ve dosya sorunları. Canlı ekrandan bağımsızdır."""
from collections import Counter

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QHeaderView, QLabel, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ground_station.session_logging.log_reader import read_recording, summary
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
    def __init__(self, recording):
        super().__init__()
        self.recording = rec = recording
        self.setWindowTitle(f"Kayıt: {rec.dir}")
        self.resize(950, 550)

        closed = rec.meta.get("end", "düzgün kapanmamış")
        info = QLabel(f"Klasör: {rec.dir}\nFormat: {rec.meta.get('format', 'bilinmiyor')}\n"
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

        layout = QVBoxLayout(self)
        for widget in (info, self.sources, rejected, self.result, self.problems):
            layout.addWidget(widget)

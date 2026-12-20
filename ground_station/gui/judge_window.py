"""Hakem ekranı (şartname 4.6.38): ikinci monitörde tam ekran, sadece görüntü. Düğme ve giriş alanı yok.

Ana ekranla aynı veriyi kullanır, kendi hesabı yoktur. Ana ekrandaki "Hakem Ekranı" düğmesiyle açılıp kapanır.
"""
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ground_station import contract as c
from ground_station import station as st
from ground_station.gui.style import (BADGE_COLORS, EMPTY, OLD_INK, TITLES, YELLOW, active_bits, badge_text, duration,
                                      paint, position_is_live, set_label)

BIG, SMALL = "font-size: 34px; font-weight: bold;", "font-size: 20px;"
ROWS = [("altitude", "Basınç irtifası"), ("gps_altitude", "GPS irtifası"), ("speed", "Dikey hız"),
        ("rate", "Veri hızı"), ("mode", "Uçuş durumu")]


class JudgePanel(QFrame):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.setFrameShape(QFrame.Shape.StyledPanel)
        title = QLabel(TITLES[source])
        title.setStyleSheet("font-size: 30px; font-weight: bold;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge, self.position_title, self.position, self.bits = QLabel(), QLabel(), QLabel(), QLabel()
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bits.setWordWrap(True)
        self.bits.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.bits.setMinimumHeight(80)                  # durum yazısı uzayınca ekran zıplamasın
        self.values = {}
        grid = QGridLayout()
        for row, (key, name) in enumerate(ROWS):
            if key == "speed" and source == c.PAYLOAD:   # görev yükü paketinde dikey hız yok
                continue
            label = QLabel(name)
            label.setStyleSheet(SMALL)
            self.values[key] = QLabel()
            grid.addWidget(label, row, 0)
            grid.addWidget(self.values[key], row, 1)
        layout = QVBoxLayout(self)
        for widget in (title, self.badge, self.position_title, self.position):
            layout.addWidget(widget)
        layout.addLayout(grid)
        layout.addWidget(self.bits)
        layout.addStretch(1)

    def show_info(self, info):
        paint(self.badge, BADGE_COLORS[info["state"]], badge_text(info), 30)
        fix, data = info["last_fix"], info["data"]
        live = position_is_live(info)
        if fix is None:
            set_label(self.position_title, "Konum", SMALL)
            set_label(self.position, EMPTY, BIG + f"color: {OLD_INK};")
        else:
            set_label(self.position_title, "Konum (canlı)" if live else
                      f"SON GEÇERLİ KONUM, {duration(info['fix_age'])} önce", SMALL)
            set_label(self.position, f"{fix[0]:.6f}, {fix[1]:.6f}", BIG + ("" if live else f"color: {OLD_INK};"))

        texts = dict.fromkeys(self.values, EMPTY)
        bits = ""
        if data is not None:
            reference = "rampaya göre" if self.source == c.PAYLOAD else "referans belirsiz"
            texts["altitude"] = f"{data['baro_alt_m']:.0f} m  ({reference})"
            texts["mode"] = data["mode"]
            if data["gps_alt_m"] is not None:
                texts["gps_altitude"] = f"{data['gps_alt_m']:.0f} m"
            if "speed" in texts:
                texts["speed"] = f"{data['vspeed_ms']:+.0f} m/s"
            if info["rate"] is not None:
                texts["rate"] = f"{info['rate']:.1f} Hz"
            bits = ", ".join(active_bits(self.source, data["status"]))
        color = "" if info["fresh"] else f"color: {OLD_INK};"
        for key, label in self.values.items():
            set_label(label, texts[key], "font-size: 28px; font-weight: bold;" + color)
        set_label(self.bits, bits, SMALL + color)


class JudgeWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Hakem Ekranı")
        self.notice = QLabel()
        self.notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.notice.setStyleSheet(f"background: {YELLOW}; color: black; font-size: 24px; font-weight: bold; padding: 6px;")
        self.notice.hide()
        self.footer = QLabel()
        self.footer.setStyleSheet(SMALL)
        self.panels = {source: JudgePanel(source) for source in st.SOURCES}
        sources = QHBoxLayout()
        for panel in self.panels.values():
            sources.addWidget(panel, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(self.notice)
        layout.addLayout(sources, 1)
        layout.addWidget(self.footer)
        QGuiApplication.instance().screenRemoved.connect(self._screen_removed)

    def open_on(self, main_screen, screens):
        """Ana ekranın OLMADIĞI monitörde tam ekran açılır. Tek monitör varsa normal pencere olur:
        tam ekran açılsa operatörün ekranını kapatırdı. Dönüş: ikinci monitör bulundu mu."""
        other = next((screen for screen in screens if screen is not main_screen), None)
        if other is None:
            self.resize(1100, 700)
            self.showNormal()
            return False
        self.setGeometry(other.geometry())
        self.showFullScreen()
        return True

    def _screen_removed(self, _screen):
        """Monitör kablosu çıkarsa Windows pencereyi ana ekrana taşır: tam ekran kalıp onu kapatmasın."""
        if self.isVisible() and self.isFullScreen():
            self.showNormal()
            self.resize(1100, 700)

    def update_view(self, infos, elapsed, notice):
        """notice: gerçek ve canlı olmayan veri için uyarı yazısı, yoksa boş."""
        self.notice.setText(notice)
        self.notice.setVisible(bool(notice))
        for source, panel in self.panels.items():
            panel.show_info(infos[source])
        session = "Yer istasyonu bağlı değil" if elapsed is None else f"Bağlantı süresi {duration(elapsed)}"
        self.footer.setText(f"Saat {datetime.now():%H:%M:%S}    •    {session}")

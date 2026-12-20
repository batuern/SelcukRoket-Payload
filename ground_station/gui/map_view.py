"""İnternetsiz harita: metre cinsinden doğu/kuzey düzlemi, kaynakların izi ve son geçerli konumları.

Uydu görüntüsü yok: alanda internet olmayacağı için çevrimiçi haritaya güvenilmez.
"""
import math

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from ground_station import contract as c
from ground_station import geo
from ground_station import station as st
from ground_station.gui.charts import BACKGROUND, COLORS, NAMES
from ground_station.gui.style import (BADGE_COLORS, EMPTY, OLD_INK, badge_text, duration, paint, position_is_live,
                                      set_label)

INK, STATION_COLOR = "#efefef", "#efefef"
LABEL_SIDE = {c.OUKB: (1.1, 1), c.PAYLOAD: (-0.1, 1)}     # etiket solda / sağda: üst üste binmesin
MIN_VIEW_M = 200               # bundan fazla yakınlaşma: duran hedefte GPS oynaması uçuş gibi görünmesin
FAR_M = 50_000                 # hedef bundan uzaksa yer istasyonu konumu yanlış girilmiş olabilir
BIG = "font-size: 18px; font-weight: bold;"


class SourceCard(QGroupBox):
    """Haritanın yanındaki kutu: durum, konum, yaşı, yer istasyonundan mesafe/yön, kopyala düğmesi."""

    def __init__(self, source):
        super().__init__(NAMES[source])
        self.badge, self.position, self.age, self.where = QLabel(), QLabel(), QLabel(), QLabel()
        self.position.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.where.setWordWrap(True)
        self.copy_btn = QPushButton("Konumu kopyala")
        self.copy_btn.clicked.connect(self.copy)
        self._copy_text = ""
        layout = QVBoxLayout(self)
        for widget in (self.badge, self.age, self.position, self.where, self.copy_btn):
            layout.addWidget(widget)

    def show_info(self, info, station):
        paint(self.badge, BADGE_COLORS[info["state"]], badge_text(info), 15)
        fix = info["last_fix"]
        self.copy_btn.setEnabled(fix is not None)
        if fix is None:
            set_label(self.age, "Hiç geçerli konum gelmedi", "")
            set_label(self.position, EMPTY, BIG + f"color: {OLD_INK};")
            set_label(self.where, "", "")
            return
        live = position_is_live(info)
        color = "" if live else f"color: {OLD_INK};"
        self._copy_text = f"{fix[0]:.6f}, {fix[1]:.6f}"
        since = "kayıt bitmeden " if info["state"] == st.RECORDED else ""
        set_label(self.age, "Canlı konum" if live else
                  f"SON GEÇERLİ KONUM\n{since}{duration(info['fix_age'])} önce, saat {fix[3][11:19]}", color)
        set_label(self.position, self._copy_text, BIG + color)
        if station is None:
            set_label(self.where, "Mesafe için yer istasyonu konumunu gir", f"color: {OLD_INK};")
        else:
            far = geo.distance_m(station, fix[:2]) > FAR_M
            set_label(self.where, geo.describe(station, fix[:2]) + ("\nÇok uzak: yer istasyonu konumu doğru mu?" if far else ""),
                      "font-size: 15px; font-weight: bold;" + color)

    def copy(self):
        QApplication.clipboard().setText(self._copy_text)


class MapView(QWidget):
    def __init__(self, station=None, on_station_changed=None):
        """station: (enlem, boylam) ya da None. on_station_changed(konum): kullanıcı yeni konum girince çağrılır."""
        super().__init__()
        self.station = station
        self._on_station_changed = on_station_changed
        self.origin = None                               # haritanın (0, 0) noktası
        self._drawn = {}                                 # kaynak -> çizilmiş nokta sayısı (boşuna çizme)

        self.plot = pg.PlotWidget()
        self.plot.setBackground(BACKGROUND)
        self.plot.getViewBox().setDefaultPadding(0.15)   # kenardaki işaretin etiketi kesilmesin
        self.plot.setAspectLocked(True)                  # 1 m doğu = 1 m kuzey, yönler bozulmasın
        self.plot.showGrid(x=True, y=True, alpha=0.15)
        self.plot.setLimits(minXRange=MIN_VIEW_M, minYRange=MIN_VIEW_M)
        for side, text in (("bottom", "Doğu (m)"), ("left", "Kuzey (m)")):
            self.plot.setLabel(side, text)
            self.plot.getAxis(side).enableAutoSIPrefix(False)
        self.tracks, self.markers, self.texts = {}, {}, {}
        for source, color in COLORS.items():
            self.tracks[source] = self.plot.plot(pen=pg.mkPen(color, width=2), connect="finite")
            self.markers[source] = pg.ScatterPlotItem()
            self.texts[source] = pg.TextItem(color=INK, anchor=LABEL_SIDE[source])
            self.texts[source].hide()
            self.plot.addItem(self.markers[source])
            self.plot.addItem(self.texts[source], ignoreBounds=True)
        self.station_marker = pg.ScatterPlotItem(size=16, symbol="t1", brush=STATION_COLOR, pen=None)
        self.station_text = pg.TextItem("Yer istasyonu", color=INK, anchor=(0.5, 0))
        self.station_text.hide()
        self.plot.addItem(self.station_marker)
        self.plot.addItem(self.station_text, ignoreBounds=True)

        self.station_edit = QLineEdit("" if station is None else f"{station[0]:.6f}, {station[1]:.6f}")
        self.station_edit.setPlaceholderText("enlem, boylam")
        self.station_edit.returnPressed.connect(self.set_station_from_text)
        save = QPushButton("Kaydet")
        save.clicked.connect(self.set_station_from_text)
        center = QPushButton("Hepsini göster")
        center.clicked.connect(self.show_all)
        self.message = QLabel()
        self.message.setWordWrap(True)

        side = QVBoxLayout()
        self.cards = {source: SourceCard(source) for source in COLORS}
        for card in self.cards.values():
            side.addWidget(card)
        box = QGroupBox("Yer istasyonunun konumu")
        grid = QGridLayout(box)
        grid.addWidget(self.station_edit, 0, 0)
        grid.addWidget(save, 0, 1)
        grid.addWidget(self.message, 1, 0, 1, 2)
        side.addWidget(box)
        side.addWidget(center)
        side.addWidget(QLabel("Yukarı = gerçek kuzey. Çizgi kopuksa o arada geçerli konum yok."))
        side.addStretch(1)
        layout = QHBoxLayout(self)
        layout.addWidget(self.plot, 1)
        layout.addLayout(side)

    def set_station_from_text(self):
        try:
            station = geo.parse_position(self.station_edit.text())
        except ValueError as e:
            self.message.setText(f"Kaydedilmedi: {e}")
            return
        self.station = station
        self.message.setText("Kaydedildi")
        self.origin = None                               # merkez değişti, her şey yeniden çizilsin
        if self._on_station_changed:
            try:
                self._on_station_changed(station)
            except OSError as e:
                self.message.setText(f"Kullanılıyor ama dosyaya yazılamadı: {e}")

    def show_all(self):
        self.plot.enableAutoRange()

    def update_map(self, infos, tracks):
        """infos: {kaynak: snapshot bilgisi}, tracks: {kaynak: geo.Track}"""
        if self.origin is None:
            fixes = [info["last_fix"][:2] for info in infos.values() if info["last_fix"]]
            self.origin = self.station or (fixes[0] if fixes else None)
            self._drawn.clear()
        for source, card in self.cards.items():
            card.show_info(infos[source], self.station)
            if self.origin is not None:
                self._draw_track(source, tracks[source])
                self._draw_marker(source, infos[source])
        if self.station is not None:
            self.station_marker.setData(*[[v] for v in geo.to_xy(self.origin, self.station)])
            self.station_text.setPos(*geo.to_xy(self.origin, self.station))
            self.station_text.show()

    def _draw_track(self, source, track):
        if self._drawn.get(source) == (id(track), len(track.points)):
            return
        self._drawn[source] = (id(track), len(track.points))
        xy = [(math.nan, math.nan) if p is None else geo.to_xy(self.origin, p) for p in track.points]
        self.tracks[source].setData([x for x, _ in xy], [y for _, y in xy])

    def _draw_marker(self, source, info):
        if info["last_fix"] is None:
            self.markers[source].clear()
            self.texts[source].hide()
            return
        live = position_is_live(info)
        x, y = geo.to_xy(self.origin, info["last_fix"][:2])
        # Canlı: dolu daire. Eski: kaynağının renginde çerçeveli gri çarpı, kurtarma ekibi için daha büyük
        if live:
            self.markers[source].setData([x], [y], symbol="o", size=14, brush=pg.mkBrush(COLORS[source]),
                                         pen=pg.mkPen(BACKGROUND, width=2))
        else:
            self.markers[source].setData([x], [y], symbol="x", size=24, brush=pg.mkBrush(INK),
                                         pen=pg.mkPen(COLORS[source], width=2))
        self.texts[source].setText(NAMES[source] + ("" if live else f"\nSON KONUM, {duration(info['fix_age'])} önce"))
        self.texts[source].setPos(x, y)
        self.texts[source].show()

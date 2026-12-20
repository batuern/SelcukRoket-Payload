"""Altı grafik: irtifalar, dikey hız, batarya, sinyal gücü, paket hızı. Canlı ekran ve eski kayıt ortak kullanır."""
from bisect import bisect_right

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ground_station import contract as c
from ground_station.session_logging.series import lonely_points, rate_series, value_series

BACKGROUND, INK, GRID_ALPHA = "#191919", "#9c9c9c", 0.15
COLORS = {c.OUKB: "#338ced", c.PAYLOAD: "#e76624"}       # kaynak her grafikte aynı renkte
NAMES = {c.OUKB: "Özgün UKB", c.PAYLOAD: "Görev yükü"}
THIN_LINE_ROWS = 3000                                    # bundan çok pakette ince çizgi: 3-4 kat hızlı çiziliyor
RATE = "rate"                                            # kolon değil, hesaplanan seri

# (başlık, [(kaynak, kolon, çizgi adı, kesikli mi)]). İki irtifanın referansı farklı: ayrı grafiklerde.
CHARTS = [
    ("Özgün UKB irtifa (m)", [(c.OUKB, "baro_alt_m", "Basınç (referans belirsiz)", False),
                              (c.OUKB, "gps_alt_m", "GPS", True)]),
    ("Görev yükü irtifa (m)", [(c.PAYLOAD, "baro_alt_m", "Basınç (rampaya göre)", False),
                               (c.PAYLOAD, "gps_alt_m", "GPS", True)]),
    ("Özgün UKB dikey hız (m/s)", [(c.OUKB, "vspeed_ms", "Dikey hız", False)]),
    ("Batarya (V)", [(s, "batt_v", NAMES[s], False) for s in COLORS]),
    ("Sinyal gücü RSSI (dBm)", [(s, "rssi_dbm", NAMES[s], False) for s in COLORS]),
    ("Paket hızı (Hz)", [(s, RATE, NAMES[s], False) for s in COLORS]),
]


def clock(seconds):
    """Oturum saniyesi -> 'dk:sn'."""
    sign, seconds = "-" if seconds < 0 else "", abs(round(seconds))
    return f"{sign}{seconds // 60}:{seconds % 60:02d}"


def legend(lines):
    """Çizgi adları başlıkta: grafiğin içindeki kutu verinin üstünü örtüyordu."""
    if len(lines) < 2:
        return ""
    return "".join(f"&nbsp;&nbsp;&nbsp; <b style='color:{COLORS[source]}'>{'- -' if dashed else '━━'}</b> {name}"
                   for source, _, name, dashed in lines)


class TimeAxis(pg.AxisItem):
    def tickStrings(self, values, scale, spacing):
        return [clock(v) for v in values]


class Charts(QWidget):
    def __init__(self, interactive=True):
        """interactive=False: canlı ekran, pencere kendisi kayar, fareyle oynanmaz."""
        super().__init__()
        self.rows = {source: [] for source in COLORS}
        self.times = {source: [] for source in COLORS}
        self.curves, self.dots, self.plots, self.markers = {}, {}, [], []
        self.area = pg.GraphicsLayoutWidget()
        self.area.setBackground(BACKGROUND)
        for i, (title, lines) in enumerate(CHARTS):
            plot = self.area.addPlot(row=i // 2, col=i % 2, axisItems={"bottom": TimeAxis("bottom")})
            plot.setTitle(title + legend(lines), color="#efefef", size="10pt")
            plot.showGrid(x=True, y=True, alpha=GRID_ALPHA)
            plot.setMouseEnabled(x=interactive, y=False)  # y her zaman görünen veriye göre ayarlanır
            plot.setAutoVisible(y=True)
            plot.setDownsampling(auto=True, mode="peak")  # uzun kayıtta tepe değerler kaybolmadan seyrelt
            plot.setClipToView(True)
            plot.getAxis("left").setWidth(50)              # grafikler alt alta hizalı olsun
            if i:
                plot.setXLink(self.plots[0])
            for source, key, _, dashed in lines:
                pen = pg.mkPen(COLORS[source], width=2, style=Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine)
                self.curves[source, key] = plot.plot(pen=pen, connect="finite")
                self.dots[source, key] = plot.plot(pen=None, symbol="o", symbolSize=5, symbolPen=None,
                                                   symbolBrush=COLORS[source])
            marker = pg.InfiniteLine(angle=90, pen=pg.mkPen(INK, width=1))
            marker.hide()
            plot.addItem(marker, ignoreBounds=True)
            self.plots.append(plot)
            self.markers.append(marker)
        limit = pg.InfiniteLine(
            pos=c.MIN_PAYLOAD_HZ, angle=0, pen=pg.mkPen(INK, width=1, style=Qt.PenStyle.DashLine),
            label="görev yükü uçuşta en az 5 Hz", labelOpts={"color": INK, "position": 0.8, "anchors": [(0.5, 1), (0.5, 1)]})
        limit.setZValue(-10)                             # veri çizgisinin arkasında kalsın
        self.plots[-1].addItem(limit, ignoreBounds=True)
        self.readout = QLabel("Değerleri görmek için fareyi grafiğin üstüne getir")
        self.readout.setMinimumHeight(40)
        layout = QVBoxLayout(self)
        layout.addWidget(self.area, 1)
        layout.addWidget(self.readout)
        self.area.scene().sigMouseMoved.connect(self._mouse_moved)

    def set_rows(self, rows):
        """rows: {kaynak: satırlar}. Saat geri gitmişse (bozuk kayıt) zamana göre sıralanır."""
        for source in self.rows:
            self.rows[source] = sorted(rows[source], key=lambda row: row["pc_mono_s"])
            self.times[source] = [row["pc_mono_s"] for row in self.rows[source]]
        width = 2 if sum(map(len, self.rows.values())) < THIN_LINE_ROWS else 1
        for (source, key), curve in self.curves.items():
            if curve.opts["pen"].width() != width:
                pen = pg.mkPen(curve.opts["pen"])
                pen.setWidth(width)
                curve.setPen(pen)
            data = rate_series(self.rows[source]) if key == RATE else value_series(self.rows[source], key)
            curve.setData(*data)
            self.dots[source, key].setData(*lonely_points(*data))

    def show_range(self, start, end):
        self.plots[0].setXRange(start, end, padding=0)

    def visible_range(self):
        return tuple(self.plots[0].viewRange()[0])

    def _mouse_moved(self, position):
        for plot in self.plots:
            if plot.sceneBoundingRect().contains(position):
                self.show_values_at(plot.vb.mapSceneToView(position).x())
                return

    def show_values_at(self, t):
        """Dikey çizgiyi altı grafikte de t anına koyar, o andaki SON paketin değerlerini yazar."""
        for marker in self.markers:
            marker.setPos(t)
            marker.show()
        lines = []
        for source in COLORS:
            i = bisect_right(self.times[source], t) - 1
            if i < 0:
                lines.append(f"{NAMES[source]}: veri yok")
                continue
            row = self.rows[source][i]
            parts = [f"{NAMES[source]} {clock(row['pc_mono_s'])} ({t - row['pc_mono_s']:.1f} sn önceki paket)",
                     row["mode"] or "mod ?"]
            for label, key, unit in (("basınç irt.", "baro_alt_m", "m"), ("GPS irt.", "gps_alt_m", "m"),
                                     ("dikey hız", "vspeed_ms", "m/s"), ("batarya", "batt_v", "V"),
                                     ("RSSI", "rssi_dbm", "dBm")):
                if key in row:
                    parts.append(f"{label} {'yok' if row[key] is None else f'{row[key]} {unit}'}")
            lines.append("  •  ".join(parts))
        self.readout.setText("\n".join(lines))

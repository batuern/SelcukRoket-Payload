"""Salt okunur yer istasyonu ekranı (PySide6). Depo kökünden çalıştırılır:

    python -m ground_station.gui.gcs_app                        # simülatör
    python -m ground_station.gui.gcs_app --port COM3            # tek alıcı
    python -m ground_station.gui.gcs_app --port COM3,COM4       # her kaynağın alıcısı ayrı

Bu dosyada karar yok: 200 ms'de bir Station.snapshot() alınır ve çizilir. Kayıt ve bağlantı takibi
okuma tarafında (station.py) yapılır, ekran donsa da devam eder.
"""
import argparse
import sys
import tempfile
import time
from collections import deque
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

from ground_station import contract as c
from ground_station import geo
from ground_station import station as st
from ground_station.gui.charts import Charts
from ground_station.gui.judge_window import JudgeWindow
from ground_station.gui.log_window import LoadThread, LogWindow
from ground_station.gui.map_view import MapView
from ground_station.gui.style import (BADGE_COLORS, EMPTY, GREEN, GREY, OLD_INK, ORANGE, RED, TITLES, YELLOW, active_bits,
                                      badge_text, duration, paint, position_is_live, set_label)
from ground_station.replay import ReplayReader, prepare
from ground_station.serial_reader import PortReader
from ground_station.session_logging.series import is_gap

VALUE = "font-size: 17px; font-weight: bold;"
OLD = VALUE + f"color: {OLD_INK};"                  # eski ya da olmayan değer
ALARM = VALUE + f"color: white; background: {RED};"
NOT_IN_PACKET = "pakette yok"
CHART_S = 600                                    # canlı grafik son 10 dakikayı gösterir

# (anahtar, etiket, biçim). Biçim None ise değer _special() içinde hazırlanır.
LINK_FIELDS = [("age", "Veri yaşı", None), ("rate", "Paket hızı", None), ("lost", "Kayıp paket", None),
               ("signal", "RSSI / SNR", None), ("first", "İlk paket", None), ("rows", "Kayıt", None)]
FIELDS = {
    c.OUKB: LINK_FIELDS + [
        ("mode", "Mod", "{}"), ("position", "Konum", None), ("gps_alt_m", "GPS irtifası", "{:.1f} m"),
        ("gps", "Uydu / fix", None), ("baro_alt_m", "Basınç irtifası (referans belirsiz)", "{:.1f} m"),
        ("vspeed_ms", "Dikey hız", "{:+.1f} m/s"), ("pressure_hpa", "Basınç", "{:.1f} hPa"),
        ("temperature", "Sıcaklık", None), ("batt_v", "Batarya", "{:.1f} V"), ("bits", "Durum", None)],
    c.PAYLOAD: LINK_FIELDS + [
        ("mode", "Mod", "{}"), ("position", "Konum", None), ("gps_alt_m", "GPS irtifası", "{:.1f} m"),
        ("gps", "Uydu / fix", None), ("baro_alt_m", "Basınç irtifası (rampaya göre)", "{:.1f} m"),
        ("pressure", "Basınç", None), ("temperature", "Sıcaklık", None), ("batt_v", "Batarya", "{:.1f} V"),
        ("sd", "Yükteki SD kaydı", None), ("science", "Bilimsel veri (ham)", None), ("bits", "Durum", None)],
}


class SourcePanel(QGroupBox):
    """Tek bir kaynağın kutusu. Sadece kendi kaynağının verisini görür, diğerinden etkilenmez."""

    def __init__(self, source):
        super().__init__(TITLES[source])
        self.source = source
        self.labels = {}
        self.formats = {}
        self.badge = QLabel()
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.fix_label = QLabel()                       # son geçerli konum: fareyle seçilip kopyalanabilir
        self.fix_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid = QGridLayout(self)
        grid.setColumnStretch(1, 1)
        grid.addWidget(self.badge, 0, 0, 1, 2)
        for row, (key, title, template) in enumerate(FIELDS[source], start=1):
            value = QLabel(EMPTY)
            value.setWordWrap(True)
            grid.addWidget(QLabel(title), row, 0)
            grid.addWidget(value, row, 1)
            self.labels[key], self.formats[key] = value, template
        last = grid.rowCount()
        grid.addWidget(QLabel("SON GEÇERLİ KONUM"), last, 0)
        grid.addWidget(self.fix_label, last, 1)
        grid.setRowStretch(last + 1, 1)
        self.show_off(None)

    def show_off(self, last_fix):
        """Bağlı değil: değerler silinir, son geçerli konum kalır (kurtarma ekibi için)."""
        paint(self.badge, GREY, st.OFF)
        for label in self.labels.values():
            set_label(label, EMPTY, OLD)
        if last_fix is None:
            set_label(self.fix_label, EMPTY, OLD)
        else:
            set_label(self.fix_label, f"{last_fix[0]:.6f}, {last_fix[1]:.6f}\nsaat {last_fix[3][11:19]}", OLD)

    def show_source(self, info, snap):
        text = badge_text(info)
        late = info["state"] == st.NO_DATA and snap["elapsed"] > c.FIRST_PACKET_LIMIT_S
        paint(self.badge, RED if late else BADGE_COLORS[info["state"]], text + ("  •  2 dk geçti!" if late else ""))

        base = VALUE if info["fresh"] else OLD          # eski değer silinmez ama gri yazılır
        for key, label in self.labels.items():
            if self.formats[key] is None:
                text, style = self._special(key, info, snap, base)
            else:
                value = info["data"][key] if info["data"] else None
                text = EMPTY if value is None else self.formats[key].format(value)
                style = base
                if info["data"] and key in info["data"]["saturated"]:
                    text, style = text + "  SINIRDA", ALARM
                if key == "batt_v" and self.source == c.PAYLOAD and info["data"] and info["data"]["status"] & (1 << 7):
                    text, style = text + "  DÜŞÜK", ALARM if info["fresh"] else OLD
            set_label(label, text, style)
        self._show_fix(info)

    def _special(self, key, info, snap, base):
        """Birden fazla alandan oluşan ya da koşullu satırlar. Dönüş: (metin, stil)."""
        data = info["data"]
        if key == "age":
            return (EMPTY, OLD) if info["age"] is None else (duration(info["age"]), base)
        if key == "rate":
            if info["rate"] is None:
                return EMPTY, OLD
            if info["low_rate"]:
                return f"{info['rate']:.1f} Hz  < {c.MIN_PAYLOAD_HZ:.0f} Hz", ALARM
            return f"{info['rate']:.1f} Hz", base
        if key == "lost":
            total = info["packets"] + info["lost"]
            percent = f"  (%{100 * info['lost'] / total:.1f})" if total else ""
            return f"{info['lost']} / {total}{percent}", VALUE
        if key == "first":
            if info["first_after"] is None:
                return f"bekleniyor, {duration(snap['elapsed'])}", VALUE
            return f"{duration(info['first_after'])} sonra geldi", VALUE
        if key == "rows":
            if snap["disk_error"]:
                return "DİSKE YAZILAMIYOR", ALARM
            return f"{snap['rows'][self.source]} satır", VALUE
        if key in ("pressure", "temperature"):
            return NOT_IN_PACKET, OLD
        if data is None:
            return EMPTY, OLD
        if key == "signal":
            return f"{data['rssi_dbm']} dBm / {data['snr_db']:.1f} dB", base
        if key == "gps":
            names = {0: "fix YOK", 1: "2D", 2: "3D"}
            return f"{data['sats']} / {names.get(data['fix'], '?')}", base
        if key == "position":
            if not data["valid_fix"]:
                return "GEÇERSİZ", ALARM if info["fresh"] else OLD
            return f"{data['lat']:.6f}, {data['lon']:.6f}", base
        if key == "sd":
            if data["status"] & (1 << 5):
                return "çalışıyor", base
            return "ÇALIŞMIYOR", ALARM if info["fresh"] else OLD
        if key == "science":
            return data["science_hex"], (base + "font-size: 11px;")
        return ", ".join(active_bits(self.source, data["status"])) or EMPTY, base + "font-size: 13px;"

    def _show_fix(self, info):
        if info["last_fix"] is None:
            set_label(self.fix_label, EMPTY, OLD)
            return
        lat, lon, *_ = info["last_fix"]
        set_label(self.fix_label, f"{lat:.6f}, {lon:.6f}\n{duration(info['fix_age'])} önce",
                  VALUE if position_is_live(info) else OLD)


class GroundStation(QMainWindow):
    def __init__(self, ports, log_dir="logs"):
        super().__init__()
        self.setWindowTitle("Yer İstasyonu (salt okunur)")
        self.setStyleSheet("QGroupBox { font-size: 17px; font-weight: bold; } QLabel { font-size: 13px; }")
        self.log_dir = log_dir
        self.station = None                             # Bağlan'da açılır, Kes'te kapanır
        self.readers = []
        self.replay = None                              # tekrar oynatma sürüyorsa ReplayReader
        self.replay_dir = None                          # onun geçici kayıt klasörü
        self.rows = {source: deque() for source in st.SOURCES}      # grafiğin son CHART_S saniyesi
        self.tracks = {source: geo.Track() for source in st.SOURCES}    # haritadaki iz (bütün oturum)
        self.last_rows = {}                             # kaynak -> son satır (izde kesintiyi bulmak için)
        self.judge = None                               # hakem ekranı, ilk açılışta oluşur
        self.last_fixes = {}                            # oturumlar arası taşınır
        self.log_windows = []                           # açık kayıt pencereleri
        self.loader = None                              # kayıt okuyan thread

        self.port_edit = QLineEdit(ports)
        self.port_edit.setToolTip("Birden fazla port virgülle ayrılır: COM3,COM4")
        self.connect_btn = QPushButton("Bağlan")
        self.connect_btn.clicked.connect(self.toggle_connection)
        self.port_label = QLabel()
        self.port_label.setMinimumWidth(320)
        top = QHBoxLayout()
        top.addWidget(QLabel("Port:"))
        top.addWidget(self.port_edit, 1)
        top.addWidget(self.connect_btn)
        top.addWidget(self.port_label)
        self.open_btn = QPushButton("Kayıt Aç")
        menu = QMenu(self.open_btn)
        menu.addAction("Oturum klasörü...", self.choose_recording)
        menu.addAction("Dışa aktarılmış CSV...", self.choose_csv)
        menu.addSeparator()
        menu.addAction("Tekrar oynat...", self.choose_replay)
        self.open_btn.setMenu(menu)
        top.addWidget(self.open_btn)
        self.judge_btn = QPushButton("Hakem Ekranı")
        self.judge_btn.clicked.connect(self.toggle_judge)
        top.addWidget(self.judge_btn)

        notice = QLabel(f"Paket sözleşmesi: {c.CONTRACT_STATUS}")
        notice.setStyleSheet(f"background: {YELLOW}; color: black; padding: 3px;")

        self.replay_bar = self._make_replay_bar()

        self.panels = {source: SourcePanel(source) for source in st.SOURCES}
        sources = QHBoxLayout()
        for panel in self.panels.values():
            sources.addWidget(panel, 3)
        sources.addWidget(self._skylogic_panel(), 1)

        self.bad_label = QLabel()
        self.events = QListWidget()
        self.events.setMaximumHeight(150)
        root = QVBoxLayout()
        root.addLayout(top)
        root.addWidget(notice)
        root.addWidget(self.replay_bar)
        values = QWidget()
        values.setLayout(sources)
        self.charts = Charts(interactive=False)
        self.tabs = QTabWidget()
        self.tabs.addTab(values, "Değerler")
        self.map = MapView(geo.load_station(log_dir), lambda position: geo.save_station(self.log_dir, position))
        self.tabs.addTab(self.charts, "Grafikler (son 10 dk)")
        self.tabs.addTab(self.map, "Harita")
        self.tabs.currentChanged.connect(self.refresh_charts)
        root.addWidget(self.tabs, 1)
        root.addWidget(self.bad_label)
        root.addWidget(self.events)
        central = QWidget()
        central.setLayout(root)
        self.setCentralWidget(central)
        self.resize(1250, 800)
        self.statusBar().showMessage("Kayıt yok. Bağlan'a basınca yeni oturum klasörü açılır")

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(200)
        self.chart_timer = QTimer(self)                 # grafik çizmek pahalı: saniyede bir yeter
        self.chart_timer.timeout.connect(self.refresh_charts)
        self.chart_timer.start(1000)
        self.refresh()

    def _skylogic_panel(self):
        """Üçüncü kaynağın yeri. Formatı doğrulanmadığı için veri okunmuyor."""
        box = QGroupBox(TITLES[c.SKYLOGIC])
        badge = QLabel()
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        paint(badge, GREY, st.NO_DATA)
        note = QLabel("Format doğrulanmadı.\nKart gelince eklenecek.")
        note.setWordWrap(True)
        layout = QVBoxLayout(box)
        layout.addWidget(badge)
        layout.addWidget(note)
        layout.addStretch(1)
        return box

    # ---- bağlantı
    def toggle_connection(self):
        if self.station is None:
            self.start_session()
        else:
            self.stop_session("Kullanıcı kesti")

    def start_session(self):
        # dict.fromkeys: aynı port iki kez yazıldıysa bir kez aç (sırayı koruyarak)
        ports = list(dict.fromkeys(p.strip() for p in self.port_edit.text().split(",") if p.strip()))
        if not ports:
            self.statusBar().showMessage("Port yazılmadı")
            return
        try:
            self.station = st.Station(ports, self.log_dir, self.last_fixes)
        except OSError as e:
            self.statusBar().showMessage(f"KAYIT KLASÖRÜ AÇILAMADI, bağlanılmadı: {e}")
            return
        self._clear_rows()
        self.readers = [PortReader(port, self.station) for port in ports]
        for reader in self.readers:
            reader.start()
        self.connect_btn.setText("Kes")
        self.port_edit.setEnabled(False)
        self.refresh()

    def _clear_rows(self):
        for rows in self.rows.values():
            rows.clear()
        self.tracks = {source: geo.Track() for source in st.SOURCES}
        self.last_rows.clear()

    def stop_session(self, reason):
        for reader in self.readers:
            reader.stop()
        for reader in self.readers:
            reader.join(timeout=3)                      # takılan sürücü programı kilitlemesin
        station, self.station, self.readers = self.station, None, []
        error = station.close(reason)
        self._add_events(station.take_events())
        if self.replay is not None:
            self._end_replay()
        else:
            self.last_fixes = {name: t.last_fix for name, t in station.trackers.items() if t.last_fix}
            self.statusBar().showMessage(f"KAYIT TAM KAPATILAMADI ({error}): {station.session.dir}" if error
                                         else f"Kayıt kapandı: {station.session.dir}")
        self.connect_btn.setText("Bağlan")
        self.port_edit.setEnabled(True)
        for source, panel in self.panels.items():
            panel.show_off(self.last_fixes.get(source))
        self.refresh()

    # ---- tekrar oynatma
    def _make_replay_bar(self):
        bar = QWidget()
        bar.setStyleSheet(f"background: {ORANGE}; color: white; font-weight: bold;")
        button_style = "background: #2d2d2d; color: white; font-weight: bold; padding: 5px 14px; border-radius: 4px;"
        self.replay_label = QLabel()
        self.pause_btn = QPushButton()
        self.pause_btn.clicked.connect(self.toggle_pause)
        step = QPushButton("Sonraki paket")
        step.clicked.connect(lambda: self.replay.step())
        self.speed_btn = QPushButton()
        self.speed_btn.setToolTip("Gerçek hız (1x) ile 5 kat hızlı arasında geçer")
        self.speed_btn.clicked.connect(self.toggle_speed)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.addWidget(self.replay_label, 1)
        for button in (self.pause_btn, step, self.speed_btn):
            button.setStyleSheet(button_style)
            layout.addWidget(button)
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar.hide()
        return bar

    def choose_replay(self):
        if self.station is not None:
            self.statusBar().showMessage("Önce Kes'e bas: canlı veri varken kayıt oynatılmaz", 5000)
            return
        directory = QFileDialog.getExistingDirectory(self, "Oynatılacak oturum klasörünü seç", self.log_dir)
        if directory:
            self.open_recording(directory, self.start_replay)

    def start_replay(self, recording, speed=1.0):
        """Kaydı canlı veriyle aynı koddan geçirir. Geçici klasöre yazar: logs/ içine sahte uçuş karışmaz,
        eski konum da canlı oturuma taşınmaz."""
        self._report_problems(recording)
        if self.station is not None:                    # kayıt okunurken Bağlan'a basılmış
            self._log_error("canlı oturum açık, kayıt oynatılmadı")
            return
        try:
            ports, items, clock = prepare(recording)
            self.replay_dir = tempfile.TemporaryDirectory(prefix="gcs_tekrar_", ignore_cleanup_errors=True)
            self.station = st.Station(ports, self.replay_dir.name, clock=clock)
        except (ValueError, OSError) as e:
            self._log_error(f"{recording.path}: {e}")
            return
        self._clear_rows()
        self.station.take_events()                      # geçici klasörün SESSION_START'ı ekranda kafa karıştırır
        self.replay = ReplayReader(self.station, items, clock, speed)
        self.replay_path = recording.path
        self.readers = [self.replay]
        self.replay.start()
        self.connect_btn.setText("Oynatmayı Bitir")
        self.port_edit.setEnabled(False)
        self.replay_bar.show()
        self.refresh()

    def _end_replay(self):
        self.replay = None
        self.replay_dir.cleanup()
        self._clear_rows()                              # eski uçuşun izi boş ekranda canlı sanılmasın
        self.replay_bar.hide()
        self.statusBar().showMessage("Tekrar oynatma bitti")

    def toggle_pause(self):
        self.replay.paused = not self.replay.paused
        self.refresh()

    def toggle_speed(self):
        self.replay.speed = 5.0 if self.replay.speed == 1.0 else 1.0
        self.refresh()

    def _refresh_replay(self, elapsed):
        replay = self.replay
        state = (f"DURDU: {replay.error}" if replay.error else "kayıt bitti" if replay.finished
                 else "duraklatıldı" if replay.paused else "oynuyor")
        set_label(self.replay_label, f"TEKRAR OYNATMA, CANLI DEĞİL  •  {state}  •  {elapsed:.1f} / {replay.duration:.1f} sn"
                  f"  •  kayıt saati {replay.clock.iso()[:19].replace('T', ' ')}", "font-size: 17px;")
        self.pause_btn.setText("Devam" if replay.paused else "Duraklat")
        self.speed_btn.setText(f"Hız: {replay.speed:.0f}x")

    # ---- hakem ekranı
    def toggle_judge(self):
        if self.judge is None:
            self.judge = JudgeWindow()
        if self.judge.isVisible():
            self.judge.hide()
        elif not self.judge.open_on(self.screen(), QApplication.screens()):
            self.statusBar().showMessage("İkinci monitör bulunamadı, hakem ekranı normal pencere olarak açıldı", 5000)
        self._refresh_judge()

    def _refresh_judge(self):
        if self.judge is None:
            return
        visible = self.judge.isVisible()                # kullanıcı pencereyi X ile de kapatabilir
        self.judge_btn.setText("Hakem Ekranını Kapat" if visible else "Hakem Ekranı")
        if visible:
            running = self.station is not None
            ports = list(self.station.ports) if running else [self.port_edit.text()]
            simulated = any("://" in port for port in ports)    # socket://... = simülatör, COM3 = gerçek alıcı
            if self.replay is not None:
                notice = "TEKRAR OYNATMA, CANLI DEĞİL" + (" (SİMÜLATÖR KAYDI)" if simulated else "")
            else:
                notice = "SİMÜLATÖR VERİSİ, GERÇEK UÇUŞ DEĞİL" if simulated else ""
            self.judge.update_view(self.infos(), self.station.snapshot()["elapsed"] if running else None, notice)

    def infos(self):
        """Kaynakların durumu. Bağlı değilken sadece son geçerli konum kalır."""
        if self.station is not None:
            return self.station.snapshot()["sources"]
        result = {}
        for source in st.SOURCES:
            fix = self.last_fixes.get(source)
            result[source] = {"state": st.OFF, "data": None, "fresh": False, "returning": False, "age": None,
                              "rate": None, "last_fix": fix, "fix_age": None if fix is None else time.monotonic() - fix[4]}
        return result

    # ---- geçmiş kayıt
    def choose_recording(self):
        directory = QFileDialog.getExistingDirectory(self, "Oturum klasörünü seç", self.log_dir)
        if directory:
            self.open_recording(directory)

    def choose_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, "CSV seç", "", "CSV (*.csv)")
        if path:
            self.open_recording(path)

    def open_recording(self, directory, then=None):
        """then(kayıt): okununca ne yapılsın. Verilmezse kayıt penceresi açılır."""
        self.open_btn.setEnabled(False)
        self.open_btn.setText("Okunuyor...")
        self.loader = LoadThread(directory)
        self.loader.loaded.connect(then or self._recording_loaded)
        self.loader.failed.connect(lambda error: self._log_error(f"{directory}: {error}"))
        self.loader.finished.connect(self._loading_finished)
        self.loader.start()

    def _report_problems(self, recording):
        if recording.problems:
            first = recording.problems[0]
            self._log_error(f"{recording.path}: {len(recording.problems)} sorun, ilki {first.file} {first.code}")

    def _recording_loaded(self, recording):
        self._report_problems(recording)
        self.log_windows = [w for w in self.log_windows if w.isVisible()]      # kapatılanları bırak
        window = LogWindow(recording, self.map.station)
        self.log_windows.append(window)
        window.show()

    def _log_error(self, detail):
        """Canlı oturum varsa onun olay kaydına, yoksa sadece ekrana yazar."""
        event = ("WARNING", "APP", "LOG_READ_ERROR", detail)
        if self.station is not None:
            self.station.event(*event)
        else:
            self._add_events([(datetime.now().isoformat(timespec="milliseconds"), *event)])

    def _loading_finished(self):
        self.open_btn.setEnabled(True)
        self.open_btn.setText("Kayıt Aç")

    # ---- ekran
    def refresh(self):
        self._refresh_judge()
        if self.station is None:
            paint(self.port_label, GREY, st.OFF)
            return
        self._add_events(self.station.take_events())
        snap = self.station.snapshot()
        for source, new_rows in self.station.take_rows().items():
            rows = self.rows[source]
            rows.extend(new_rows)
            for row in new_rows:
                previous = self.last_rows.get(source)
                self.tracks[source].add(row, previous is not None and is_gap(previous, row))
                self.last_rows[source] = row
            while rows and rows[0]["pc_mono_s"] < snap["elapsed"] - CHART_S:
                rows.popleft()
        for source, panel in self.panels.items():
            panel.show_source(snap["sources"][source], snap)
        failed = [port for port, status in snap["ports"].items() if isinstance(status, str)]
        waiting = [port for port, status in snap["ports"].items() if status is None]
        if self.replay is not None:
            self._refresh_replay(snap["elapsed"])
            paint(self.port_label, ORANGE, "TEKRAR OYNATMA")
        elif failed:
            paint(self.port_label, RED, "PORT HATASI: " + ", ".join(failed))
        elif waiting:
            paint(self.port_label, GREY, "AÇILIYOR: " + ", ".join(waiting))
        else:
            paint(self.port_label, GREEN, f"{len(snap['ports'])} PORT AÇIK")
        bad = ", ".join(f"{code}: {n}" for code, n in snap["bad"].items()) or "yok"
        self.bad_label.setText(f"Geçersiz çerçeve: {bad}")
        if snap["disk_error"]:
            self.statusBar().showMessage(f"DİSKE YAZILAMIYOR: {snap['disk_error']}")
        elif self.replay is not None:
            self.statusBar().showMessage(f"Oynatılan kayıt: {self.replay_path}")
        else:
            self.statusBar().showMessage(f"● KAYIT: {snap['dir']}  |  oturum {duration(snap['elapsed'])}  |  "
                                         f"son yazma {(snap['last_write'] or '')[11:19]}")

    def refresh_charts(self):
        """Sadece açık olan sekmeyi çizer. Kes'ten sonra grafikte son görüntü, haritada son konum kalır."""
        if self.map.isVisible():
            self.map.update_map(self.infos(), self.tracks)
        if self.station is not None and self.charts.isVisible():
            self.charts.set_rows(self.rows)
            now = self.station.snapshot()["elapsed"]
            self.charts.show_range(max(0, now - CHART_S), max(now, 60))

    def _add_events(self, events):
        for iso, level, source, event, detail in events:
            item = QListWidgetItem(f"{"TEKRAR  " if self.replay else ""}{iso[11:19]}  [{level}]  {source}  {event}  {detail}")
            if level != "INFO":
                item.setForeground(QColor(RED if level == "ERROR" else ORANGE))
            self.events.insertItem(0, item)
        while self.events.count() > 500:                # dosyada hepsi var
            self.events.takeItem(self.events.count() - 1)

    def closeEvent(self, event):
        if self.station is not None:
            self.stop_session("Program kapatıldı")
        if self.loader is not None:
            self.loader.wait()                          # çalışan thread silinirse program çöker
        for window in self.log_windows:
            window.close()
        if self.judge is not None:
            self.judge.close()
        super().closeEvent(event)


def main():
    ap = argparse.ArgumentParser(description="Salt okunur yer istasyonu")
    ap.add_argument("--port", default="socket://127.0.0.1:50007", help="COM3 ya da COM3,COM4")
    ap.add_argument("--log-dir", default="logs")
    args = ap.parse_args()
    app = QApplication(sys.argv)
    window = GroundStation(args.port, args.log_dir)
    window.showMaximized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Görev yükü Ground Station (PySide6). Depo kökünden çalıştırılır:

    python -m ground_station.gui.gcs_app                 # varsayılan: simülatör
    python -m ground_station.gui.gcs_app --port COM3     # gerçek cihaz

Yapı:
    SerialReader (ayrı thread)                 --sinyal-->  GroundStation (arayüz)
    - bayt okur, çerçeveye ayırır, çözer                    - değerleri gösterir (bayatsa NO DATA)
    - HER baytı diske yazar (session_log.py)                - 200 ms'de bir sensör durumu ve hız
    - seq ile kayıp paket tespit eder                       - durum değişimlerini event log'a yazar
    - bağlantı koparsa yeniden dener

Ekran (plan, bölüm 2):
    GNSS (Lat/Lon/Alt)   IMU (Roll/Pitch/Yaw)   LiDAR (Distance/Flatness/Slope/Obstacle)
    Landing (Zone/Score/Status)   System (LiDAR / IMU / GNSS / COMM: OK ya da ERROR, Hz, son paket)
"""
import argparse
import sys
import time
from collections import deque
from datetime import datetime

import serial
from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QPushButton,
                               QVBoxLayout, QWidget)

from ground_station.session_logging.session_log import SessionLog, now_iso
from ground_station.telemetry.decode import decode_frame
from ground_station.telemetry.frames import FrameBuffer

# Zaman aşımı UÇUŞ MODUNA göre (Aviyonik telsiz raporu, 10 Ara): görev yükü rampada 0.5 Hz
# (2 sn'de bir paket), uçuşta 5 Hz gönderiyor. Tek eşik olsaydı rampada ekran sürekli ERROR olurdu.
# Bir sensörden bu kadar saniye veri gelmezse ERROR. Kesin değerler Batuhan + Aviyonik ile
# netleşince SADECE bu iki sözlük değişir.
TIMEOUTS = {
    "RAMPA": 5.0,   # 0.5 Hz'de ~2 paket kaybı. Rampada 0.2 Hz'e inerse ~12 sn yapılmalı
    "UÇUŞ": 0.6,    # 5 Hz'de 3 paket kaybı: tek tük kayıp alarm vermez, gerçek kesinti hemen görünür
}
# Hz, bu penceredeki paketlerin ARALIKLARINDAN ölçülür: (paket sayısı - 1) / (ilk ile son paket arası).
# Eskiden "son 1 sn'de kaç paket" sayılıyordu. Telsiz tam 5 Hz gönderince geliş zamanı biraz oynadıkça
# pencereye bazen 4 paket düşüyor, ekranda "DÜŞÜK HIZ" yanıp sönüyordu (A6 uçtan uca testinde görüldü).
RATE_WINDOW_S = {"RAMPA": 10.0, "UÇUŞ": 3.0}
# Ölçüm payı: tam 5 Hz'te ölçüm 4.9-5.1 arası oynar. 4.8 altı "düşük" sayılır. Gerçek kayıp yine
# yakalanır: 3 sn'de tek paket kaybı bile ölçümü ~4.6'ya düşürür.
RATE_TOLERANCE_HZ = 0.2
RAMP_STATES = ("IDLE", "ARMED")   # bu durumlarda RAMPA; diğer her durumda (bilinmeyen dahil) UÇUŞ
FIRST_DATA_S = 3.0     # bağlandıktan sonra bu sürede hiç veri gelmeyen sensör hatalı sayılır
# ERROR'dan OK'a dönmek için veri bu kadar süre KESİNTİSİZ gelmeli. Yoksa uçuşta 1 Hz'te her paket
# 600 ms taze, 400 ms bayat olur: gösterge yanıp söner, event log her saniye LOST/OK ile dolar.
RECOVER_S = 1.0
LZ_STALE_S = 3.0       # LANDING_ZONE paketi 1 Hz gelir: bundan eskiyse koordinat NO DATA
RECONNECT_S = 2.0      # bağlantı koparsa kaç saniyede bir yeniden denensin
MIN_RATE_HZ = 5        # şartname 4.3.7: bilimsel veri yer istasyonuna en az 5 Hz (sadece UÇUŞ'ta)
# Hız bu kadar süre düşük kalırsa event log'a COMM_LATENCY yazılır. Uçuştaki 3 sn'lik pencereden UZUN
# olmalı: tek bir kayıp paket hızı 3 sn boyunca ~4.7 Hz gösterir (ekranda görünür, doğru), ama log'a
# her tek kayıp için uyarı yazılmasın. Sadece süren düşüş yazılır.
LOW_RATE_GRACE_S = 4.0
RATE_SETTLE_S = 2.0    # bağlandıktan sonra bu kadar süre hız uyarısı yok (ölçüm otursun)

BAD_EVENT_S = 1.0      # geçersiz veri olayı en fazla saniyede bir yazılır (raw log'da hepsi var)
LANDING_STATES = ("DESCENT", "LANDED")   # iniş skoru bu durumlarda beklenir

NO_DATA = "NO DATA"
GREEN, YELLOW, ORANGE, RED, GREY = "#2e7d32", "#f9a825", "#ef6c00", "#c62828", "#757575"
VALUE_STYLE = "font-size: 22px; font-weight: bold;"
NO_DATA_STYLE = VALUE_STYLE + f"color: {GREY};"
# Landing Status: SAFE yeşil, RISKY sarı, UNSAFE kırmızı (sarı zeminde yazı siyah, okunsun diye)
LANDING_COLORS = {"SAFE": (GREEN, "white"), "RISKY": (YELLOW, "black"), "UNSAFE": (RED, "white")}

# Ekrandaki gruplar: (anahtar, etiket, format). Anahtarlar decode.py'nin ürettikleriyle aynı.
GROUPS = {
    "GNSS": [("latitude", "Latitude", "{:.6f}"), ("longitude", "Longitude", "{:.6f}"),
             ("altitude", "Altitude", "{:.1f} m")],
    "IMU": [("roll", "Roll", "{:+.1f}°"), ("pitch", "Pitch", "{:+.1f}°"),
            ("yaw", "Yaw (göreli)", "{:+.1f}°")],   # manyetometre yok: kuzeye göre değil, kayabilir
    "LIDAR": [("lidar_distance", "Distance", "{:.2f} m"), ("flatness", "Flatness", "{:.0f} %"),
              ("slope", "Slope", "{:.1f}°"), ("obstacle", "Obstacle", "{}")],
    "LANDING": [("landing_zone", "Zone", "{}"), ("landing_score", "Score", "{:.0f} / 100"),
                ("landing_status", "Status", "{}")],
    "SYSTEM": [("state", "Uçuş durumu", "{}"), ("batt_v", "Batarya", "{:.2f} V")],
}
TITLES = {"GNSS": "GNSS", "IMU": "IMU", "LIDAR": "LiDAR", "LANDING": "LANDING", "SYSTEM": "SYSTEM"}


def fmt(template, value):
    """Değeri biçimlendirir. Tip beklenenden farklı gelirse çökmez, olduğu gibi yazar."""
    try:
        return template.format(value)
    except (ValueError, TypeError):
        return str(value)


def set_label(label, text, style):
    """Sadece değiştiyse günceller (stil hesaplamak pahalı, 200 ms'de bir çağrılıyor)."""
    if label.text() != text:
        label.setText(text)
    if label.styleSheet() != style:
        label.setStyleSheet(style)


def paint(label, color, text, fg="white"):
    """Renkli kutu: OK yeşil, ERROR kırmızı, karar yok gri."""
    set_label(label, text, f"color: {fg}; background: {color}; padding: 4px; "
                           f"font-size: 16px; font-weight: bold;")


def ago(seconds):
    if seconds < 60:
        return f"{seconds:.0f} sn önce"
    return f"{seconds // 60:.0f} dk {seconds % 60:.0f} sn önce"


def duration(seconds):
    """Zaman aşımı süresi okunaklı: 0.6 -> '600 ms', 5.0 -> '5 sn'."""
    return f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:g} sn"


def landing_style(status):
    """Landing Status değerinin rengi. Bilinmeyen değer düz yazılır."""
    if status not in LANDING_COLORS:
        return ""
    color, fg = LANDING_COLORS[status]
    return f"color: {fg}; background: {color}; padding: 2px 8px;"


def obstacle_style(value):
    """Engel varsa (YES) kırmızı zemin, yoksa düz yazı."""
    if value == "YES":
        return f"color: white; background: {RED}; padding: 2px 8px;"
    return ""


# ---------------------------------------------------------------- okuma thread'i
class SerialReader(QThread):
    """Seri porttan okur ve HER paketi diske yazar. Arayüzü dondurmamak için ayrı thread'de
    çalışır. Kayıt da burada yapıldığı için arayüz yavaşlasa bile veri kaydı aksamaz.
    Arayüzle sadece sinyallerle konuşur (thread'den widget'a doğrudan dokunulmaz)."""
    packet = Signal(dict)              # geçerli TELEMETRY paketi geldi
    landing_zone = Signal(dict)        # geçerli LANDING_ZONE paketi geldi (1 Hz)
    event = Signal(str, str, str, str) # (level, source, event, detail) -> olay listesi ve log
    link = Signal(bool)                # bağlantı açıldı / kapandı

    def __init__(self, port, baud, session):
        super().__init__()
        self.port, self.baud = port, baud
        self.session = session
        self._running = True
        # sayaçlar (arayüz okur, sadece bu thread yazar)
        self.valid = self.invalid = self.lost = 0
        self._last_seq = self._last_ms = None
        self._disk_error = False
        self._last_bad_event = None
        self._suppressed = 0           # olay listesine yazılmayan geçersiz parça sayısı
        self._range_errors = []
        self._last_state = self._last_errors = None

    def stop(self):
        self._running = False

    def run(self):
        open_error_shown = False
        while self._running:
            try:
                ser = serial.serial_for_url(self.port, baudrate=self.baud, timeout=0.2)
            except Exception as e:                    # thread ASLA sessizce ölmesin (aşağıda da)
                if not open_error_shown:              # her 2 sn'de aynı hatayı basma
                    self.event.emit("ERROR", "COMM", "PORT_OPEN_FAILED",
                                    f"{self.port} açılamadı, yeniden deneniyor: {e}")
                    open_error_shown = True
                self._wait(RECONNECT_S)
                continue
            open_error_shown = False

            self.link.emit(True)
            self.event.emit("INFO", "COMM", "CONNECTED", self.port)
            buffer = FrameBuffer()                     # her bağlantıda boş: eski yarım paket taşınmaz
            try:
                while self._running:
                    chunk = ser.read(max(1, ser.in_waiting))
                    if not chunk:
                        continue                       # timeout, arayüz zaten bayatlığı izliyor
                    self._handle_chunks(buffer.feed(chunk))
            except Exception as e:
                # Kablo çekilince sürücüye göre SerialException dışında hatalar da gelebilir
                # (OSError, PermissionError...). Hangisi olursa olsun yeniden bağlanmayı dene.
                self.event.emit("ERROR", "COMM", "DISCONNECTED", f"{type(e).__name__}: {e}")
            finally:
                try:
                    ser.close()
                except Exception:
                    pass                               # kopmuş port kapanırken de hata verebilir
                self.link.emit(False)
                # Kullanıcı Kes'e bastıysa yarım paket hata değildir, sadece ham kayda girer
                self._handle_chunks(buffer.finish(), count_bad=self._running)
            if self._running:
                self._wait(RECONNECT_S)

    def _handle_chunks(self, chunks, count_bad=True):
        for chunk in chunks:
            timestamp = now_iso()
            data, reason = None, chunk.reason
            if chunk.ok:
                try:
                    data = decode_frame(chunk.raw)
                except ValueError as e:
                    reason = str(e)
            is_telemetry = data is not None and data["type"] == "TELEMETRY"
            in_csv = data is not None and data["type"] in ("TELEMETRY", "LANDING_ZONE")
            self._record(timestamp, chunk.raw, data is not None, data if in_csv else None)
            if data is None:
                if count_bad:
                    self._bad(reason, chunk.raw)
                continue
            self.valid += 1
            if data["type"] != "CMD":              # CMD'nin seq'i yer istasyonunun kendi sayacı
                self._check_seq(data["seq"], data["payload_ms"])
            self._report(data)
            if is_telemetry:
                self.packet.emit(data)

    def _bad(self, reason, raw):
        """Geçersiz veri: atılır (ham kayıtta durur). Yanlış baud gibi durumda olay listesi
        dolmasın diye olay en fazla saniyede bir yazılır."""
        self.invalid += 1
        now = time.monotonic()
        if self._last_bad_event is not None and now - self._last_bad_event < BAD_EVENT_S:
            self._suppressed += 1
            return
        more = f", öncesinde {self._suppressed} tane daha" if self._suppressed else ""
        self.event.emit("ERROR", "PARSER", "INVALID_PACKET",
                        f"{reason}, {len(raw)} bayt{more}: {raw[:16].hex(' ')}")
        self._last_bad_event, self._suppressed = now, 0

    def _record(self, timestamp, raw, ok, row):
        """Diske yaz: ham baytlar her zaman, çözülmüş satır TELEMETRY ise."""
        try:
            self.session.raw(timestamp, raw, ok)
            if row is not None:
                self.session.row(timestamp, row)
            self.session.flush()
        except OSError as e:
            if not self._disk_error:                  # bir kez uyar, göstermeye devam et
                self.event.emit("ERROR", "APP", "DISK_ERROR", f"DİSKE YAZILAMIYOR: {e}")
                self._disk_error = True

    def _check_seq(self, seq, payload_ms):
        """Sıra numarasından kayıp paket tespiti (u16: 65535'ten sonra 0)."""
        if self._last_seq is not None:
            if payload_ms < self._last_ms:
                self.event.emit("WARNING", "PAYLOAD", "PAYLOAD_RESTART",
                                f"görev yükü saati geri gitti ({self._last_ms} -> {payload_ms} ms)")
            else:
                gap = (seq - self._last_seq - 1) & 0xFFFF
                if 0 < gap < 0x8000:
                    self.lost += gap
                    self.event.emit("WARNING", "COMM", "PACKET_LOSS",
                                    f"{gap} paket kayıp (son seq {self._last_seq}, gelen {seq})")
                elif gap >= 0x8000:
                    self.event.emit("WARNING", "COMM", "SEQ_JUMP",
                                    f"seq sırası bozuk ({self._last_seq} -> {seq})")
        self._last_seq, self._last_ms = seq, payload_ms

    def _report(self, data):
        """Görev yükünün bildirdikleri. Tekrar eden durumlar sadece DEĞİŞİNCE yazılır."""
        kind = data["type"]
        if kind == "TELEMETRY":
            if data["state"] != self._last_state:
                self.event.emit("INFO", "PAYLOAD", "STATE_CHANGE", data["state"])
                self._last_state = data["state"]
            if data["range_errors"] != self._range_errors:
                if data["range_errors"]:
                    self.event.emit("WARNING", "PARSER", "OUT_OF_RANGE",
                                    "aralık dışı, atıldı: " + ", ".join(data["range_errors"]))
                else:
                    self.event.emit("INFO", "PARSER", "RANGE_OK", "değerler yeniden aralıkta")
                self._range_errors = data["range_errors"]
        elif kind == "HEARTBEAT":
            if data["errors"] != self._last_errors:
                level = "WARNING" if data["errors"] else "INFO"
                self.event.emit(level, "PAYLOAD", "HEARTBEAT_ERRORS",
                                f"hata maskesi 0x{data['errors']:04X}")
                self._last_errors = data["errors"]
        elif kind == "EVENT":
            self.event.emit("INFO", "PAYLOAD", "FLIGHT_EVENT", f"{data['event']} (arg {data['arg']})")
        elif kind == "ACK":
            self.event.emit("INFO", "PAYLOAD", "ACK", f"{data['cmd']} {data['ack']}")
        elif kind == "LANDING_ZONE":
            self.landing_zone.emit(data)   # Hz'e sayılmaz: Hz sadece packet (TELEMETRY) sinyalinden
        elif kind != "CMD":
            self.event.emit("WARNING", "PARSER", "UNKNOWN_TYPE", f"bilinmeyen paket tipi {kind}")

    def _wait(self, seconds):
        end = time.monotonic() + seconds
        while self._running and time.monotonic() < end:
            time.sleep(0.05)


# ---------------------------------------------------------------- sensör durumu
class Sensor:
    """Bir sensörün OK/ERROR durumu. Sensörün alanlarına en son ne zaman veri geldiğine bakılır:
    moda göre zaman aşımından (TIMEOUTS) eskiyse ERROR. Olay sadece durum DEĞİŞİNCE yazılır (OK->ERROR, ERROR->OK)."""

    def __init__(self, name, keys, error_text, lost_event, ok_event, source=None, level="ERROR"):
        self.name = name                     # göstergedeki ad
        self.keys = keys                     # bu alanların HEPSİ taze ise sensör OK
        self.error_text = error_text         # ekranda: "GNSS LOST", "LIDAR ERROR"...
        self.lost_event, self.ok_event = lost_event, ok_event
        self.source = source or name         # event log'daki source
        self.level = level                   # kayıp olayının seviyesi
        self.ok = None                       # son karar: None (henüz yok), True, False
        self.down_since = None               # kesintiden önceki son veri zamanı
        self.fresh_since = None              # veri ne zamandan beri kesintisiz taze (RECOVER_S)

    def reset(self):
        self.ok = self.down_since = self.fresh_since = None


# ---------------------------------------------------------------- grup kutusu
class GroupPanel(QGroupBox):
    """Bir grubun alanlarını gösteren kutu (GNSS, IMU...). Taze veri yoksa alan NO DATA yazar."""

    def __init__(self, title, fields):
        super().__init__(title)
        self.grid = QGridLayout(self)
        self.labels = {}                     # anahtar -> (değer etiketi, format)
        for key, label, template in fields:
            self.labels[key] = (self.add_row(label), template)
        self.extra_style = {}                # anahtar -> değere göre ek stil (Landing Status rengi)
        self.status = None                   # durum satırı (add_status ile eklenir)

    def add_row(self, label):
        """Alt alta bir satır ekler: solda ad, sağda değer. Değer etiketini döndürür."""
        row = self.grid.rowCount() if self.grid.count() else 0   # boş grid de rowCount()=1 der
        self.grid.addWidget(QLabel(label), row, 0)
        value = QLabel(NO_DATA)
        value.setStyleSheet(NO_DATA_STYLE)
        self.grid.addWidget(value, row, 1)
        return value

    def add_wide(self, widget):
        """İki sütunu kaplayan satır (durum satırı, gösterge şeridi)."""
        self.grid.addWidget(widget, self.grid.rowCount(), 0, 1, 2)

    def add_status(self):
        self.status = QLabel()
        self.add_wide(self.status)
        paint(self.status, GREY, "BAĞLI DEĞİL")

    def show_values(self, values, fresh):
        """fresh(anahtar) True ise değeri, değilse NO DATA yazar."""
        for key, (label, template) in self.labels.items():
            if fresh(key):
                style = VALUE_STYLE + self.extra_style.get(key, lambda v: "")(values[key])
                set_label(label, fmt(template, values[key]), style)
            else:
                set_label(label, NO_DATA, NO_DATA_STYLE)


# ---------------------------------------------------------------- ana pencere
class GroundStation(QMainWindow):
    def __init__(self, port, baud, log_dir="logs"):
        super().__init__()
        self.setWindowTitle("Görev Yükü Ground Station")
        self.setStyleSheet("QGroupBox { font-size: 16px; font-weight: bold; } "
                           "QLabel { font-size: 15px; }")
        self.baud = baud
        self.log_root = log_dir
        self.reader = None
        self.session = None             # aktif kayıt oturumu (Bağlan'da açılır, Kes'te kapanır)
        self.session_at = None          # Bağlan'a basılan an (monotonic)
        self.linked = False
        self.linked_at = None
        self.last_packet = None
        self.values = {}                # alan -> en son gelen değer
        self.seen = {}                  # alan -> en son ne zaman geldi (monotonic)
        # Son geçerli GNSS konumu: (lat, lon, saat, monotonic). Bilerek SİLİNMEZ, yeni oturumda
        # da ekranda kalır: kurtarma ekibi son geçerli konuma gider (şartname EK-8, 4.2.17).
        self.last_fix = None
        self.rx_times = deque()         # son paket zamanları (Hz hesabı için, en çok RATE_WINDOW_S kadar)
        self.low_rate_since = None      # hız 5 Hz altına ne zaman düştü
        self.low_rate_warned = False
        self.lidar_oor = False          # LiDAR menzil dışı mı (olayı sadece değişince yazmak için)
        self.last_lz = None             # son LANDING_ZONE paketi: (sözlük, monotonic)
        self.mode_logged = None         # event log'a yazılan son mod (RAMPA/UÇUŞ), değişince yazılır

        # System göstergeleri. COMM: her TELEMETRY paketinde "seq" var, yani paket gelme zamanı.
        self.sensors = {
            "COMM": Sensor("COMM", ("seq",), "COMM ERROR", "COMM_LOST", "COMM_OK"),
            "LIDAR": Sensor("LIDAR", ("lidar_distance",), "LIDAR ERROR", "LIDAR_LOST", "LIDAR_OK"),
            "IMU": Sensor("IMU", ("roll", "pitch", "yaw"), "IMU ERROR", "IMU_ERROR", "IMU_OK"),
            "GNSS": Sensor("GNSS", ("latitude", "longitude"), "GNSS LOST", "GNSS_LOST", "GNSS_OK"),
        }
        # İniş skoru sensör değil, görev yükünün hesabı: System'de göstergesi yok, kendi kutusunda.
        self.landing = Sensor("LANDING", ("landing_score",), "LANDING VERİSİ YOK",
                              "LANDING_LOST", "LANDING_OK", source="PAYLOAD", level="WARNING")

        # --- üst bar: port + bağlan + bağlantı durumu
        self.port_edit = QLineEdit(port)
        self.connect_btn = QPushButton("Bağlan")
        self.connect_btn.clicked.connect(self.toggle_connection)
        self.link_label = QLabel()
        self.link_label.setMinimumWidth(300)
        top = QHBoxLayout()
        top.addWidget(QLabel("Port:"))
        top.addWidget(self.port_edit, 1)
        top.addWidget(self.connect_btn)
        top.addWidget(self.link_label)

        # --- gruplar
        self.panels = {name: GroupPanel(TITLES[name], fields) for name, fields in GROUPS.items()}
        self.panels["LANDING"].extra_style["landing_status"] = landing_style
        self.panels["LIDAR"].extra_style["obstacle"] = obstacle_style
        self.fix_label = self.panels["GNSS"].add_row("Son geçerli konum")
        self.lz_lat_label = self.panels["LANDING"].add_row("Zone Lat")
        self.lz_lon_label = self.panels["LANDING"].add_row("Zone Lon")
        self.lz_age_label = self.panels["LANDING"].add_row("Son LZ paketi")
        for name in ("GNSS", "IMU", "LIDAR", "LANDING"):
            self.panels[name].add_status()
        system = self.panels["SYSTEM"]
        self.rate_label = system.add_row("Paket hızı")
        self.age_label = system.add_row("Son paket")
        strip = QHBoxLayout()
        self.indicators = {}
        for name in self.sensors:
            indicator = QLabel()
            indicator.setMinimumWidth(130)
            strip.addWidget(indicator)
            self.indicators[name] = indicator
        strip_box = QWidget()
        strip_box.setLayout(strip)
        system.add_wide(strip_box)

        grid = QGridLayout()
        grid.addWidget(self.panels["GNSS"], 0, 0)
        grid.addWidget(self.panels["IMU"], 0, 1)
        grid.addWidget(self.panels["LIDAR"], 0, 2)
        grid.addWidget(self.panels["LANDING"], 1, 0)
        grid.addWidget(self.panels["SYSTEM"], 1, 1, 1, 2)

        # --- olay listesi
        self.events = QListWidget()
        self.events.setMaximumHeight(170)

        root = QVBoxLayout()
        root.addLayout(top)
        root.addLayout(grid)
        root.addWidget(QLabel("Olaylar"))
        root.addWidget(self.events)
        central = QWidget()
        central.setLayout(root)
        self.setCentralWidget(central)
        self.resize(1200, 760)
        self.statusBar().showMessage("Kayıt yok — Bağlan'a basınca yeni oturum klasörü açılır")

        # --- 200 ms'de bir durum kontrolü
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start(200)
        self.refresh_status()

    # ---- bağlantı
    def toggle_connection(self):
        if self.reader is None:
            self.start_session()
        else:
            self.stop_session("Bağlantı kullanıcı tarafından kesildi")

    def start_session(self):
        port = self.port_edit.text().strip()
        try:
            self.session = SessionLog(self.log_root, meta={"port": port, "baud": self.baud})
        except OSError as e:
            self.add_event("ERROR", "APP", "LOG_DIR_ERROR", f"Log klasörü açılamadı: {e}")
            return
        # önceki oturumun değerleri ve durumları yeni oturuma taşınmasın (last_fix hariç)
        self.values.clear()
        self.seen.clear()
        for sensor in (*self.sensors.values(), self.landing):
            sensor.reset()
        self.last_packet = None
        self.session_at = time.monotonic()
        self.rx_times.clear()
        self.low_rate_since, self.low_rate_warned = None, False
        self.lidar_oor = False
        self.last_lz = None
        self.mode_logged = None
        self.add_event("INFO", "APP", "SESSION_START", self.session.dir)
        self.reader = SerialReader(port, self.baud, self.session)
        self.reader.packet.connect(self.on_packet)
        self.reader.landing_zone.connect(self.on_landing_zone)
        self.reader.event.connect(self.add_event)
        self.reader.link.connect(self.on_link)
        self.reader.start()
        self.connect_btn.setText("Kes")
        self.port_edit.setEnabled(False)

    def stop_session(self, reason):
        # Kapanırken durum kontrolü çalışmasın: wait() sırasında veri gelmiyor, yoksa event log'a
        # SESSION_END'den hemen önce sahte COMM_LOST/LIDAR_LOST... yazılır (düşük hızda görüldü).
        self.timer.stop()
        self.reader.stop()
        self.reader.wait()
        QApplication.processEvents()   # thread'den kuyrukta kalan olaylar da log'a girsin
        r = self.reader
        stats = {"valid_packets": r.valid, "invalid_packets": r.invalid, "lost_packets": r.lost}
        self.add_event("INFO", "APP", "SESSION_END", f"{reason}. Özet: {r.valid} geçerli, "
                                                     f"{r.invalid} geçersiz, {r.lost} kayıp paket")
        log_dir = self.session.dir
        try:
            self.session.close(stats)
            message = f"Kayıt kapandı: {log_dir}"
        except OSError as e:                  # disk dolu vb.: program yine de kapanabilmeli
            message = f"KAYIT TAM KAPATILAMADI ({e}): {log_dir}"
            self.session = None               # bozuk dosyaya olay yazmayı deneme
            self.add_event("ERROR", "APP", "LOG_CLOSE_ERROR", message)
        self.statusBar().showMessage(message)
        self.reader = self.session = None
        self.linked = False
        self.linked_at = self.session_at = None
        self.connect_btn.setText("Bağlan")
        self.port_edit.setEnabled(True)
        self.timer.start(200)
        self.refresh_status()

    def on_link(self, up):
        self.linked = up
        self.linked_at = time.monotonic() if up else None

    # ---- veri
    def on_packet(self, data):
        now = time.monotonic()
        self.last_packet = now
        self.rx_times.append(now)
        for key, value in data.items():
            self.values[key] = value
            self.seen[key] = now
        if "latitude" in data and "longitude" in data:
            self.last_fix = (data["latitude"], data["longitude"], datetime.now(), now)
        self.refresh_status()           # ekranı 200 ms beklemeden hemen güncelle

    def on_landing_zone(self, data):
        """LANDING_ZONE paketi. rx_times'a EKLENMEZ: Hz sadece TELEMETRY'yi sayar."""
        self.last_lz = (data, time.monotonic())
        self.refresh_status()

    def mode(self):
        """RAMPA ya da UÇUŞ. Son bilinen uçuş durumuna bakar (veri kesik olsa bile son durum geçerli).
        Durum hiç bilinmiyorsa UÇUŞ: sıkı eşik, hata geç değil erken görünsün."""
        return "RAMPA" if self.values.get("state") in RAMP_STATES else "UÇUŞ"

    def stale_s(self):
        """Şu anki moda göre zaman aşımı (sn)."""
        return TIMEOUTS[self.mode()]

    def fresh(self, key, now):
        """Bu alana son stale_s() içinde veri geldi mi? (Bağlı değilken hiçbir alan taze değil.)"""
        t = self.seen.get(key)
        return self.reader is not None and t is not None and now - t <= self.stale_s()

    def lidar_out_of_range(self, now):
        """LiDAR şu an menzil dışı mı? (0xFFFE: yüksekte normal, ARIZA DEĞİL.)
        Menzil dışı bilgisi taze olmalı ve son mesafe ölçümünden daha yeni olmalı."""
        t = self.seen.get("lidar_out_of_range")
        return self.fresh("lidar_out_of_range", now) and t > self.seen.get("lidar_distance", -1.0)

    def refresh_status(self):
        now = time.monotonic()
        while self.rx_times and now - self.rx_times[0] > max(RATE_WINDOW_S.values()):
            self.rx_times.popleft()
        rate = self._measure_rate(now)

        self._log_mode()
        self._show_values(now, rate)
        self._show_sensors(now)
        self._show_link(now, rate)
        self._check_rate(now, rate)

        if self.reader is not None:            # durum çubuğu: kayıt bilgisi
            r = self.reader
            self.statusBar().showMessage(
                f"● KAYIT: {self.session.dir}   |   {r.valid} geçerli  •  "
                f"{r.invalid} geçersiz  •  {r.lost} kayıp paket")

    def _measure_rate(self, now):
        """Paket hızı (Hz): penceredeki paketlerin aralıklarından. Pencere uçuşta 3 sn, rampada 10 sn.
        Veri kesildiyse (zaman aşımı) 0: eski paketlerden hesaplanmış hız gösterilmesin.
        Sadece SON KESİNTİDEN SONRAKİ paketler sayılır: kesintiyi COMM_LOST zaten yazdı. Yoksa
        veri geri geldikten sonra 3 sn boyunca hız düşük görünür, sahte COMM_LATENCY yazılırdı."""
        stale = self.stale_s()
        if self.last_packet is None or now - self.last_packet > stale:
            return 0.0
        window = RATE_WINDOW_S[self.mode()]
        times = [self.rx_times[-1]]
        for t in reversed(list(self.rx_times)[:-1]):   # sondan geriye: kesinti ya da pencere sonuna kadar
            if now - t > window or times[0] - t > stale:
                break
            times.insert(0, t)
        if len(times) < 2:
            return 0.0
        return (len(times) - 1) / (times[-1] - times[0])

    def is_low_rate(self, rate):
        """Şartname 4.3.7: uçuşta en az 5 Hz (ölçüm payıyla). Rampada 0.5 Hz normal: hiç düşük değil."""
        return self.mode() == "UÇUŞ" and rate < MIN_RATE_HZ - RATE_TOLERANCE_HZ

    def _show_values(self, now, rate):
        for panel in self.panels.values():
            panel.show_values(self.values, lambda key: self.fresh(key, now))
        if self.lidar_out_of_range(now):      # NO DATA yerine: ölçüm yok ama sensör sağlam
            set_label(self.panels["LIDAR"].labels["lidar_distance"][0], "OUT OF RANGE",
                      VALUE_STYLE + f"color: black; background: {YELLOW}; padding: 2px 8px;")
        self._show_landing_zone(now)

        if self.last_fix is None:
            set_label(self.fix_label, NO_DATA, NO_DATA_STYLE)
        else:                                  # GNSS kesikken turuncu: bu konum ESKİ
            lat, lon, clock, t = self.last_fix
            stale = "" if self.fresh("latitude", now) else f"color: {ORANGE};"
            set_label(self.fix_label, f"{lat:.6f}, {lon:.6f}\n{clock:%H:%M:%S} ({ago(now - t)})",
                      "font-size: 15px; font-weight: bold;" + stale)

        if self.reader is None:
            set_label(self.rate_label, NO_DATA, NO_DATA_STYLE)
            set_label(self.age_label, NO_DATA, NO_DATA_STYLE)
            return
        set_label(self.rate_label, f"{rate:.1f} Hz",
                  VALUE_STYLE + (f"color: {RED};" if self.is_low_rate(rate) else ""))
        if self.last_packet is None:
            set_label(self.age_label, NO_DATA, NO_DATA_STYLE)
        else:
            age = now - self.last_packet
            text = f"{age * 1000:.0f} ms önce" if age < 10 else ago(age)
            set_label(self.age_label, text, VALUE_STYLE + (f"color: {RED};" if age > self.stale_s() else ""))

    def _show_landing_zone(self, now):
        """Seçilen iniş bölgesinin koordinatı (1 Hz). LZ_STALE_S'den eskiyse koordinat NO DATA,
        paketin yaşı kırmızı yazılmaya devam eder (ne zamandır gelmediği görülsün)."""
        if self.reader is None or self.last_lz is None:
            for label in (self.lz_lat_label, self.lz_lon_label, self.lz_age_label):
                set_label(label, NO_DATA, NO_DATA_STYLE)
            return
        lz, t = self.last_lz
        age = now - t
        fresh = age <= LZ_STALE_S and "lz_latitude" in lz   # koordinat geçersizse decode koymaz
        for label, key in ((self.lz_lat_label, "lz_latitude"), (self.lz_lon_label, "lz_longitude")):
            if fresh:
                set_label(label, f"{lz[key]:.6f}", VALUE_STYLE)
            else:
                set_label(label, NO_DATA, NO_DATA_STYLE)
        zone = f"Bölge {lz['landing_zone']}, " if "landing_zone" in lz else ""
        set_label(self.lz_age_label, zone + ago(age),
                  "font-size: 15px; font-weight: bold;" + ("" if age <= LZ_STALE_S else f"color: {RED};"))

    def _evaluate(self, sensor, now):
        """Dönüş: (ok, ekran metni). ok=None: henüz karar yok (gri)."""
        times = [self.seen.get(key) for key in sensor.keys]
        if None in times:
            # Hiç veri gelmedi: "son veri" olmadığı için süre bağlantı anından (bağlantı yoksa
            # Bağlan'a basılan andan) sayılır.
            start = self.linked_at if self.linked_at is not None else self.session_at
            if now - start <= FIRST_DATA_S:
                return None, "VERİ BEKLENİYOR"
            return False, f"{sensor.error_text}  (hiç veri yok)"
        age = now - min(times)
        if age <= self.stale_s():
            return True, "OK"
        return False, f"{sensor.error_text}  ({age:.1f} sn)"

    def _update(self, sensor, now):
        """Sensörün durumunu hesaplar, DEĞİŞTİYSE olay yazar. Dönüş: (ok, ekran metni)."""
        ok, text = self._evaluate(sensor, now)
        if ok:
            if sensor.fresh_since is None:
                sensor.fresh_since = now
            if sensor.ok is False and now - sensor.fresh_since < RECOVER_S:
                return False, f"{sensor.error_text}  (veri geliyor, bekleniyor)"
        else:
            sensor.fresh_since = None
        if ok is None or ok == sensor.ok:      # karar yok ya da değişiklik yok: olay yok
            return ok, text
        if not ok:                             # OK (ya da ilk karar) -> ERROR
            times = [self.seen.get(key) for key in sensor.keys]
            sensor.down_since = None if None in times else min(times)
            if sensor.down_since is None:
                detail = f"bağlandıktan beri hiç veri yok ({FIRST_DATA_S:.0f} sn)"
            else:
                detail = f"{duration(self.stale_s())}'den uzun süredir veri yok ({self.mode()})"
            if sensor is not self.sensors["COMM"] and self.sensors["COMM"].ok is False:
                detail += " (iletişim de yok)"
            self.add_event(sensor.level, sensor.source, sensor.lost_event, detail)
        elif sensor.ok is False:               # ERROR -> OK (veri RECOVER_S'dir kesintisiz geliyor)
            # kesinti = son eski veri ile ilk yeni veri arası (RECOVER_S beklemesi dahil değil)
            gap = (f", {sensor.fresh_since - sensor.down_since:.1f} sn kesinti"
                   if sensor.down_since is not None else "")
            self.add_event("INFO", sensor.source, sensor.ok_event, f"veri geri geldi{gap}")
        sensor.ok = ok
        return ok, text

    def _check_lidar_range(self, now):
        """Menzil dışı durumu DEĞİŞİNCE olay yazar (her pakette değil)."""
        out = self.lidar_out_of_range(now)
        if out == self.lidar_oor:
            return
        if out:
            self.add_event("INFO", "LIDAR", "LIDAR_OUT_OF_RANGE", "zemin ölçüm menzili dışında (arıza değil)")
        elif self.fresh("lidar_distance", now):   # gerçekten ölçüm geldi. Gelmediyse LIDAR_LOST yazılacak
            self.add_event("INFO", "LIDAR", "LIDAR_IN_RANGE", "mesafe yeniden ölçülüyor")
        self.lidar_oor = out

    def _show_sensors(self, now):
        if self.reader is None:
            for name, indicator in self.indicators.items():
                paint(indicator, GREY, f"{name}  —")
            for name in ("GNSS", "IMU", "LIDAR", "LANDING"):
                paint(self.panels[name].status, GREY, "BAĞLI DEĞİL")
            return

        self._check_lidar_range(now)
        for name, sensor in self.sensors.items():   # COMM ilk: diğerlerinin olayı ona bakıyor
            if name == "LIDAR" and self.lidar_oor:  # menzil dışı: sarı, LIDAR_LOST yazılmaz
                paint(self.indicators[name], YELLOW, "LIDAR OUT OF RANGE", fg="black")
                paint(self.panels[name].status, YELLOW, "OUT OF RANGE (arıza değil)", fg="black")
                continue
            ok, text = self._update(sensor, now)
            color = GREY if ok is None else GREEN if ok else RED
            paint(self.indicators[name], color,
                  f"{name}  OK" if ok else sensor.error_text if ok is False else f"{name}  —")
            if name in self.panels:
                paint(self.panels[name].status, color, text)

        # İniş skoru inişten önce üretilmez: yokluğu hata değil (paket akışı sürüyorsa)
        landing_panel = self.panels["LANDING"]
        if self.fresh("state", now) and self.values["state"] not in LANDING_STATES:
            self.landing.reset()
            paint(landing_panel.status, GREY, "İNİŞTE HESAPLANACAK")
        else:
            ok, text = self._update(self.landing, now)
            paint(landing_panel.status, GREY if ok is None else GREEN if ok else RED, text)

    def _show_link(self, now, rate):
        if self.reader is None:
            self._link(GREY, "BAĞLI DEĞİL")
        elif not self.linked:
            self._link(RED, "BAĞLANTI YOK — yeniden deneniyor")
        elif self.last_packet is None or now - self.last_packet > self.stale_s():
            self._link(ORANGE, "BAĞLI — VERİ GELMİYOR")
        elif self.is_low_rate(rate):
            self._link(ORANGE, f"BAĞLI — DÜŞÜK HIZ {rate:.1f} Hz (< {MIN_RATE_HZ})")
        else:
            self._link(GREEN, f"BAĞLI  •  {rate:.1f} Hz  •  {self.mode()}")

    def _check_rate(self, now, rate):
        """Şartname 4.3.7: veri en az 5 Hz gelmeli. LOW_RATE_GRACE_S (4 sn) boyunca altında kalırsa olay yaz.
        Sadece UÇUŞ'ta: rampada görev yükü bilerek 0.5 Hz gönderiyor.
        (Veri hiç gelmiyorsa bunu COMM göstergesi zaten yazıyor.)"""
        receiving = (self.linked and self.last_packet is not None
                     and now - self.last_packet <= self.stale_s())
        settled = self.linked_at is not None and now - self.linked_at > RATE_SETTLE_S
        low = self.is_low_rate(rate)           # rampada hep False: uyarı yok
        if receiving and settled and low:
            if self.low_rate_since is None:
                self.low_rate_since = now
            if not self.low_rate_warned and now - self.low_rate_since >= LOW_RATE_GRACE_S:
                self.add_event("WARNING", "COMM", "COMM_LATENCY",
                               f"veri hızı {rate:.1f} Hz (şartname: en az {MIN_RATE_HZ} Hz)")
                self.low_rate_warned = True
        elif receiving and not low:
            if self.low_rate_warned:
                self.add_event("INFO", "COMM", "COMM_RATE_OK", f"veri hızı normale döndü: {rate:.1f} Hz")
            self.low_rate_since, self.low_rate_warned = None, False
        elif not receiving:
            # veri hiç gelmiyor: hız ölçülemez, sayacı sıfırla (kesintiyi COMM zaten yazıyor).
            # Böylece kesintiden dönerken hız sıfırdan yükselirken yanlış alarm çıkmaz.
            self.low_rate_since = None

    def _log_mode(self):
        """Mod (RAMPA/UÇUŞ) DEĞİŞİNCE event log'a yaz: hangi eşiğin ne zaman geçerli olduğu
        sonradan log'dan okunabilsin. Durum hiç gelmediyse yazılmaz."""
        if self.reader is None or "state" not in self.values or self.mode() == self.mode_logged:
            return
        self.mode_logged = self.mode()
        rate = f", en az {MIN_RATE_HZ} Hz" if self.mode() == "UÇUŞ" else ", hız uyarısı kapalı"
        self.add_event("INFO", "APP", "TIMEOUT_MODE",
                       f"{self.mode()}: zaman aşımı {duration(self.stale_s())}{rate}")

    def _link(self, color, text):
        set_label(self.link_label, text, f"color: white; background: {color}; padding: 6px; "
                                         f"font-weight: bold;")

    # ---- olaylar
    def add_event(self, level, source, event, detail=""):
        item = QListWidgetItem(f"{datetime.now():%H:%M:%S}  [{level}]  {source}  {event}  {detail}")
        if level == "ERROR":
            item.setForeground(QColor(RED))
        elif level == "WARNING":
            item.setForeground(QColor(ORANGE))
        self.events.insertItem(0, item)
        if self.events.count() > 500:              # liste sonsuza kadar büyümesin (dosyada hepsi var)
            self.events.takeItem(self.events.count() - 1)
        if self.session is not None:
            try:
                self.session.event(level, source, event, detail)
            except OSError:
                pass                                # disk hatası okuma thread'inde zaten raporlanıyor

    def closeEvent(self, e):
        if self.reader:
            self.stop_session("Program kapatıldı")
        super().closeEvent(e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="socket://127.0.0.1:50007")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()
    app = QApplication(sys.argv)
    win = GroundStation(args.port, args.baud)
    win.showMaximized()                # hakem ekranında/laptopta kenardan taşmasın, tüm alan görünsün
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

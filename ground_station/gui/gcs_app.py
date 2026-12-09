#!/usr/bin/env python3
"""
Görev yükü Ground Station (PySide6). Depo kökünden çalıştırılır:

    python -m ground_station.gui.gcs_app                 # varsayılan: simülatör
    python -m ground_station.gui.gcs_app --port COM3     # gerçek cihaz

Yapı:
    SerialReader (ayrı thread)                 --sinyal-->  GroundStation (arayüz)
    - bayt okur, çerçeveye ayırır, çözer                    - panelleri günceller
    - HER baytı diske yazar (session_log.py)                - 200 ms'de bir bayatlık/hız kontrolü
    - seq ile kayıp paket tespit eder                       - olayları events.log'a yazar
    - bağlantı koparsa yeniden dener
"""
import argparse
import sys
import time
from collections import deque
from datetime import datetime

import serial
from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMainWindow, QPushButton, QVBoxLayout,
                               QWidget)

from ground_station.session_logging.session_log import SessionLog, now_iso
from ground_station.telemetry.decode import decode_frame
from ground_station.telemetry.frames import FrameBuffer

# Bir sensörden bu kadar saniye veri gelmezse ERROR. 10 Hz'de 500 ms = arka arkaya 5 paket
# kaybı. Radyoda tek tük kayıp (1-2 paket) alarm vermez, gerçek kesinti yarım saniyede görünür.
# Plan: 500 ms. Saha testinde yanlış alarm çıkarsa artırılacak.
STALE_S = 0.5
FIRST_DATA_S = 3.0     # bağlandıktan sonra bu sürede hiç veri gelmeyen sensör hatalı sayılır
RECONNECT_S = 2.0      # bağlantı koparsa kaç saniyede bir yeniden denensin
MIN_RATE_HZ = 5        # şartname 4.3.7: bilimsel veri yer istasyonuna en az 5 Hz
LOW_RATE_GRACE_S = 2.0 # hız bu kadar süre 5 Hz altında kalırsa uyar

BAD_EVENT_S = 1.0      # geçersiz veri olayı en fazla saniyede bir yazılır (raw.log'da hepsi var)
LANDING_STATES = ("DESCENT", "LANDED")   # iniş skoru bu durumlarda beklenir

GREEN, ORANGE, RED, GREY = "#2e7d32", "#ef6c00", "#c62828", "#757575"
STALE_GREY = "#b0b0b0"
VALUE_STYLE = "font-size: 22px; font-weight: bold;"


# ---------------------------------------------------------------- okuma thread'i
class SerialReader(QThread):
    """Seri porttan okur ve HER paketi diske yazar. Arayüzü dondurmamak için ayrı thread'de
    çalışır. Kayıt da burada yapıldığı için arayüz yavaşlasa bile veri kaydı aksamaz.
    Arayüzle sadece sinyallerle konuşur (thread'den widget'a doğrudan dokunulmaz)."""
    packet = Signal(dict)          # geçerli TELEMETRY paketi geldi
    event = Signal(str, str)       # (seviye, mesaj) -> olay listesine/log'a
    link = Signal(bool)            # bağlantı açıldı / kapandı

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
                    self.event.emit("ERROR", f"Port açılamadı, yeniden deneniyor: {e}")
                    open_error_shown = True
                self._wait(RECONNECT_S)
                continue
            open_error_shown = False

            self.link.emit(True)
            self.event.emit("INFO", f"Bağlandı: {self.port}")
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
                self.event.emit("ERROR", f"Bağlantı koptu: {type(e).__name__}: {e}")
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
            self._record(timestamp, chunk.raw, data is not None, data if is_telemetry else None)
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
        """Geçersiz veri. Yanlış baud gibi durumda olay listesi dolmasın diye sınırlanır."""
        self.invalid += 1
        now = time.monotonic()
        if self._last_bad_event is not None and now - self._last_bad_event < BAD_EVENT_S:
            self._suppressed += 1
            return
        more = f", öncesinde {self._suppressed} tane daha" if self._suppressed else ""
        self.event.emit("ERROR", f"Geçersiz paket ({reason}, {len(raw)} bayt{more}): "
                                 f"{raw[:16].hex(' ')}")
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
                self.event.emit("ERROR", f"DİSKE YAZILAMIYOR: {e}")
                self._disk_error = True

    def _check_seq(self, seq, payload_ms):
        """Sıra numarasından kayıp paket tespiti (u16: 65535'ten sonra 0)."""
        if self._last_seq is not None:
            if payload_ms < self._last_ms:
                self.event.emit("WARNING", f"Görev yükü saati geri gitti ({self._last_ms} -> "
                                           f"{payload_ms} ms): yeniden başlamış olabilir")
            else:
                gap = (seq - self._last_seq - 1) & 0xFFFF
                if 0 < gap < 0x8000:
                    self.lost += gap
                    self.event.emit("WARNING", f"PAKET KAYBI: {gap} paket "
                                               f"(son seq {self._last_seq}, gelen {seq})")
                elif gap >= 0x8000:
                    self.event.emit("WARNING", f"Seq sırası bozuk ({self._last_seq} -> {seq})")
        self._last_seq, self._last_ms = seq, payload_ms

    def _report(self, data):
        """Olay olarak yazılacak bilgiler. Tekrar eden durumlar sadece değişince yazılır."""
        kind = data["type"]
        if kind == "TELEMETRY":
            if data["state"] != self._last_state:
                self.event.emit("INFO", f"Uçuş durumu: {data['state']}")
                self._last_state = data["state"]
            if data["range_errors"] != self._range_errors:
                self._range_errors = data["range_errors"]
                if self._range_errors:
                    self.event.emit("WARNING", f"ARALIK DIŞI DEĞER: {', '.join(self._range_errors)}")
        elif kind == "HEARTBEAT":
            if data["errors"] != self._last_errors:
                level = "WARNING" if data["errors"] else "INFO"
                self.event.emit(level, f"Görev yükü hata maskesi: 0x{data['errors']:04X}")
                self._last_errors = data["errors"]
        elif kind == "EVENT":
            self.event.emit("INFO", f"Görev yükü olayı: {data['event']} (arg {data['arg']})")
        elif kind == "ACK":
            self.event.emit("INFO", f"ACK: {data['cmd']} {data['ack']}")
        elif kind != "CMD":
            self.event.emit("WARNING", f"Bilinmeyen paket tipi {kind}")

    def _wait(self, seconds):
        end = time.monotonic() + seconds
        while self._running and time.monotonic() < end:
            time.sleep(0.05)


# ---------------------------------------------------------------- sensör paneli
class SensorPanel(QGroupBox):
    """Bir sensörün değerlerini ve durumunu (OK / hata) gösteren kutu."""

    def __init__(self, title, fields, error_text, optional=()):
        """fields: [(anahtar, etiket, format), ...]   error_text: veri yoksa yazılacak uyarı
        optional: pakette olmasa da panelin güncellenebildiği alanlar ("—" gösterilir)"""
        super().__init__(title)
        self.error_text = error_text
        self.optional = optional
        self.not_expected = ""         # doluysa: veri bu aşamada beklenmiyor, hata sayılmaz
        self.last_update = None        # en son ne zaman veri geldi (monotonic)
        self.ok = None                 # son kontrol sonucu (olay üretmek için)
        self.labels = {}

        grid = QGridLayout(self)
        for row, (key, label, fmt) in enumerate(fields):
            grid.addWidget(QLabel(label), row, 0)
            value = QLabel("—")
            value.setStyleSheet(VALUE_STYLE)
            grid.addWidget(value, row, 1)
            self.labels[key] = (value, fmt)
        self.state = QLabel("VERİ BEKLENİYOR")
        grid.addWidget(self.state, len(fields), 0, 1, 2)
        self._paint(GREY, "VERİ BEKLENİYOR")

    def update_values(self, data):
        """Paket bu panelin TÜM alanlarını içeriyorsa günceller (örn. GNSS için lat+lon)."""
        if not all(key in data or key in self.optional for key in self.labels):
            return
        for key, (label, fmt) in self.labels.items():
            label.setText(fmt.format(data[key]) if key in data else "—")
            label.setStyleSheet(VALUE_STYLE)
        self.last_update = time.monotonic()

    def reset(self):
        """Yeni oturum: süre ve durum sıfırlanır. Son değer gri olarak ekranda kalır
        (son bilinen konum kaybolmasın)."""
        self.last_update = None
        self.ok = None
        self.not_expected = ""
        self._paint(GREY, "VERİ BEKLENİYOR")

    def check(self, now, linked_at):
        """Veri bayat mı diye bakar, paneli boyar.
        linked_at: bağlantının kurulduğu an (bağlı değilse None).
        Dönüş: "LOST" (yeni koptu), "BACK" (geri geldi) ya da None (değişiklik yok)."""
        fresh = self.last_update is not None and now - self.last_update <= STALE_S
        if self.not_expected and not fresh:
            self.ok = None
            self._paint(GREY, self.not_expected)
            return None
        if self.last_update is None:
            # Hiç veri gelmedi: "son veri" olmadığı için süre bağlantı anından sayılır.
            if linked_at is None or now - linked_at <= FIRST_DATA_S:
                return None
            ok = False
            self._paint(RED, f"{self.error_text}  (hiç veri yok, {now - linked_at:.0f} sn)")
        else:
            age = now - self.last_update
            ok = age <= STALE_S
            if ok:
                self._paint(GREEN, "OK")
            else:
                self._paint(RED, f"{self.error_text}  ({age:.1f} sn)")

        previous, self.ok = self.ok, ok
        if not ok and previous is not False:
            return "LOST"
        if ok and previous is False:
            return "BACK"
        return None

    def _paint(self, color, text):
        self.state.setText(text)
        self.state.setStyleSheet(f"color: white; background: {color}; padding: 4px; "
                                 f"font-weight: bold;")
        if color != GREEN:                   # güncel veri yok: son bilinen değer gri (soluk) kalır
            for label, _ in self.labels.values():
                label.setStyleSheet(VALUE_STYLE + f"color: {STALE_GREY};")


# ---------------------------------------------------------------- ana pencere
class GroundStation(QMainWindow):
    def __init__(self, port, baud, log_dir="logs"):
        super().__init__()
        self.setWindowTitle("Görev Yükü Ground Station")
        self.baud = baud
        self.log_root = log_dir
        self.reader = None
        self.session = None             # aktif kayıt oturumu (Bağlan'da açılır, Kes'te kapanır)
        self.linked = False
        self.linked_at = None
        self.last_packet = None
        self.state = self.state_at = None
        self.rx_times = deque()         # son 1 sn'deki paket zamanları (Hz hesabı için)
        self.low_rate_since = None      # hız 5 Hz altına ne zaman düştü
        self.low_rate_warned = False

        # --- üst bar: port + bağlan + bağlantı durumu
        self.port_edit = QLineEdit(port)
        self.connect_btn = QPushButton("Bağlan")
        self.connect_btn.clicked.connect(self.toggle_connection)
        self.link_label = QLabel()
        self.link_label.setMinimumWidth(260)
        top = QHBoxLayout()
        top.addWidget(QLabel("Port:"))
        top.addWidget(self.port_edit, 1)
        top.addWidget(self.connect_btn)
        top.addWidget(self.link_label)

        # --- sensör panelleri
        self.panels = {
            "ALTITUDE": SensorPanel("ALTITUDE", [("altitude", "İrtifa", "{:.1f} m")], "ALTITUDE YOK"),
            "GNSS": SensorPanel("GNSS", [("latitude", "Lat", "{:.6f}"),
                                         ("longitude", "Lon", "{:.6f}")], "GNSS LOST"),
            "IMU": SensorPanel("IMU", [("roll", "Roll", "{:+.1f}°"),
                                       ("pitch", "Pitch", "{:+.1f}°")], "IMU ERROR"),
            "LIDAR": SensorPanel("LiDAR", [("lidar", "Mesafe", "{:.1f} m")], "LIDAR ERROR"),
            "LANDING": SensorPanel("LANDING", [("landing_status", "Durum", "{}"),
                                               ("landing_score", "Score", "{:.0f} / 100")],
                                   "LANDING VERİSİ YOK", optional=("landing_status",)),
            "SYSTEM": SensorPanel("GÖREV YÜKÜ", [("state", "Uçuş", "{}"),
                                                 ("batt_v", "Batarya", "{:.2f} V")],
                                  "TELEMETRİ YOK"),
        }
        grid = QGridLayout()
        for i, panel in enumerate(self.panels.values()):
            grid.addWidget(panel, i // 3, i % 3)

        # --- olay listesi
        self.events = QListWidget()
        self.events.setMaximumHeight(160)

        root = QVBoxLayout()
        root.addLayout(top)
        root.addLayout(grid)
        root.addWidget(QLabel("Olaylar"))
        root.addWidget(self.events)
        central = QWidget()
        central.setLayout(root)
        self.setCentralWidget(central)
        self.resize(900, 580)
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
            self.add_event("ERROR", f"Log klasörü açılamadı: {e}")
            return
        # önceki oturumun süre/durum bilgisi yeni oturuma taşınmasın
        for panel in self.panels.values():
            panel.reset()
        self.last_packet = self.state = self.state_at = None
        self.rx_times.clear()
        self.low_rate_since, self.low_rate_warned = None, False
        self.add_event("INFO", f"Kayıt başladı: {self.session.dir}")
        self.reader = SerialReader(port, self.baud, self.session)
        self.reader.packet.connect(self.on_packet)
        self.reader.event.connect(self.add_event)
        self.reader.link.connect(self.on_link)
        self.reader.start()
        self.connect_btn.setText("Kes")
        self.port_edit.setEnabled(False)

    def stop_session(self, reason):
        self.reader.stop()
        self.reader.wait()
        QApplication.processEvents()   # thread'den kuyrukta kalan olaylar da log'a girsin
        r = self.reader
        stats = {"valid_packets": r.valid, "invalid_packets": r.invalid, "lost_packets": r.lost}
        self.add_event("INFO", f"{reason}. Özet: {r.valid} geçerli, {r.invalid} geçersiz, "
                               f"{r.lost} kayıp paket")
        log_dir = self.session.dir
        try:
            self.session.close(stats)
            message = f"Kayıt kapandı: {log_dir}"
        except OSError as e:                  # disk dolu vb.: program yine de kapanabilmeli
            message = f"KAYIT TAM KAPATILAMADI ({e}): {log_dir}"
            self.session = None               # bozuk dosyaya olay yazmayı deneme
            self.add_event("ERROR", message)
        self.statusBar().showMessage(message)
        self.reader = self.session = None
        self.linked = False
        self.linked_at = None
        self.connect_btn.setText("Bağlan")
        self.port_edit.setEnabled(True)

    def on_link(self, up):
        self.linked = up
        self.linked_at = time.monotonic() if up else None

    # ---- veri
    def on_packet(self, data):
        now = time.monotonic()
        self.last_packet = now
        self.rx_times.append(now)
        self.state, self.state_at = data["state"], now
        for panel in self.panels.values():
            panel.update_values(data)
        status = data.get("landing_status")
        if status:
            color = {"SAFE": GREEN, "RISKY": ORANGE, "UNSAFE": RED}.get(status, GREY)
            self.panels["LANDING"].labels["landing_status"][0].setStyleSheet(VALUE_STYLE + f"color: {color};")
        self.refresh_status()           # paneli 200 ms beklemeden hemen yeşile çevir

    def refresh_status(self):
        now = time.monotonic()
        while self.rx_times and now - self.rx_times[0] > 1.0:
            self.rx_times.popleft()

        # iniş skoru inişten önce üretilmez: yokluğu hata değil (paket akışı sürüyorsa)
        waiting = (self.state is not None and now - self.state_at <= STALE_S
                   and self.state not in LANDING_STATES)
        self.panels["LANDING"].not_expected = "İNİŞTE HESAPLANACAK" if waiting else ""

        # sensör panelleri: durum değişince olay üret
        for name, panel in self.panels.items():
            change = panel.check(now, self.linked_at)
            if change == "LOST":
                never = panel.last_update is None
                self.add_event("WARNING", panel.error_text + (" (bağlandıktan beri hiç veri yok)"
                                                              if never else ""))
            elif change == "BACK":
                self.add_event("INFO", f"{name} verisi geri geldi")

        # bağlantı göstergesi
        rate = len(self.rx_times)
        if self.reader is None:
            self._link(GREY, "BAĞLI DEĞİL")
        elif not self.linked:
            self._link(RED, "BAĞLANTI YOK — yeniden deneniyor")
        elif self.last_packet is None or now - self.last_packet > STALE_S:
            self._link(ORANGE, "BAĞLI — VERİ GELMİYOR")
        elif rate < MIN_RATE_HZ:
            self._link(ORANGE, f"BAĞLI — DÜŞÜK HIZ {rate} Hz (< {MIN_RATE_HZ})")
        else:
            self._link(GREEN, f"BAĞLI  •  {rate} Hz")
        self._check_rate(now, rate)

        # durum çubuğu: kayıt bilgisi
        if self.reader is not None:
            r = self.reader
            self.statusBar().showMessage(
                f"● KAYIT: {self.session.dir}   |   {r.valid} geçerli  •  "
                f"{r.invalid} geçersiz  •  {r.lost} kayıp paket")

    def _check_rate(self, now, rate):
        """Şartname 4.3.7: veri en az 5 Hz gelmeli. 2 sn boyunca altında kalırsa olay yaz.
        (Veri hiç gelmiyorsa bunu sensör panelleri zaten yazıyor.)"""
        receiving = self.linked and self.last_packet is not None and now - self.last_packet <= STALE_S
        settled = self.linked_at is not None and now - self.linked_at > LOW_RATE_GRACE_S
        if receiving and settled and rate < MIN_RATE_HZ:
            if self.low_rate_since is None:
                self.low_rate_since = now
            if not self.low_rate_warned and now - self.low_rate_since >= LOW_RATE_GRACE_S:
                self.add_event("WARNING", f"DÜŞÜK VERİ HIZI: {rate} Hz (şartname: en az {MIN_RATE_HZ} Hz)")
                self.low_rate_warned = True
        elif receiving and rate >= MIN_RATE_HZ:
            if self.low_rate_warned:
                self.add_event("INFO", f"Veri hızı normale döndü: {rate} Hz")
            self.low_rate_since, self.low_rate_warned = None, False
        elif not receiving:
            # veri hiç gelmiyor: hız ölçülemez, sayacı sıfırla (kesintiyi paneller zaten yazıyor).
            # Böylece kesintiden dönerken hız sıfırdan yükselirken yanlış alarm çıkmaz.
            self.low_rate_since = None

    def _link(self, color, text):
        self.link_label.setText(text)
        self.link_label.setStyleSheet(f"color: white; background: {color}; padding: 6px; "
                                      f"font-weight: bold;")

    # ---- olaylar
    def add_event(self, level, msg):
        self.events.insertItem(0, f"{datetime.now():%H:%M:%S}  [{level}]  {msg}")
        if self.events.count() > 500:              # liste sonsuza kadar büyümesin (dosyada hepsi var)
            self.events.takeItem(self.events.count() - 1)
        if self.session is not None:
            try:
                self.session.event(level, msg)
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
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

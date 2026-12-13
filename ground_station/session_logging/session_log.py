"""
Oturum kaydı. Her "Bağlan" yeni bir klasör açar. Dosya adlarında oturumun başlangıç zamanı var,
böylece dosyalar klasörden dışarı kopyalansa da karışmaz:

    logs/2026-12-18_10-30-00/
        telemetry_2026-12-18_10-30-00.csv  -> çözülmüş TELEMETRY paketleri, her satırda timestamp
        events_2026-12-18_10-30-00.csv     -> olaylar: timestamp, level, source, event, detail
        raw_2026-12-18_10-30-00.log        -> gelen HER bayt (hex), bozuklar dahil: zaman, OK/BAD, hex
        session_2026-12-18_10-30-00.json   -> oturum bilgisi (port, baud, başlangıç/bitiş, sayaçlar)

Kurallar:
- Her paket geldiği anda diske yazılır (flush), saniyede bir de fsync yapılır.
  Bilgisayar kapansa/çökse bile o ana kadarki veri dosyada kalır.
- Eksik alan BOŞ bırakılır; önceki değerle ya da 0 ile doldurulmaz (kesinti gizlenmesin).
- raw log sayesinde parser'da hata çıkarsa veri sonradan yeniden çözülebilir.
- Event log'a sadece DURUM DEĞİŞİMLERİ yazılır (OK -> ERROR, ERROR -> OK), her paket değil.

Dosyalara yazanlar: raw + telemetry -> okuma thread'i, events -> arayüz thread'i.
Her dosyaya tek bir thread yazdığı için kilit gerekmez.
"""
import csv
import json
import os
import time
from datetime import datetime

CSV_COLUMNS = [
    "timestamp",                                         # yer istasyonu saati (ISO, ms)
    # --- plandaki kolonlar (docs: "Log formatları"). Protokolde olmayan alan BOŞ kalır.
    "latitude", "longitude", "altitude",
    "roll", "pitch", "yaw",
    "lidar_distance", "flatness", "slope", "obstacle",
    "landing_zone", "landing_score", "landing_status",
    "lidar_status", "imu_status", "gnss_status", "comm_status",   # bu paketteki durum: OK / ERROR
    # --- analiz için ek kolonlar
    "gcs_t_s",       # oturum başından beri saniye
    "type",          # TELEMETRY (10 Hz) ya da LANDING_ZONE (1 Hz, kendi satırı: koordinat kopyalanmaz)
    "lz_latitude", "lz_longitude",   # seçilen iniş bölgesinin koordinatı (sadece LANDING_ZONE satırında)
    "seq",           # görev yükü paket sıra numarası (kayıp paket buradan bulunur)
    "payload_ms",    # görev yükü saati (ms)
    "state",         # uçuş durumu (IDLE ... LANDED)
    "acc_x", "acc_y", "acc_z", "gyr_x", "gyr_y", "gyr_z",
    "batt_v", "flags",
]
EVENT_COLUMNS = ["timestamp", "level", "source", "event", "detail"]


def now_iso():
    return datetime.now().isoformat(timespec="milliseconds")


def new_session_dir(root):
    """Yeni oturum klasörü açar. Aynı adda klasör varsa ASLA üzerine yazmaz, _2, _3... ekler."""
    base = os.path.join(root, datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
    path, n = base, 1
    while True:
        try:
            os.makedirs(path)                  # klasör varsa FileExistsError
            return path
        except FileExistsError:
            if not os.path.isdir(path):        # klasör değil dosya engelliyor (ör. "logs" adlı dosya)
                raise
            n += 1
            path = f"{base}_{n}"


class SessionLog:
    def __init__(self, root="logs", meta=None):
        self.dir = new_session_dir(root)
        self.name = os.path.basename(self.dir)            # ör. 2026-12-18_10-30-00 (ya da ..._2)
        self.t0 = time.monotonic()
        self._last_sync = self.t0
        self.meta = {"start": now_iso(), **(meta or {})}

        self.telemetry_path = self._path("telemetry", "csv")
        self.events_path = self._path("events", "csv")
        self.raw_path = self._path("raw", "log")
        self.meta_path = self._path("session", "json")

        # newline="": csv modülü satır sonunu kendisi yazar (yoksa Windows'ta araya boş satır girer)
        self._csv_file = open(self.telemetry_path, "w", newline="", encoding="utf-8")
        self._csv = csv.DictWriter(self._csv_file, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        self._csv.writeheader()
        self._raw = open(self.raw_path, "w", encoding="utf-8")
        self._events_file = open(self.events_path, "w", newline="", encoding="utf-8")
        self._events = csv.writer(self._events_file)      # detail içinde virgül olsa da tırnaklar
        self._events.writerow(EVENT_COLUMNS)
        self._events_file.flush()
        self._write_meta()

    def _path(self, kind, ext):
        return os.path.join(self.dir, f"{kind}_{self.name}.{ext}")

    def _write_meta(self):
        with open(self.meta_path, "w", encoding="utf-8") as f:
            json.dump(self.meta, f, ensure_ascii=False, indent=2)

    # ---- okuma thread'i çağırır
    def raw(self, timestamp, data, ok):
        self._raw.write(f"{timestamp}\t{'OK' if ok else 'BAD'}\t{data.hex(' ')}\n")

    def row(self, timestamp, data):
        self._csv.writerow({"timestamp": timestamp,
                            "gcs_t_s": f"{time.monotonic() - self.t0:.3f}", **data})

    def flush(self):
        """Her paketten sonra çağrılır: Python tamponunu boşalt, saniyede bir diske zorla."""
        self._csv_file.flush()
        self._raw.flush()
        now = time.monotonic()
        if now - self._last_sync >= 1.0:
            os.fsync(self._csv_file.fileno())
            os.fsync(self._raw.fileno())
            self._last_sync = now

    # ---- arayüz thread'i çağırır
    def event(self, level, source, event, detail=""):
        """level: INFO / WARNING / ERROR
        source: LIDAR / IMU / GNSS / COMM / PARSER / APP / PAYLOAD
        event: kısa kod (LIDAR_LOST, COMM_OK, INVALID_PACKET...)  detail: serbest açıklama"""
        self._events.writerow([now_iso(), level, source, event, detail])
        self._events_file.flush()

    def close(self, stats=None):
        """Bir dosya hata verse bile diğerlerini kapatır, ilk hatayı en sonda fırlatır."""
        self.meta.update({"end": now_iso(), **(stats or {})})
        error = None
        for f in (self._csv_file, self._raw, self._events_file):
            try:
                f.flush()
                os.fsync(f.fileno())
            except OSError as e:
                error = error or e
            try:
                f.close()
            except OSError as e:
                error = error or e
        try:
            self._write_meta()
        except OSError as e:
            error = error or e
        if error:
            raise error

"""
Oturum kaydı. Her "Bağlan" yeni bir klasör açar:

    logs/20261127_141500/
        session.json   -> oturum bilgisi (port, baud, başlangıç/bitiş, sayaçlar)
        raw.log        -> gelen HER bayt (hex), bozuklar dahil: zaman, OK/BAD, hex
        telemetry.csv  -> çözülmüş TELEMETRY paketleri, her satırda timestamp
        events.log     -> olaylar: bağlantı, hata, sensör kaybı, paket kaybı...

Kurallar:
- Her paket geldiği anda diske yazılır (flush), saniyede bir de fsync yapılır.
  Bilgisayar kapansa/çökse bile o ana kadarki veri dosyada kalır.
- Eksik alan BOŞ bırakılır; önceki değerle ya da 0 ile doldurulmaz (kesinti gizlenmesin).
- raw.log sayesinde parser'da hata çıkarsa veri sonradan yeniden çözülebilir.

Dosyalara yazanlar: raw.log + telemetry.csv -> okuma thread'i, events.log -> arayüz thread'i.
Her dosyaya tek bir thread yazdığı için kilit gerekmez.
"""
import csv
import json
import os
import time
from datetime import datetime

CSV_COLUMNS = [
    "timestamp",     # yer istasyonu saati (ISO, ms)
    "gcs_t_s",       # oturum başından beri saniye
    "seq",           # görev yükü paket sıra numarası
    "payload_ms",    # görev yükü saati (ms)
    "frame",         # son kamera karesi numarası
    "state",         # uçuş durumu (IDLE ... LANDED)
    "latitude", "longitude", "altitude",
    "roll", "pitch", "yaw",
    "lidar",
    "landing_score", "landing_status",   # status protokol v0.1'de yok, gelene kadar boş
    "acc_x", "acc_y", "acc_z", "gyr_x", "gyr_y", "gyr_z",
    "batt_v", "flags",
]


def now_iso():
    return datetime.now().isoformat(timespec="milliseconds")


def new_session_dir(root):
    """Yeni oturum klasörü açar. Aynı adda klasör varsa ASLA üzerine yazmaz, _2, _3... ekler."""
    base = os.path.join(root, datetime.now().strftime("%Y%m%d_%H%M%S"))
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
        self.t0 = time.monotonic()
        self._last_sync = self.t0
        self.meta = {"start": now_iso(), **(meta or {})}

        self._csv_file = open(self._path("telemetry.csv"), "w", newline="", encoding="utf-8")
        self._csv = csv.DictWriter(self._csv_file, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        self._csv.writeheader()
        self._raw = open(self._path("raw.log"), "w", encoding="utf-8")
        self._events = open(self._path("events.log"), "w", encoding="utf-8")
        self._write_meta()

    def _path(self, name):
        return os.path.join(self.dir, name)

    def _write_meta(self):
        with open(self._path("session.json"), "w", encoding="utf-8") as f:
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
    def event(self, level, msg):
        self._events.write(f"{now_iso()} [{level}] {msg}\n")
        self._events.flush()

    def close(self, stats=None):
        """Bir dosya hata verse bile diğerlerini kapatır, ilk hatayı en sonda fırlatır."""
        self.meta.update({"end": now_iso(), **(stats or {})})
        error = None
        for f in (self._csv_file, self._raw, self._events):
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

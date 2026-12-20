"""Oturum kaydı. Her "Bağlan" yeni bir klasör açar:

    logs/2026-12-22_14-30-05/
        meta.json          oturum bilgisi, sözleşme durumu, sayaçlar
        raw_frames.hex     gelen HER bayt (bozuklar dahil): zaman, port, OK ya da hata kodu, hex
        oukb.csv           çözülmüş Ö-UKB paketleri
        payload.csv        çözülmüş görev yükü paketleri (+ science_hex)
        events.csv         olaylar: timestamp, level, source, event, detail

- Her satır geldiği anda dosyaya verilir (flush), saniyede bir diske zorlanır (fsync).
- Eksik alan BOŞ bırakılır, 0 ya da önceki değerle doldurulmaz.
- Ham kayıt sayesinde çözücüde hata çıkarsa veri sonradan yeniden çözülebilir.
Kilit burada yok: station.py bütün çağrıları kendi kilidi altında yapar.
"""
import csv
import json
import os
import time
from datetime import datetime

from ground_station import contract as c

FORMAT_LINE = "# FORMAT: GECICI v0 – nihai paket sözleşmesi gelene kadar"
COMMON = ["pc_time_iso", "pc_mono_s", "port", "channel", "source_id", "counter", "lost_since_prev",
          "pkt_time_s", "pkt_time_wraps", "rssi_dbm", "snr_db", "mode", "status", "valid_fix", "fix",
          "sats", "lat", "lon", "gps_alt_m", "baro_alt_m", "batt_v"]
COLUMNS = {
    c.OUKB: COMMON + ["vspeed_ms", "pressure_hpa", "acc_x_g", "acc_y_g", "acc_z_g",
                      "ang_x_deg", "ang_y_deg", "ang_z_deg", "saturated"],
    c.PAYLOAD: COMMON + ["science_hex", "saturated"],
}
CSV_NAMES = {c.OUKB: "oukb.csv", c.PAYLOAD: "payload.csv"}
RAW_COLUMNS = ["pc_time_iso", "pc_mono_s", "port", "result", "hex"]
EVENT_COLUMNS = ["timestamp", "level", "source", "event", "detail"]


def now_iso():
    return datetime.now().isoformat(timespec="milliseconds")


def csv_row(row):
    """Paket satırını CSV'ye yazılacak biçime çevirir (oturum kaydı ve dışa aktarma ortak kullanır)."""
    fix = row["valid_fix"]
    return {**row, "pc_mono_s": f"{row['pc_mono_s']:.3f}", "valid_fix": None if fix is None else int(fix),
            "saturated": " ".join(row["saturated"])}


def new_session_dir(root):
    """Yeni oturum klasörü açar. Aynı adda klasör varsa ASLA üzerine yazmaz, _2, _3... ekler."""
    base = os.path.join(root, datetime.now().strftime("%Y-%m-%d_%H-%M-%S"))
    path, n = base, 1
    while True:
        try:
            os.makedirs(path)
            return path
        except FileExistsError:
            if not os.path.isdir(path):        # "logs" adlı bir DOSYA engelliyor
                raise
            n += 1
            path = f"{base}_{n}"


class SessionLog:
    def __init__(self, root="logs", meta=None):
        self.dir = new_session_dir(root)
        self.rows = {c.OUKB: 0, c.PAYLOAD: 0}      # yazılan satır sayısı (ekranda gösterilir)
        self.last_write = None
        self._last_sync = time.monotonic()
        self.meta = {"format": FORMAT_LINE.removeprefix("# "), "contract_status": c.CONTRACT_STATUS,
                     "start": now_iso(), **(meta or {})}
        self._files = []
        self._raw = self._open("raw_frames.hex", RAW_COLUMNS)
        self._csv = {source: self._open(name, COLUMNS[source]) for source, name in CSV_NAMES.items()}
        self._events = self._open("events.csv", EVENT_COLUMNS)
        self._write_meta()

    def _open(self, name, columns):
        # newline="": satır sonunu csv modülü yazar (yoksa Windows'ta araya boş satır girer)
        f = open(os.path.join(self.dir, name), "w", newline="", encoding="utf-8")
        self._files.append(f)
        f.write(FORMAT_LINE + "\r\n")                  # csv modülü de \r\n kullanıyor
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        f.flush()
        return writer

    def _write_meta(self):
        with open(os.path.join(self.dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(self.meta, f, ensure_ascii=False, indent=2)

    def raw(self, iso, mono_s, port, result, data):
        self._raw.writerow({"pc_time_iso": iso, "pc_mono_s": f"{mono_s:.3f}", "port": port,
                            "result": result, "hex": data.hex()})

    def packet(self, row):
        self._csv[row["source"]].writerow(csv_row(row))        # None alanlar boş yazılır
        self.rows[row["source"]] += 1

    def event(self, iso, level, source, event, detail=""):
        self._events.writerow({"timestamp": iso, "level": level, "source": source,
                               "event": event, "detail": " ".join(detail.split())})     # tek satır kalsın

    def flush(self):
        for f in self._files:
            f.flush()
        now = time.monotonic()
        if now - self._last_sync >= 1.0:
            self._last_sync = now
            for f in self._files:
                os.fsync(f.fileno())
        self.last_write = now_iso()

    def close(self, stats=None):
        """Bir dosya hata verse bile diğerlerini kapatır, ilk hatayı en sonda fırlatır."""
        self.meta.update({"end": now_iso(), **(stats or {})})
        error = None
        for f in self._files:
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

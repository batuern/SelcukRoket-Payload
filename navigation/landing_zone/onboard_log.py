"""Görev yükü üzerinde (SD kart) bilimsel veri kaydı.

Şartname EK-5 madde 1.5: bilimsel veriler yer istasyonuna kesintisiz iletilmeli VE görev yükü
üzerinde de depolanıp Yarışma Komitesine teslim edilmelidir; aksi halde görev tam başarılı olsa
bile "kısmî başarı" sayılır. Yer istasyonu kaydı (Sümeyra) bunun yerine geçmez.

Üç dosya yazılır (her oturum ayrı klasörde):
- nav.csv       : NavData (konum + yönelim), her örnek
- zones.csv     : her karar anında bölge bazlı arazi analizi ve skorlar
- decisions.csv : her LandingResult (durum, bölge, skor, etiket, koordinat, gerekçe)

Güç kesintisinde veri kaybını azaltmak için her satırdan sonra flush, her FSYNC_EVERY satırda
fsync yapılır. Kayıt hatası (SD dolu / çıkmış) görev yazılımını DURDURMAZ: hata sayılır ve
`errors` ile raporlanır.
"""
import csv
import os
import time

FSYNC_EVERY = 25

NAV_COLS = ["t", "latitude", "longitude", "altitude", "roll", "pitch", "yaw", "gnss_fix", "gnss_age_s"]
ZONE_COLS = ["t", "zone", "flatness", "obstacle", "slope_deg", "free_area", "sensor_confidence",
             "east_m", "north_m", "score", "label", "raw_score", "vetoed_by"]
DECISION_COLS = ["t", "status", "zone", "score", "label", "latitude", "longitude",
                 "coordinate_source", "reasons"]


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.7f}" if abs(v) < 1000 else f"{v:.3f}"
    if isinstance(v, (list, tuple)):
        return ";".join(str(x) for x in v)
    return v


class OnboardLogger:
    def __init__(self, root, session=None):
        session = session or time.strftime("%Y%m%d_%H%M%S")
        self.dir = os.path.join(root, session)
        self.errors = 0
        self.rows = {"nav": 0, "zones": 0, "decisions": 0}
        self._files, self._writers = {}, {}
        try:
            os.makedirs(self.dir, exist_ok=True)
            for name, cols in (("nav", NAV_COLS), ("zones", ZONE_COLS), ("decisions", DECISION_COLS)):
                f = open(os.path.join(self.dir, f"{name}.csv"), "a", newline="", encoding="utf-8")
                w = csv.writer(f)
                if f.tell() == 0:
                    w.writerow(cols)
                self._files[name], self._writers[name] = f, w
        except OSError:
            self.errors += 1

    def _write(self, name, row):
        w = self._writers.get(name)
        if w is None:
            self.errors += 1
            return
        try:
            w.writerow([_fmt(v) for v in row])
            f = self._files[name]
            f.flush()
            self.rows[name] += 1
            if self.rows[name] % FSYNC_EVERY == 0:
                os.fsync(f.fileno())
        except (OSError, ValueError):
            self.errors += 1

    def nav(self, n):
        self._write("nav", [n.timestamp, n.latitude, n.longitude, n.altitude, n.roll, n.pitch, n.yaw,
                            int(bool(n.gnss_fix)), getattr(n, "gnss_age_s", None)])

    def zones(self, t, zone_scores):
        for zs in zone_scores:
            tr = zs.terrain
            self._write("zones", [t, tr.zone, tr.flatness, tr.obstacle, tr.slope_deg, tr.free_area,
                                  tr.sensor_confidence, tr.east_m, tr.north_m, zs.score, zs.label,
                                  zs.raw_score, zs.vetoed_by])

    def decision(self, r):
        self._write("decisions", [r.timestamp, r.status, r.zone, r.score, r.label, r.latitude,
                                  r.longitude, r.coordinate_source, r.reasons])

    def close(self):
        for f in self._files.values():
            try:
                f.flush()
                os.fsync(f.fileno())
                f.close()
            except (OSError, ValueError):
                self.errors += 1
        self._files, self._writers = {}, {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def rate_hz(path, col="t"):
    """Kayıttaki ortalama örnek hızı (Hz). Şartname 4.3.7 için >= 5 Hz kontrolü."""
    with open(path, encoding="utf-8") as f:
        ts = [float(r[col]) for r in csv.DictReader(f) if r[col]]
    if len(ts) < 2 or ts[-1] == ts[0]:
        return 0.0
    return (len(ts) - 1) / (ts[-1] - ts[0])

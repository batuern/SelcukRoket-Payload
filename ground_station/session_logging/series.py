"""Kayıt satırlarından grafik serisi ve CSV dışa aktarma. Canlı veri ve eski kayıt aynı satır biçimini kullanır."""
import csv
import math
import os

from ground_station import contract as c
from ground_station.session_logging.session_log import COLUMNS, FORMAT_LINE, csv_row
from ground_station.telemetry.tracker import ADAPT_MAX_S, RATE_WINDOW_S

NAN = math.nan                 # grafikte boşluk: çizgi burada kopar


def is_gap(previous, row):
    """İki paket arası kesinti mi? Uzun boşluk tek başına yetmez: sayaçta kayıp yoksa kart yavaş gönderiyordur
    (rampa, iniş sonrası). 15 sn'den uzun boşluk her zaman kesintidir."""
    elapsed = row["pc_mono_s"] - previous["pc_mono_s"]
    return elapsed > ADAPT_MAX_S or (bool(row["lost_since_prev"]) and elapsed > c.STALE_S.get(previous["mode"], 1.0))


def value_series(rows, key):
    """(zamanlar, değerler). Boş değerde ve kesintide NaN: grafik olmayan veriyi düz çizgiyle birleştirmesin."""
    times, values, previous = [], [], None
    for row in rows:
        if previous is not None and is_gap(previous, row):
            times.append(previous["pc_mono_s"])
            values.append(NAN)
        times.append(row["pc_mono_s"])
        values.append(NAN if row[key] is None else row[key])
        previous = row
    return times, values


def lonely_points(times, values):
    """İki yanı da boş olan noktalar. Çizgi bunları gösteremez, nokta olarak ayrıca çizilir."""
    empty = [True, *map(math.isnan, values), True]
    lonely = [i for i in range(len(values)) if not empty[i + 1] and empty[i] and empty[i + 2]]
    return [times[i] for i in lonely], [values[i] for i in lonely]


def rate_series(rows):
    """Her paket anında ölçülen hız (Hz), canlı ekrandaki gibi: uçuşta son 5 sn, rampada son 30 sn.
    Kesintide ve mod değişince ölçüm baştan başlar."""
    times, values, start = [], [], 0
    for i, row in enumerate(rows):
        if i and is_gap(rows[i - 1], row):
            times.append(rows[i - 1]["pc_mono_s"])
            values.append(NAN)
            start = i
        elif i and row["mode"] != rows[i - 1]["mode"]:
            start = i
        now = row["pc_mono_s"]
        while now - rows[start]["pc_mono_s"] > RATE_WINDOW_S.get(row["mode"], 5.0):
            start += 1
        span = now - rows[start]["pc_mono_s"]
        times.append(now)
        values.append((i - start) / span if i - start >= 2 and span > 0 else NAN)
    return times, values


def export_csv(path, source, rows, start=None, end=None):
    """start-end (oturum saniyesi, uçlar dahil) arasını kaydeder. Okuyucuyla geri okunabilir.
    Önce geçici dosyaya yazılır: yarıda hata olursa eski dosya bozulmaz. Dönüş: satır sayısı."""
    chosen = [row for row in rows if (start is None or row["pc_mono_s"] >= start)
              and (end is None or row["pc_mono_s"] <= end)]
    temporary = path + ".tmp"
    try:
        with open(temporary, "w", newline="", encoding="utf-8") as f:
            f.write(FORMAT_LINE + "\r\n")
            writer = csv.DictWriter(f, fieldnames=COLUMNS[source], extrasaction="ignore")
            writer.writeheader()
            writer.writerows(csv_row(row) for row in chosen)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return len(chosen)

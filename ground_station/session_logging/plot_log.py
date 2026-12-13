#!/usr/bin/env python3
"""Oturum CSV'sinden irtifa, LiDAR ve Landing Score grafiği çizer (PNG).

    python -m ground_station.session_logging.plot_log logs/2026-12-18_10-30-00/telemetry_2026-12-18_10-30-00.csv

Boş hücreler (o anda veri yok) çizilmez; grafikte boşluk olarak görünür.
"""
import csv
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def column(rows, name):
    return [float(r[name]) if r[name] != "" else float("nan") for r in rows]


path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    # Sadece TELEMETRY satırları: LANDING_ZONE satırlarında irtifa boş, çizgi her saniye kopardı.
    # "type" kolonu olmayan eski log'larda bütün satırlar TELEMETRY.
    rows = [r for r in csv.DictReader(f) if r.get("type", "TELEMETRY") == "TELEMETRY"]
t = column(rows, "gcs_t_s")

fig, (ax1, ax2) = plt.subplots(2, 1, sharex=True, figsize=(9, 6))
ax1.plot(t, column(rows, "altitude"), label="Altitude")
ax1.plot(t, column(rows, "lidar_distance"), label="LiDAR", alpha=0.7)
ax1.set_ylabel("m")
ax1.legend()
ax1.grid(True)
ax2.plot(t, column(rows, "landing_score"), color="tab:orange")
ax2.set_ylabel("Landing Score")
ax2.set_xlabel("Oturum zamanı (s)")
ax2.grid(True)
fig.suptitle(path)
out = path.rsplit(".", 1)[0] + ".png"
fig.savefig(out, dpi=120, bbox_inches="tight")
print("Kaydedildi:", out)

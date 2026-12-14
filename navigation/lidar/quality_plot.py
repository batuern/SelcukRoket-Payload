
import csv
from pathlib import Path
import matplotlib.pyplot as plt

folder = Path(__file__).parent

with open(folder / "sample_quality_data.csv",
          encoding="utf-8") as file:
    raw_data = list(csv.DictReader(file))

with open(folder / "validated_data.csv",
          encoding="utf-8") as file:
    valid_data = list(csv.DictReader(file))

total = len(raw_data)
valid = len(valid_data)
invalid = total - valid

labels = ["Ham Veri", "Gecerli Veri", "Gecersiz Veri"]
values = [total, valid, invalid]
colors = ["royalblue", "seagreen", "crimson"]

plt.figure(figsize=(10, 6))

bars = plt.bar(labels, values, color=colors)

plt.bar_label(bars, padding=4, fontsize=13)

plt.title("LiDAR - Sentetik Veri Kalite Analizi")
plt.ylabel("Olcum Sayisi")
plt.ylim(0, max(values) + 2)
plt.grid(axis="y", alpha=0.2)

plt.tight_layout()

plt.savefig(folder / "quality_report.png", dpi=300)
plt.show()

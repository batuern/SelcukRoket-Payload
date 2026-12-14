
import csv
import statistics
from pathlib import Path
import matplotlib.pyplot as plt

folder = Path(__file__).parent

with open(folder / "sample_data.csv", encoding="utf-8") as file:
    distances = [
        float(row["distance_m"])
        for row in csv.DictReader(file)
    ]

mean = statistics.mean(distances)
std = statistics.stdev(distances)

print("--- SENTETIK VERI ISTATISTIK RAPORU ---")
print(f"Olcum sayisi: {len(distances)}")
print(f"Ortalama: {mean:.4f} m")
print(f"Standart sapma: {std:.4f} m")
print(f"Varyans: {statistics.variance(distances):.6f} m²")

plt.figure(figsize=(10, 5))
plt.hist(distances, bins=5, color="steelblue",
         edgecolor="black")

plt.axvline(mean, color="red", linestyle="--",
            label="Ortalama")

plt.title("Sentetik Olcum Dagilimi")
plt.xlabel("Mesafe (m)")
plt.ylabel("Olcum Sayisi")
plt.legend()
plt.tight_layout()
plt.savefig(folder / "noise_analysis.png", dpi=300)
plt.show()

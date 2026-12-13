
import csv
from pathlib import Path
import matplotlib.pyplot as plt

folder = Path(__file__).parent

ids = []
distances = []

with open(folder / "sample_data.csv", encoding="utf-8") as file:
    reader = csv.DictReader(file)

    for row in reader:
        ids.append(int(row["measurement_id"]))
        distances.append(float(row["distance_m"]))

plt.figure(figsize=(10, 5))

plt.plot(ids, distances, marker="o", color="blue",
         label="Ornek olcumler")

plt.title("LiDAR - Sentetik Ham Veri Grafigi")
plt.xlabel("Olcum numarasi")
plt.ylabel("Mesafe (m)")
plt.grid(True, alpha=0.3)
plt.legend()
plt.tight_layout()

plt.savefig(folder / "raw_data_plot.png", dpi=300)

plt.show()

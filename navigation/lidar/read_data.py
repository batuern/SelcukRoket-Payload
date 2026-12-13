
import csv
from pathlib import Path

file_path = Path(__file__).parent / "sample_data.csv"

distances = []

with open(file_path, "r", encoding="utf-8") as file:
    reader = csv.DictReader(file)

    for row in reader:
        distance = float(row["distance_m"])
        distances.append(distance)

        print(f"Olcum {row['measurement_id']}: {distance:.2f} m")

print("\n--- OLCUM RAPORU ---")
print(f"Toplam veri: {len(distances)}")
print(f"Minimum mesafe: {min(distances):.2f} m")
print(f"Maksimum mesafe: {max(distances):.2f} m")
print(f"Ortalama mesafe: {sum(distances)/len(distances):.2f} m")

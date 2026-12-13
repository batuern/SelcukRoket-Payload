
import csv
import math
from pathlib import Path

folder = Path(__file__).parent

valid = []
invalid = []

with open(folder / "sample_quality_data.csv",
          encoding="utf-8") as file:

    reader = csv.DictReader(file)

    for row in reader:
        try:
            distance = float(row["distance_m"])

            if not math.isfinite(distance) or distance < 0:
                raise ValueError("Gecersiz mesafe")

            valid.append(row)

        except (ValueError, TypeError):
            invalid.append(row)

with open(folder / "validated_data.csv", "w",
          newline="", encoding="utf-8") as file:

    writer = csv.DictWriter(
        file,
        fieldnames=["measurement_id", "distance_m"]
    )

    writer.writeheader()
    writer.writerows(valid)

print("--- VERI KALITE RAPORU ---")
print(f"Toplam olcum: {len(valid) + len(invalid)}")
print(f"Gecerli olcum: {len(valid)}")
print(f"Gecersiz olcum: {len(invalid)}")

print("\nAyiklanan veriler:")

for row in invalid:
    print(row)

print("\nSonuc: validated_data.csv")
